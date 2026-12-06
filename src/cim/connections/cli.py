"""Phase 2 commands, mounted on `cim` by `register` (as `cim.mcp.cli` and `cim.skills.cli` are).

`cim log verify | anchor`: check the hash-chained event log, and write its tip outside the
store. The broker, worker and connections commands join this module in later PRs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from cim.common.config import ConfigError, load_config
from cim.connections.eventlog import EventLogError, default_anchors_path, verify_log, write_anchor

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


def register(app: typer.Typer) -> None:
    """Add the Phase 2 commands to the shared `cim` app."""
    app.add_typer(log_app, name="log")
