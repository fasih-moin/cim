"""The worker's launch plan: scope, limits, bubblewrap arguments, environment; and its runner."""

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from cim.common.config import WorkerLimits
from cim.common.scope import Member
from cim.connections.sandbox import LaunchPlan, SandboxError
from cim.worker import sandbox as worker_sandbox
from cim.worker.sandbox import (
    in_worker_scope,
    inner_command,
    interrupt,
    plan_worker_launch,
    run_plan,
    worker_unit,
)

SECRET = "sk-ant-fake-key-for-the-plan-test"  # gitleaks:allow (fake)


class Layout:
    """A user's home and runtime folder, with a Python venv, a checkout and the socket."""

    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "home"
        self.run = tmp_path / "run"
        self.interpreter = self.home / ".local" / "py"
        (self.interpreter / "bin").mkdir(parents=True)
        self.venv = self.home / "proj" / ".venv"
        (self.venv / "bin").mkdir(parents=True)
        (self.venv / "pyvenv.cfg").write_text(f"home = {self.interpreter / 'bin'}\n")
        self.python = self.venv / "bin" / "python"
        self.python.write_text("")
        self.package = self.home / "proj" / "src"
        self.package.mkdir()
        self.config = self.home / "proj" / "cim.toml"
        self.config.write_text("")
        self.socket = self.run / "cim" / "broker.sock"
        self.socket.parent.mkdir(parents=True)
        self.socket.write_text("")
        self.host = {
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.run),
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.run}/bus",
            "PATH": "/host/bin",
            "USER": "someone",
            "ANTHROPIC_API_KEY": "from-the-host-never-passed-on",
        }

    def plan(self, **changes: Any) -> LaunchPlan:
        fields: dict[str, Any] = {
            "socket": self.socket,
            "config": self.config,
            "limits": WorkerLimits(),
            "credentials": {"ANTHROPIC_API_KEY": SECRET},
            "invocation_id": "inv-abc",
            "bwrap": "/usr/bin/bwrap",
            "host_env": self.host,
            "package": self.package,
        }
        fields.update(changes)
        command = fields.pop("command", inner_command(["--task", "t"], python=str(self.python)))
        return plan_worker_launch(command, **fields)


@pytest.fixture
def layout(tmp_path: Path) -> Layout:
    return Layout(tmp_path)


def test_the_exact_command_line(layout: Layout) -> None:
    plan = layout.plan(limits=WorkerLimits(memory_max="512M", tasks_max=64, cpu_quota="50%"))
    assert list(plan.argv) == [
        "systemd-run", "--user", "--scope", "--quiet", "--collect",
        "--unit=cim-worker-inv-abc",
        "-p", "MemoryMax=512M", "-p", "TasksMax=64", "-p", "CPUQuota=50%",
        "--",
        "env",
        "--unset=DBUS_SESSION_BUS_ADDRESS", "--unset=INVOCATION_ID", "--unset=LOGNAME",
        "--unset=SHELL", "--unset=TERM", "--unset=USER", "--unset=XDG_RUNTIME_DIR",
        "--",
        "/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-pid",
        "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--tmpfs", str(layout.home), "--tmpfs", str(layout.run),
        "--dir", "/tmp/home",
        "--ro-bind", str(layout.venv), str(layout.venv),
        "--ro-bind", str(layout.interpreter), str(layout.interpreter),
        "--ro-bind", str(layout.package), str(layout.package),
        "--ro-bind", str(layout.config), str(layout.config),
        "--ro-bind", str(layout.socket), str(layout.socket),
        "--chdir", "/tmp/home",
        "--",
        str(layout.python), "-I", "-m", "cim", "worker", "run", "--in-sandbox", "--task", "t",
    ]  # fmt: skip
    assert plan.unit == "cim-worker-inv-abc"
    assert (plan.bwrap, plan.network, plan.home, plan.cwd) == (True, True, None, None)


def test_the_network_stays_on_and_the_runtime_folder_is_not_mounted_whole(
    layout: Layout,
) -> None:
    argv = list(layout.plan().argv)
    assert "--unshare-net" not in argv
    binds = [argv[i + 1] for i, arg in enumerate(argv) if arg in ("--bind", "--ro-bind")]
    assert str(layout.run) not in binds and str(layout.socket.parent) not in binds
    assert "--bind" not in argv  # nothing of the host is writable


def test_the_environment_is_the_allow_list_and_the_secret_is_never_an_argument(
    layout: Layout,
) -> None:
    plan = layout.plan()
    assert dict(plan.env) == {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp/home",
        "LANG": "C.UTF-8",
        "ANTHROPIC_API_KEY": SECRET,
        "XDG_RUNTIME_DIR": str(layout.run),  # systemd-run's only; unset before bwrap
        "DBUS_SESSION_BUS_ADDRESS": layout.host["DBUS_SESSION_BUS_ADDRESS"],
    }
    assert plan.server_env_names == ("ANTHROPIC_API_KEY", "HOME", "LANG", "PATH", "PWD")
    assert all(SECRET not in arg for arg in plan.argv)
    assert SECRET not in repr(plan)
    assert "from-the-host-never-passed-on" not in repr(dict(plan.env))


def test_an_auth_token_is_passed_the_same_way_and_empty_values_are_dropped(
    layout: Layout,
) -> None:
    plan = layout.plan(credentials={"ANTHROPIC_AUTH_TOKEN": SECRET, "ANTHROPIC_API_KEY": ""})
    assert plan.env["ANTHROPIC_AUTH_TOKEN"] == SECRET
    assert "ANTHROPIC_API_KEY" not in plan.env
    assert all(SECRET not in arg for arg in plan.argv)
    assert "ANTHROPIC_API_KEY" not in layout.plan(credentials={}).env


def test_only_what_is_hidden_is_shown_back(layout: Layout, tmp_path: Path) -> None:
    extra = layout.home / "data"
    extra.mkdir()
    plan = layout.plan(package=Path("/usr"), config=None, readable=[extra, Path("/etc")])
    shown = [plan.argv[i + 1] for i, arg in enumerate(plan.argv) if arg == "--ro-bind"]
    assert "/usr" not in shown and "/etc" not in shown  # already visible, read-only
    assert str(extra) in shown
    assert str(layout.config) not in shown


def test_other_absolute_arguments_are_not_shown(layout: Layout) -> None:
    private = layout.home / ".ssh"
    private.mkdir()
    plan = layout.plan(command=[str(layout.python), "-I", "x.py", "--read", str(private)])
    shown = [plan.argv[i + 1] for i, arg in enumerate(plan.argv) if arg == "--ro-bind"]
    assert str(private) not in shown


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"bwrap": None}, "bubblewrap"),
        ({"host_env": {"HOME": "/home/x"}}, "XDG_RUNTIME_DIR is not set"),
        ({"credentials": {"AWS_SECRET_ACCESS_KEY": "x"}}, "may be passed in"),
        ({"command": ["python", "-m", "cim"]}, "absolute path"),
        ({"command": []}, "absolute path"),
        ({"socket": Path("/nowhere/broker.sock")}, "no broker daemon socket"),
        ({"socket": Path("broker.sock")}, "no broker daemon socket"),
        ({"config": Path("/nowhere/cim.toml")}, "the config must be an existing file"),
        ({"readable": [Path("/nowhere")]}, "readable paths must exist"),
        ({"invocation_id": "../x"}, "not a usable launch id"),
    ],
)
def test_what_cannot_be_sandboxed_is_refused(
    layout: Layout, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(SandboxError, match=message):
        layout.plan(**changes)


def test_unit_and_inner_command() -> None:
    assert worker_unit("inv-0123456789ab") == "cim-worker-inv-0123456789ab"
    assert inner_command(["--task", "x"])[:7] == [
        sys.executable, "-I", "-m", "cim", "worker", "run", "--in-sandbox",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "inside"),
    [
        ("0::/user.slice/user@1000.service/app.slice/cim-worker-inv-1a2b.scope\n", True),
        ("0::/user.slice/user@1000.service/app.slice/cim-mcp-fs-inv-1.scope\n", False),
        ("0::/user.slice/user@1000.service/app.slice/app-gnome-Terminal.scope\n", False),
        ("12:memory:/cim-worker-x.scope\n0::/\n", False),  # only the unified hierarchy counts
        ("", False),
    ],
)
def test_in_worker_scope(text: str, inside: bool) -> None:
    assert in_worker_scope(text) is inside


def test_this_process_is_not_in_a_worker_scope() -> None:
    assert in_worker_scope() is False


def test_run_plan_returns_the_exit_code() -> None:
    plan = LaunchPlan(argv=(sys.executable, "-c", "import sys; sys.exit(3)"), env={})
    assert run_plan(plan) == 3


class _Interrupted:
    """A Popen whose first wait is interrupted by Ctrl-C."""

    def __init__(self, *_args: Any, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.waits: list[float | None] = []
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        self.waits.append(timeout)
        if len(self.waits) == 1:
            raise KeyboardInterrupt
        if len(self.waits) == 2 and self.slow:
            raise subprocess.TimeoutExpired("worker", timeout or 0)
        return 0

    def kill(self) -> None:
        self.killed = True

    slow = False


@pytest.mark.parametrize("slow", [False, True])
def test_ctrl_c_is_passed_to_the_worker_and_the_scope_is_cleaned_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, slow: bool
) -> None:
    made: list[_Interrupted] = []

    def popen(*args: Any, **kwargs: Any) -> _Interrupted:
        proc = _Interrupted(*args, **kwargs)
        proc.slow = slow
        made.append(proc)
        return proc

    interrupted: list[str | None] = []
    killed: list[str] = []
    monkeypatch.setattr(worker_sandbox.subprocess, "Popen", popen)
    monkeypatch.setattr(worker_sandbox, "interrupt", interrupted.append)
    monkeypatch.setattr(worker_sandbox, "scope_cgroup", lambda _unit: tmp_path)
    monkeypatch.setattr(worker_sandbox, "kill_scope", lambda _cg, unit: killed.append(unit))
    monkeypatch.setattr(worker_sandbox, "wait_empty", lambda _cg: None)
    plan = LaunchPlan(argv=("true",), env={"A": "1"}, unit="cim-worker-inv-x")
    assert run_plan(plan, grace_s=0.5) == 130
    proc = made[0]
    assert proc.kwargs["start_new_session"] is True  # a Ctrl-C reaches only the launcher
    assert proc.kwargs["stdin"] == subprocess.DEVNULL
    assert interrupted == ["cim-worker-inv-x"]
    assert proc.waits[1] == 0.5
    assert proc.killed is slow
    assert killed == ["cim-worker-inv-x"]


def test_interrupt_signals_the_worker_not_the_sandbox(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: list[tuple[int, int]] = []

    def kill(pid: int, signum: int) -> None:
        sent.append((pid, signum))
        if pid == 30:
            raise ProcessLookupError

    monkeypatch.setattr(worker_sandbox, "scope_cgroup", lambda _unit: tmp_path)
    monkeypatch.setattr(
        worker_sandbox,
        "read_members",
        lambda _cg: [Member(10, "bwrap"), Member(20, "python3"), Member(30, "python3")],
    )
    monkeypatch.setattr(worker_sandbox.os, "kill", kill)
    interrupt("cim-worker-inv-x")
    assert sent == [(20, signal.SIGINT), (30, signal.SIGINT)]
    sent.clear()
    interrupt(None)
    monkeypatch.setattr(worker_sandbox, "scope_cgroup", lambda _unit: None)
    interrupt("cim-worker-gone")
    assert sent == []
