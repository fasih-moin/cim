"""The worker loop against the real broker daemon (socket, fake MCP servers, scripted model).

No test here calls the Claude API: `ScriptedModelClient` plays the model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from test_connection_broker import FakeAdapters, _config

from cim.common.store import BaselineStore
from cim.connections.broker import Broker
from cim.connections.client import BrokerClient, BrokerClientError
from cim.connections.daemon import serve_broker
from cim.connections.eventlog import EventLog, read_anchors, verify_log
from cim.connections.events import (
    CallRequest,
    CallResponse,
    Disconnected,
    WorkerSessionEnded,
    WorkerSessionStarted,
    WorkerTurn,
)
from cim.worker.loop import SYSTEM_PROMPT, WorkerSettings, run_task
from cim.worker.model import (
    ModelReply,
    ModelRequest,
    ScriptedModelClient,
    answer,
    refusal,
    tool_calls,
)

TASK = "Echo the word hello."


@dataclass
class Served:
    sock: Path
    broker: Broker
    anchors: Path

    def events(self, kind: type) -> list[Any]:
        return [r.event for r in self.broker.log.records() if isinstance(r.event, kind)]


@asynccontextmanager
async def served(tmp_path: Path, **defaults: Any) -> AsyncIterator[Served]:
    """The broker daemon on a socket in `tmp_path`, with the fake adapters."""
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    db = tmp_path / "store.sqlite"
    adapters = FakeAdapters(db)
    anchors = tmp_path / "anchors.jsonl"
    with BaselineStore(db) as store:
        log = EventLog(
            store,
            key=b"k" * 32,
            artefact_type=lambda cid: "skill" if cid == "wc" else "mcp_server",
            secrets=adapters.secrets,
        )
        async with Broker.running(_config(tmp_path, **defaults), log, adapters) as broker:
            stop, ready = anyio.Event(), anyio.Event()
            async with anyio.create_task_group() as group:
                group.start_soon(
                    lambda: serve_broker(
                        broker,
                        socket_path=run / "broker.sock",
                        store_path=db,
                        anchors_path=anchors,
                        stop=stop,
                        ready=ready,
                    )
                )
                await ready.wait()
                yield Served(run / "broker.sock", broker, anchors)
                stop.set()
    assert verify_log(db).ok


async def _approve(client: BrokerClient, cid: str = "fs") -> None:
    """Pin `cid` (the owner's review), then close it: a session opens it again."""
    await client.request("connections.connect", {"id": cid})
    review = await client.request("connections.review", {"id": cid})
    await client.request(
        "connections.approve", {"id": cid, "manifest_hash": review["manifest_hash"]}
    )
    await client.request("connections.disconnect", {"id": cid})


def _run(body: Any) -> None:
    anyio.run(body)


def test_a_task_runs_through_the_broker_and_every_step_is_logged(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            await _approve(client, "mail")  # approved but not asked for: never offered
            first = tool_calls(
                ("mcp__fs__echo", {"text": "hello"}), ("mcp__fs__echo", {"text": "again"})
            )
            model = ScriptedModelClient([first, answer("hello")])
            result = await run_task(client, model, TASK, connections=["fs"])

            assert (result.outcome, result.text, result.turns) == ("completed", "hello", 2)
            assert (result.input_tokens, result.output_tokens) == (220, 50)

            # No bypass (E5): the model is offered exactly fs's tools, the same on every turn.
            await client.request("connections.connect", {"id": "fs"})
            exposed = {t["name"] for t in await client.request("tools.list")}
            assert {t["name"] for t in model.requests[0].tools} == exposed
            assert all(r.tools == model.requests[0].tools for r in model.requests)
            assert all(r.system == SYSTEM_PROMPT for r in model.requests)

            # The conversation: the task, the tool calls, then every result in one message.
            messages = model.requests[1].messages
            assert [m["role"] for m in messages] == ["user", "assistant", "user"]
            results = messages[2]["content"]
            ids = [use["id"] for use in first.tool_uses]
            assert [r["tool_use_id"] for r in results] == ids
            assert all(not r["is_error"] and 'trust="untrusted"' in r["content"] for r in results)
            assert "hello" in results[0]["content"] and "again" in results[1]["content"]

            # Every call recorded (E4), under the model's own tool-use ids.
            assert [e.call_id for e in s.events(CallRequest)] == ids
            assert [e.call_id for e in s.events(CallResponse)] == ids

            started = s.events(WorkerSessionStarted)[-1]
            assert (started.session, started.model, started.effort) == (
                result.session,
                "scripted",
                "low",
            )
            assert (started.task, started.connections) == (TASK, ["fs"])
            turns = s.events(WorkerTurn)
            assert [(t.turn, t.stop_reason, t.tool_calls) for t in turns] == [
                (1, "tool_use", 2),
                (2, "end_turn", 0),
            ]
            ended = s.events(WorkerSessionEnded)[-1]
            assert (ended.reason, ended.turns, ended.input_tokens, ended.output_tokens) == (
                "completed",
                2,
                220,
                50,
            )
            closed = [e for e in s.events(Disconnected) if e.connection == "fs"][-1]
            assert closed.reason == "worker_session_ended"  # the session opened it
            assert read_anchors(s.anchors)  # anchored at the session's end

    _run(body)


def test_refusals_are_errors_and_cim_notices_are_system_messages(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            model = ScriptedModelClient(
                [tool_calls(("mcp__fs__nope", {})), answer("fs was disconnected")]
            )
            result = await run_task(client, model, TASK, connections=["fs"])
            assert result.outcome == "completed"
            messages = model.requests[1].messages
            assert [m["role"] for m in messages] == ["user", "assistant", "user", "system"]
            refused = messages[2]["content"][0]
            assert refused["is_error"] and "Refused by CIM (tool_not_allowed)" in refused["content"]
            assert "CIM disconnected" not in refused["content"]
            assert messages[3]["content"] == (
                "CIM disconnected fs (tool_not_allowed): its tools are no longer available."
            )
            assert s.broker.state("fs").status_reason == "tool_not_allowed"

    _run(body)


@pytest.mark.parametrize(
    ("script", "settings", "outcome", "detail", "calls"),
    [
        ([refusal("cyber")], None, "refusal", "declined (category: cyber)", 0),
        ([refusal(None)], None, "refusal", "declined (category: none)", 0),
        (
            [tool_calls(("mcp__fs__echo", {"text": "x"})) for _ in range(3)],
            WorkerSettings(max_turns=2),
            "max_turns",
            "stopped after 2 turns",
            2,
        ),
        (
            [tool_calls(("mcp__fs__echo", {"text": "x"})) for _ in range(3)],
            WorkerSettings(token_budget=150),
            "token_budget_exhausted",
            "240 tokens used; the budget is 150",
            1,  # the second turn's calls are never made
        ),
        (
            [ModelReply("scripted", "max_tokens", [{"type": "text", "text": "cut"}])],
            None,
            "error",
            "the model stopped with max_tokens",
            0,
        ),
        ([], None, "error", "model: the script has no more replies", 0),
    ],
)
def test_how_a_session_ends(
    tmp_path: Path,
    script: list[ModelReply],
    settings: WorkerSettings | None,
    outcome: str,
    detail: str,
    calls: int,
) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            model = ScriptedModelClient(script)
            result = await run_task(client, model, TASK, connections=["fs"], settings=settings)
            assert (result.outcome, result.detail, result.text) == (outcome, detail, "")
            assert len(s.events(CallRequest)) == calls
            ended = s.events(WorkerSessionEnded)[-1]
            assert (ended.reason, ended.detail) == (outcome, detail)
            assert s.broker.sessions == []

    _run(body)


def test_a_connection_that_is_not_usable_stops_the_task_first(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            model = ScriptedModelClient([answer("never asked")])
            result = await run_task(client, model, TASK, connections=["fs"])  # never approved
            assert result.outcome == "error"
            assert result.detail == (
                "connections not usable: fs is quarantined (awaiting_first_approval)"
            )
            assert model.requests == []
            assert s.events(WorkerSessionEnded)[-1].reason == "error"

    _run(body)


def test_without_named_connections_every_exposed_tool_is_offered(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            await client.request("connections.connect", {"id": "fs"})
            model = ScriptedModelClient([answer("ok")])
            result = await run_task(client, model, TASK)
            assert result.outcome == "completed"
            assert {t["name"] for t in model.requests[0].tools} == {
                t.name for t in s.broker.tools()
            }
            assert s.broker.state("fs").status.value == "connected"  # not the session's to close

    _run(body)


class _Hangs:
    model = "hangs"
    effort = "low"

    async def create(self, request: ModelRequest) -> ModelReply:
        await anyio.sleep_forever()
        raise AssertionError("unreachable")


def test_an_interrupted_task_still_ends_its_session(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            with anyio.move_on_after(0.5):
                await run_task(client, _Hangs(), TASK, connections=["fs"])
            ended = s.events(WorkerSessionEnded)[-1]
            assert (ended.reason, ended.detail) == ("interrupted", "the worker was stopped")
            assert s.broker.state("fs").status_reason == "worker_session_ended"

    _run(body)


def test_a_worker_that_vanishes_is_logged_as_lost(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s:
            async with BrokerClient.connect(s.sock) as client:
                await client.request("sessions.start", {"model": "m", "task": TASK})
            with anyio.fail_after(10):
                while not s.events(WorkerSessionEnded):
                    await anyio.sleep(0.05)
            assert s.events(WorkerSessionEnded)[-1].reason == "worker_lost"

    _run(body)


def test_the_session_methods_check_their_params(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            plain = (await client.request("sessions.start"))["session"]  # no model: not a worker
            worker = (await client.request("sessions.start", {"model": "m"}))["session"]
            turn = {"model": "m", "stop_reason": "end_turn", "input_tokens": 1, "output_tokens": 1}
            assert (await client.request("sessions.turn", {"session": worker, **turn})) == {
                "turn": 1
            }
            for method, params, code in [
                ("sessions.turn", {"session": plain, **turn}, -32000),
                ("sessions.turn", {"session": worker, **turn, "input_tokens": -1}, -32602),
                ("sessions.turn", {"session": worker, **turn, "tool_calls": True}, -32602),
                ("sessions.end", {"session": worker, "outcome": "finished"}, -32602),
                ("sessions.end", {"session": worker, "detail": 5}, -32602),
                ("sessions.start", {"task": 5}, -32602),
            ]:
                with pytest.raises(BrokerClientError) as caught:
                    await client.request(method, params)
                assert caught.value.code == code, (method, params)
            await client.request("sessions.end", {"session": plain})
            assert not [e for e in s.events(WorkerSessionEnded) if e.session == plain]
            await client.request("sessions.end", {"session": worker, "outcome": "completed"})
            assert s.events(WorkerSessionEnded)[-1].turns == 1

    _run(body)


class _StopsTheDaemon:
    """A model that, while 'thinking', has the daemon stopped from another connection."""

    model = "stops"
    effort = "low"

    def __init__(self, sock: Path) -> None:
        self.sock = sock

    async def create(self, request: ModelRequest) -> ModelReply:
        async with BrokerClient.connect(self.sock) as other:
            await other.request("broker.stop")
        return answer("too late")


def test_a_daemon_that_goes_away_mid_task_ends_it_as_a_broker_error(tmp_path: Path) -> None:
    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            result = await run_task(client, _StopsTheDaemon(s.sock), TASK, connections=["fs"])
            assert result.outcome == "error"
            assert result.detail == "broker: the broker daemon closed the connection"
            assert s.events(WorkerSessionEnded)[-1].reason == "worker_lost"  # the daemon's view

    _run(body)


def test_settings_must_allow_at_least_one_turn_and_token() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        WorkerSettings(max_turns=0)
    with pytest.raises(ValueError, match="at least 1"):
        WorkerSettings(token_budget=0)
