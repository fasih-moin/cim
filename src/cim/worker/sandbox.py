"""How `cim worker run` runs the worker in a sandbox. `plan_worker_launch` is pure.

```
systemd-run --user --scope --quiet --collect --unit=cim-worker-<launch id>
            -p MemoryMax=… -p TasksMax=… -p CPUQuota=… --
  env --unset=<every variable the worker must not see> --
  bwrap --die-with-parent --new-session --unshare-pid --ro-bind / / --dev /dev --proc /proc
        --tmpfs /tmp --tmpfs <user home> --tmpfs <user runtime dir> --dir /tmp/home
        [--ro-bind <shown> <shown> …] --chdir /tmp/home --
  <python> -I -m cim worker run --in-sandbox --socket <socket> [--config <cim.toml>] …
```

The pieces are the ones the broker launches stdio MCP servers with (`cim.connections.sandbox`):

- **Scope:** the worker and everything it starts are one cgroup, with `[worker.limits]` from
  `cim.toml`. The daemon reads the scope from the kernel for every client. Inside a
  `cim-worker-…` scope a client may only start, record and end its own sessions and list and
  call tools; it may never approve, connect, reload or stop anything.
- **Environment:** exactly `PATH`, `HOME` (`/tmp/home`, inside the private `/tmp`), `LANG`
  and the worker's Claude API credential (`ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`).
  They are the *process environment* of `systemd-run`, never arguments, so the credential is
  never in a `/proc/<pid>/cmdline`. `env --unset` drops what only `systemd-run` needed.
- **Filesystem:** read-only; a private `/tmp`; the user's home and runtime folder empty. Shown
  back, read-only: the Python environment and the interpreter it was made from, the folder
  `cim` is imported from, `cim.toml` (that file only) and the broker's socket (that file only,
  not the runtime folder). The repository itself is not shown: a `.env` beside it may hold the
  secrets of connections, which only the broker may have.
- **Processes:** its own process list (`--unshare-pid`): the user's other processes, and their
  command lines, are not there. The cgroup filesystem is read-only, so the worker cannot move
  itself out of its scope.
- **Network:** on, for the Claude API.
- **Refused, never weakened:** with no bubblewrap or no systemd user session, the plan raises
  `SandboxError`. Only `--no-sandbox`, which the broker logs as a warning, runs the worker
  without its sandbox.

The launch id names the scope (`cim-worker-inv-<12 hex>`). The broker's session id does not
exist yet when the scope starts; `worker.session_started` records the scope, which ties the two.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import cim
from cim.common.config import WorkerLimits
from cim.common.scope import (
    kill_scope,
    read_members,
    read_proc,
    scope_cgroup,
    wait_empty,
)
from cim.connections.sandbox import (
    BASE_PATH,
    LaunchPlan,
    SandboxError,
    bwrap_command,
    hidden_roots,
    launch_env,
    program_paths,
    scope_command,
    visible,
)

CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
SANDBOX_HOME = Path("/tmp/home")
PRIVATE_TMP = Path("/tmp")
UNIT_PREFIX = "cim-worker-"
INTERRUPT_GRACE_S = 10.0
_UNIT = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_WORKER_SCOPE = re.compile(r"^cim-worker-[^/]*\.scope$")
# The sandbox's own helpers in the scope, which a Ctrl-C forwarded to the worker must skip.
_HELPERS = frozenset({"bwrap", "systemd-run", "env"})


def package_root() -> Path:
    """The folder `cim` is imported from: `src/` in a checkout, site-packages when installed."""
    return Path(cim.__file__).resolve().parent.parent


def worker_unit(invocation_id: str) -> str:
    """`cim-worker-<invocation id>`, the scope's unit name (without `.scope`)."""
    if not _UNIT.match(invocation_id):
        raise SandboxError(f"not a usable launch id: {invocation_id!r}")
    return f"{UNIT_PREFIX}{invocation_id}"


def inner_command(args: Sequence[str], *, python: str | None = None) -> list[str]:
    """What runs inside: this interpreter, isolated (`-I`), re-running `cim worker run`."""
    return [python or sys.executable, "-I", "-m", "cim", "worker", "run", "--in-sandbox", *args]


def plan_worker_launch(
    command: Sequence[str],
    *,
    socket: Path,
    config: Path | None,
    limits: WorkerLimits,
    credentials: Mapping[str, str],
    invocation_id: str,
    bwrap: str | None,
    host_env: Mapping[str, str],
    readable: Sequence[Path] = (),
    package: Path | None = None,
) -> LaunchPlan:
    """The sandboxed launch of `command` (see `inner_command`); see the module docstring.

    `credentials` holds only `CREDENTIALS` names. `readable` are more paths to show read-only
    (tests use it for their own scripts); `package` is where `cim` is imported from.
    """
    if bwrap is None:
        raise SandboxError(
            "the worker runs under bubblewrap (bwrap), which is not installed; install it "
            "(it is the `bubblewrap` package), or use --no-sandbox for development only"
        )
    if not host_env.get("XDG_RUNTIME_DIR", "").strip():
        raise SandboxError(
            "no user session: XDG_RUNTIME_DIR is not set, so the worker has no systemd scope"
        )
    extra = sorted(set(credentials) - set(CREDENTIALS))
    if extra:
        raise SandboxError(f"only {', '.join(CREDENTIALS)} may be passed in, not {extra}")
    if not command or not command[0].startswith("/"):
        raise SandboxError("the worker's program must be an absolute path")
    if not socket.is_absolute() or not socket.exists():
        raise SandboxError(f"no broker daemon socket at {socket}: start `cim broker serve`")
    if config is not None and (not config.is_absolute() or not config.is_file()):
        raise SandboxError(f"the config must be an existing file, by absolute path: {config}")
    missing = [str(path) for path in readable if not path.is_absolute() or not path.exists()]
    if missing:
        raise SandboxError(f"readable paths must exist, by absolute path: {missing}")

    unit = worker_unit(invocation_id)
    worker_env = {
        "PATH": BASE_PATH,
        "HOME": str(SANDBOX_HOME),
        "LANG": "C.UTF-8",
        **{name: value for name, value in credentials.items() if value},
    }
    argv = scope_command(
        unit,
        memory_max=limits.memory_max,
        tasks_max=limits.tasks_max,
        cpu_quota=limits.cpu_quota,
        child_env=worker_env,
    )
    # Paths under /tmp are gone too (the sandbox's /tmp is private), so they are shown back.
    hidden = (*hidden_roots(host_env), PRIVATE_TMP)
    wanted = [
        *program_paths(command[:1]),  # the program only: no other argument is shown
        package or package_root(),
        *([config] if config is not None else []),
        socket,
        *readable,
    ]
    argv += bwrap_command(
        bwrap,
        network=True,
        hidden=hidden_roots(host_env),
        shown=visible(wanted, hidden),
        chdir=SANDBOX_HOME,
        own_pids=True,
        dirs=(SANDBOX_HOME,),
    )
    argv += command
    return LaunchPlan(
        argv=tuple(argv),
        env=launch_env(worker_env, host_env),
        unit=unit,
        bwrap=True,
        network=True,
        server_env_names=tuple(sorted({*worker_env, "PWD"})),
    )


def in_worker_scope(cgroup_text: str | None = None) -> bool:
    """True if this process runs in a `cim-worker-…` scope (from `/proc/self/cgroup`)."""
    text = read_proc(Path("/proc/self/cgroup")) if cgroup_text is None else cgroup_text
    for line in (text or "").splitlines():
        hierarchy, _, rest = line.partition(":")
        if hierarchy != "0":
            continue
        _controllers, _, path = rest.partition(":")
        return any(_WORKER_SCOPE.match(part) for part in path.split("/"))
    return False


def run_plan(plan: LaunchPlan, *, grace_s: float = INTERRUPT_GRACE_S) -> int:
    """Run `plan` to its end and return the worker's exit code; leave nothing behind.

    The sandbox starts in its own process group, so a Ctrl-C reaches only this process, which
    passes it on to the worker inside (not to bwrap, whose death would kill the worker before
    it ends its session). After `grace_s` the scope is killed.
    """
    proc = subprocess.Popen(  # noqa: S603 - a fixed command built by plan_worker_launch
        list(plan.argv),
        env=dict(plan.env),
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        try:
            return proc.wait()
        except KeyboardInterrupt:
            interrupt(plan.unit)
            try:
                proc.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            return 130
    finally:
        if plan.unit is not None:
            cgroup = scope_cgroup(plan.unit)
            if cgroup is not None:
                kill_scope(cgroup, plan.unit)
                wait_empty(cgroup)


def interrupt(unit: str | None) -> None:
    """SIGINT to the worker in scope `unit`: every member but the sandbox's helpers."""
    cgroup = scope_cgroup(unit) if unit is not None else None
    if cgroup is None:
        return
    for member in read_members(cgroup):
        if member.comm in _HELPERS:
            continue
        try:
            os.kill(member.pid, signal.SIGINT)
        except OSError:
            pass  # already gone
