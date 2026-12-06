"""`cim broker mcp`: an MCP client reaching servers only through the broker.

In process, the MCP SDK's own `Client` talks to the facade's server. Over real stdio, CIM's own
MCP client launches `cim broker mcp` as a subprocess, as Claude Code would.
"""

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import Client
from test_connection_cli import Setup, running

from cim.connections.client import BrokerClient
from cim.connections.events import (
    CallRequest,
    Disconnected,
    WorkerSessionEnded,
    WorkerSessionStarted,
)
from cim.connections.facade import Facade, FacadeError, open_facade
from cim.connections.mcp_client import stdio_adapter
from cim.connections.sandbox import LaunchPlan


async def _approve(s: Setup, cid: str = "fs") -> None:
    """Pin `cid`, then close it: the facade's session opens it again."""
    await s.broker.connect(cid)
    review = await s.broker.review(cid)
    await s.broker.approve(cid, review.manifest_hash)
    await s.broker.disconnect(cid)


def _texts(result: Any) -> list[str]:
    return [block.text for block in result.content]


def _run(body: Any) -> None:
    anyio.run(body)


def test_a_client_sees_only_the_broker_tools_and_every_call_is_logged(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s, BrokerClient.connect(s.sock) as broker:
            await _approve(s)
            facade = await open_facade(broker, connections=["fs"], agent="claude-code")
            exposed = {t.name for t in s.broker.tools()}
            async with Client(facade.server()) as client:
                listed = await client.list_tools()
                assert {tool.name for tool in listed.tools} == exposed  # no bypass
                echo = next(t for t in listed.tools if t.name == "mcp__fs__echo")
                assert echo.input_schema["properties"] == {"text": {"type": "string"}}

                said = await client.call_tool("mcp__fs__echo", {"text": "hello"})
                assert not said.is_error
                (text,) = _texts(said)
                assert text.startswith('<tool-output connection="fs" tool="echo"')
                assert "hello" in text

                refused = await client.call_tool("mcp__fs__nope", {})
                assert refused.is_error
                assert _texts(refused)[1] == (
                    "[CIM] CIM disconnected fs (tool_not_allowed): its tools are no longer "
                    "available."
                )
                after = await client.call_tool("mcp__fs__echo", {"text": "again"})
                assert after.is_error and "not_connected" in _texts(after)[0]

            await facade.end("completed", "the MCP client disconnected after 3 calls")
            started = [e for e in s.events(WorkerSessionStarted) if e.session == facade.session]
            assert (started[0].model, started[0].effort) == ("claude-code", "external")
            requests = [e for e in s.events(CallRequest) if e.session == facade.session]
            assert [e.tool for e in requests] == ["echo"]  # refused calls never reach a server
            assert requests[0].call_id.startswith("mcp-")
            ended = s.events(WorkerSessionEnded)[-1]
            assert (ended.session, ended.reason) == (facade.session, "completed")

    _run(body)


def test_a_connection_that_is_not_approved_stops_the_facade(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s, BrokerClient.connect(s.sock) as broker:
            with pytest.raises(FacadeError) as caught:
                await open_facade(broker, connections=["fs"])
            assert "fs is quarantined (awaiting_first_approval)" in str(caught.value)
            assert "cim connections review" in str(caught.value)
            ended = s.events(WorkerSessionEnded)[-1]
            assert (ended.reason, ended.turns) == ("error", 0)
            assert s.broker.sessions == []

    _run(body)


def test_calls_fail_cleanly_when_the_daemon_is_gone(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            await _approve(s)
            async with BrokerClient.connect(s.sock) as broker:
                facade = await open_facade(broker, connections=["fs"])
            gone = Facade(facade.broker, facade.session, facade.tools)  # its socket is closed
            async with Client(gone.server()) as client:
                failed = await client.call_tool("mcp__fs__echo", {"text": "x"})
            assert failed.is_error
            assert _texts(failed)[0].startswith("CIM could not make this call")
            await gone.end("completed", "")  # does not raise without a daemon

    _run(body)


def test_over_real_stdio_like_claude_code(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            await _approve(s)
            argv = (sys.executable, "-m", "cim", "broker", "mcp", "--socket", str(s.sock))
            plan = LaunchPlan(
                argv=(*argv, "--connections", "fs", "--agent", "stdio-test"),
                env={"PATH": "/usr/bin"},
            )
            async with stdio_adapter(plan, connect_timeout_s=30) as client:
                definition = await client.definition()
                assert definition.server_name == "cim-broker"
                assert (
                    definition.instructions is not None and "untrusted" in definition.instructions
                )
                names = {str(t["name"]) for t in definition.tools}
                assert names == {t.name for t in s.broker.tools()}
                said = await client.call("mcp__fs__echo", {"text": "over stdio"}, timeout_s=30)
                assert said.failure is None and not said.is_error
            with anyio.fail_after(20):  # the client went away: the session ends
                while not [e for e in s.events(WorkerSessionEnded) if e.reason == "completed"]:
                    await anyio.sleep(0.05)
            started = s.events(WorkerSessionStarted)[-1]
            assert started.model == "stdio-test"
            closed = [e for e in s.events(Disconnected) if e.connection == "fs"][-1]
            assert closed.reason == "worker_session_ended"

    _run(body)


def test_without_a_daemon_it_says_so_on_stderr(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "cim", "broker", "mcp", "--socket", str(tmp_path / "none.sock")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 1
    assert done.stdout == ""  # stdout is for MCP frames only
    assert "broker mcp: no broker daemon" in done.stderr


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_a_client_that_stops_the_facade_with_a_signal_still_ends_the_session(
    tmp_path: Path, signum: int
) -> None:
    """Claude Code stops its MCP servers with SIGINT as it exits: a normal end, not a loss."""
    outcome = "completed"

    async def body() -> None:
        async with running(tmp_path) as s:
            await _approve(s)
            argv = [sys.executable, "-m", "cim", "broker", "mcp", "--socket", str(s.sock)]
            process = await anyio.open_process(
                [*argv, "--connections", "fs", "--agent", "signal-test"],
                stdin=subprocess.PIPE,  # held open: the client is still there
            )
            try:
                with anyio.fail_after(30):
                    while not s.events(WorkerSessionStarted):
                        await anyio.sleep(0.05)
                await anyio.sleep(0.5)  # serving on stdio by now
                process.send_signal(signum)
                with anyio.fail_after(30):
                    await process.wait()
                    while not s.events(WorkerSessionEnded):
                        await anyio.sleep(0.05)
            finally:
                if process.returncode is None:
                    process.kill()
                await process.aclose()
            ended = s.events(WorkerSessionEnded)[-1]
            assert ended.reason == outcome, ended
            assert signal.Signals(signum).name in ended.detail
            closed = [e for e in s.events(Disconnected) if e.connection == "fs"][-1]
            assert closed.reason == "worker_session_ended"  # not worker_lost

    _run(body)
