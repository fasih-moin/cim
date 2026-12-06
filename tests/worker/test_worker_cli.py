"""`cim worker run` against the real daemon, with the model scripted (no API calls)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio
import pytest
from test_worker_loop import _approve, served
from typer.testing import CliRunner, Result

from cim.cli import app
from cim.connections.client import BrokerClient
from cim.worker import cli as worker_cli
from cim.worker.model import AnthropicModelClient, ScriptedModelClient, answer, refusal, tool_calls

runner = CliRunner()


def _scripted(monkeypatch: pytest.MonkeyPatch, *script: Any) -> list[tuple[Any, ...]]:
    """Make `cim worker run` use a scripted model; returns how it asked for one."""
    asked: list[tuple[Any, ...]] = []

    def make(effort: str, fallbacks: bool, api_key: str | None) -> ScriptedModelClient:
        asked.append((effort, fallbacks, api_key))
        return ScriptedModelClient(list(script), effort=effort)

    monkeypatch.setattr(worker_cli, "make_model", make)
    return asked


async def _invoke(*args: str) -> Result:
    return await anyio.to_thread.run_sync(lambda: runner.invoke(app, ["worker", "run", *args]))


def test_a_task_completes_and_prints_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _scripted(
        monkeypatch, tool_calls(("mcp__fs__echo", {"text": "hello"})), answer("hello back")
    )
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            result = await _invoke(
                "--task", "Echo hello.", "--connections", "fs", "--effort", "medium",
                "--no-fallbacks", "--max-turns", "5", "--socket", str(s.sock),
            )  # fmt: skip
            assert result.exit_code == 0, result.output
            first, answer_line = result.output.strip().splitlines()
            assert first.startswith("worker: completed after 2 turns (220 in, 50 out tokens)")
            assert answer_line == "hello back"

    anyio.run(body)
    assert asked == [("medium", False, None)]


def test_any_other_outcome_exits_1_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _scripted(monkeypatch, refusal("cyber"))

    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            result = await _invoke("--task", "x", "--connections", "fs", "--socket", str(s.sock))
            assert result.exit_code == 1
            assert "worker: refusal after 1 turn" in result.output
            assert "declined (category: cyber)" in result.output

    anyio.run(body)


def test_usage_and_daemon_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _scripted(monkeypatch, answer("x"))
    bad = runner.invoke(app, ["worker", "run", "--task", "x", "--effort", "extreme"])
    assert bad.exit_code == 2 and "--effort must be one of" in bad.output
    none = runner.invoke(
        app, ["worker", "run", "--task", "x", "--socket", str(tmp_path / "none.sock")]
    )
    assert none.exit_code == 1 and "no broker daemon" in none.output
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("CIM_BROKER_SOCKET", raising=False)
    homeless = runner.invoke(app, ["worker", "run", "--task", "x"])
    assert homeless.exit_code == 2 and "XDG_RUNTIME_DIR" in homeless.output


def test_the_key_is_read_from_dotenv_only_when_the_environment_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("OTHER=1\nANTHROPIC_API_KEY=key-from-dotenv\n", encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert worker_cli.dotenv_key(dotenv) == "key-from-dotenv"
    assert worker_cli.dotenv_key(tmp_path / "missing.env") is None
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "from-the-environment")
    assert worker_cli.dotenv_key(dotenv) is None  # the environment's credential wins
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-environment")
    assert worker_cli.dotenv_key(dotenv) is None
    dotenv.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert worker_cli.dotenv_key(dotenv) is None


def test_the_real_model_is_the_one_decided() -> None:
    model = worker_cli.make_model("low", True, "key-for-this-test-only")
    assert isinstance(model, AnthropicModelClient)
    assert (model.model, model.effort, model.fallbacks) == ("claude-sonnet-5-5", "low", True)
