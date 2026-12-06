"""`cim worker run`: give the worker model a task, through the running broker daemon.

Credentials are the SDK's own: an `ant auth login` profile or `ANTHROPIC_API_KEY`. When neither
`ANTHROPIC_API_KEY` nor `ANTHROPIC_AUTH_TOKEN` is set, `ANTHROPIC_API_KEY` is also read from the
gitignored `.env` next to `cim.toml`, and from nowhere else. The key is handed to the SDK only:
never printed, logged or stored.

Exit codes: 0 the task completed; 1 it ended any other way (or no daemon is running); 2 a
usage or configuration problem.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, cast

import anthropic
import anyio
import typer

from cim.common.config import ConfigError, load_config
from cim.connections.client import BrokerClient, BrokerClientError
from cim.connections.daemon import DaemonError, default_socket_path
from cim.connections.secrets import parse_dotenv
from cim.worker.loop import MAX_TURNS, TOKEN_BUDGET, WorkerResult, WorkerSettings, run_task
from cim.worker.model import EFFORTS, MODEL, AnthropicModelClient, Effort, ModelClient

KEY = "ANTHROPIC_API_KEY"

worker_app = typer.Typer(
    name="worker",
    help="The worker model: a Claude model whose only tools are the broker's.",
    no_args_is_help=True,
)


def dotenv_key(dotenv: Path) -> str | None:
    """`ANTHROPIC_API_KEY` from `dotenv`, when the environment gives no credential itself."""
    if os.environ.get(KEY) or os.environ.get("ANTHROPIC_AUTH_TOKEN") or not dotenv.is_file():
        return None
    value = parse_dotenv(dotenv.read_text(encoding="utf-8")).get(KEY, "").strip()
    return value or None


def make_model(effort: Effort, fallbacks: bool, api_key: str | None) -> ModelClient:
    """The model the worker asks (tests replace this with a scripted one)."""
    client = anthropic.AsyncAnthropic(api_key=api_key) if api_key else None
    return AnthropicModelClient(model=MODEL, effort=effort, fallbacks=fallbacks, client=client)


async def _run(
    path: Path, model: ModelClient, task: str, connections: list[str], settings: WorkerSettings
) -> WorkerResult:
    async with BrokerClient.connect(path) as client:
        return await run_task(client, model, task, connections=connections, settings=settings)


@worker_app.command("run")
def worker_run(
    task: Annotated[str, typer.Option("--task", help="What the model should do")],
    connections: Annotated[
        str,
        typer.Option("--connections", help="Comma-separated ids; default: every exposed tool"),
    ] = "",
    max_turns: Annotated[int, typer.Option("--max-turns", min=1)] = MAX_TURNS,
    token_budget: Annotated[int, typer.Option("--token-budget", min=1)] = TOKEN_BUDGET,
    effort: Annotated[str, typer.Option("--effort", help=f"One of {', '.join(EFFORTS)}")] = "low",
    fallbacks: Annotated[
        bool,
        typer.Option(
            "--fallbacks/--no-fallbacks", help="Server-side refusal fallbacks (on by default)"
        ),
    ] = True,
    config_path: Annotated[
        Path | None, typer.Option("--config", help="cim.toml (its folder holds .env)")
    ] = None,
    socket: Annotated[
        Path | None,
        typer.Option("--socket", help="Daemon socket (default: $XDG_RUNTIME_DIR/cim/broker.sock)"),
    ] = None,
) -> None:
    """Run one task: one broker session, logged turn by turn, ended with its outcome."""
    if effort not in EFFORTS:
        typer.echo(f"worker run: --effort must be one of {', '.join(EFFORTS)}", err=True)
        raise typer.Exit(code=2)
    try:
        config = load_config(config_path)
        path = socket or default_socket_path()
    except (ConfigError, DaemonError) as exc:
        typer.echo(f"worker run: {exc}", err=True)
        raise typer.Exit(code=2) from None
    base = config.source.parent if config.source is not None else Path.cwd()
    model = make_model(cast(Effort, effort), fallbacks, dotenv_key(base / ".env"))
    wanted = [c.strip() for c in connections.split(",") if c.strip()]
    settings = WorkerSettings(max_turns=max_turns, token_budget=token_budget)
    try:
        result = anyio.run(_run, path, model, task, wanted, settings)
    except BrokerClientError as exc:
        typer.echo(f"worker run: {exc}", err=True)
        raise typer.Exit(code=1) from None
    turns = f"{result.turns} turn{'s' if result.turns != 1 else ''}"
    usage = f"{result.input_tokens} in, {result.output_tokens} out tokens"
    why = f": {result.detail}" if result.detail else ""
    typer.echo(f"worker: {result.outcome} after {turns} ({usage}); session {result.session}{why}")
    if result.text:
        typer.echo(result.text)
    if result.outcome != "completed":
        raise typer.Exit(code=1)


def register(app: typer.Typer) -> None:
    app.add_typer(worker_app, name="worker")
