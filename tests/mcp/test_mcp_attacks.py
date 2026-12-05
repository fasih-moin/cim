"""T-17 MCP attack pack (A1 rug-pull, A2 behavioural trigger)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from cim.cli import app
from cim.common.status import load_status
from cim.mcp.attacks import run_a1, run_a2

runner = CliRunner()


def test_a1_rug_pull_records_schema_drift(tmp_path: Path) -> None:
    report = run_a1(tmp_path / "a1")
    assert report.passed, report.render()
    assert report.findings >= 1
    status = load_status(report.store)
    assert status.chain_ok
    assert any(f.side == "mcp" for f in status.findings)


def test_a2_trigger_writes_behaviour_alert(tmp_path: Path) -> None:
    report = run_a2(tmp_path / "a2", warmup=30)
    assert report.passed, report.render()
    assert report.alerts >= 1
    status = load_status(report.store)
    assert status.mcp.behaviour_alerts >= 1
    assert status.clean is False


def test_cli_mcp_attack_a1(tmp_path: Path) -> None:
    work = tmp_path / "work"
    result = runner.invoke(app, ["mcp-attack", "A1", "--work", str(work)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout


def test_cli_mcp_attack_a2(tmp_path: Path) -> None:
    work = tmp_path / "work"
    result = runner.invoke(app, ["mcp-attack", "A2", "--work", str(work), "--warmup", "30"])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout


def test_a1_a2_shared_store(tmp_path: Path) -> None:
    """T-18 stage: both attacks append into one store; status sees findings + alerts."""
    shared = tmp_path / "store.sqlite"
    a1 = run_a1(tmp_path / "a1", db=shared)
    assert a1.passed, a1.render()
    a2 = run_a2(tmp_path / "a2", db=shared, warmup=30)
    assert a2.passed, a2.render()
    assert a1.store == shared == a2.store
    status = load_status(shared)
    assert status.chain_ok
    assert any(f.side == "mcp" for f in status.findings)
    assert status.mcp.behaviour_alerts >= 1


def test_cli_mcp_attack_shared_db(tmp_path: Path) -> None:
    work = tmp_path / "work"
    db = tmp_path / "shared.sqlite"
    r1 = runner.invoke(app, ["mcp-attack", "A1", "--work", str(work / "a1"), "--db", str(db)])
    assert r1.exit_code == 0, r1.stdout + r1.stderr
    r2 = runner.invoke(
        app,
        ["mcp-attack", "A2", "--work", str(work / "a2"), "--db", str(db), "--warmup", "30"],
    )
    assert r2.exit_code == 0, r2.stdout + r2.stderr
    assert "PASS" in r1.stdout and "PASS" in r2.stdout
