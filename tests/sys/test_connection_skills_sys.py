"""The skills adapter's `run` on the real machine: Phase 1's scoped, traced exec path.

Skips where there is no user systemd session or no strace, as `cim skills exec` does.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import anyio
import pytest

from cim.common.store import BaselineStore
from cim.connections.skills import SkillAdapter
from cim.skills.collector import tracer_available
from cim.skills.corpus import default_root
from cim.skills.scoped import scope_available

pytestmark = [
    pytest.mark.sys,
    pytest.mark.skipif(
        not scope_available() or not tracer_available(),
        reason="needs a systemd user session and strace, as `cim skills exec` does",
    ),
]


def _skill(tmp_path: Path, name: str = "word-count") -> Path:
    target = tmp_path / "skills" / name
    shutil.copytree(default_root() / name, target)
    return target


def _behaviour(db: Path, skill_id: str) -> list[str]:
    with BaselineStore(db) as store:
        artefacts = {a.id: a for a in store.read_artefacts()}
        return [
            r.payload
            for r in store.read_records()
            if r.kind == "behaviour"
            and artefacts[r.artefact_id].type == "skill"
            and artefacts[r.artefact_id].name == skill_id
        ]


def test_run_executes_the_helper_traced_and_records_it(tmp_path: Path) -> None:
    folder = _skill(tmp_path)
    (tmp_path / "input.txt").write_text("one two three\nfour\n", encoding="utf-8")
    db = tmp_path / "store.sqlite"
    adapter = SkillAdapter(folder, db=db)

    async def body() -> None:
        adapter.load("s")
        out = await adapter.run(
            "s", "scripts/count.py", [str(tmp_path / "input.txt")], timeout_s=30
        )
        assert (out.exit_status, out.failure, out.is_error) == (0, None, False)
        assert "words=4" in out.stdout
        assert out.text.startswith("exit status 0")

    anyio.run(body)
    assert len(_behaviour(db, "word-count")) == 1
    with BaselineStore(db) as store:
        assert store.verify_chain().ok


def test_a_failing_helper_is_an_error_and_a_slow_one_times_out(tmp_path: Path) -> None:
    folder = _skill(tmp_path)
    (folder / "scripts" / "fail.sh").write_text("echo nope >&2\nexit 3\n", encoding="utf-8")
    (folder / "scripts" / "slow.sh").write_text("sleep 30\n", encoding="utf-8")
    adapter = SkillAdapter(folder, db=tmp_path / "store.sqlite")

    async def body() -> None:
        adapter.load("s")
        failed = await adapter.run("s", "scripts/fail.sh", [], timeout_s=30)
        assert (failed.exit_status, failed.failure, failed.is_error) == (3, None, True)
        assert "nope" in failed.stderr
        slow = await adapter.run("s", "scripts/slow.sh", [], timeout_s=1)
        assert (slow.failure, slow.is_error) == ("timeout", True)

    anyio.run(body)
