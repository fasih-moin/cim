"""The broker daemon on a real Unix socket, with fake adapters: protocol, access, sessions."""

from __future__ import annotations

import json
import os
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import pytest
from test_connection_broker import FakeAdapters, _config

from cim.common.store import BaselineStore
from cim.connections import daemon as daemon_module
from cim.connections.broker import Broker
from cim.connections.client import BrokerClient, BrokerClientError, events
from cim.connections.daemon import (
    DaemonError,
    cim_scope_of,
    default_socket_path,
    prepare_socket,
    scope_in_cgroup,
    serve_broker,
)
from cim.connections.eventlog import EventLog, read_anchors
from cim.connections.events import ClientRefused, WorkerSessionStarted, WorkerWarning


@asynccontextmanager
async def daemon(tmp_path: Path) -> AsyncIterator[tuple[Path, Broker, anyio.Event]]:
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    sock = run / "broker.sock"
    db = tmp_path / "store.sqlite"
    adapters = FakeAdapters(db)
    with BaselineStore(db) as store:
        log = EventLog(
            store,
            key=b"k" * 32,
            artefact_type=lambda cid: "skill" if cid == "wc" else "mcp_server",
            secrets=adapters.secrets,
        )
        async with Broker.running(_config(tmp_path), log, adapters) as broker:
            stop, ready = anyio.Event(), anyio.Event()
            async with anyio.create_task_group() as group:
                group.start_soon(
                    lambda: serve_broker(
                        broker,
                        socket_path=sock,
                        store_path=db,
                        anchors_path=tmp_path / "anchors.jsonl",
                        stop=stop,
                        ready=ready,
                    )
                )
                await ready.wait()
                yield sock, broker, stop
                stop.set()


async def _raw(sock: Path, line: bytes) -> dict[str, Any]:
    async with await anyio.connect_unix(sock) as stream:
        await stream.send(line)
        data = b""
        while not data.endswith(b"\n"):
            data += await stream.receive()
        found: dict[str, Any] = json.loads(data)
        return found


def test_the_whole_flow_over_the_socket(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, _broker, _stop):
            async with BrokerClient.connect(sock) as client:
                status = await client.request("broker.status")
                assert status["socket"] == str(sock) and status["sessions"] == 0
                listed = await client.request("connections.list")
                assert {c["id"] for c in listed} == {"fs", "mail", "wc"}
                state = await client.request("connections.connect", {"id": "fs"})
                assert state["status"] == "quarantined"
                review = await client.request("connections.review", {"id": "fs"})
                assert len(review["manifest_hash"]) == 64 and "tool echo" in review["text"]
                approved = await client.request(
                    "connections.approve", {"id": "fs", "manifest_hash": review["manifest_hash"]}
                )
                assert approved["status"] == "connected"
                started = await client.request("sessions.start", {"connections": ["fs"]})
                session = started["session"]
                assert started["connections"]["fs"]["status"] == "connected"
                tools = await client.request("tools.list")
                assert "mcp__fs__echo" in {t["name"] for t in tools}
                result = await client.request(
                    "tools.call",
                    {"session": session, "name": "mcp__fs__echo", "arguments": {"text": "hi"}},
                )
                assert not result["is_error"] and "hi" in result["text"]
                ended = await client.request("sessions.end", {"session": session})
                assert ended["anchored"]["count"] > 0
                one = await client.request("connections.status", {"id": "fs"})
                assert one["status"] == "connected"  # already open before the session: kept
                down = await client.request(
                    "connections.disconnect", {"id": "fs", "detail": "done"}
                )
                assert down["status"] == "disconnected"
        assert read_anchors(tmp_path / "anchors.jsonl")

    anyio.run(body)


def test_events_stream_as_they_are_recorded(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, _broker, _stop):
            seen: list[str] = []
            subscribed = anyio.Event()

            async def watch() -> None:
                stream = events(sock)
                subscribed.set()
                async for item in stream:
                    seen.append(item["event"]["event"])
                    if item["event"]["event"] == "connection.quarantined":
                        return

            async with anyio.create_task_group() as group:
                group.start_soon(watch)
                await subscribed.wait()
                await anyio.sleep(0.2)
                async with BrokerClient.connect(sock) as client:
                    await client.request("connections.connect", {"id": "fs"})
            assert seen[:2] == ["connection.connect_requested", "connection.discovered"]
            assert seen[-1] == "connection.quarantined"

    anyio.run(body)


def test_protocol_errors(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, _broker, _stop):
            assert (await _raw(sock, b"not json\n"))["error"]["code"] == -32700
            assert (await _raw(sock, b'{"id": 1}\n'))["error"]["code"] == -32600
            bad_params = b'{"jsonrpc": "2.0", "id": 1, "method": "x", "params": []}\n'
            assert (await _raw(sock, bad_params))["error"]["code"] == -32600
            async with BrokerClient.connect(sock) as client:
                for method, params, code in [
                    ("nope", {}, -32601),
                    ("connections.connect", {}, -32602),
                    ("connections.status", {"id": "ghost"}, -32000),
                    ("connections.approve", {"id": "fs", "manifest_hash": "1" * 64}, -32000),
                    ("connections.connect", {"id": "ghost"}, -32000),
                    ("sessions.end", {"session": "sess-none"}, -32000),
                    ("tools.call", {"session": "sess-none", "name": "x"}, -32000),
                    ("connections.disconnect", {"id": "fs", "detail": 3}, -32602),
                    ("sessions.start", {"connections": "fs"}, -32602),
                    ("connections.reload", {}, -32000),  # not started from a file
                ]:
                    with pytest.raises(BrokerClientError) as caught:
                        await client.request(method, params)
                    assert caught.value.code == code, (method, caught.value)
                started = await client.request("sessions.start")
                bad_args = {"session": started["session"], "name": "x", "arguments": []}
                with pytest.raises(BrokerClientError) as caught:
                    await client.request("tools.call", bad_args)
                assert caught.value.code == -32602

    anyio.run(body)


def test_other_users_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, _broker, _stop):
            someone_else = os.getuid() + 1
            monkeypatch.setattr(daemon_module.os, "getuid", lambda: someone_else)
            refused = await _raw(sock, b'{"jsonrpc": "2.0", "id": 1, "method": "broker.status"}\n')
            assert refused["error"]["code"] == -32001
        assert (tmp_path / "run").stat().st_mode & 0o777 == 0o700

    anyio.run(body)


def test_a_client_that_vanishes_loses_its_session(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, broker, _stop):
            async with BrokerClient.connect(sock) as client:
                await client.request("connections.connect", {"id": "fs"})
                review = await client.request("connections.review", {"id": "fs"})
                await client.request(
                    "connections.approve", {"id": "fs", "manifest_hash": review["manifest_hash"]}
                )
                await client.request("connections.disconnect", {"id": "fs"})
            async with BrokerClient.connect(sock) as client:
                started = await client.request("sessions.start", {"connections": ["fs"]})
                assert started["connections"]["fs"]["status"] == "connected"
            with anyio.fail_after(10):
                while broker.state("fs").status_reason != "worker_lost":
                    await anyio.sleep(0.05)
            assert broker.sessions == []

    anyio.run(body)


def test_stop_ends_the_daemon_and_removes_the_socket(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, _broker, stop):
            async with BrokerClient.connect(sock) as client:
                assert (await client.request("broker.stop")) == {"stopping": True}
            with anyio.fail_after(10):
                await stop.wait()
                while sock.exists():
                    await anyio.sleep(0.05)
            with pytest.raises(BrokerClientError, match="no broker daemon"):
                async with BrokerClient.connect(sock):
                    pass

    anyio.run(body)


def test_socket_preparation(tmp_path: Path) -> None:
    async def body() -> None:
        run = tmp_path / "run"
        run.mkdir(mode=0o700)
        stale = run / "stale.sock"
        leftover = socket.socket(socket.AF_UNIX)
        leftover.bind(str(stale))
        leftover.close()  # a socket file nobody listens on
        await prepare_socket(stale)
        assert not stale.exists()
        loose = tmp_path / "loose"
        loose.mkdir(mode=0o755)
        loose.chmod(0o755)
        with pytest.raises(DaemonError, match="must be private"):
            await prepare_socket(loose / "b.sock")
        async with daemon(tmp_path / "live") as (sock, _broker, _stop):
            with pytest.raises(DaemonError, match="already listening"):
                await prepare_socket(sock)

    (tmp_path / "live").mkdir()
    anyio.run(body)


def test_default_socket_path() -> None:
    assert default_socket_path({"CIM_BROKER_SOCKET": "/x/b.sock"}) == Path("/x/b.sock")
    assert default_socket_path({"XDG_RUNTIME_DIR": "/run/user/1"}) == Path(
        "/run/user/1/cim/broker.sock"
    )
    with pytest.raises(DaemonError, match="XDG_RUNTIME_DIR"):
        default_socket_path({})


def test_a_process_cim_runs_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, broker, _stop):
            monkeypatch.setattr(daemon_module, "cim_scope_of", lambda _pid: "cim-mcp-fs-1.scope")
            refused = await _raw(sock, b'{"jsonrpc": "2.0", "id": 1, "method": "broker.status"}\n')
            assert refused["error"]["code"] == -32001
            assert "a process CIM runs (cim-mcp-fs-1.scope)" in refused["error"]["message"]
            logged = [r.event for r in broker.log.records() if isinstance(r.event, ClientRefused)]
            assert [(e.scope, e.method) for e in logged] == [("cim-mcp-fs-1.scope", None)]
            assert "a process CIM runs" in logged[0].detail

    anyio.run(body)


WORKER_SCOPE = "cim-worker-inv-0123456789ab.scope"
FORBIDDEN_TO_WORKERS = [
    ("connections.approve", {"id": "fs", "manifest_hash": "0" * 64}),
    ("connections.connect", {"id": "mail"}),
    ("connections.reload", {}),
    ("connections.review", {"id": "fs"}),
    ("connections.disconnect", {"id": "fs"}),
    ("connections.list", {}),
    ("connections.status", {"id": "fs"}),
    ("connections.history", {}),
    ("events.subscribe", {}),
    ("log.anchor", {}),
    ("broker.status", {}),
    ("broker.stop", {}),
]


async def _approve_fs(sock: Path) -> None:
    async with BrokerClient.connect(sock) as client:
        await client.request("connections.connect", {"id": "fs"})
        review = await client.request("connections.review", {"id": "fs"})
        await client.request(
            "connections.approve", {"id": "fs", "manifest_hash": review["manifest_hash"]}
        )


def test_a_sandboxed_worker_may_only_run_its_own_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, broker, _stop):
            await _approve_fs(sock)
            async with BrokerClient.connect(sock) as owner:
                other = (await owner.request("sessions.start", {"connections": ["fs"]}))["session"]
                monkeypatch.setattr(daemon_module, "cim_scope_of", lambda _pid: WORKER_SCOPE)
                async with BrokerClient.connect(sock) as worker:
                    started = await worker.request(
                        "sessions.start", {"connections": ["fs"], "model": "m", "task": "t"}
                    )
                    own = started["session"]
                    assert started["connections"]["fs"]["status"] == "connected"
                    assert "mcp__fs__echo" in {
                        t["name"] for t in await worker.request("tools.list")
                    }
                    called = await worker.request(
                        "tools.call",
                        {"session": own, "name": "mcp__fs__echo", "arguments": {"text": "hi"}},
                    )
                    assert not called["is_error"]
                    turn = {
                        "model": "m", "stop_reason": "end_turn",
                        "input_tokens": 1, "output_tokens": 1,
                    }  # fmt: skip
                    assert (await worker.request("sessions.turn", {"session": own, **turn}))[
                        "turn"
                    ] == 1
                    for method, params in [
                        *FORBIDDEN_TO_WORKERS,
                        ("tools.call", {"session": other, "name": "mcp__fs__echo"}),
                        ("sessions.turn", {"session": other, **turn}),
                        ("sessions.end", {"session": other}),
                        ("tools.call", {"name": "mcp__fs__echo"}),
                    ]:
                        with pytest.raises(BrokerClientError) as refused:
                            await worker.request(method, params)
                        assert refused.value.code == -32001, method
                        assert WORKER_SCOPE in str(refused.value)
                    with pytest.raises(BrokerClientError) as unknown:
                        await worker.request("connections.nothing")
                    assert unknown.value.code == -32601
                    await worker.request("sessions.end", {"session": own, "outcome": "completed"})
                monkeypatch.undo()
                # Nothing a refused call asked for happened.
                assert (await owner.request("broker.status"))["sessions"] == 1
                states = {c["id"]: c["status"] for c in await owner.request("connections.list")}
                assert states["fs"] == "connected" and states["mail"] != "connected"
                await owner.request("sessions.end", {"session": other})
            events = [r.event for r in broker.log.records()]
            refusals = [e for e in events if isinstance(e, ClientRefused)]
            assert [e.method for e in refusals] == [
                *(m for m, _p in FORBIDDEN_TO_WORKERS),
                "tools.call",
                "sessions.turn",
                "sessions.end",
                "tools.call",
            ]
            assert {e.scope for e in refusals} == {WORKER_SCOPE}
            assert "may not call connections.approve" in refusals[0].detail
            assert "only in a session it started" in refusals[-1].detail
            scopes = [e.scope for e in events if isinstance(e, WorkerSessionStarted)]
            assert scopes == [WORKER_SCOPE]

    anyio.run(body)


def test_a_worker_without_its_sandbox_is_logged_with_a_warning(tmp_path: Path) -> None:
    async def body() -> None:
        async with daemon(tmp_path) as (sock, broker, _stop):
            async with BrokerClient.connect(sock) as client:
                with pytest.raises(BrokerClientError) as bad:
                    await client.request("sessions.start", {"model": "m", "sandbox": "off"})
                assert bad.value.code == -32602
                started = await client.request(
                    "sessions.start", {"model": "m", "sandbox": "disabled"}
                )
                plain = await client.request("sessions.start", {"model": "m"})
            events = [r.event for r in broker.log.records()]
            warned = [e for e in events if isinstance(e, WorkerWarning)]
            assert [(e.session, e.warning) for e in warned] == [
                (started["session"], "sandbox_disabled")
            ]
            assert "--no-sandbox" in warned[0].detail
            begun = [e for e in events if isinstance(e, WorkerSessionStarted)]
            assert [e.session for e in begun] == [started["session"], plain["session"]]
            assert {e.scope for e in begun} == {None}

    anyio.run(body)


@pytest.mark.parametrize(
    ("text", "scope"),
    [
        (
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/cim-mcp-fs-ab12.scope\n",
            "cim-mcp-fs-ab12.scope",
        ),
        (
            "0::/user.slice/user@1000.service/app.slice/cim-skill-wc-9f.scope\n",
            "cim-skill-wc-9f.scope",
        ),
        ("0::/user.slice/user@1000.service/app.slice/app-org.gnome.Terminal.scope\n", None),
        ("0::/user.slice/user@1000.service/app.slice/cim-mcp-x.service\n", None),
        ("12:memory:/cim-mcp-old-v1.scope\n0::/\n", "cim-mcp-old-v1.scope"),
        (
            "0::/user.slice/user@1000.service/app.slice/cim-worker-inv-1a2b.scope\n",
            "cim-worker-inv-1a2b.scope",
        ),
        (  # a cgroup made inside a scope: the scope CIM put it in wins
            "0::/user.slice/app.slice/cim-mcp-fs-1.scope/cim-worker-x.scope\n",
            "cim-mcp-fs-1.scope",
        ),
        ("", None),
    ],
)
def test_cim_scopes_are_recognised_in_cgroup_text(text: str, scope: str | None) -> None:
    assert scope_in_cgroup(text) == scope


def test_the_current_process_is_not_in_a_cim_scope() -> None:
    assert cim_scope_of(os.getpid()) is None
    assert cim_scope_of(2**22 + 12345) is None  # no such process
