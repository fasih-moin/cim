"""Tests for scripts/check_pr_title.py and its use in the merge gate."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_pr_title.py"
MERGE_GATE = ROOT / ".github" / "workflows" / "merge-gate.yml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_pr_title", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guard = _load()


@pytest.mark.parametrize(
    "title",
    [
        "chore: repo setup for Phase 2",
        "feat(broker): add hash-chained event log",
        "fix(mcp.stdio): kill the server scope on timeout",
        "refactor(common/schema)!: rename envelope field",
        "docs: research notes v2.1 for the MCP spec",
        "ci: run merge gate on conventional titles",
    ],
)
def test_valid_titles_pass(title: str) -> None:
    assert guard.problems(title) == []


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("T-18: short report", "not of the form"),
        ("Add a broker", "not of the form"),
        ("feat:missing space", "not of the form"),
        ("feat: ", "not of the form"),
        ("Feat: capital type", "not of the form"),
        ("feat(Broker): upper-case scope", "not of the form"),
        ("feature: unknown type", "is not one of"),
        ("wip: unknown type", "is not one of"),
        ("fix: ends with a period.", "ends with a period"),
        ("fix: trailing space ", "trailing whitespace"),
        ("feat: " + "x" * 70, "longer than 72"),
    ],
)
def test_invalid_titles_fail(title: str, reason: str) -> None:
    found = guard.problems(title)
    assert any(reason in p for p in found), found


def test_length_limit_is_inclusive() -> None:
    title = "feat: " + "x" * (guard.MAX_LENGTH - len("feat: "))
    assert len(title) == guard.MAX_LENGTH
    assert guard.problems(title) == []


def test_main_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    assert guard.main(["chore: repo setup"]) == 0
    assert "OK PR title" in capsys.readouterr().out
    assert guard.main(["T-01: old style"]) == 1
    assert "FAIL" in capsys.readouterr().err


def test_runs_as_a_script_without_dependencies() -> None:
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "docs: CLAUDE.md"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_merge_gate_uses_the_script_with_the_title_from_env() -> None:
    workflow = MERGE_GATE.read_text(encoding="utf-8")
    assert "TITLE: ${{ github.event.pull_request.title }}" in workflow
    assert 'python3 scripts/check_pr_title.py "$TITLE"' in workflow
    assert "T-[0-9]{2}" not in workflow
