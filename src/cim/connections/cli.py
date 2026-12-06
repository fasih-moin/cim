"""Phase 2 commands, mounted on `cim` by `register` (as `cim.mcp.cli` and `cim.skills.cli` are).

- `cim log verify | anchor`: check the hash-chained event log, and write its tip outside the
  store.
- `cim broker serve | status | stop`: run the broker daemon in the foreground, ask it how it
  is, stop it.

The connections and worker commands join this module in later PRs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import anyio
import typer

from cim.common.config import ConfigError, load_config
from cim.connections.client import BrokerClient, BrokerClientError
from cim.connections.config import ConnectionsError
from cim.connections.daemon import DaemonError, default_socket_path, serve
from cim.connections.eventlog import EventLogError, default_anchors_path, verify_log, write_anchor
from cim.connections.evidence import EvidenceKeyError

log_app = typer.Typer(
    name="log",
    help="The hash-chained event log: verify it, and anchor its tip outside the store.",
    no_args_is_help=True,
)

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="cim.toml to read (default: $CIM_CONFIG, ./cim.toml, ...)"),
]
StoreOption = Annotated[
    Path | None, typer.Option("--store", help="Store to use (default: \\[store].path)")
]
AnchorsOption = Annotated[
    Path | None,
    typer.Option("--anchors", help="Anchors file (default: ~/.local/state/cim/anchors.jsonl)"),
]


def _store(config: Path | None, store: Path | None, command: str) -> Path:
    try:
        path = store or load_config(config).store_path
    except ConfigError as exc:
        typer.echo(f"log {command}: {exc}", err=True)
        raise typer.Exit(code=2) from None
    if not path.is_file():
        typer.echo(f"log {command}: no store at {path}", err=True)
        raise typer.Exit(code=2)
    return path


@log_app.command("verify")
def verify(
    config_path: ConfigOption = None,
    store: StoreOption = None,
    anchors: AnchorsOption = None,
    anchored_as: Annotated[
        Path | None,
        typer.Option(
            "--anchored-as",
            help="Check the anchors written for this store path (to verify a copy of it)",
        ),
    ] = None,
) -> None:
    """Recompute the hash chain, check every broker event, and check the anchors.

    Exit 1 if a record was edited, deleted or reordered, if a broker event is not valid, or
    if the store no longer holds what an anchor says it held (cut short or rebuilt).
    """
    path = _store(config_path, store, "verify")
    anchors_path = anchors or default_anchors_path()
    try:
        found = verify_log(path, anchors_path, anchored_as=anchored_as)
    except EventLogError as exc:
        typer.echo(f"log verify: {exc}", err=True)
        raise typer.Exit(code=2) from None
    chain = found.chain
    if not chain.ok:
        where = "" if chain.broken_at is None else f" at record {chain.broken_at}"
        typer.echo(f"log verify: broken{where}: {chain.reason}")
    for problem in found.problems:
        typer.echo(f"log verify: {problem}")
    if not found.ok:
        raise typer.Exit(code=1)
    anchored = (
        f"{found.anchors_checked} anchors checked"
        if found.anchors_checked
        else "no anchors (a cut or rebuilt store is not detectable; run `cim log anchor`)"
    )
    typer.echo(
        f"log verify: ok ({chain.count} records, {found.broker_records} broker events, "
        f"{anchored}) tip={chain.tip}"
    )


@log_app.command("anchor")
def anchor(
    config_path: ConfigOption = None,
    store: StoreOption = None,
    anchors: AnchorsOption = None,
) -> None:
    """Write the store's verified record count and tip hash to the anchors file."""
    path = _store(config_path, store, "anchor")
    anchors_path = anchors or default_anchors_path()
    try:
        written = write_anchor(path, anchors_path)
    except EventLogError as exc:
        typer.echo(f"log anchor: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"log anchor: {written.count} records, tip={written.tip} -> {anchors_path}")


broker_app = typer.Typer(
    name="broker",
    help="The broker daemon: the only path from a worker model to MCP servers and skills.",
    no_args_is_help=True,
)
SocketOption = Annotated[
    Path | None,
    typer.Option(
        "--socket",
        help="Daemon socket (default: $CIM_BROKER_SOCKET, then $XDG_RUNTIME_DIR/cim/broker.sock)",
    ),
]


def _socket(socket: Path | None, command: str) -> Path:
    try:
        return socket or default_socket_path()
    except DaemonError as exc:
        typer.echo(f"broker {command}: {exc}", err=True)
        raise typer.Exit(code=2) from None


@broker_app.command("serve")
def broker_serve(
    config_path: ConfigOption = None,
    socket: SocketOption = None,
    anchors: AnchorsOption = None,
) -> None:
    """Run the broker daemon in the foreground until Ctrl-C, SIGTERM or `cim broker stop`."""
    path = _socket(socket, "serve")
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        typer.echo(f"broker serve: {exc}", err=True)
        raise typer.Exit(code=2) from None

    async def run() -> None:
        ready = anyio.Event()

        async def announce() -> None:
            await ready.wait()
            typer.echo(f"broker: serving on {path} (store {config.store_path})")

        async with anyio.create_task_group() as group:
            group.start_soon(announce)
            await serve(config, socket_path=path, anchors_path=anchors, ready=ready)
            group.cancel_scope.cancel()

    try:
        anyio.run(run)
    except Exception as exc:  # task groups wrap what serve raised
        known = _known_error(exc)
        if known is None:
            raise
        typer.echo(f"broker serve: {known}", err=True)
        raise typer.Exit(code=2) from None
    typer.echo("broker: stopped")


_START_ERRORS = (DaemonError, ConnectionsError, EvidenceKeyError, EventLogError)


def _known_error(exc: BaseException) -> BaseException | None:
    """A start-up error the owner can act on, found inside any exception groups."""
    if isinstance(exc, _START_ERRORS):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            found = _known_error(inner)
            if found is not None:
                return found
    return None


async def _ask(path: Path, method: str) -> object:
    async with BrokerClient.connect(path) as client:
        return await client.request(method)


@broker_app.command("status")
def broker_status(socket: SocketOption = None) -> None:
    """Ask the running daemon how it is. Exit 1 if none answers."""
    path = _socket(socket, "status")
    try:
        found = anyio.run(_ask, path, "broker.status")
    except BrokerClientError as exc:
        typer.echo(f"broker status: {exc}")
        raise typer.Exit(code=1) from None
    assert isinstance(found, dict)
    counts = ", ".join(f"{n} {s}" for s, n in sorted(found["connections"].items())) or "none"
    typer.echo(
        f"broker: running (pid {found['pid']}) on {found['socket']}; store {found['store']}; "
        f"connections: {counts}; sessions: {found['sessions']}"
    )


@broker_app.command("stop")
def broker_stop(socket: SocketOption = None) -> None:
    """Stop the running daemon: every connection is closed and the log is anchored."""
    path = _socket(socket, "stop")
    try:
        anyio.run(_ask, path, "broker.stop")
    except BrokerClientError as exc:
        typer.echo(f"broker stop: {exc}")
        raise typer.Exit(code=1) from None
    typer.echo("broker: stopping")


def register(app: typer.Typer) -> None:
    """Add the Phase 2 commands to the shared `cim` app."""
    app.add_typer(log_app, name="log")
    app.add_typer(broker_app, name="broker")
