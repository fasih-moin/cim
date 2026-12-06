"""`cim log verify | anchor` and the broker kind in `cim events`."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cim.cli import app
from cim.common.store import BaselineStore
from cim.connections.eventlog import EventLog
from cim.connections.events import CallRequest, ConnectRequested, WorkerTurn

runner = CliRunner()


@pytest.fixture
def store(tmp_path: Path) -> Path:
    db = tmp_path / "store.sqlite"
    with BaselineStore(db) as opened:
        log = EventLog(opened, key=b"k" * 32, artefact_type=lambda cid: "mcp_server")
        log.append(ConnectRequested(connection="fs", by="manual"))
        log.append(CallRequest(connection="fs", call_id="c1", tool="read"))
        log.append(
            WorkerTurn(
                session="w",
                turn=1,
                model="m",
                stop_reason="end_turn",
                input_tokens=1,
                output_tokens=1,
            )
        )
    return db


def test_verify_ok_without_anchors(store: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["log", "verify", "--store", str(store), "--anchors", str(tmp_path / "a.jsonl")]
    )
    assert result.exit_code == 0, result.output
    assert "ok (3 records, 3 broker events, no anchors" in result.output


def test_anchor_then_verify_a_tampered_copy(store: Path, tmp_path: Path) -> None:
    anchors = str(tmp_path / "a.jsonl")
    anchored = runner.invoke(app, ["log", "anchor", "--store", str(store), "--anchors", anchors])
    assert anchored.exit_code == 0 and "3 records" in anchored.output
    copy = tmp_path / "copy.sqlite"
    copy.write_bytes(store.read_bytes())
    with sqlite3.connect(copy) as conn:
        conn.execute("DELETE FROM record WHERE id = 3")
    args = [
        "log",
        "verify",
        "--store",
        str(copy),
        "--anchors",
        anchors,
        "--anchored-as",
        str(store),
    ]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "records are missing: 3 were anchored" in result.output
    clean = runner.invoke(app, ["log", "verify", "--store", str(store), "--anchors", anchors])
    assert clean.exit_code == 0 and "1 anchors checked" in clean.output


def test_edited_record_fails_verify(store: Path, tmp_path: Path) -> None:
    with sqlite3.connect(store) as conn:
        conn.execute("UPDATE record SET payload = replace(payload, 'read', 'rm') WHERE id = 2")
    result = runner.invoke(
        app, ["log", "verify", "--store", str(store), "--anchors", str(tmp_path / "a")]
    )
    assert result.exit_code == 1
    assert "broken at record 2" in result.output


def test_anchor_refuses_a_broken_chain_and_missing_stores(store: Path, tmp_path: Path) -> None:
    with sqlite3.connect(store) as conn:
        conn.execute("DELETE FROM record WHERE id = 1")
    result = runner.invoke(
        app, ["log", "anchor", "--store", str(store), "--anchors", str(tmp_path / "a")]
    )
    assert result.exit_code == 1 and "chain is broken" in result.output
    missing = runner.invoke(app, ["log", "verify", "--store", str(tmp_path / "none.sqlite")])
    assert missing.exit_code == 2 and "no store at" in missing.output


def test_verify_reports_a_bad_anchors_file(store: Path, tmp_path: Path) -> None:
    bad = tmp_path / "a.jsonl"
    bad.write_text("garbage\n", encoding="utf-8")
    result = runner.invoke(app, ["log", "verify", "--store", str(store), "--anchors", str(bad)])
    assert result.exit_code == 2 and "line 1: not an anchor" in result.output


def test_verify_uses_the_config_store(store: Path, tmp_path: Path) -> None:
    config = tmp_path / "cim.toml"
    config.write_text(f'[store]\npath = "{store}"\n', encoding="utf-8")
    result = runner.invoke(
        app, ["log", "verify", "--config", str(config), "--anchors", str(tmp_path / "a")]
    )
    assert result.exit_code == 0, result.output
    broken = tmp_path / "broken.toml"
    broken.write_text("[nope]\n", encoding="utf-8")
    assert runner.invoke(app, ["log", "verify", "--config", str(broken)]).exit_code == 2


def test_events_lists_broker_records(store: Path) -> None:
    result = runner.invoke(app, ["events", "--db", str(store), "--kind", "broker"])
    assert result.exit_code == 0, result.output
    assert "fs: connection.connect_requested" in result.output
    assert "fs: call.request (read)" in result.output
    assert "worker: worker.turn" in result.output
