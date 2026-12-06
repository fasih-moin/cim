"""How the broker launches a stdio MCP server (design §4.2). Pure: it plans, it runs nothing.

```
systemd-run --user --scope --quiet --collect --unit=cim-mcp-<id>-<inv>
            -p MemoryMax=… -p TasksMax=… -p CPUQuota=… --
  env --unset=<every variable the server must not see> --
  bwrap --die-with-parent --new-session [--unshare-net] --ro-bind / / --dev /dev --proc /proc
        --tmpfs /tmp --bind <home> <home> [--bind <writable> …] --chdir <cwd> --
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
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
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
    if connection.cwd is not None and not connection.cwd.is_dir():
        raise SandboxError(f"{connection.id}: cwd is not a folder: {connection.cwd}")
    if "XDG_RUNTIME_DIR" not in host_env:
        raise SandboxError("no user session: XDG_RUNTIME_DIR is not set, so no systemd scope")
    if bwrap is None and "=" in connection.command[0]:
        raise SandboxError(f"{connection.id}: the program name must not contain '='")

    unit = unit_name("mcp", connection.id, invocation_id)
    server_env = {"PATH": BASE_PATH, "HOME": str(home), "LANG": "C.UTF-8", **declared_env}
    launch_env = {
        **server_env,
        **{key: host_env[key] for key in LAUNCHER_ONLY if key in host_env},
    }
    added = set(DEFAULT_INHERITED_ENV_VARS) | set(LAUNCHER_ONLY) | set(SYSTEMD_ADDED)
    drop = sorted(added - set(server_env))
    limits = connection.limits
    argv: list[str] = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--unit={unit}",
        "-p",
        f"MemoryMax={limits.memory_max}",
        "-p",
        f"TasksMax={limits.tasks_max}",
        "-p",
        f"CPUQuota={limits.cpu_quota}",
        "--",
        "env",
        *(f"--unset={name}" for name in drop),
        "--",
    ]
    if bwrap is not None:
        argv += _bwrap(bwrap, connection, home)
    argv += connection.command
    return LaunchPlan(
        argv=tuple(argv),
        env=launch_env,
        cwd=connection.cwd,
        unit=unit,
        home=home,
        bwrap=bwrap is not None,
        network=connection.network,
        # bwrap sets PWD to the folder it starts the server in.
        server_env_names=tuple(sorted({*server_env, *(["PWD"] if bwrap is not None else [])})),
    )


def _bwrap(bwrap: str, connection: McpStdioConnection, home: Path) -> list[str]:
    args = [bwrap, "--die-with-parent", "--new-session"]
    if not connection.network:
        args.append("--unshare-net")
    args += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    args += ["--bind", str(home), str(home)]
    for path in connection.writable:
        args += ["--bind", str(path), str(path)]
    args += ["--chdir", str(connection.cwd or home), "--"]
    return args
