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
from cim.connections.events import WorkerSessionStarted, WorkerWarning
from cim.connections.sandbox import LaunchPlan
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
                "--no-fallbacks", "--max-turns", "5", "--socket", str(s.sock), "--no-sandbox",
            )  # fmt: skip
            assert result.exit_code == 0, result.output
            first, answer_line = result.stdout.strip().splitlines()
            assert first.startswith("worker: completed after 2 turns (220 in, 50 out tokens)")
            assert answer_line == "hello back"
            # Outside its sandbox: said on stderr, and logged by the broker as a warning.
            assert result.stderr.strip() == worker_cli.NO_SANDBOX_WARNING
            warned = s.events(WorkerWarning)
            assert [w.warning for w in warned] == ["sandbox_disabled"]
            assert [e.scope for e in s.events(WorkerSessionStarted)] == [None]

    anyio.run(body)
    assert asked == [("medium", False, None)]


def test_any_other_outcome_exits_1_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _scripted(monkeypatch, refusal("cyber"))

    async def body() -> None:
        async with served(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            await _approve(client)
            result = await _invoke(
                "--task", "x", "--connections", "fs", "--socket", str(s.sock), "--no-sandbox"
            )  # fmt: skip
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
    unsandboxed = runner.invoke(
        app,
        ["worker", "run", "--task", "x", "--socket", str(tmp_path / "none.sock"), "--no-sandbox"],
    )
    assert unsandboxed.exit_code == 1 and "worker run: " in unsandboxed.stderr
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


def _sandbox(
    monkeypatch: pytest.MonkeyPatch,
    *,
    code: int = 0,
    bwrap: str | None = "/usr/bin/bwrap",
    scopes: bool = True,
) -> list[LaunchPlan]:
    """Stub the machine: bwrap, the user session, and the runner (which records the plan)."""
    plans: list[LaunchPlan] = []

    def run(plan: LaunchPlan) -> int:
        plans.append(plan)
        return code

    monkeypatch.setattr(worker_cli, "run_plan", run)
    monkeypatch.setattr(worker_cli, "find_bwrap", lambda: bwrap)
    monkeypatch.setattr(worker_cli, "scope_available", lambda: scopes)
    return plans


def _socket(tmp_path: Path) -> Path:
    sock = tmp_path / "run" / "broker.sock"
    sock.parent.mkdir()
    sock.write_text("")
    return sock


def test_the_worker_is_sandboxed_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "sk-ant-fake-key-from-dotenv"  # gitleaks:allow (fake)
    (tmp_path / "cim.toml").write_text('[worker.limits]\nmemory_max = "768M"\n')
    (tmp_path / ".env").write_text(f"ANTHROPIC_API_KEY={key}\nCIM_SECRET_T=for-servers-only\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    sock = _socket(tmp_path)
    plans = _sandbox(monkeypatch)
    result = runner.invoke(
        app,
        [
            "worker", "run", "--task", "Echo hello.", "--connections", "fs", "--effort", "high",
            "--no-fallbacks", "--max-turns", "4", "--token-budget", "900",
            "--config", str(tmp_path / "cim.toml"), "--socket", str(sock),
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert result.output == ""  # the worker inside prints; nothing here
    (plan,) = plans
    argv = list(plan.argv)
    assert "MemoryMax=768M" in argv
    inner = argv[argv.index("-I") - 1 :]
    assert inner[1:7] == ["-I", "-m", "cim", "worker", "run", "--in-sandbox"]
    assert inner[7:] == [
        "--task", "Echo hello.", "--connections", "fs", "--max-turns", "4",
        "--token-budget", "900", "--effort", "high", "--no-fallbacks",
        "--config", str((tmp_path / "cim.toml").resolve()), "--socket", str(sock),
    ]  # fmt: skip
    assert plan.env["ANTHROPIC_API_KEY"] == key  # from .env, through the environment only
    assert all(key not in arg for arg in argv)
    assert "CIM_SECRET_T" not in plan.env


def test_the_worker_exit_code_and_a_missing_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-from-the-environment")
    sock = _socket(tmp_path)
    plans = _sandbox(monkeypatch, code=1)
    result = runner.invoke(app, ["worker", "run", "--task", "x", "--socket", str(sock)])
    assert result.exit_code == 1
    assert plans[0].env["ANTHROPIC_AUTH_TOKEN"] == "token-from-the-environment"
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN")
    result = runner.invoke(app, ["worker", "run", "--task", "x", "--socket", str(sock)])
    assert "cannot use an `ant auth login` profile" in result.stderr
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"} & set(plans[1].env)


@pytest.mark.parametrize(
    ("bwrap", "scopes", "message"),
    [
        (None, True, "bubblewrap (bwrap), which is not installed"),
        ("/usr/bin/bwrap", False, "no systemd user session"),
    ],
)
def test_no_sandbox_means_no_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bwrap: str | None,
    scopes: bool,
    message: str,
) -> None:
    plans = _sandbox(monkeypatch, bwrap=bwrap, scopes=scopes)
    sock = _socket(tmp_path)
    result = runner.invoke(app, ["worker", "run", "--task", "x", "--socket", str(sock)])
    assert result.exit_code == 2
    assert message in result.stderr and "--no-sandbox for development only" in result.stderr
    assert plans == []  # never run without the sandbox


def test_in_sandbox_is_refused_outside_a_worker_scope(tmp_path: Path) -> None:
    sock = _socket(tmp_path)
    result = runner.invoke(
        app, ["worker", "run", "--task", "x", "--socket", str(sock), "--in-sandbox"]
    )
    assert result.exit_code == 2 and "not a cim-worker scope" in result.stderr


def test_inside_the_sandbox_the_credential_comes_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _scripted(monkeypatch, answer("done"))
    monkeypatch.setattr(worker_cli, "in_worker_scope", lambda: True)
    (tmp_path / "cim.toml").write_text("")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=must-not-be-read-inside\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    async def body() -> None:
        async with served(tmp_path) as s:
            result = await _invoke(
                "--task", "x", "--socket", str(s.sock), "--in-sandbox",
                "--config", str(tmp_path / "cim.toml"),
            )  # fmt: skip
            assert result.exit_code == 0, result.output
            assert result.stderr == ""  # no warning: this is the sandbox
            assert s.events(WorkerWarning) == []

    anyio.run(body)
    assert asked == [("low", True, None)]


def test_worker_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("ANTHROPIC_API_KEY=from-dotenv\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    both = {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "OTHER": "o"}
    assert worker_cli.worker_credentials(both, dotenv) == {
        "ANTHROPIC_API_KEY": "k",
        "ANTHROPIC_AUTH_TOKEN": "t",
    }
    assert worker_cli.worker_credentials({"ANTHROPIC_API_KEY": " "}, dotenv) == {
        "ANTHROPIC_API_KEY": "from-dotenv"
    }
    assert worker_cli.worker_credentials({}, tmp_path / "none.env") == {}


def test_ctrl_c_outside_the_sandbox_exits_130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _scripted(monkeypatch, answer("x"))

    def interrupted(*_args: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(worker_cli.anyio, "run", interrupted)
    result = runner.invoke(
        app, ["worker", "run", "--task", "x", "--socket", str(tmp_path / "s"), "--no-sandbox"]
    )
    assert result.exit_code == 130 and "worker: interrupted" in result.stderr
