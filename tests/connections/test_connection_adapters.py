"""MCP client adapters against real processes: the fake stdio server and an SDK HTTP server."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCRequest, JSONRPCResponse

from cim.connections.mcp_client import (
    AdapterError,
    McpAdapter,
    RawTee,
    http_adapter,
    stdio_adapter,
)
from cim.connections.sandbox import LaunchPlan

FAKES = Path(__file__).resolve().parents[1] / "fakes"
FAKE = str(FAKES / "fake_mcp_server.py")


def _adapter(*flags: str, home: Path | None = None) -> McpAdapter:
    plan = LaunchPlan(argv=(sys.executable, FAKE, *flags), env={"PATH": "/usr/bin"}, home=home)
    return stdio_adapter(plan, connect_timeout_s=10)


def _run(body: Callable[[], Awaitable[None]]) -> None:
    anyio.run(body)


@pytest.mark.parametrize(("era", "version"), [("modern", "2026-07-28"), ("legacy", "2025-11-25")])
def test_definition_in_both_eras_keeps_every_raw_field(era: str, version: str) -> None:
    async def body() -> None:
        async with _adapter("--era", era, "--name", "fakesrv", "--instructions", "be nice") as a:
            definition = await a.definition()
            assert (definition.era, definition.protocol_version) == (era, version)
            assert (definition.server_name, definition.server_version) == ("fakesrv", "1.0")
            assert definition.instructions == "be nice"
            assert {tool["name"] for tool in definition.tools} >= {"echo", "fail", "slow"}
            assert all(tool["x-cim-test"] == {"kept": True} for tool in definition.tools)

    _run(body)


def test_calls_report_results_errors_timeouts_and_protocol_failures() -> None:
    async def body() -> None:
        async with _adapter() as a:
            ok = await a.call("echo", {"text": "hi"}, timeout_s=5)
            assert (ok.is_error, ok.failure) == (False, None)
            assert ok.result is not None and ok.result["content"][0]["text"] == "hi"
            assert ok.duration_ms >= 0
            failed = await a.call("fail", {}, timeout_s=5)
            assert (failed.is_error, failed.failure) == (True, None)
            assert failed.result is not None and failed.result["isError"] is True
            refused = await a.call("ask", {}, timeout_s=5)
            assert (refused.failure, refused.result) == ("input_required_refused", None)
            bad = await a.call("bad", {}, timeout_s=5)
            assert (bad.failure, bad.code, bad.is_error) == ("protocol_error", -32603, True)
            slow = await a.call("slow", {"seconds": 2}, timeout_s=0.5)
            assert (slow.failure, slow.code, slow.result) == ("timeout", -32001, None)
            await anyio.sleep(2)  # let the slow call finish on the single-threaded server
            again = await a.call("echo", {"text": "after"}, timeout_s=5)
            assert again.result is not None and again.result["content"][0]["text"] == "after"
            assert a.alive

    _run(body)


def test_drift_is_visible_on_the_next_definition() -> None:
    async def body() -> None:
        async with _adapter("--drift-after", "1") as a:
            before = {t["name"]: t["description"] for t in (await a.definition()).tools}
            await a.call("echo", {"text": "x"}, timeout_s=5)
            after = {t["name"]: t["description"] for t in (await a.definition()).tools}
            assert before["echo"] != after["echo"]
            assert {k: v for k, v in before.items() if k != "echo"} == {
                k: v for k, v in after.items() if k != "echo"
            }

    _run(body)


def test_a_crash_is_a_lost_connection() -> None:
    async def body() -> None:
        async with _adapter("--crash-after", "1") as a:
            assert (await a.call("echo", {"text": "1"}, timeout_s=5)).failure is None
            lost = await a.call("echo", {"text": "2"}, timeout_s=5)
            assert lost.failure == "connection_lost"
            assert not a.alive

    _run(body)


@pytest.mark.parametrize(
    ("flags", "announces", "listening"),
    [
        (("--list-changed",), True, True),  # 2026-07-28: changes come on a listen stream
        (("--era", "legacy", "--list-changed"), True, False),  # legacy: sent unasked
        (("--list-changed", "--refuse-listen"), True, False),  # advertised, then refused
        ((), False, False),  # not advertised: not asked
    ],
)
def test_watching_asks_for_change_announcements_where_it_can(
    flags: tuple[str, ...], announces: bool, listening: bool
) -> None:
    async def body() -> None:
        async with _adapter(*flags, "--drift-after", "1") as a:
            assert a.announces_changes is announces
            async with a.watching():
                assert a.listening is listening
                await a.call("echo", {"text": "x"}, timeout_s=5)  # drifts
                if announces and (listening or "legacy" in flags):
                    with anyio.fail_after(5):
                        while not a.take_list_changed():
                            await anyio.sleep(0.02)
                    assert not a.take_list_changed()  # taken once
                else:
                    await anyio.sleep(0.2)
                    assert not a.take_list_changed()
                assert (await a.call("echo", {"text": "y"}, timeout_s=5)).failure is None
            assert not a.listening

    _run(body)


def test_a_definition_read_after_the_server_exited_is_an_adapter_error() -> None:
    async def body() -> None:
        async with _adapter("--exit-after", "1") as a:
            await a.definition()  # as the broker does: else the SDK lists tools after the call
            assert (await a.call("echo", {"text": "bye"}, timeout_s=5)).failure is None
            with anyio.fail_after(5):
                while a.alive:
                    await anyio.sleep(0.02)
            with pytest.raises(AdapterError, match="server/discover failed"):
                await a.definition()

    _run(body)


def test_every_page_is_fetched_and_paging_is_bounded() -> None:
    async def body() -> None:
        async with _adapter("--tools", "40", "--page-size", "7") as a:
            names = [tool["name"] for tool in (await a.definition()).tools]
            assert sorted(n for n in names if n.startswith("gen_")) == [
                f"gen_{n:04d}" for n in range(40)
            ]
            assert len(names) == len(set(names))  # every page once, none repeated
        async with _adapter("--tools", "1000", "--page-size", "200") as a:
            with pytest.raises(AdapterError, match="too large"):
                await a.definition()

    _run(body)


def test_a_server_that_cannot_start_is_an_adapter_error(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    async def body() -> None:
        plan = LaunchPlan(argv=(str(tmp_path / "missing-program"),), env={}, home=home)
        with pytest.raises(AdapterError, match="connect failed"):
            async with stdio_adapter(plan, connect_timeout_s=5):
                pass

    _run(body)
    assert not home.exists()  # the close hook ran even though the connect failed


def test_close_removes_the_home_and_stderr_is_kept(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    async def body() -> None:
        adapter = _adapter(home=home)
        async with adapter as a:
            await a.call("echo", {"text": "x"}, timeout_s=5)
        assert isinstance(adapter.stderr_tail(), str)
        with pytest.raises(AdapterError, match="not connected"):
            _ = adapter.client

    _run(body)
    assert not home.exists()


def _request(mid: int, method: str) -> SessionMessage:
    return SessionMessage(JSONRPCRequest(jsonrpc="2.0", id=mid, method=method))


def _response(mid: int, result: dict[str, Any]) -> SessionMessage:
    return SessionMessage(JSONRPCResponse(jsonrpc="2.0", id=mid, result=result))


def test_tee_keeps_only_the_newest_reply_of_each_method() -> None:
    tee = RawTee()
    tee.sent(_request(1, "tools/call"))
    tee.sent(_request(2, "tools/call"))  # the first one timed out; a retry went out
    tee.received(_response(1, {"late": True}))
    assert tee.take("tools/call") is None
    tee.received(_response(2, {"current": True}))
    assert tee.take("tools/call") == {"current": True}
    assert tee.take("tools/call") is None  # taken once
    tee.sent(_request(3, "ping"))  # untracked methods are ignored
    tee.received(_response(3, {}))
    assert tee.take("ping") is None
    tee.received(ValueError("transport error"))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture(scope="module")
def http_server() -> Iterator[str]:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, str(FAKES / "sdk_http_server.py"), str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("the SDK HTTP test server did not start")
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_http_adapter_against_a_real_sdk_server(http_server: str) -> None:
    async def body() -> None:
        headers = {"Authorization": "Bearer resolved-secret", "X-Team": "cim"}
        async with http_adapter(http_server, headers, connect_timeout_s=10) as a:
            definition = await a.definition()
            assert (definition.era, definition.server_name) == ("modern", "cim-http-test")
            assert definition.instructions == "HTTP test server"
            assert {tool["name"] for tool in definition.tools} == {"add", "headers"}
            added = await a.call("add", {"a": 2, "b": 3}, timeout_s=5)
            assert added.result is not None and added.result["structuredContent"] == {"result": 5}
            seen = await a.call("headers", {}, timeout_s=5)
            assert seen.result is not None
            got = seen.result["structuredContent"]  # a dict result is not wrapped
            assert got["authorization"] == "Bearer resolved-secret"
            assert got["x-team"] == "cim"
            assert got["mcp-method"] == "tools/call"
            assert got["mcp-name"] == "headers"

    _run(body)


def test_http_adapter_to_a_closed_port_is_an_adapter_error() -> None:
    async def body() -> None:
        url = f"http://127.0.0.1:{_free_port()}/mcp"
        with pytest.raises(AdapterError, match="connect failed"):
            async with http_adapter(url, {}, connect_timeout_s=3):
                pass

    _run(body)


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (("--bad-list",), "tools/list result is invalid"),
        (("--repeat-cursor",), "repeats a cursor"),
        (("--tools", "100", "--page-size", "1"), "more than 100 pages"),
        (("--discover-once",), "server/discover failed"),
    ],
)
def test_unusable_definitions_are_adapter_errors(flags: tuple[str, ...], message: str) -> None:
    async def body() -> None:
        async with _adapter(*flags) as a:
            with pytest.raises(AdapterError, match=message):
                await a.definition()

    _run(body)


def test_http_adapter_has_no_stderr(http_server: str) -> None:
    async def body() -> None:
        async with http_adapter(http_server, {}, connect_timeout_s=10) as a:
            assert a.stderr_tail() == ""

    _run(body)
