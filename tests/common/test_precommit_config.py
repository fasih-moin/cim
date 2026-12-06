"""The pre-commit ruff hooks run the locked ruff with exactly the commands CI runs.

A separately pinned ruff (the ruff-pre-commit repo) drifted from uv.lock and disagreed with
CI on import order. These tests fail if a second ruff version comes back, or if the hook and
CI commands stop matching.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ("ci-push.yml", "merge-gate.yml")
# The CI step names and the ruff arguments each one runs.
CI_STEPS = {"Ruff format check": "ruff format --check .", "Ruff lint": "ruff check ."}
HOOKS = {"ruff-format": "ruff format --check .", "ruff": "ruff check ."}


def _load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _hooks() -> dict[str, dict[str, Any]]:
    config = _load(ROOT / ".pre-commit-config.yaml")
    found: dict[str, dict[str, Any]] = {}
    for repo in config["repos"]:
        for hook in repo["hooks"]:
            found[hook["id"]] = {"repo": repo["repo"], **hook}
    return found


def test_no_separately_pinned_ruff() -> None:
    config = _load(ROOT / ".pre-commit-config.yaml")
    repos = [repo["repo"] for repo in config["repos"]]
    assert not any("ruff-pre-commit" in repo for repo in repos), repos


@pytest.mark.parametrize(("hook_id", "command"), sorted(HOOKS.items()))
def test_ruff_hook_runs_the_locked_ruff_over_the_tree(hook_id: str, command: str) -> None:
    hook = _hooks()[hook_id]
    assert hook["repo"] == "local"
    assert hook["language"] == "system"
    assert hook["entry"] == f"uv run --no-sync {command}"
    assert hook["pass_filenames"] is False
    assert hook["always_run"] is True


@pytest.mark.parametrize("workflow", WORKFLOWS)
def test_hooks_match_the_ci_steps(workflow: str) -> None:
    jobs = _load(ROOT / ".github" / "workflows" / workflow)["jobs"]
    steps = {step.get("name"): step.get("run") for job in jobs.values() for step in job["steps"]}
    hooks = _hooks()
    for name, command in CI_STEPS.items():
        assert steps[name] == f"uv run {command}", (workflow, name)
    ci_commands = {steps[name].removeprefix("uv run ") for name in CI_STEPS}
    hook_commands = {hooks[i]["entry"].removeprefix("uv run --no-sync ") for i in HOOKS}
    assert hook_commands == ci_commands
