"""Auto-disconnect (design §6): one test per trigger, on an injected clock where time matters.

Fake servers run as plain subprocesses, as in `test_connection_broker.py`; the sandboxed path
(a crash that empties the server's scope) is in `tests/sys/test_broker_sys.py`.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import pytest
from test_connection_broker import FakeAdapters, _approved, _config, _events

from cim.common.store import BaselineStore
from cim.connections.broker import Broker, Opened
from cim.connections.config import (
    ConnectionsFile,
    McpHttpConnection,
    McpStdioConnection,
    SkillConnection,
    Thresholds,
    parse_connections,
)
from cim.connections.eventlog import EventLog, verify_log
from cim.connections.events import (
    CallRefused,
    Disconnected,
    IntegrityChecked,
    PolicyViolation,
    Quarantined,
)
from cim.connections.mcp_client import McpAdapter, http_adapter
from cim.connections.registry import Status
from cim.connections.skills import SkillAdapter
from cim.connections.watchdog import Meter

FAKES = Path(__file__).resolve().parents[1] / "fakes"
NOTE = "CIM disconnected {cid} ({reason}): its tools are no longer available."


class Clock:
    """The broker's monotonic clock, moved by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@asynccontextmanager
async def watched(
    tmp_path: Path,
    adapters: Any = None,
    *,
    clock: Callable[[], float] | None = None,
    interval: float | None = None,
    config: ConnectionsFile | None = None,
    **defaults: Any,
) -> AsyncIterator[Broker]:
    """A broker whose watchdog runs only when the test calls `watch()` (unless `interval`)."""
    db = tmp_path / "store.sqlite"
    adapters = adapters or FakeAdapters(db)
    with BaselineStore(db) as store:
        log = EventLog(
            store,
            key=b"k" * 32,
            artefact_type=lambda cid: "skill" if cid == "wc" else "mcp_server",
            secrets=adapters.secrets,
        )
        async with Broker.running(
            config or _config(tmp_path, **defaults),
            log,
            adapters,
            clock=clock or Clock(),
            watch_interval_s=interval,
        ) as running:
            yield running
    assert verify_log(db).ok


def _last(b: Broker, kind: type, cid: str = "fs") -> Any:
    return [e for e in _events(b, kind) if e.connection == cid][-1]


def _status(b: Broker, cid: str = "fs") -> tuple[Status, str | None]:
    state = b.state(cid)
    return state.status, state.status_reason


async def _until(condition: Any, b: Broker | None = None, timeout: float = 10.0) -> None:
    """Wait for `condition()`, running watchdog passes on `b` meanwhile."""
    with anyio.fail_after(timeout):
        while not condition():
            if b is not None:
                await b.watch()
            await anyio.sleep(0.02)


def _run(body: Any) -> None:
    anyio.run(body)


# ------------------------------------------------------------------------------- the meter


def test_the_rate_window_slides_and_rate_is_checked_before_the_budget() -> None:
    limits = Thresholds(calls_per_minute=3, max_calls_per_session=10)
    meter = Meter.start(0.0)
    assert [meter.admit(t, 0, limits) for t in (0.0, 1.0, 2.0)] == [None, None, None]
    assert meter.admit(59.0, 0, limits) == "rate_limit"
    assert meter.admit(60.0, 0, limits) is None  # the call at 0 s left the window
    assert meter.admit(60.0, 10, limits) == "rate_limit"  # still 3 in the window
    assert meter.admit(61.5, 10, limits) == "call_budget_exhausted"
    assert meter.counters(61.5) == {"calls_last_minute": 2, "idle_s": 1, "connected_s": 61}
    assert not meter.idle(61.5, limits) and meter.idle(60.0 + 900, limits)
    assert not meter.recheck_due(59.0, limits) and meter.recheck_due(60.0, limits)


# ------------------------------------------------------------------------------------ idle


def test_an_idle_connection_is_disconnected_with_its_counters_and_thresholds(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        clock = Clock()
        async with watched(tmp_path, clock=clock) as b:
            await _approved(b)
            await _approved(b, "wc")
            clock.advance(899)
            await b.call("mcp__fs__echo", {"text": "still here"}, session="s")
            await b.watch()
            assert _status(b) == (Status.CONNECTED, None)
            assert _status(b, "wc") == (Status.CONNECTED, None)
            clock.advance(1)
            await b.watch()
            assert _status(b, "wc") == (Status.DISCONNECTED, "idle_timeout")  # 900 s unused
            assert _status(b) == (Status.CONNECTED, None)  # its last call was 1 s ago
            clock.advance(899)
            await b.watch()
            assert _status(b) == (Status.DISCONNECTED, "idle_timeout")
            idle = _last(b, Disconnected)
            assert idle.detail == "no call for 900 s"
            assert idle.counters == {
                "calls": 1,
                "errors": 0,
                "consecutive_errors": 0,
                "refused": 0,
                "calls_last_minute": 0,
                "idle_s": 900,
                "connected_s": 1799,
            }
            assert idle.thresholds == Thresholds().model_dump()
            assert b.tools() == []

    _run(body)


# --------------------------------------------------------------------------- definition drift


def test_the_timed_recheck_finds_a_drift_and_passes_a_clean_definition(tmp_path: Path) -> None:
    async def body() -> None:
        clock = Clock()
        adapters = FakeAdapters(tmp_path / "store.sqlite")
        adapters.flags["fs"] = ["--drift-after", "1"]
        async with watched(tmp_path, adapters, clock=clock, recheck="timer_only") as b:
            await _approved(b)
            await _approved(b, "mail")
            await b.call("mcp__fs__echo", {"text": "x"}, session="s")  # the server drifts now
            clock.advance(59)
            await b.watch()
            assert not [e for e in _events(b, IntegrityChecked) if e.trigger == "timer"]
            clock.advance(1)
            await b.watch()
            assert _status(b) == (Status.QUARANTINED, "definition_drift")
            assert _status(b, "mail") == (Status.CONNECTED, None)
            checks = {e.connection: e for e in _events(b, IntegrityChecked) if e.trigger == "timer"}
            assert not checks["fs"].ok and checks["mail"].ok
            drift = _last(b, Quarantined)
            assert drift.diff == ["changed: echo"] and "timer re-check" in drift.detail

    _run(body)


@pytest.mark.parametrize("era", ["modern", "legacy"])
def test_a_list_changed_announcement_rechecks_at_once(tmp_path: Path, era: str) -> None:
    async def body() -> None:
        adapters = FakeAdapters(tmp_path / "store.sqlite")
        adapters.flags["fs"] = ["--era", era, "--list-changed", "--drift-after", "1"]
        async with watched(tmp_path, adapters, recheck="timer_only", recheck_interval_s=3600) as b:
            await _approved(b)
            adapter = b._live["fs"].adapter
            assert isinstance(adapter, McpAdapter)
            assert adapter.listening is (era == "modern")  # legacy servers announce unasked
            await b.call("mcp__fs__echo", {"text": "x"}, session="s")  # drifts and announces
            await _until(lambda: b.state("fs").status is not Status.CONNECTED, b)
            assert _status(b) == (Status.QUARANTINED, "definition_drift")
            check = _last(b, IntegrityChecked)
            assert (check.trigger, check.ok) == ("list_changed", False)

    _run(body)


def test_a_skill_edited_or_removed_while_connected_is_quarantined(tmp_path: Path) -> None:
    async def body() -> None:
        clock = Clock()
        async with watched(tmp_path, clock=clock) as b:
            await _approved(b, "wc")
            script = tmp_path / "skills" / "word-count" / "scripts" / "count.py"
            script.write_text(script.read_text(encoding="utf-8") + "\n# edited\n", "utf-8")
            clock.advance(60)
            await b.watch()
            assert _status(b, "wc") == (Status.QUARANTINED, "definition_drift")
            assert _last(b, Quarantined, "wc").diff == ["changed: scripts/count.py"]

            review = await b.review("wc")
            assert (await b.approve("wc", review.manifest_hash)).status is Status.CONNECTED
            shutil.rmtree(tmp_path / "skills" / "word-count")
            clock.advance(60)
            await b.watch()
            assert _status(b, "wc") == (Status.QUARANTINED, "definition_drift")
            gone = _last(b, Quarantined, "wc")
            assert "could not be read (timer re-check)" in gone.detail
            assert not _last(b, IntegrityChecked, "wc").ok

    _run(body)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads files whatever their mode")
def test_an_unreadable_skill_file_quarantines_and_never_stops_the_broker(tmp_path: Path) -> None:
    async def body() -> None:
        clock = Clock()
        async with watched(tmp_path, clock=clock) as b:
            await _approved(b, "wc")
            locked = tmp_path / "skills" / "word-count" / "scripts" / "count.py"
            locked.chmod(0o000)  # an edit in progress, or a file the broker may not read
            try:
                clock.advance(60)
                await b.watch()
                assert _status(b, "wc") == (Status.QUARANTINED, "definition_drift")
                assert "Permission denied" in _last(b, Quarantined, "wc").detail
                await b.disconnect("wc")
                failed = await b.connect("wc")  # the same at connect: an error, not a hang
                assert (failed.status, failed.status_reason) == (Status.ERROR, "connect_failed")
            finally:
                locked.chmod(0o644)

    _run(body)


# --------------------------------------------------------------------- errors and timeouts


def test_consecutive_errors_end_in_error(tmp_path: Path) -> None:
    async def body() -> None:
        async with watched(tmp_path) as b:
            await _approved(b)
            for _ in range(2):
                assert (await b.call("mcp__fs__fail", {}, session="s")).is_error
            await b.call("mcp__fs__echo", {"text": "ok"}, session="s")  # a success resets
            await b.call("mcp__fs__fail", {}, session="s")  # isError
            await b.call("mcp__fs__bad", {}, session="s")  # a JSON-RPC error
            assert _status(b) == (Status.CONNECTED, None)
            third = await b.call("mcp__fs__echo", {"text": 7}, session="s")  # bad arguments
            assert third.refused == "invalid_arguments"
            assert third.text.endswith(NOTE.format(cid="fs", reason="consecutive_errors"))
            assert _status(b) == (Status.ERROR, "consecutive_errors")
            ended = _last(b, Disconnected)
            assert ended.detail == "3 failed calls in a row"
            assert ended.counters["consecutive_errors"] == 3 and ended.counters["errors"] == 5
            assert ended.thresholds["max_consecutive_errors"] == 3

    _run(body)


def test_consecutive_timeouts_end_in_error(tmp_path: Path) -> None:
    async def body() -> None:
        async with watched(
            tmp_path, call_timeout_s=1, max_consecutive_errors=2, recheck="timer_only"
        ) as b:
            await _approved(b)
            first = await b.call("mcp__fs__slow", {"seconds": 5}, session="s")
            assert first.is_error and "timeout" in first.text
            assert _status(b) == (Status.CONNECTED, None)
            await b.call("mcp__fs__slow", {"seconds": 5}, session="s")
            assert _status(b) == (Status.ERROR, "consecutive_errors")

    _run(body)


# --------------------------------------------------------------------------- lost servers


def test_a_server_that_dies_mid_call_is_an_error_at_once(tmp_path: Path) -> None:
    async def body() -> None:
        adapters = FakeAdapters(tmp_path / "store.sqlite")
        adapters.flags["fs"] = ["--crash-after", "1"]
        async with watched(tmp_path, adapters, recheck="timer_only") as b:
            await _approved(b)
            await b.call("mcp__fs__echo", {"text": "1"}, session="s")
            lost = await b.call("mcp__fs__echo", {"text": "2"}, session="s")
            assert lost.is_error and "connection_lost" in lost.text
            assert lost.text.endswith(NOTE.format(cid="fs", reason="server_crashed"))
            assert _status(b) == (Status.ERROR, "server_crashed")
            assert b.state("fs").consecutive_errors < 3  # no waiting for the error threshold

    _run(body)


def test_a_server_that_exits_between_calls_is_found_by_the_watchdog(tmp_path: Path) -> None:
    async def body() -> None:
        adapters = FakeAdapters(tmp_path / "store.sqlite")
        adapters.flags["fs"] = ["--exit-after", "1"]
        async with watched(tmp_path, adapters) as b:
            await _approved(b)
            assert not (await b.call("mcp__fs__echo", {"text": "last"}, session="s")).is_error
            await _until(lambda: b.state("fs").status is not Status.CONNECTED, b)
            assert _status(b) == (Status.ERROR, "server_crashed")
            assert "transport ended" in _last(b, Disconnected).detail
            assert (await b.connect("fs")).status is Status.CONNECTED  # the owner may retry

    _run(body)


def test_a_server_that_exited_is_found_by_the_pre_call_check(tmp_path: Path) -> None:
    async def body() -> None:
        adapters = FakeAdapters(tmp_path / "store.sqlite")
        adapters.flags["fs"] = ["--exit-after", "1"]
        async with watched(tmp_path, adapters) as b:
            await _approved(b)
            await b.call("mcp__fs__echo", {"text": "last"}, session="s")
            await _until(lambda: b._live["fs"].gone)  # exited; no watchdog pass has run
            after = await b.call("mcp__fs__echo", {"text": "again"}, session="s")
            assert after.refused == "not_connected"
            assert after.text.endswith(NOTE.format(cid="fs", reason="server_crashed"))
            assert _status(b) == (Status.ERROR, "server_crashed")
            assert "pre_call re-check" in _last(b, Disconnected).detail

    _run(body)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def http_server() -> Iterator[tuple[str, subprocess.Popen[bytes]]]:
    """A real SDK server over Streamable HTTP that the test may stop."""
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
        yield f"http://127.0.0.1:{port}/mcp", proc
    finally:
        proc.kill()
        proc.wait(timeout=10)


class HttpAdapters:
    def __init__(self, url: str) -> None:
        self.url = url

    def mcp(
        self, connection: McpStdioConnection | McpHttpConnection, thresholds: Thresholds
    ) -> Opened:
        return Opened(http_adapter(self.url, {}, connect_timeout_s=5, read_timeout_s=5))

    def skill(self, connection: SkillConnection, thresholds: Thresholds) -> SkillAdapter:
        raise AssertionError("no skills here")

    def secrets(self) -> Iterable[str]:
        return ()


def test_an_http_server_that_goes_away_is_unreachable(
    tmp_path: Path, http_server: tuple[str, subprocess.Popen[bytes]]
) -> None:
    url, proc = http_server
    config = parse_connections({"connection": [{"id": "web", "type": "mcp-http", "url": url}]})

    async def body() -> None:
        async with watched(tmp_path, HttpAdapters(url), config=config) as b:
            await _approved(b, "web")
            adapter = b._live["web"].adapter
            assert isinstance(adapter, McpAdapter) and adapter.listening  # SDK servers announce
            added = await b.call("mcp__web__add", {"a": 2, "b": 3}, session="s")
            assert not added.is_error and "5" in added.text
            proc.kill()  # gone at once (SIGTERM would wait for the open listen stream)
            proc.wait(timeout=10)
            after = await b.call("mcp__web__add", {"a": 1, "b": 1}, session="s")
            assert after.is_error
            assert after.text.endswith(NOTE.format(cid="web", reason="server_unreachable"))
            assert _status(b, "web") == (Status.ERROR, "server_unreachable")

    _run(body)


# ------------------------------------------------------------------------ rate and budget


def test_the_call_rate_is_limited_in_a_sliding_minute(tmp_path: Path) -> None:
    async def body() -> None:
        clock = Clock()
        async with watched(tmp_path, clock=clock, calls_per_minute=3) as b:
            await _approved(b)
            for step in (0, 1, 1):  # calls at 0, 1 and 2 s
                clock.advance(step)
                assert not (await b.call("mcp__fs__echo", {"text": "x"}, session="s")).is_error
            clock.advance(58)  # 60 s after the first: it left the window
            assert not (await b.call("mcp__fs__echo", {"text": "x"}, session="s")).is_error
            fifth = await b.call("mcp__fs__echo", {"text": "x"}, session="s")
            assert fifth.refused == "rate_limit"
            assert fifth.text.endswith(NOTE.format(cid="fs", reason="rate_limit"))
            violation = _last(b, PolicyViolation)
            assert (violation.rule, violation.action) == ("rate_limit", "disconnected")
            assert _status(b) == (Status.DISCONNECTED, "rate_limit")
            limited = _last(b, Disconnected)
            assert limited.detail == "more than 3 calls in 60 s"
            assert limited.counters["calls_last_minute"] == 3
            assert _last(b, CallRefused).reason == "rate_limit"

    _run(body)


def test_each_session_has_a_call_budget_per_connection(tmp_path: Path) -> None:
    async def body() -> None:
        async with watched(tmp_path, max_calls_per_session=2) as b:
            await _approved(b)
            first, _ = await b.start_session()
            second, _ = await b.start_session()
            for session in (first, first, second):
                assert not (await b.call("mcp__fs__echo", {"text": "x"}, session=session)).is_error
            over = await b.call("mcp__fs__echo", {"text": "x"}, session=first)
            assert over.refused == "call_budget_exhausted"
            assert _status(b) == (Status.DISCONNECTED, "call_budget_exhausted")
            assert _last(b, PolicyViolation).rule == "call_budget"
            assert _last(b, Disconnected).detail == f"session {first} used its 2 calls"

            await b.connect("fs")  # a reconnect does not refill the session's budget
            again = await b.call("mcp__fs__echo", {"text": "x"}, session=first)
            assert again.refused == "call_budget_exhausted"
            await b.connect("fs")
            assert not (await b.call("mcp__fs__echo", {"text": "x"}, session=second)).is_error
            await b.end_session(first)
            reused = await b.call("mcp__fs__echo", {"text": "x"}, session=first)
            assert not reused.is_error  # a session's budget ends with the session

    _run(body)


# ---------------------------------------------------------------------------------- policy


def test_a_tool_outside_the_allow_list_disconnects(tmp_path: Path) -> None:
    async def body() -> None:
        async with watched(tmp_path) as b:
            await _approved(b, "mail")  # allow-list: echo only
            hidden = await b.call("mcp__mail__fail", {}, session="s")
            assert hidden.refused == "tool_not_allowed"
            assert _status(b, "mail") == (Status.DISCONNECTED, "tool_not_allowed")
            assert _last(b, Disconnected, "mail").detail == (
                "the worker called mcp__mail__fail, not exposed"
            )

    _run(body)


# --------------------------------------------------------------------------- the task


def test_the_watchdog_runs_on_its_own(tmp_path: Path) -> None:
    async def body() -> None:
        async with watched(tmp_path, clock=time.monotonic, interval=0.05, idle_timeout_s=1) as b:
            await _approved(b)
            await _until(lambda: b.state("fs").status is not Status.CONNECTED, timeout=10)
            assert _status(b) == (Status.DISCONNECTED, "idle_timeout")

    _run(body)
