"""A store someone has damaged: every reader says so in one line, and nothing shows it as clean.

These are the things an examiner can do to the store during a demo: overwrite the file, damage
its pages, or write something that is not JSON into one row. Before, each gave a Python
traceback from the CLI, and the dashboard dropped the connection, which left the page showing
its last good state ("Chain verified") with only "Paused" beside it.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from urllib.request import urlopen

import pytest
from typer.testing import CliRunner

from cim.cli import app
from cim.common.store import BaselineStore
from cim.dashboard.board import as_dict, load_board, read_board
from cim.dashboard.page import render_page
from cim.dashboard.serve import make_server
from cim.skills.inventory import fold_known

runner = CliRunner()
TS = "2026-12-04T09:00:00Z"
READERS = (["verify-chain"], ["status"], ["events"], ["envelope"])
CORPUS = Path(__file__).resolve().parents[2] / "corpora" / "skills"


def _store(path: Path, records: int = 3) -> Path:
    """A small, valid store: one skill baseline, then integrity records for it."""
    with BaselineStore(path) as store:
        artefact = store.append_artefact("skill", "word-count", "lab")
        store.append_record(
            artefact,
            "artefact",
            {"skill_id": "word-count", "files": [{"path": "SKILL.md", "sha256": "a" * 64}]},
            TS,
        )
        for index in range(records - 1):
            store.append_record(
                artefact,
                "integrity",
                {
                    "skill_id": "word-count",
                    "change": "modify",
                    "path": "SKILL.md",
                    "old_sha256": "a" * 64,
                    "new_sha256": f"{index:064x}",
                    "old_path": None,
                },
                TS,
            )
    return path


def _sql(path: Path, statement: str) -> None:
    con = sqlite3.connect(path)
    con.execute(statement)
    con.commit()
    con.close()


def _not_a_database(path: Path) -> Path:
    path.write_bytes(b"this is not an SQLite file, someone overwrote it" * 100)
    return path


def _damaged(tmp_path: Path) -> Path:
    path = _store(tmp_path / "damaged.sqlite", records=300)
    con = sqlite3.connect(path)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    with path.open("r+b") as handle:  # pages 3 to 6 of a 4 KiB-page file
        handle.seek(2 * 4096)
        handle.write(b"\xff" * 4 * 4096)
    return path


@pytest.mark.parametrize("command", READERS, ids=lambda c: c[0])
def test_a_file_that_is_not_a_database_gives_one_line(tmp_path: Path, command: list[str]) -> None:
    path = _not_a_database(tmp_path / "store.sqlite")
    result = runner.invoke(app, [*command, "--db", str(path)])
    assert result.exit_code == 1, result.output
    assert "store unreadable" in result.output
    assert "file is not a database" in result.output
    assert "treat it as changed" in result.output
    assert "Traceback" not in result.output
    assert len(result.output.strip().splitlines()) == 1


def test_damaged_pages_fail_verify_chain_in_one_line(tmp_path: Path) -> None:
    path = _damaged(tmp_path)
    result = runner.invoke(app, ["verify-chain", "--db", str(path)])
    assert result.exit_code == 1, result.output
    assert "verify-chain: store unreadable" in result.output
    assert "Traceback" not in result.output


def test_a_row_that_is_not_json_is_a_break_not_a_crash(tmp_path: Path) -> None:
    path = _store(tmp_path / "store.sqlite")
    _sql(path, "UPDATE record SET payload = 'not json' WHERE id = 2")

    chain = runner.invoke(app, ["verify-chain", "--db", str(path)])
    assert chain.exit_code == 1
    assert chain.output.startswith("verify-chain: broken at record 2:")

    status = runner.invoke(app, ["status", "--db", str(path)])
    assert status.exit_code == 1, status.output
    assert "Traceback" not in status.output
    assert "CHAIN BROKEN at record 2" in status.output


def test_a_skill_baseline_that_is_not_json_is_skipped_the_rest_replay(tmp_path: Path) -> None:
    # The real seed corpus, read only: 15 skill baselines, then one of them is overwritten.
    path = tmp_path / "store.sqlite"
    made = runner.invoke(
        app, ["inventory", "--db", str(path), "--side", "skills", "--skill-root", str(CORPUS)]
    )
    assert made.exit_code == 0, made.output
    with BaselineStore(path) as store:
        assert len(fold_known(store.read_records())) == 15
    _sql(path, "UPDATE record SET payload = 'not json' WHERE id = 1")
    with BaselineStore(path) as store:
        known = fold_known(store.read_records())
    assert len(known) == 14  # the edited row is skipped; the other baselines still replay
    status = runner.invoke(app, ["status", "--db", str(path)])
    assert status.exit_code == 1 and "CHAIN BROKEN at record 1" in status.output


def test_a_missing_artefact_names_no_record_none(tmp_path: Path) -> None:
    path = _store(tmp_path / "store.sqlite")
    _sql(path, "UPDATE record SET artefact_id = 99 WHERE id = 2")
    result = runner.invoke(app, ["verify-chain", "--db", str(path)])
    assert result.exit_code == 1
    assert "None" not in result.output
    assert result.output.startswith("verify-chain: broken")


def test_the_board_of_an_unreadable_store_is_broken_not_clean(tmp_path: Path) -> None:
    path = _not_a_database(tmp_path / "store.sqlite")
    with pytest.raises(sqlite3.DatabaseError):
        load_board(path)  # the raw loader still raises; read_board is the safe one
    board = read_board(path)
    assert board.chain_ok is False
    assert not board.empty
    assert "cannot be read" in board.chain_reason
    page = render_page(board)
    assert "<span>Chain broken</span>" in page  # the chip as first painted
    assert "<span>Chain verified" not in page
    once = runner.invoke(app, ["dashboard", "--db", str(path), "--once"])
    assert once.exit_code == 0 and "<span>Chain broken</span>" in once.output


def test_the_served_board_turns_broken_when_the_store_is_damaged_live(tmp_path: Path) -> None:
    path = _store(tmp_path / "store.sqlite")
    server = make_server(path, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[0], server.server_address[1]
    try:
        with urlopen(f"http://{host}:{port}/api/board", timeout=5) as response:
            before = json.loads(response.read())
        assert before["chain_ok"] is True

        _not_a_database(path)
        for name in ("store.sqlite-wal", "store.sqlite-shm"):
            (tmp_path / name).unlink(missing_ok=True)
        with urlopen(f"http://{host}:{port}/api/board", timeout=5) as response:
            assert response.status == 200
            after = json.loads(response.read())
        assert after["chain_ok"] is False
        assert "cannot be read" in after["chain_reason"]
        with urlopen(f"http://{host}:{port}/", timeout=5) as response:
            assert "<span>Chain broken</span>" in response.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()


def test_the_page_does_not_stay_green_when_its_server_is_gone(tmp_path: Path) -> None:
    page = render_page(read_board(_store(tmp_path / "store.sqlite")))
    assert ".catch(offline)" in page
    assert "Not checked: board offline" in page
    assert "Board unreachable" in page


def test_unreadable_board_serialises(tmp_path: Path) -> None:
    data = as_dict(read_board(_not_a_database(tmp_path / "store.sqlite")))
    assert data["chain_ok"] is False and data["broken_at"] is None
    assert data["tools"] == [] and data["calls"] == []
    json.dumps(data)
