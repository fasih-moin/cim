"""The broker event log: what is stored, where, how it is capped, replay, anchors and verify."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from cim.common.schema.envelope import Artefact, Event
from cim.common.store import BaselineStore
from cim.connections.config import parse_connections
from cim.connections.eventlog import (
    EventLog,
    EventLogError,
    default_anchors_path,
    read_anchors,
    read_records,
    verify_log,
    write_anchor,
)
from cim.connections.events import (
    Approved,
    BrokerEvent,
    CallRequest,
    CallResponse,
    Connected,
    ConnectRequested,
    Disconnected,
    Discovered,
    Quarantined,
    ToolHash,
    WorkerSessionStarted,
    WorkerTurn,
)
from cim.connections.evidence import content_hmac
from cim.connections.registry import Registry, Status
from cim.mcp.inventory import hashable

KEY = b"k" * 32
PIN = "1" * 64
SECRET = "hunter2-the-secret"
TYPES = {"fs": "mcp_server", "wc": "skill"}


def _log(store: BaselineStore, **extra: Any) -> EventLog:
    return EventLog(
        store,
        key=KEY,
        artefact_type=lambda cid: TYPES[cid],  # type: ignore[return-value]
        secrets=lambda: [SECRET],
        clock=lambda: "2026-12-06T10:00:00Z",
        **extra,
    )


def _history() -> list[BrokerEvent]:
    return [
        ConnectRequested(connection="fs", by="manual"),
        Quarantined(connection="fs", reason="awaiting_first_approval"),
        Approved(connection="fs", manifest_hash=PIN),
        Connected(connection="fs", manifest_hash=PIN),
        CallRequest(connection="fs", call_id="c1", tool="read", args={"path": "/x"}),
        CallResponse(connection="fs", call_id="c1", duration_ms=5, is_error=False, result="ok"),
        Disconnected(connection="fs", reason="idle_timeout", counters={"calls": 1}),
    ]


def test_stored_copy_is_redacted_and_the_hmac_commits_to_the_full_payload(tmp_path: Path) -> None:
    event = CallRequest(
        connection="fs",
        call_id="c1",
        tool="read",
        args={"path": "/x", "password": "pw", "note": f"uses {SECRET}", "ratio": 1.5},
    )
    with BaselineStore(tmp_path / "s.sqlite") as store:
        written = _log(store).append(event)
    stored = written.record.event
    assert isinstance(stored, CallRequest)
    assert stored.args == {
        "path": "/x",
        "password": "[REDACTED:key]",
        "note": "uses [REDACTED:secret]",
        "ratio": "1.5",
    }
    assert stored.content is not None
    full = hashable(event.model_dump(mode="json", exclude={"content"}))
    assert stored.content.hmac_sha256 == content_hmac(KEY, full)
    assert stored.content.redactions == ["$.args.password", "$.args.note:secret"]
    assert stored.content.truncated is False
    assert stored.content.full_bytes > 0 and stored.content.stored_bytes > 0
    assert written.record.ts == "2026-12-06T10:00:00Z"


def test_events_sit_under_their_artefacts(tmp_path: Path) -> None:
    with BaselineStore(tmp_path / "s.sqlite") as store:
        log = _log(store)
        log.append(ConnectRequested(connection="fs", by="manual"))
        log.append(ConnectRequested(connection="wc", by="manual"))
        log.append(WorkerSessionStarted(session="w1", model="m", effort="low", task=f"x {SECRET}"))
        found = {(a.type, a.name, a.origin) for a in store.read_artefacts()}
        records = store.read_records()
    assert found == {
        ("mcp_server", "fs", "broker"),
        ("skill", "wc", "broker"),
        ("monitor", "worker", "broker"),
    }
    assert {r.kind for r in records} == {"broker"}
    assert "[REDACTED:secret]" in json.loads(records[-1].payload)["task"]


def test_replay_from_the_store_rebuilds_the_registry(tmp_path: Path) -> None:
    config = parse_connections(
        {"connection": [{"id": "fs", "type": "mcp-stdio", "command": ["s"]}]}
    )
    with BaselineStore(tmp_path / "s.sqlite") as store:
        log = _log(store)
        for event in _history():
            log.append(event)
        log.append(
            WorkerTurn(
                session="w1",
                turn=1,
                model="m",
                stop_reason="end_turn",
                input_tokens=10,
                output_tokens=2,
            )
        )
        registry = Registry.replay(config, log.records())
        assert len(list(read_records(store))) == 8
        assert store.verify_chain().ok
    fs = registry.get("fs")
    assert (fs.status, fs.status_reason, fs.total_calls) == (Status.DISCONNECTED, "idle_timeout", 1)
    assert fs.pinned_manifest_hash == PIN


def test_oversized_events_are_cut_to_fit(tmp_path: Path) -> None:
    big = CallResponse(
        connection="fs", call_id="c", duration_ms=1, is_error=False, result=["y" * 1500] * 90
    )
    many = Discovered(
        connection="fs",
        era="modern",
        manifest_hash=PIN,
        tool_names=[f"tool_{n:04d}" for n in range(900)],
        tool_hashes=[ToolHash(name=f"tool_{n:04d}", sha256=PIN) for n in range(900)],
    )
    with BaselineStore(tmp_path / "s.sqlite") as store:
        log = _log(store, max_stored_bytes=16 * 1024)
        cut = log.append(big).record.event
        shortened = log.append(many).record.event
    assert isinstance(cut, CallResponse) and isinstance(shortened, Discovered)
    assert cut.result == "[cut: the stored event is capped at 16384 bytes]"
    assert cut.content is not None and cut.content.truncated
    assert cut.content.stored_bytes <= 16 * 1024
    assert 0 < len(shortened.tool_hashes) < 900
    assert shortened.content is not None and shortened.content.truncated


def test_an_event_that_cannot_fit_is_refused(tmp_path: Path) -> None:
    with BaselineStore(tmp_path / "s.sqlite") as store:
        with pytest.raises(EventLogError, match="does not fit"):
            _log(store, max_stored_bytes=300).append(ConnectRequested(connection="fs", by="manual"))
        assert store.read_records() == []


def test_envelope_v12_places_broker_events(tmp_path: Path) -> None:
    payload = ConnectRequested(connection="fs", by="manual").model_dump(mode="json")
    Event(
        ts="2026-12-06T10:00:00Z",
        artefact=Artefact(type="mcp_server", server="fs"),
        kind="broker",
        payload=payload,
    )
    Event(
        ts="2026-12-06T10:00:00Z",
        artefact=Artefact(type="skill", skill="fs"),
        kind="broker",
        payload=payload,
    )
    worker = WorkerTurn(
        session="w", turn=1, model="m", stop_reason="x", input_tokens=0, output_tokens=0
    )
    Event(
        ts="2026-12-06T10:00:00Z",
        artefact=Artefact(type="monitor", component="worker"),
        kind="broker",
        payload=worker.model_dump(mode="json"),
    )
    bad = [
        (Artefact(type="mcp_server", server="other"), payload, "its connection's artefact"),
        (
            Artefact(type="monitor", component="watchdog"),
            worker.model_dump(mode="json"),
            "monitor 'worker'",
        ),
        (
            Artefact(type="mcp_server", server="fs"),
            worker.model_dump(mode="json"),
            "monitor 'worker'",
        ),
        (
            Artefact(type="mcp_server", server="fs"),
            {"event": "nope", "connection": "fs"},
            "broker payload",
        ),
    ]
    for artefact, body, message in bad:
        with pytest.raises(ValidationError, match=message):
            Event(ts="2026-12-06T10:00:00Z", artefact=artefact, kind="broker", payload=body)


def _filled(tmp_path: Path) -> Path:
    db = tmp_path / "store.sqlite"
    with BaselineStore(db) as store:
        log = _log(store)
        for event in _history():
            log.append(event)
    return db


def _sql(db: Path, statement: str) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute(statement)


def test_verify_a_clean_log_with_and_without_anchors(tmp_path: Path) -> None:
    db = _filled(tmp_path)
    anchors = tmp_path / "state" / "anchors.jsonl"
    plain = verify_log(db, anchors)
    assert plain.ok and (plain.broker_records, plain.anchors_checked) == (7, 0)
    written = write_anchor(db, anchors, ts="2026-12-06T11:00:00Z")
    assert (written.count, len(written.tip)) == (7, 64)
    assert anchors.stat().st_mode & 0o777 == 0o600
    anchored = verify_log(db, anchors)
    assert anchored.ok and anchored.anchors_checked == 1
    assert read_anchors(anchors)[0] == written


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("UPDATE record SET payload = replace(payload, 'read', 'rm') WHERE id = 5", "record_hash"),
        ("DELETE FROM record WHERE id = 3", "missing record id 3"),
        ("UPDATE record SET ts = '2026-12-06T09:00:00Z' WHERE id = 2", "record_hash"),
    ],
)
def test_verify_catches_edits_deletions_and_time_changes(
    tmp_path: Path, statement: str, message: str
) -> None:
    db = _filled(tmp_path)
    _sql(db, statement)
    found = verify_log(db)
    assert not found.ok
    assert message in found.chain.reason


def test_anchors_catch_a_cut_tail_and_a_rebuilt_store(tmp_path: Path) -> None:
    db = _filled(tmp_path)
    anchors = tmp_path / "anchors.jsonl"
    write_anchor(db, anchors)
    cut = tmp_path / "cut.sqlite"
    cut.write_bytes(db.read_bytes())
    _sql(cut, "DELETE FROM record WHERE id >= 6")
    assert verify_log(cut).chain.ok  # the chain alone cannot see a cut tail
    found = verify_log(cut, anchors, anchored_as=db)
    assert not found.ok and "records are missing: 7" in found.problems[0]
    rebuilt = tmp_path / "rebuilt.sqlite"
    with BaselineStore(rebuilt) as store:  # a whole new chain with the same count
        log = _log(store)
        for event in _history()[:-1]:
            log.append(event)
        log.append(Disconnected(connection="fs", reason="manual"))
    found = verify_log(rebuilt, anchors, anchored_as=db)
    assert found.chain.ok and not found.ok
    assert "not the one anchored" in found.problems[0]


def test_verify_flags_broker_records_that_skipped_the_event_log(tmp_path: Path) -> None:
    db = tmp_path / "s.sqlite"
    with BaselineStore(db) as store:
        aid = store.get_or_create_artefact("mcp_server", "fs", "broker")
        store.append_record(
            aid,
            "broker",
            {"event": "connection.removed", "connection": "fs"},
            "2026-12-06T10:00:00Z",
        )
        store.append_record(aid, "broker", {"event": "nonsense"}, "2026-12-06T10:00:01Z")
    found = verify_log(db)
    assert found.chain.ok and not found.ok
    assert found.problems == (
        "record 1: broker event without its content block",
        "record 2: not a valid broker event",
    )


def test_anchoring_a_broken_chain_is_refused(tmp_path: Path) -> None:
    db = _filled(tmp_path)
    _sql(db, "DELETE FROM record WHERE id = 2")
    with pytest.raises(EventLogError, match="chain is broken"):
        write_anchor(db, tmp_path / "anchors.jsonl")


def test_a_bad_anchors_file_names_its_line(tmp_path: Path) -> None:
    path = tmp_path / "anchors.jsonl"
    path.write_text('{"store": "/s", "count": 1, "tip": "x", "ts": "t"}\n\nnot json\n', "utf-8")
    with pytest.raises(EventLogError, match="line 3"):
        read_anchors(path)
    assert read_anchors(tmp_path / "missing.jsonl") == []


def test_default_anchors_path() -> None:
    assert default_anchors_path({"XDG_STATE_HOME": "/s"}) == Path("/s/cim/anchors.jsonl")
    assert default_anchors_path({"HOME": "/h"}) == Path("/h/.local/state/cim/anchors.jsonl")
