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
from cim.common.store import BaselineStore
from cim.connections.broker import Broker
from cim.connections.config import ConnectionsFile, McpStdioConnection
from cim.connections.daemon import serve_broker
from cim.connections.eventlog import EventLog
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


def _launch(
    runtime: Path, *, sandboxed: bool = True, **fields: Any
) -> tuple[McpAdapter, LaunchPlan]:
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
        bwrap=find_bwrap() if sandboxed else None,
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
            hidden = _text(await a.call("write", {"path": str(other / "f")}, timeout_s=10))
            assert hidden.startswith("refused") and "No such file" in hidden  # not even visible
            system = _text(await a.call("write", {"path": "/usr/cim-sandbox-test"}, timeout_s=10))
            assert system.startswith("refused") and "Read-only" in system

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


def test_the_user_files_and_the_broker_socket_are_hidden(runtime: Path) -> None:
    """Found in the live tests: read-only was still readable, and the broker socket reachable."""
    user_home = Path.home()
    secret = runtime / "keys" / "id_test"
    secret.parent.mkdir()
    secret.write_text("not for servers", encoding="utf-8")
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(str(runtime / "fake-broker.sock"))
    listening.listen(1)
    adapter, plan = _launch(runtime)

    async def body() -> None:
        async with adapter as a:
            for path in (secret, user_home / ".bashrc", user_home / ".ssh", user_home):
                seen = _text(await a.call("exists", {"path": str(path)}, timeout_s=10))
                if path == user_home:
                    assert seen == "visible"  # an empty folder now
                else:
                    assert seen == "hidden", path
            reached = _text(
                await a.call("connect", {"path": str(runtime / "fake-broker.sock")}, timeout_s=10)
            )
            assert reached.startswith("unreachable"), reached
            assert _text(await a.call("exists", {"path": FAKE}, timeout_s=10)) == "visible"

    try:
        _run(body)
    finally:
        listening.close()
    assert "--tmpfs" in plan.argv and str(user_home) in plan.argv


def test_the_daemon_refuses_a_process_cim_runs_even_without_the_sandbox(runtime: Path) -> None:
    """The second line: a server in a CIM scope may not use the broker, socket visible or not."""
    run = runtime / "run"
    run.mkdir(mode=0o700)
    sock = run / "broker.sock"
    adapter, plan = _launch(runtime, sandboxed=False, network=True)  # sees the real socket

    async def body() -> None:
        with BaselineStore(runtime / "store.sqlite") as store:
            log = EventLog(store, key=b"k" * 32, artefact_type=lambda _c: "mcp_server")
            async with Broker.running(ConnectionsFile(), log, _NoAdapters()) as broker:
                stop, ready = anyio.Event(), anyio.Event()
                async with anyio.create_task_group() as group:
                    group.start_soon(
                        lambda: serve_broker(
                            broker,
                            socket_path=sock,
                            store_path=runtime / "store.sqlite",
                            anchors_path=runtime / "anchors.jsonl",
                            stop=stop,
                            ready=ready,
                        )
                    )
                    await ready.wait()
                    async with adapter as a:
                        said = _text(await a.call("connect", {"path": str(sock)}, timeout_s=10))
                    stop.set()
        assert said.startswith("answered:"), said
        assert "-32001" in said and f"a process CIM runs ({plan.unit}.scope)" in said

    _run(body)


class _NoAdapters:
    def mcp(self, *_args: Any) -> Any:
        raise AssertionError("no connections here")

    def skill(self, *_args: Any) -> Any:
        raise AssertionError("no connections here")

    def secrets(self) -> tuple[str, ...]:
        return ()
