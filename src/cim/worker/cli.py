"""`cim worker run`: give the worker model a task, through the running broker daemon.

**Sandboxed by default** (`cim.worker.sandbox`): this command plans the sandbox (a
`cim-worker-…` systemd scope plus bubblewrap), starts it, and runs `cim worker run
--in-sandbox` inside it, which is the worker itself. With no bubblewrap or no user systemd
session it refuses to start. `--no-sandbox` runs the worker in this process instead, for
development: it says so on stderr, and the broker logs a `worker.warning` for the session.

**Credentials:** `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` from the environment. When
neither is set, `ANTHROPIC_API_KEY` is also read from the gitignored `.env` next to `cim.toml`,
and from nowhere else. The sandbox gets the credential through its process environment, never
as an argument. An `ant auth login` profile lives in the user's home, which the sandbox hides,
so only `--no-sandbox` can use one. The key is handed to the SDK only: never printed, logged
or stored.

Exit codes: 0 the task completed; 1 it ended any other way (or no daemon is running); 2 a
usage or configuration problem, or no sandbox; 130 interrupted.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, cast

import anthropic
import anyio
import typer

from cim.common.config import CimConfig, ConfigError, load_config
from cim.common.scope import new_invocation_id, scope_available
from cim.connections.client import BrokerClient, BrokerClientError
from cim.connections.daemon import DaemonError, default_socket_path
from cim.connections.sandbox import SandboxError, find_bwrap
from cim.connections.secrets import parse_dotenv
from cim.worker.loop import MAX_TURNS, TOKEN_BUDGET, WorkerResult, WorkerSettings, run_task
from cim.worker.model import EFFORTS, MODEL, AnthropicModelClient, Effort, ModelClient
from cim.worker.sandbox import (
    CREDENTIALS,
    in_worker_scope,
    inner_command,
    plan_worker_launch,
    run_plan,
)

KEY = "ANTHROPIC_API_KEY"
NO_SANDBOX_WARNING = (
    "worker run: WARNING: --no-sandbox: the worker runs with your files, your other "
    "processes and the network; the broker logs this session as unsandboxed"
)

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


def worker_credentials(env: Mapping[str, str], dotenv: Path) -> dict[str, str]:
    """What the sandboxed worker gets to reach the Claude API: from `env`, else from `.env`."""
    found = {name: env[name] for name in CREDENTIALS if env.get(name, "").strip()}
    if not found:
        key = dotenv_key(dotenv)
        if key:
            found[KEY] = key
    return found


def make_model(effort: Effort, fallbacks: bool, api_key: str | None) -> ModelClient:
    """The model the worker asks (tests replace this with a scripted one)."""
    client = anthropic.AsyncAnthropic(api_key=api_key) if api_key else None
    return AnthropicModelClient(model=MODEL, effort=effort, fallbacks=fallbacks, client=client)


async def _run(
    path: Path,
    model: ModelClient,
    task: str,
    connections: list[str],
    settings: WorkerSettings,
    sandbox_disabled: bool,
) -> WorkerResult:
    async with BrokerClient.connect(path) as client:
        return await run_task(
            client,
            model,
            task,
            connections=connections,
            settings=settings,
            sandbox_disabled=sandbox_disabled,
        )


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
    sandbox: Annotated[
        bool,
        typer.Option(
            "--sandbox/--no-sandbox",
            help="Run the worker in its sandbox (default). --no-sandbox is for development "
            "only, and is logged as a warning",
        ),
    ] = True,
    in_sandbox: Annotated[
        bool, typer.Option("--in-sandbox", hidden=True, help="Set by the sandbox launcher")
    ] = False,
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
    if in_sandbox and not in_worker_scope():
        typer.echo("worker run: --in-sandbox, but this is not a cim-worker scope", err=True)
        raise typer.Exit(code=2)
    if not in_sandbox and sandbox:
        inner = [
            *("--task", task, "--connections", connections),
            *("--max-turns", str(max_turns), "--token-budget", str(token_budget)),
            *("--effort", effort, "--fallbacks" if fallbacks else "--no-fallbacks"),
        ]
        raise typer.Exit(code=_launch_sandboxed(config, path, inner))
    if not in_sandbox:
        typer.echo(NO_SANDBOX_WARNING, err=True)
    base = config.source.parent if config.source is not None else Path.cwd()
    # Inside, the credential is already in the environment, where the SDK finds it.
    api_key = None if in_sandbox else dotenv_key(base / ".env")
    model = make_model(cast(Effort, effort), fallbacks, api_key)
    wanted = [c.strip() for c in connections.split(",") if c.strip()]
    settings = WorkerSettings(max_turns=max_turns, token_budget=token_budget)
    try:
        result = anyio.run(_run, path, model, task, wanted, settings, not in_sandbox)
    except BrokerClientError as exc:
        typer.echo(f"worker run: {exc}", err=True)
        raise typer.Exit(code=1) from None
    except KeyboardInterrupt:
        typer.echo("worker: interrupted", err=True)
        raise typer.Exit(code=130) from None
    turns = f"{result.turns} turn{'s' if result.turns != 1 else ''}"
    usage = f"{result.input_tokens} in, {result.output_tokens} out tokens"
    why = f": {result.detail}" if result.detail else ""
    typer.echo(f"worker: {result.outcome} after {turns} ({usage}); session {result.session}{why}")
    if result.text:
        typer.echo(result.text)
    if result.outcome != "completed":
        raise typer.Exit(code=1)


def _launch_sandboxed(config: CimConfig, socket: Path, args: list[str]) -> int:
    """Plan the sandbox, run the worker in it, and return its exit code."""
    socket = socket.absolute()
    if not socket.exists():
        typer.echo(f"worker run: no broker daemon at {socket}: start `cim broker serve`", err=True)
        return 1
    source = config.source.resolve() if config.source is not None else None
    base = source.parent if source is not None else Path.cwd()
    credentials = worker_credentials(os.environ, base / ".env")
    if not credentials:
        typer.echo(
            "worker run: no ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN in the environment or "
            f"{base / '.env'}; the sandboxed worker cannot use an `ant auth login` profile",
            err=True,
        )
    if source is not None:
        args = [*args, "--config", str(source)]
    try:
        plan = plan_worker_launch(
            inner_command([*args, "--socket", str(socket)]),
            socket=socket,
            config=source,
            limits=config.worker.limits,
            credentials=credentials,
            invocation_id=new_invocation_id(),
            bwrap=find_bwrap(),
            host_env=os.environ,
        )
        if not scope_available():
            raise SandboxError(
                "no systemd user session: `systemd-run --user --scope` failed, so the worker "
                "has no scope; use --no-sandbox for development only"
            )
    except SandboxError as exc:
        typer.echo(f"worker run: {exc}", err=True)
        return 2
    return run_plan(plan)


def register(app: typer.Typer) -> None:
    app.add_typer(worker_app, name="worker")
