"""The stdio launch plan: scope, limits, environment and bubblewrap arguments."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cim.connections.config import McpStdioConnection
from cim.connections.sandbox import BASE_PATH, LaunchPlan, SandboxError, plan_launch

HOST = {
    "XDG_RUNTIME_DIR": "/run/user/1000",
    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
    "PATH": "/host/bin",
    "USER": "fasih",
}
SECRET = "s3cr3t-value-123"


def _connection(tmp_path: Path, **extra: Any) -> McpStdioConnection:
    fields: dict[str, Any] = {
        "id": "fs",
        "type": "mcp-stdio",
        "command": ("npx", "-y", "server", "/data"),
    }
    fields.update(extra)
    return McpStdioConnection.model_validate(fields)


def _plan(tmp_path: Path, bwrap: str | None = "/usr/bin/bwrap", **extra: Any) -> LaunchPlan:
    return plan_launch(
        _connection(tmp_path, **extra),
        declared_env={"API_TOKEN": SECRET, "MODE": "test"},
        home=tmp_path / "home",
        invocation_id="inv-abc",
        bwrap=bwrap,
        host_env=HOST,
    )


def test_scope_limits_and_command(tmp_path: Path) -> None:
    plan = _plan(tmp_path, limits={"memory_max": "256M", "tasks_max": 32, "cpu_quota": "50%"})
    argv = list(plan.argv)
    assert argv[:6] == [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "--unit=cim-mcp-fs-inv-abc",
    ]
    assert ["-p", "MemoryMax=256M", "-p", "TasksMax=32", "-p", "CPUQuota=50%"] == argv[6:12]
    assert argv[12:14] == ["--", "env"]
    assert argv[-4:] == ["npx", "-y", "server", "/data"]
    assert plan.unit == "cim-mcp-fs-inv-abc"
    assert plan.home == tmp_path / "home"


def test_secrets_are_never_in_the_command_line(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    assert all(SECRET not in arg for arg in plan.argv)
    assert plan.env["API_TOKEN"] == SECRET
    assert SECRET not in repr(plan)


def test_environment_is_exactly_the_server_env_plus_what_systemd_run_needs(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    assert dict(plan.env) == {
        "PATH": BASE_PATH,
        "HOME": str(tmp_path / "home"),
        "LANG": "C.UTF-8",
        "API_TOKEN": SECRET,
        "MODE": "test",
        "XDG_RUNTIME_DIR": HOST["XDG_RUNTIME_DIR"],
        "DBUS_SESSION_BUS_ADDRESS": HOST["DBUS_SESSION_BUS_ADDRESS"],
    }
    assert plan.server_env_names == ("API_TOKEN", "HOME", "LANG", "MODE", "PATH", "PWD")
    unset = [arg.removeprefix("--unset=") for arg in plan.argv if arg.startswith("--unset=")]
    assert {
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "INVOCATION_ID",
        "USER",
        "SHELL",
        "LOGNAME",
        "TERM",
    } <= set(unset)
    assert not {"PATH", "HOME", "LANG", "API_TOKEN", "MODE"} & set(unset)


def test_bwrap_without_network_by_default(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    start = plan.argv.index("/usr/bin/bwrap")
    sandbox = list(plan.argv[start:])
    assert "--unshare-net" in sandbox
    assert ["--ro-bind", "/", "/"] == sandbox[sandbox.index("--ro-bind") :][:3]
    assert ["--tmpfs", "/tmp"] == sandbox[sandbox.index("--tmpfs") :][:2]
    home = str(tmp_path / "home")
    assert ["--bind", home, home] == sandbox[sandbox.index("--bind") :][:3]
    assert ["--chdir", home, "--"] == sandbox[sandbox.index("--chdir") :][:3]
    assert plan.bwrap is True and plan.network is False


def test_network_and_writable_paths(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    plan = _plan(tmp_path, network=True, writable=(out,), cwd=out)
    assert "--unshare-net" not in plan.argv
    sandbox = list(plan.argv)
    binds = [sandbox[i + 1] for i, arg in enumerate(sandbox) if arg == "--bind"]
    assert binds == [str(tmp_path / "home"), str(out)]
    assert sandbox[sandbox.index("--chdir") + 1] == str(out)
    assert plan.cwd == out


def test_no_network_needs_bwrap(tmp_path: Path) -> None:
    with pytest.raises(SandboxError, match="needs bubblewrap"):
        _plan(tmp_path, bwrap=None)
    plan = _plan(tmp_path, bwrap=None, network=True)  # runs in its scope only
    assert plan.bwrap is False
    assert not any("bwrap" in arg for arg in plan.argv)
    assert plan.argv[-4:] == ("npx", "-y", "server", "/data")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"writable": (Path("/no/such/dir"),)}, "existing folders"),
        ({"cwd": Path("/no/such/dir")}, "cwd is not a folder"),
    ],
)
def test_missing_paths_are_refused(tmp_path: Path, extra: dict[str, Any], message: str) -> None:
    with pytest.raises(SandboxError, match=message):
        _plan(tmp_path, **extra)


def test_no_user_session_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SandboxError, match="XDG_RUNTIME_DIR"):
        plan_launch(
            _connection(tmp_path),
            declared_env={},
            home=tmp_path,
            invocation_id="inv-1",
            bwrap="/usr/bin/bwrap",
            host_env={},
        )


def test_program_with_equals_is_refused_without_bwrap(tmp_path: Path) -> None:
    with pytest.raises(SandboxError, match="must not contain '='"):
        _plan(tmp_path, bwrap=None, network=True, command=("A=B", "x"))
