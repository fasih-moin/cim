"""Phase 2 commands, mounted on `cim` by `register` (as `cim.mcp.cli` and `cim.skills.cli` are).

- `cim log verify | anchor`: check the hash-chained event log, and write its tip outside the
  store.
- `cim broker serve | status | stop`: run the broker daemon in the foreground, ask it how it
  is, stop it.
- `cim broker mcp`: serve the broker's tools to an MCP client over stdio
  (`cim.connections.facade`), so Claude Code or another client reaches servers only through
  CIM.
- `cim connections ...`: the owner's view of the connections (design §7). Everything but
  `add` and `remove` asks the running daemon. Those two edit `connections.toml`
  (`cim.connections.editing`) and then ask the daemon to reload it, which logs the change.

Exit codes: 0 done; 1 the daemon refused, or none is running; 2 a usage or file problem.
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Annotated, Any

import anyio
import typer

from cim.common.config import ConfigError, load_config
from cim.connections.client import BrokerClient, BrokerClientError, events
from cim.connections.config import ConnectionsError
from cim.connections.daemon import DaemonError, default_socket_path, serve
from cim.connections.editing import EditError, add_connection, remove_connection
from cim.connections.eventlog import EventLogError, default_anchors_path, verify_log, write_anchor
from cim.connections.evidence import EvidenceKeyError
from cim.connections.facade import FacadeError, run_facade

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


# ----------------------------------------------------------------------------- connections

connections_app = typer.Typer(
    name="connections",
    help="The MCP servers and skills a worker reaches through the broker: see, add, connect, "
    "review, approve, watch.",
    no_args_is_help=True,
)

COLOURS = {
    "connection.connected": "green",
    "connection.approved": "green",
    "connection.quarantined": "red",
    "policy.violation": "red",
    "call.refused": "red",
    "call.error": "red",
    "connection.disconnected": "yellow",
    "connection.process_exited": "yellow",
    "worker.session_ended": "cyan",
    "worker.warning": "yellow",
    "broker.client_refused": "red",
}
SHOWN = (
    "reason",
    "by",
    "trigger",
    "ok",
    "tool",
    "call_id",
    "is_error",
    "withheld",
    "duration_ms",
    "rule",
    "action",
    "manifest_hash",
    "turn",
    "model",
    "stop_reason",
    "timeout",
    "warning",
    "scope",
    "method",
    "detail",
)


async def _request(path: Path, method: str, params: dict[str, Any] | None = None) -> Any:
    async with BrokerClient.connect(path) as client:
        return await client.request(method, params)


def _daemon(
    socket: Path | None, command: str, method: str, params: dict[str, Any] | None = None
) -> Any:
    """Ask the daemon; on a refusal or no daemon, say so and exit 1."""
    path = _socket(socket, command)
    try:
        return anyio.run(_request, path, method, params)
    except BrokerClientError as exc:
        typer.echo(f"connections {command}: {exc}", err=True)
        raise typer.Exit(code=1) from None


def describe(item: dict[str, Any]) -> str:
    """One event as one line: time, event, who, then its telling fields."""
    event = dict(item.get("event") or {})
    kind = str(event.get("event", "?"))
    who = str(event.get("connection") or event.get("session") or "-")
    parts = []
    for key in SHOWN:
        value = event.get(key)
        if value is None or value == "" or value == []:
            continue
        if key == "manifest_hash":
            value = str(value)[:12]
        text = str(value)
        parts.append(f"{key}={text[:80] + '...' if len(text) > 80 else text}")
    when = str(item.get("ts", ""))[11:]
    return f"{when}  {kind:<30} {who:<16} {' '.join(parts)}".rstrip()


def _short(value: object, size: int = 12) -> str:
    return str(value)[:size] if value else "-"


@connections_app.command("list")
def connections_list(socket: SocketOption = None) -> None:
    """Every connection: status, why, counters, last activity and pin."""
    found = _daemon(socket, "list", "connections.list")
    if not found:
        typer.echo("no connections (add one with `cim connections add`)")
        return
    typer.echo(
        f"{'ID':<16} {'TYPE':<10} {'STATUS':<12} {'REASON':<24} {'CALLS':>5} {'ERRS':>5}  "
        f"{'LAST ACTIVITY':<20} PIN"
    )
    for state in found:
        typer.echo(
            f"{state['id']:<16} {state['type']:<10} {state['status']:<12} "
            f"{_short(state.get('status_reason'), 24):<24} {state['calls']:>5} "
            f"{state['errors']:>5}  {_short(state.get('last_activity'), 20):<20} "
            f"{_short(state.get('pinned_manifest_hash'))}"
        )


@connections_app.command("status")
def connections_status(
    connection: Annotated[str, typer.Argument(help="Connection id")],
    recent: Annotated[int, typer.Option("--events", min=1, max=500, help="Recent events")] = 10,
    socket: SocketOption = None,
) -> None:
    """One connection: its state, thresholds, pin, latest findings and recent events."""
    state = _daemon(socket, "status", "connections.status", {"id": connection})
    history = _daemon(socket, "status", "connections.history", {"id": connection, "limit": recent})
    typer.echo(f"{state['id']} ({state['type']}): {state['status']}")
    for key in ("status_reason", "source", "connected_at", "last_activity", "session"):
        if state.get(key):
            typer.echo(f"  {key.replace('_', ' ')}: {state[key]}")
    typer.echo(
        f"  calls: {state['calls']} (errors {state['errors']}, refused {state['refused']}, "
        f"{state['consecutive_errors']} in a row); lifetime {state['total_calls']} calls, "
        f"{state['total_errors']} errors"
    )
    typer.echo(f"  pin: {state.get('pinned_manifest_hash') or 'none (not approved yet)'}")
    if state.get("approved_at"):
        typer.echo(f"  approved at: {state['approved_at']}")
    if state.get("thresholds"):
        limits = ", ".join(f"{k}={v}" for k, v in state["thresholds"].items())
        typer.echo(f"  thresholds: {limits}")
    discovered = [h for h in history if h["event"]["event"] == "connection.discovered"]
    if discovered:
        findings = discovered[-1]["event"].get("findings") or []
        typer.echo(f"  findings at the last read: {len(findings)}")
        for finding in findings[:20]:
            typer.echo(f"    {finding}")
    typer.echo(f"  recent events ({len(history)}):")
    for item in history:
        typer.echo(f"    {describe(item)}")


@connections_app.command("connect")
def connections_connect(
    connection: Annotated[str, typer.Argument(help="Connection id")], socket: SocketOption = None
) -> None:
    """Open a connection. A first connect, or a changed definition, ends in quarantine."""
    state = _daemon(socket, "connect", "connections.connect", {"id": connection})
    reason = f" ({state['status_reason']})" if state.get("status_reason") else ""
    typer.echo(f"{connection}: {state['status']}{reason}")
    if state["status"] == "quarantined":
        typer.echo(f"review it: cim connections review {connection}")


@connections_app.command("disconnect")
def connections_disconnect(
    connection: Annotated[str, typer.Argument(help="Connection id")],
    reason: Annotated[str, typer.Option("--reason", help="Why, for the log")] = "",
    socket: SocketOption = None,
) -> None:
    """Close a connection (logged as `manual`, with your reason)."""
    state = _daemon(
        socket, "disconnect", "connections.disconnect", {"id": connection, "detail": reason}
    )
    typer.echo(f"{connection}: {state['status']}")


@connections_app.command("review")
def connections_review(
    connection: Annotated[str, typer.Argument(help="Connection id")], socket: SocketOption = None
) -> None:
    """Read the definition now and show it, hidden characters spelled out, before approving."""
    found = _daemon(socket, "review", "connections.review", {"id": connection})
    typer.echo(found["text"].rstrip())
    typer.echo("")
    typer.echo(f"pinned:   {found.get('pinned_hash') or 'none'}")
    typer.echo(f"manifest: {found['manifest_hash']}")
    for line in found.get("diff") or []:
        typer.echo(f"  diff: {line}")
    findings = found.get("findings") or []
    typer.echo(f"findings: {len(findings)}")
    for finding in findings:
        typer.echo(f"  {finding}")
    typer.echo(
        f"approve exactly this definition with: "
        f"cim connections approve {connection} --manifest {found['manifest_hash']}"
    )


@connections_app.command("approve")
def connections_approve(
    connection: Annotated[str, typer.Argument(help="Connection id")],
    manifest: Annotated[
        str, typer.Option("--manifest", help="The full manifest hash that review showed")
    ],
    socket: SocketOption = None,
) -> None:
    """Pin the reviewed definition and connect. A definition that changed since is quarantined."""
    state = _daemon(
        socket, "approve", "connections.approve", {"id": connection, "manifest_hash": manifest}
    )
    reason = f" ({state['status_reason']})" if state.get("status_reason") else ""
    typer.echo(f"{connection}: {state['status']}{reason}")


@connections_app.command("watch")
def connections_watch(
    count: Annotated[
        int | None, typer.Option("--count", min=1, help="Stop after this many events")
    ] = None,
    socket: SocketOption = None,
) -> None:
    """Every broker event as it is recorded, one line each, until Ctrl-C."""
    path = _socket(socket, "watch")

    async def run() -> None:
        seen = 0
        async for item in events(path):
            kind = str((item.get("event") or {}).get("event", ""))
            typer.echo(typer.style(describe(item), fg=COLOURS.get(kind)))
            seen += 1
            if count is not None and seen >= count:
                return

    try:
        anyio.run(run)
    except BrokerClientError as exc:
        typer.echo(f"connections watch: {exc}", err=True)
        raise typer.Exit(code=1) from None
    except KeyboardInterrupt:
        pass


def _pairs(values: list[str], option: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for value in values:
        name, sep, text = value.partition("=")
        if not sep or not name:
            typer.echo(f"connections add: {option} takes NAME=VALUE, not {value!r}", err=True)
            raise typer.Exit(code=2)
        found[name] = text
    return found


def _connections_file(config_path: Path | None, command: str) -> Path:
    try:
        return load_config(config_path).connections_path
    except ConfigError as exc:
        typer.echo(f"connections {command}: {exc}", err=True)
        raise typer.Exit(code=2) from None


def _reload(socket: Path | None, command: str) -> None:
    """Ask a running daemon to reload; without one, the change is logged at its next start."""
    try:
        path = socket or default_socket_path()
        changes = anyio.run(_request, path, "connections.reload", None)
    except (DaemonError, BrokerClientError) as exc:
        typer.echo(
            f"connections {command}: no daemon reloaded it ({exc}); "
            "the daemon logs the change when it next starts"
        )
        return
    done = "; ".join(f"{k} {', '.join(v)}" for k, v in changes.items() if v) or "nothing new"
    typer.echo(f"connections {command}: the daemon reloaded the file and logged: {done}")


@connections_app.command("add")
def connections_add(
    connection: Annotated[str, typer.Argument(help="New connection id ([a-z][a-z0-9-]*)")],
    kind: Annotated[
        str, typer.Option("--type", help="mcp-stdio, mcp-http or skill", show_default=False)
    ],
    command: Annotated[
        str | None, typer.Option("--command", help="mcp-stdio: the server command line")
    ] = None,
    url: Annotated[str | None, typer.Option("--url", help="mcp-http: the endpoint")] = None,
    skill_path: Annotated[Path | None, typer.Option("--path", help="skill: its folder")] = None,
    cwd: Annotated[str | None, typer.Option("--cwd", help="mcp-stdio: working folder")] = None,
    env: Annotated[
        list[str] | None,
        typer.Option("--env", help="mcp-stdio: NAME=VALUE; a secret as ${secret:NAME}"),
    ] = None,
    header: Annotated[
        list[str] | None,
        typer.Option("--header", help="mcp-http: NAME=VALUE; a secret as ${secret:NAME}"),
    ] = None,
    network: Annotated[
        bool, typer.Option("--network", help="mcp-stdio: let the server use the network")
    ] = False,
    writable: Annotated[
        list[str] | None, typer.Option("--writable", help="mcp-stdio: a folder it may write")
    ] = None,
    tool: Annotated[
        list[str] | None, typer.Option("--tool", help="Allow only these tools (repeat)")
    ] = None,
    config_path: ConfigOption = None,
    socket: SocketOption = None,
) -> None:
    """Add a connection to connections.toml (validated, the old file kept as a backup).

    A new connection exposes nothing until you connect, review and approve it.
    """
    entry: dict[str, Any] = {"id": connection, "type": kind}
    if command is not None:
        entry["command"] = shlex.split(command)
    if url is not None:
        entry["url"] = url
    if skill_path is not None:
        entry["path"] = str(skill_path)
    if cwd is not None:
        entry["cwd"] = cwd
    if env:
        entry["env"] = _pairs(env, "--env")
    if header:
        entry["headers"] = _pairs(header, "--header")
    if network:
        entry["network"] = True
    if writable:
        entry["writable"] = list(writable)
    if tool:
        entry["tools"] = list(tool)
    path = _connections_file(config_path, "add")
    try:
        backup = add_connection(path, entry)
    except EditError as exc:
        typer.echo(f"connections add: {exc}", err=True)
        raise typer.Exit(code=2) from None
    kept = f" (the old file is kept as {backup.name})" if backup else ""
    typer.echo(f"connections add: {connection} added to {path}{kept}")
    _reload(socket, "add")


@connections_app.command("remove")
def connections_remove(
    connection: Annotated[str, typer.Argument(help="Connection id")],
    config_path: ConfigOption = None,
    socket: SocketOption = None,
) -> None:
    """Remove a connection from connections.toml (the old file kept as a backup).

    A running daemon disconnects it first. Its history stays in the log.
    """
    path = _connections_file(config_path, "remove")
    try:
        backup = remove_connection(path, connection)
    except EditError as exc:
        typer.echo(f"connections remove: {exc}", err=True)
        raise typer.Exit(code=2) from None
    typer.echo(f"connections remove: {connection} removed from {path} (kept as {backup.name})")
    _reload(socket, "remove")


@broker_app.command("mcp")
def broker_mcp(
    connections: Annotated[
        str,
        typer.Option(
            "--connections", help="Comma-separated ids to connect and offer (default: all exposed)"
        ),
    ] = "",
    agent: Annotated[
        str, typer.Option("--agent", help="The client's name in the log (worker.session_started)")
    ] = "mcp-client",
    socket: SocketOption = None,
) -> None:
    """Serve the broker's tools to one MCP client on stdin/stdout (for example Claude Code).

    Add it to a client as a stdio server: `claude mcp add cim -- cim broker mcp`. Needs a
    running `cim broker serve`. Messages go to stderr; stdout carries MCP only.
    """
    path = _socket(socket, "mcp")
    wanted = [c.strip() for c in connections.split(",") if c.strip()]
    try:
        anyio.run(lambda: run_facade(path, connections=wanted, agent=agent or "mcp-client"))
    except FacadeError as exc:
        typer.echo(f"broker mcp: {exc}", err=True)
        raise typer.Exit(code=1) from None
    except KeyboardInterrupt:
        pass


def register(app: typer.Typer) -> None:
    """Add the Phase 2 commands to the shared `cim` app."""
    app.add_typer(log_app, name="log")
    app.add_typer(broker_app, name="broker")
    app.add_typer(connections_app, name="connections")
