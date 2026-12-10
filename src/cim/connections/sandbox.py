"""How the broker launches a stdio MCP server (design §4.2). Pure: it plans, it runs nothing.

```
systemd-run --user --scope --quiet --collect --unit=cim-mcp-<id>-<inv>
            -p MemoryMax=… -p TasksMax=… -p CPUQuota=… --
  env --unset=<every variable the server must not see> --
  bwrap --die-with-parent --new-session [--unshare-net] --ro-bind / / --dev /dev --proc /proc
        --tmpfs /tmp --tmpfs <user home> --tmpfs <user runtime dir>
        [--ro-bind <shown> <shown> …] --bind <home> <home> [--bind <writable> …] --chdir <cwd> --
  <command …>
```

- **Scope:** every server process, children included, is in its own cgroup, with the
  connection's limits. Closing the connection kills the whole cgroup (`cim.common.scope`).
- **Environment:** the server gets exactly `PATH`, a fresh `HOME`, `LANG` and the connection's
  declared variables. These are the *process environment* of `systemd-run`, which passes them
  on. They are never written as command-line arguments, which every local user can read in
  `/proc/<pid>/cmdline`, so a secret never appears in one. `env --unset` then drops what only
  `systemd-run` needed (`XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS`, which would let the
  server talk to the user's systemd), what systemd adds to every unit (`INVOCATION_ID`), and
  what the MCP SDK adds from the host (`USER`, `SHELL`, ...). Under bwrap the server also has
  `PWD`, its working folder.
- **Sandbox:** `bwrap` makes the whole filesystem read-only, except the fresh `HOME`, a private
  `/tmp` and the connection's `writable` paths, and removes the network unless
  `network = true`. Without `bwrap`, a connection that asks for `network = false` is refused,
  never silently run with the network. A connection with `network = true` then runs in its
  scope only.
- **Hidden:** the user's home and runtime folder (`$XDG_RUNTIME_DIR`) are empty inside the
  sandbox. The live tests showed why: read-only is still readable, so a server could read SSH
  keys, the `.env` secrets, other tools' credentials and CIM's evidence key; and the runtime
  folder holds the broker's own socket, which a same-user process could use to approve itself.
  The server gets back, read-only, only what it needs (`shown_paths`): the absolute paths in its
  command (for a program in a Python virtual environment, that environment and the interpreter
  it was made from), its `cwd`, and the connection's `readable` paths. Its fresh `HOME` and
  `writable` paths are then mounted read-write on top.

The pieces (`scope_command`, `launch_env`, `bwrap_command`, `program_paths`, `visible`) are
shared: `cim.worker.sandbox` builds the worker's sandbox from the same ones.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS

from cim.common.scope import unit_name
from cim.connections.config import McpStdioConnection

BASE_PATH = "/usr/local/bin:/usr/bin:/bin"
# What systemd-run needs to reach the user manager. The server must not have them.
LAUNCHER_ONLY = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
# What systemd adds to the environment of every unit it starts; not ours to pass on.
SYSTEMD_ADDED = ("INVOCATION_ID",)


class SandboxError(RuntimeError):
    """The server cannot be launched as the connection asks. Nothing was started."""


@dataclass(frozen=True)
class LaunchPlan:
    """A command line and the environment of its first process.

    The broker builds plans only with `plan_launch`. Tests may build a plain one, with no
    unit, to run a fake server directly.
    """

    argv: tuple[str, ...]
    env: Mapping[str, str] = field(repr=False)  # may hold resolved secrets
    cwd: Path | None = None
    unit: str | None = None  # the systemd scope to kill on close
    home: Path | None = None  # the server's fresh HOME, removed on close
    bwrap: bool = False
    network: bool = True
    server_env_names: tuple[str, ...] = ()  # what the server sees (names only, for the log)


def find_bwrap() -> str | None:
    return shutil.which("bwrap")


def plan_launch(
    connection: McpStdioConnection,
    *,
    declared_env: Mapping[str, str],
    home: Path,
    invocation_id: str,
    bwrap: str | None,
    host_env: Mapping[str, str],
) -> LaunchPlan:
    """The launch of `connection`. `declared_env` is its `env` with secrets already resolved."""
    if not connection.network and bwrap is None:
        raise SandboxError(
            f"{connection.id}: network = false needs bubblewrap (bwrap), which is not installed; "
            "install it, or set network = true to run this server with the network"
        )
    missing = [str(path) for path in connection.writable if not path.is_dir()]
    if missing:
        raise SandboxError(f"{connection.id}: writable paths must be existing folders: {missing}")
    unreadable = [str(path) for path in connection.readable if not path.exists()]
    if unreadable:
        raise SandboxError(f"{connection.id}: readable paths must exist: {unreadable}")
    if connection.cwd is not None and not connection.cwd.is_dir():
        raise SandboxError(f"{connection.id}: cwd is not a folder: {connection.cwd}")
    if "XDG_RUNTIME_DIR" not in host_env:
        raise SandboxError("no user session: XDG_RUNTIME_DIR is not set, so no systemd scope")
    if bwrap is None and "=" in connection.command[0]:
        raise SandboxError(f"{connection.id}: the program name must not contain '='")

    unit = unit_name("mcp", connection.id, invocation_id)
    server_env = {"PATH": BASE_PATH, "HOME": str(home), "LANG": "C.UTF-8", **declared_env}
    limits = connection.limits
    argv = scope_command(
        unit,
        memory_max=limits.memory_max,
        tasks_max=limits.tasks_max,
        cpu_quota=limits.cpu_quota,
        child_env=server_env,
    )
    if bwrap is not None:
        hidden = hidden_roots(host_env)
        argv += bwrap_command(
            bwrap,
            network=connection.network,
            hidden=hidden,
            shown=shown_paths(connection, hidden),
            writable=(home, *connection.writable),
            chdir=connection.cwd or home,
        )
    argv += connection.command
    return LaunchPlan(
        argv=tuple(argv),
        env=launch_env(server_env, host_env),
        cwd=connection.cwd,
        unit=unit,
        home=home,
        bwrap=bwrap is not None,
        network=connection.network,
        # bwrap sets PWD to the folder it starts the server in.
        server_env_names=tuple(sorted({*server_env, *(["PWD"] if bwrap is not None else [])})),
    )


def scope_command(
    unit: str, *, memory_max: str, tasks_max: int, cpu_quota: str, child_env: Mapping[str, str]
) -> list[str]:
    """`systemd-run … --unit=<unit> -p <limits> -- env --unset=… --`: what starts the scope.

    `env --unset` removes everything the child must not have that is not in `child_env`: what
    only `systemd-run` needed, what systemd adds to every unit, and what the MCP SDK adds.
    """
    added = set(DEFAULT_INHERITED_ENV_VARS) | set(LAUNCHER_ONLY) | set(SYSTEMD_ADDED)
    drop = sorted(added - set(child_env))
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--unit={unit}",
        "-p",
        f"MemoryMax={memory_max}",
        "-p",
        f"TasksMax={tasks_max}",
        "-p",
        f"CPUQuota={cpu_quota}",
        "--",
        "env",
        *(f"--unset={name}" for name in drop),
        "--",
    ]


def launch_env(child_env: Mapping[str, str], host_env: Mapping[str, str]) -> dict[str, str]:
    """The environment `systemd-run` starts with: the child's, plus what it needs itself."""
    return {**child_env, **{key: host_env[key] for key in LAUNCHER_ONLY if key in host_env}}


def bwrap_command(
    bwrap: str,
    *,
    network: bool,
    hidden: tuple[Path, ...],
    shown: tuple[Path, ...],
    writable: tuple[Path, ...] = (),
    chdir: Path,
    own_pids: bool = False,
    dirs: tuple[Path, ...] = (),
) -> list[str]:
    """`bwrap … --`: a read-only root, private `/tmp`, `hidden` emptied, `shown` read-only.

    `writable` paths are mounted read-write on top, `dirs` are made inside the sandbox (after
    `/tmp` and the hidden folders are emptied), and `own_pids` gives it its own process list.
    """
    args = [bwrap, "--die-with-parent", "--new-session"]
    if own_pids:
        args.append("--unshare-pid")
    if not network:
        args.append("--unshare-net")
    args += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    for root in hidden:
        args += ["--tmpfs", str(root)]
    for path in dirs:
        args += ["--dir", str(path)]
    for path in shown:
        args += ["--ro-bind", str(path), str(path)]
    for path in writable:
        args += ["--bind", str(path), str(path)]
    args += ["--chdir", str(chdir), "--"]
    return args


def hidden_roots(host_env: Mapping[str, str]) -> tuple[Path, ...]:
    """The user's home and runtime folder: empty inside the sandbox."""
    found: list[Path] = []
    for name in ("HOME", "XDG_RUNTIME_DIR"):
        value = host_env.get(name, "").strip()
        if not value:
            continue
        path = Path(value)
        if path.is_absolute() and path != Path("/") and path.is_dir() and path not in found:
            found.append(path)
    return tuple(found)


def under(path: Path, roots: tuple[Path, ...]) -> bool:
    """True if `path` is one of `roots` or inside one."""
    return any(path == root or path.is_relative_to(root) for root in roots)


def _venv_of(path: Path) -> Path | None:
    """The virtual environment a program lives in (`<venv>/bin/<program>`), if any."""
    for candidate in (path.parent.parent, path.parent):
        if (candidate / "pyvenv.cfg").is_file():
            return candidate
    return None


def _interpreter_of(venv: Path) -> Path | None:
    """The installation a virtual environment was made from (`home` in its pyvenv.cfg)."""
    try:
        text = (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "home" and value.strip():
            bin_dir = Path(value.strip())
            return bin_dir.parent if bin_dir.name == "bin" else bin_dir
    return None


def program_paths(command: Sequence[str]) -> list[Path]:
    """What the absolute paths in `command` need: for a program in a Python virtual
    environment, that environment and the interpreter it was made from."""
    wanted: list[Path] = []
    for arg in command:
        if not arg.startswith("/"):
            continue
        path = Path(arg)
        if not path.exists():
            continue
        venv = _venv_of(path) if path.is_file() else None
        wanted.append(venv or path)
        if path.resolve() != path:
            wanted.append(path.resolve())
        if venv is not None:
            interpreter = _interpreter_of(venv)
            if interpreter is not None and interpreter.is_dir():
                wanted += [interpreter, interpreter.resolve()]
    return wanted


def visible(
    wanted: Iterable[Path], hidden: tuple[Path, ...], *, writable: tuple[Path, ...] = ()
) -> tuple[Path, ...]:
    """The paths of `wanted` that are under a hidden folder, once each, `writable` left out."""
    shown: list[Path] = []
    for path in wanted:
        if under(path, hidden) and path not in shown and path not in writable:
            shown.append(path)
    return tuple(shown)


def shown_paths(connection: McpStdioConnection, hidden: tuple[Path, ...]) -> tuple[Path, ...]:
    """What, under the hidden folders, the server needs to see (read-only)."""
    wanted: list[Path] = [*connection.readable, *program_paths(connection.command)]
    if connection.cwd is not None:
        wanted.append(connection.cwd)
    return visible(wanted, hidden, writable=connection.writable)
