"""Guard: subprocesses started by tests measure coverage the same way as pytest itself.

pytest-cov passes its config file to subprocesses (``COV_CORE_CONFIG``) only when the
file exists at its default path, ``.coveragerc``. With the settings in pyproject.toml
instead, a subprocess whose working directory is a temp folder finds no config, records
statement data only, and the final combine fails ("Can't combine statement coverage
data with branch data"). That broke merge-gate on and off (PRs #58, #62).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import coverage
import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_coverage_settings_live_in_coveragerc() -> None:
    rc = ROOT / ".coveragerc"
    assert rc.is_file(), "coverage settings must stay in .coveragerc (see module docstring)"
    cov = coverage.Coverage(config_file=str(rc))
    assert cov.get_option("run:branch") is True
    assert cov.get_option("run:source") == ["cim"]
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "coverage" not in pyproject.get("tool", {}), (
        "[tool.coverage] in pyproject.toml is ignored while .coveragerc exists; keep one source"
    )


def test_subprocesses_get_the_config_file() -> None:
    if "COV_CORE_SOURCE" not in os.environ:
        pytest.skip("not running under pytest --cov")
    handed_on = os.environ.get("COV_CORE_CONFIG", "")
    assert handed_on != os.pathsep, "pytest-cov found no config file to hand to subprocesses"
    assert Path(handed_on).resolve() == (ROOT / ".coveragerc").resolve()
