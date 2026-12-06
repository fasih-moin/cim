"""The broker's stdio launch on the real machine: systemd user scope plus bubblewrap.

Each test launches the fake MCP server exactly as the broker will (`plan_launch` and then
`stdio_adapter`), and asks it, from inside, what it can see and do. The tests skip where there
is no user systemd session or no bwrap (for example CI runners).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest

from cim.common.scope import new_invocation_id, read_members, scope_available, scope_cgroup
from cim.connections.config import McpStdioConnection
from cim.connections.mcp_client import McpAdapter, stdio_adapter
from cim.connections.sandbox import LaunchPlan, find_bwrap, plan_launch

FAKE = str(Path(__file__).resolve().parents[1] / "fakes" / "fake_mcp_server.py")
SECRET = "s3cr3t-for-the-sandbox-test"

pytestmark = [
    pytest.mark.sys,
    pytest.mark.skipif(
        not scope_available() or find_bwrap() is None,
        reason="needs a systemd user session and bubblewrap (bwrap)",
    ),
]


@pytest.fixture
def runtime() -> Iterator[Path]:
    """A scratch folder outside /tmp (the sandbox hides /tmp), removed afterwards."""
    base = os.environ.get("XDG_RUNTIME_DIR") or None
    path = Path(tempfile.mkdtemp(prefix="cim-sandbox-test-", dir=base))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _launch(runtime: Path, **fields: Any) -> tuple[McpAdapter, LaunchPlan]:
    home = runtime / "home"
    home.mkdir()
    connection = McpStdioConnection.model_validate(
        {
            "id": "fake",
            "type": "mcp-stdio",
            "command": (sys.executable, FAKE),
            "env": {"API_TOKEN": "${secret:T}"},
            **fields,
        }
    )
    plan = plan_launch(
        connection,
        declared_env={"API_TOKEN": SECRET},
        home=home,
        invocation_id=new_invocation_id(),
        bwrap=find_bwrap(),
        host_env=dict(os.environ),
    )
    return stdio_adapter(plan, connect_timeout_s=20), plan


def _text(outcome: Any) -> str:
    assert outcome.failure is None, outcome
    return str(outcome.result["content"][0]["text"])


def _run(body: Callable[[], Awaitable[None]]) -> None:
    anyio.run(body)


def test_environment_is_exactly_the_planned_one_and_no_cmdline_holds_the_secret(
    runtime: Path,
) -> None:
    adapter, plan = _launch(runtime)

    async def body() -> None:
        async with adapter as a:
            env = json.loads(_text(await a.call("env", {}, timeout_s=10)))
            assert sorted(env) == list(plan.server_env_names)
            assert env["API_TOKEN"] == SECRET
            assert env["HOME"] == str(plan.home)
            assert "XDG_RUNTIME_DIR" not in env and "DBUS_SESSION_BUS_ADDRESS" not in env
            assert plan.unit is not None
            cgroup = scope_cgroup(plan.unit)
            assert cgroup is not None
            members = read_members(cgroup)
            assert members
            for member in members:
                cmdline = Path(f"/proc/{member.pid}/cmdline").read_bytes()
                assert SECRET.encode() not in cmdline

    _run(body)


def test_the_server_runs_in_its_own_scope_with_its_limits(runtime: Path) -> None:
    adapter, plan = _launch(runtime, limits={"memory_max": "256M", "tasks_max": 32})

    async def body() -> None:
        async with adapter as a:
            assert plan.unit is not None
            assert f"{plan.unit}.scope" in _text(await a.call("cgroup", {}, timeout_s=10))
            cgroup = scope_cgroup(plan.unit)
            assert cgroup is not None
            assert (cgroup / "memory.max").read_text().strip() == str(256 * 1024 * 1024)
            assert (cgroup / "pids.max").read_text().strip() == "32"

    _run(body)


@pytest.mark.parametrize(("network", "expected"), [(False, "blocked"), (True, "connected")])
def test_network_follows_the_connection(runtime: Path, network: bool, expected: str) -> None:
    adapter, _plan = _launch(runtime, network=network)
    with socket.socket() as listener:  # on the host's loopback; no internet needed
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        async def body() -> None:
            async with adapter as a:
                args = {"host": "127.0.0.1", "port": port}
                assert _text(await a.call("net", args, timeout_s=15)).startswith(expected)

        _run(body)


def test_only_writable_paths_can_be_written(runtime: Path) -> None:
    allowed = runtime / "allowed"
    other = runtime / "other"
    allowed.mkdir()
    other.mkdir()
    adapter, _plan = _launch(runtime, writable=(allowed,))

    async def body() -> None:
        async with adapter as a:
            ok = _text(await a.call("write", {"path": str(allowed / "f")}, timeout_s=10))
            assert ok == "written"
            denied = _text(await a.call("write", {"path": str(other / "f")}, timeout_s=10))
            assert denied.startswith("refused") and "Read-only" in denied

    _run(body)
    assert (allowed / "f").exists()
    assert not (other / "f").exists()


def test_close_ends_the_scope_and_removes_home(runtime: Path) -> None:
    adapter, plan = _launch(runtime)

    async def body() -> None:
        async with adapter as a:
            await a.call("echo", {"text": "x"}, timeout_s=10)
            assert plan.unit is not None and scope_cgroup(plan.unit) is not None

    _run(body)
    assert plan.unit is not None
    assert scope_cgroup(plan.unit) is None
    assert plan.home is not None and not plan.home.exists()


def test_close_kills_what_the_server_left_behind(runtime: Path) -> None:
    adapter, plan = _launch(runtime)
    leaked: list[int] = []

    async def body() -> None:
        async with adapter as a:
            leaked.append(int(_text(await a.call("spawn", {}, timeout_s=10))))

    _run(body)
    assert plan.unit is not None and scope_cgroup(plan.unit) is None
    assert not Path(f"/proc/{leaked[0]}").exists()  # the outliving child was killed with its scope
