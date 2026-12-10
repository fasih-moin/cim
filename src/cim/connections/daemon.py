"""`cim broker serve`: the broker as a local daemon on a Unix socket (design §2).

One daemon is the single store writer (ADR-007). The CLI, the dashboard and the worker are
its clients. It holds every server process and credential, and the clients hold none.

**Access.** The socket is `$XDG_RUNTIME_DIR/cim/broker.sock` (or `CIM_BROKER_SOCKET`).
- Its folder is mode 0700 and the socket 0600.
- Every client's uid is read from the kernel (`SO_PEERCRED`), and anyone but the daemon's own
  user is refused.
- A client running inside a scope CIM started (`cim-mcp-…` for an MCP server, `cim-skill-…`
  for a skill run) is refused too, although it is the same user: a server must never approve
  itself or call other connections. The sandbox already hides the socket from servers; this is
  the second line.
- A client inside a sandboxed worker's scope (`cim-worker-…`, `cim worker run`) may call only
  `WORKER_METHODS`: start, record and end its own sessions, list the tools and call them.
  Everything else (`connections.approve`, `connections.connect`, `broker.stop`, ...) is
  forbidden, and so is a session it did not start: a worker must never approve, connect,
  reload or stop anything, or act in another client's session.
- Every refusal of a client in a CIM scope is logged (`broker.client_refused`).
- A stale socket file is removed at start-up; a daemon that is already listening is never
  replaced.

**Protocol.** JSON-RPC 2.0, one JSON object per line (at most 4 MiB). Errors:
- -32700 parse error, -32600 invalid request, -32601 unknown method, -32602 bad params;
- -32000 the broker refused the request; -32001 forbidden.

Methods:
- `broker.status`, `broker.stop`
- `connections.list`, `connections.status {id}` (with its thresholds),
  `connections.history {id?, limit?}` (the latest events as stored: a connection's, or with no
  id everyone's), `connections.connect {id}`,
  `connections.disconnect {id, detail?}`, `connections.review {id}`,
  `connections.approve {id, manifest_hash}`, `connections.reload` (read `connections.toml`
  again and log what was added, changed or removed)
- `sessions.start {connections?, model?, effort?, task?, sandbox?}` (`sandbox: "disabled"`
  from `cim worker run --no-sandbox` logs a `worker.warning`),
  `sessions.turn {session, model, stop_reason, input_tokens, output_tokens, cache_read_tokens?,
  tool_calls?}`, `sessions.end {session, outcome?, detail?}`: with `model`, a worker model's
  session, whose start, turns and end are logged
- `tools.list`, `tools.call {session, name, arguments?, call_id?}`
- `log.anchor`
- `events.subscribe`: after its result, the connection carries only `events.event`
  notifications, one per broker event, until either side closes it.

**Sessions** a client connection started, and did not end, are ended as `worker_lost` when the
connection drops. **Anchors** are written at every session end, every 10 minutes if the log
grew, and at shutdown.
"""

from __future__ import annotations

import json
import os
import re
import socket
import struct
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, get_args

import anyio
from anyio.abc import SocketAttribute, SocketStream
from anyio.streams.buffered import BufferedByteReceiveStream

from cim.common.config import CimConfig
from cim.common.store import BaselineStore
from cim.connections.broker import Broker, BrokerError, LocalAdapters
from cim.connections.config import ConnectionsError, ConnectionsFile, load_connections
from cim.connections.eventlog import EventLog, EventLogError, default_anchors_path, write_anchor
from cim.connections.events import WorkerEndReason, connection_of
from cim.connections.evidence import default_key_path, load_or_create_key
from cim.connections.registry import ConnectionState
from cim.connections.secrets import SecretSource

SOCKET_ENV = "CIM_BROKER_SOCKET"
MAX_FRAME = 4 * 1024 * 1024
ANCHOR_INTERVAL_S = 600.0
MAX_HISTORY = 500
CIM_SCOPE = re.compile(r"^cim-(mcp|skill|worker)-[^/]*\.scope$")
WORKER_SCOPE_PREFIX = "cim-worker-"
# What a client in a `cim-worker-…` scope may call. The last three only on its own sessions.
WORKER_METHODS = frozenset(
    {"sessions.start", "sessions.turn", "sessions.end", "tools.list", "tools.call"}
)
OWN_SESSION_METHODS = frozenset({"sessions.turn", "sessions.end", "tools.call"})

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
REFUSED = -32000
FORBIDDEN = -32001


class DaemonError(RuntimeError):
    """The daemon cannot start (another one is running, the folder is not private, ...)."""


@dataclass
class _Client:
    """One client connection: its CIM scope, if any, and the sessions it started."""

    scope: str | None = None
    started: set[str] = field(default_factory=set)

    @property
    def worker(self) -> bool:
        return self.scope is not None and self.scope.startswith(WORKER_SCOPE_PREFIX)


class _RequestError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def default_socket_path(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    named = source.get(SOCKET_ENV, "").strip()
    if named:
        return Path(named)
    runtime = source.get("XDG_RUNTIME_DIR", "").strip()
    if not runtime:
        raise DaemonError("XDG_RUNTIME_DIR is not set: no private place for the socket")
    return Path(runtime) / "cim" / "broker.sock"


def peer_credentials(sock: socket.socket) -> tuple[int, int]:
    """The pid and uid of the process on the other end of a Unix socket, from the kernel."""
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    pid, uid, _gid = struct.unpack("3i", raw)
    return int(pid), int(uid)


def peer_uid(sock: socket.socket) -> int:
    return peer_credentials(sock)[1]


def scope_in_cgroup(text: str) -> str | None:
    """The CIM scope named in a `/proc/<pid>/cgroup` text, if the process runs in one.

    The outermost one wins: a process that made a cgroup of its own inside its scope is still
    judged by the scope CIM put it in.
    """
    for line in text.splitlines():
        _hierarchy, _, rest = line.partition(":")
        _controllers, _, path = rest.partition(":")
        for part in path.split("/"):
            if CIM_SCOPE.match(part):
                return part
    return None


def cim_scope_of(pid: int) -> str | None:
    """The CIM scope process `pid` runs in (an MCP server, a skill run, a worker), if any."""
    try:
        return scope_in_cgroup(Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8"))
    except OSError:
        return None  # gone already: it can send nothing


def state_json(state: ConnectionState) -> dict[str, Any]:
    found = asdict(state)
    found["status"] = state.status.value
    return found


class Daemon:
    """Serves one broker to the clients of one socket."""

    def __init__(
        self,
        broker: Broker,
        *,
        store_path: Path,
        anchors_path: Path,
        socket_path: Path,
        stop: anyio.Event,
        reload: Callable[[], ConnectionsFile] | None = None,
    ) -> None:
        self.broker = broker
        self._reload_config = reload
        self.store_path = store_path
        self.anchors_path = anchors_path
        self.socket_path = socket_path
        self.stop = stop
        self._anchored_count = -1
        self._stop_after_reply = False

    # --------------------------------------------------------------------------- anchors

    def anchor(self) -> dict[str, Any] | None:
        """Anchor the store if it grew since the last anchor. A broken chain is not anchored."""
        with BaselineStore(self.store_path) as store:
            count = store.verify_chain().count
        if count == self._anchored_count:
            return None
        try:
            written = write_anchor(self.store_path, self.anchors_path)
        except EventLogError:
            return None  # `cim log verify` will say why
        self._anchored_count = written.count
        return {"count": written.count, "tip": written.tip, "anchors": str(self.anchors_path)}

    async def anchor_every(self, interval_s: float = ANCHOR_INTERVAL_S) -> None:
        while True:
            await anyio.sleep(interval_s)
            await anyio.to_thread.run_sync(self.anchor)

    # ------------------------------------------------------------------------- clients

    async def handle(self, stream: SocketStream) -> None:
        """One client connection: requests, or (after events.subscribe) an event stream."""
        async with stream:
            raw = stream.extra(SocketAttribute.raw_socket)
            pid, uid = peer_credentials(raw)
            if uid != os.getuid():
                await _send(
                    stream, _error(None, FORBIDDEN, "only the daemon's own user may connect")
                )
                return
            client = _Client(scope=cim_scope_of(pid))
            if client.scope is not None and not client.worker:
                message = f"a process CIM runs ({client.scope}) may not use the broker"
                self.broker.client_refused(client.scope, detail=message)
                await _send(stream, _error(None, FORBIDDEN, message))
                return
            reader = BufferedByteReceiveStream(stream)
            try:
                while True:
                    try:
                        line = await reader.receive_until(b"\n", MAX_FRAME)
                    except (anyio.EndOfStream, anyio.IncompleteRead, anyio.BrokenResourceError):
                        return
                    except anyio.DelimiterNotFound:
                        await _send(
                            stream, _error(None, PARSE_ERROR, f"frame over {MAX_FRAME} bytes")
                        )
                        return
                    if not line.strip():
                        continue
                    reply, subscribed = await self._reply(line, client)
                    await _send(stream, reply)
                    if self._stop_after_reply:  # the caller has its answer: now stop
                        self.stop.set()
                        return
                    if subscribed:
                        await self._stream_events(stream)
                        return
            finally:
                for session in sorted(client.started & set(self.broker.sessions)):
                    with anyio.CancelScope(shield=True):
                        await self.broker.end_session(session, reason="worker_lost")
                        await anyio.to_thread.run_sync(self.anchor)

    async def _stream_events(self, stream: SocketStream) -> None:
        events = self.broker.subscribe()
        async with events:
            async for record in events:
                note = {
                    "jsonrpc": "2.0",
                    "method": "events.event",
                    "params": record.model_dump(mode="json"),
                }
                try:
                    await _send(stream, note)
                except (anyio.BrokenResourceError, anyio.ClosedResourceError):
                    return

    async def _reply(self, line: bytes, client: _Client) -> tuple[dict[str, Any], bool]:
        try:
            request = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            return _error(None, PARSE_ERROR, "not JSON"), False
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return _error(None, INVALID_REQUEST, "not a JSON-RPC 2.0 request"), False
        rid = request.get("id")
        method = request.get("method")
        params = request.get("params", {})
        if not isinstance(method, str) or not isinstance(params, dict):
            return _error(rid, INVALID_REQUEST, "method must be text and params an object"), False
        handler = self._methods().get(method)
        if handler is None:
            return _error(rid, METHOD_NOT_FOUND, f"no method {method!r}"), False
        forbidden = self._forbidden(client, method, params)
        if forbidden is not None:
            assert client.scope is not None  # only a client in a CIM scope is ever forbidden
            self.broker.client_refused(client.scope, method=method, detail=forbidden)
            return _error(rid, FORBIDDEN, forbidden), False
        try:
            result = await handler(params, client)
        except _RequestError as exc:
            return _error(rid, exc.code, str(exc)), False
        except (BrokerError, KeyError) as exc:
            return _error(rid, REFUSED, str(exc).strip("'\"")), False
        return {"jsonrpc": "2.0", "id": rid, "result": result}, method == "events.subscribe"

    @staticmethod
    def _forbidden(client: _Client, method: str, params: dict[str, Any]) -> str | None:
        """Why `client` may not call `method`, or None if it may."""
        if not client.worker:
            return None
        if method not in WORKER_METHODS:
            return f"a sandboxed worker ({client.scope}) may not call {method}"
        if method in OWN_SESSION_METHODS and params.get("session") not in client.started:
            return f"a sandboxed worker ({client.scope}) may act only in a session it started"
        return None

    def _methods(self) -> dict[str, Callable[[dict[str, Any], _Client], Any]]:
        return {
            "broker.status": self._status,
            "broker.stop": self._stop,
            "connections.list": self._list,
            "connections.status": self._one,
            "connections.history": self._history,
            "connections.reload": self._reload,
            "connections.connect": self._connect,
            "connections.disconnect": self._disconnect,
            "connections.review": self._review,
            "connections.approve": self._approve,
            "sessions.start": self._session_start,
            "sessions.turn": self._session_turn,
            "sessions.end": self._session_end,
            "tools.list": self._tools,
            "tools.call": self._call,
            "log.anchor": self._anchor,
            "events.subscribe": self._subscribe,
        }

    async def _status(self, _params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for state in self.broker.registry:
            counts[state.status.value] = counts.get(state.status.value, 0) + 1
        return {
            "pid": os.getpid(),
            "socket": str(self.socket_path),
            "store": str(self.store_path),
            "connections": counts,
            "sessions": len(self.broker.sessions),
        }

    async def _stop(self, _params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        self._stop_after_reply = True  # set once the reply is sent, or it is cut off
        return {"stopping": True}

    async def _list(self, _params: dict[str, Any], _client: _Client) -> list[dict[str, Any]]:
        return [state_json(state) for state in self.broker.registry]

    async def _one(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        cid = _text(params, "id")
        if cid not in self.broker.registry:
            raise _RequestError(REFUSED, f"no connection {cid!r}")
        found = state_json(self.broker.state(cid))
        configured = cid in self.broker.config.ids
        found["thresholds"] = self.broker.config.thresholds(cid).model_dump() if configured else {}
        return found

    async def _history(self, params: dict[str, Any], _client: _Client) -> list[dict[str, Any]]:
        cid = _text(params, "id") if "id" in params else None
        if cid is not None and cid not in self.broker.registry:
            raise _RequestError(REFUSED, f"no connection {cid!r}")
        limit = _count(params, "limit", 20)
        if not 1 <= limit <= MAX_HISTORY:
            raise _RequestError(INVALID_PARAMS, f"limit must be 1 to {MAX_HISTORY}")
        records = list(self.broker.log.records())  # the store's connection is this thread's
        if cid is not None:
            records = [r for r in records if connection_of(r.event) == cid]
        return [record.model_dump(mode="json") for record in records[-limit:]]

    async def _reload(self, _params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        if self._reload_config is None:
            raise _RequestError(REFUSED, "this daemon was not started from a connections file")
        try:
            config = await anyio.to_thread.run_sync(self._reload_config)
        except ConnectionsError as exc:
            raise _RequestError(REFUSED, f"connections.toml not reloaded: {exc}") from None
        return await self.broker.reload(config)

    async def _connect(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        return state_json(await self.broker.connect(_text(params, "id")))

    async def _disconnect(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        detail = params.get("detail", "")
        if not isinstance(detail, str):
            raise _RequestError(INVALID_PARAMS, "detail must be text")
        return state_json(await self.broker.disconnect(_text(params, "id"), detail=detail))

    async def _review(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        return asdict(await self.broker.review(_text(params, "id")))

    async def _approve(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        state = await self.broker.approve(_text(params, "id"), _text(params, "manifest_hash"))
        return state_json(state)

    async def _session_start(self, params: dict[str, Any], client: _Client) -> dict[str, Any]:
        wanted = params.get("connections", [])
        if not isinstance(wanted, list) or not all(isinstance(c, str) for c in wanted):
            raise _RequestError(INVALID_PARAMS, "connections must be a list of ids")
        model = _text(params, "model") if "model" in params else None
        effort = _text(params, "effort") if "effort" in params else "default"
        task = params.get("task", "")
        if not isinstance(task, str):
            raise _RequestError(INVALID_PARAMS, "task must be text")
        sandbox = params.get("sandbox")
        if sandbox not in (None, "disabled"):
            raise _RequestError(INVALID_PARAMS, 'sandbox may only be "disabled"')
        session, states = await self.broker.start_session(
            wanted,
            model=model,
            effort=effort,
            task=task,
            scope=client.scope,
            sandbox_disabled=sandbox == "disabled",
        )
        client.started.add(session)
        return {"session": session, "connections": {c: state_json(s) for c, s in states.items()}}

    async def _session_turn(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        turn = self.broker.record_turn(
            _text(params, "session"),
            model=_text(params, "model"),
            stop_reason=_text(params, "stop_reason"),
            input_tokens=_count(params, "input_tokens"),
            output_tokens=_count(params, "output_tokens"),
            cache_read_tokens=_count(params, "cache_read_tokens", 0),
            tool_calls=_count(params, "tool_calls", 0),
        )
        return {"turn": turn}

    async def _session_end(self, params: dict[str, Any], client: _Client) -> dict[str, Any]:
        session = _text(params, "session")
        if session not in self.broker.sessions:
            raise _RequestError(REFUSED, f"no session {session!r}")
        outcome = params.get("outcome")
        if outcome is not None and outcome not in get_args(WorkerEndReason):
            raise _RequestError(INVALID_PARAMS, f"outcome {outcome!r} is not a session end reason")
        detail = params.get("detail", "")
        if not isinstance(detail, str):
            raise _RequestError(INVALID_PARAMS, "detail must be text")
        await self.broker.end_session(session, outcome=outcome, detail=detail)
        client.started.discard(session)
        anchored = await anyio.to_thread.run_sync(self.anchor)
        return {"ended": session, "anchored": anchored}

    async def _tools(self, _params: dict[str, Any], _client: _Client) -> list[dict[str, Any]]:
        return [asdict(tool) for tool in self.broker.tools()]

    async def _call(self, params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        session = _text(params, "session")
        if session not in self.broker.sessions:
            raise _RequestError(REFUSED, f"no session {session!r}; start one with sessions.start")
        arguments = params.get("arguments", {})
        call_id = params.get("call_id")
        if not isinstance(arguments, dict) or not (call_id is None or isinstance(call_id, str)):
            raise _RequestError(INVALID_PARAMS, "arguments must be an object and call_id text")
        result = await self.broker.call(
            _text(params, "name"), arguments, session=session, call_id=call_id
        )
        return asdict(result)

    async def _anchor(self, _params: dict[str, Any], _client: _Client) -> dict[str, Any] | None:
        return await anyio.to_thread.run_sync(self.anchor)

    async def _subscribe(self, _params: dict[str, Any], _client: _Client) -> dict[str, Any]:
        return {"subscribed": True}


async def _send(stream: SocketStream, message: dict[str, Any]) -> None:
    data = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
    await stream.send(data.encode("utf-8"))


def _error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _count(params: dict[str, Any], key: str, default: int | None = None) -> int:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _RequestError(INVALID_PARAMS, f"{key} must be a whole number, 0 or more")
    return value


def _text(params: dict[str, Any], key: str) -> str:
    value = params.get(key)
    if not isinstance(value, str) or not value:
        raise _RequestError(INVALID_PARAMS, f"{key} must be non-empty text")
    return value


# --------------------------------------------------------------------------------- serving


async def prepare_socket(path: Path) -> None:
    """A private folder for the socket; a stale socket removed; a live daemon left alone."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.stat().st_mode & 0o077:
        raise DaemonError(f"{path.parent} must be private (mode 0700)")
    if path.exists() or path.is_symlink():
        try:
            stream = await anyio.connect_unix(path)
        except OSError:
            path.unlink()  # nobody listens: a socket left by a daemon that died
        else:
            await stream.aclose()
            raise DaemonError(f"a broker daemon is already listening on {path}")


async def serve_broker(
    broker: Broker,
    *,
    socket_path: Path,
    store_path: Path,
    anchors_path: Path,
    stop: anyio.Event | None = None,
    ready: anyio.Event | None = None,
    anchor_interval_s: float = ANCHOR_INTERVAL_S,
    reload: Callable[[], ConnectionsFile] | None = None,
) -> None:
    """Serve `broker` on `socket_path` until `stop` is set (or broker.stop is called).

    `reload` reads the connections file again, for `connections.reload`.
    """
    stop = stop or anyio.Event()
    await prepare_socket(socket_path)
    listener = await anyio.create_unix_listener(socket_path, mode=0o600)
    daemon = Daemon(
        broker,
        store_path=store_path,
        anchors_path=anchors_path,
        socket_path=socket_path,
        stop=stop,
        reload=reload,
    )
    try:
        async with listener, anyio.create_task_group() as group:
            group.start_soon(listener.serve, daemon.handle)
            group.start_soon(daemon.anchor_every, anchor_interval_s)
            if ready is not None:
                ready.set()
            await stop.wait()
            group.cancel_scope.cancel()
    finally:
        socket_path.unlink(missing_ok=True)
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(daemon.anchor)


async def serve(
    config: CimConfig,
    *,
    socket_path: Path | None = None,
    anchors_path: Path | None = None,
    key_path: Path | None = None,
    stop: anyio.Event | None = None,
    ready: anyio.Event | None = None,
) -> None:
    """The production daemon: config, store, evidence key, real adapters, signals."""
    stop = stop or anyio.Event()
    path = socket_path or default_socket_path()
    await prepare_socket(path)  # refuse a second daemon before opening anything

    def read_connections() -> ConnectionsFile:
        return load_connections(
            config.connections_path, required=config.connections.file is not None
        )

    connections = read_connections()
    running: list[Broker] = []  # the broker, once it exists: its config follows reloads
    store_path = config.store_path
    store_path.parent.mkdir(parents=True, exist_ok=True)
    key = load_or_create_key(key_path or default_key_path())
    base = config.source.parent if config.source is not None else Path.cwd()
    adapters = LocalAdapters(store=store_path, source=SecretSource.load(dotenv_path=base / ".env"))

    def kind(cid: str) -> Any:
        current = running[0].config if running else connections
        try:
            return "skill" if current.get(cid).type == "skill" else "mcp_server"
        except KeyError:
            return "mcp_server"

    async def on_signal() -> None:
        import signal

        with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as signals:
            async for _signum in signals:
                stop.set()
                return

    with BaselineStore(store_path) as store:
        log = EventLog(store, key=key, artefact_type=kind, secrets=adapters.secrets)
        async with (
            Broker.running(connections, log, adapters) as broker,
            anyio.create_task_group() as group,
        ):
            running.append(broker)
            if threading.current_thread() is threading.main_thread():
                group.start_soon(on_signal)  # signal handlers exist only in the main thread
            await serve_broker(
                broker,
                socket_path=path,
                store_path=store_path,
                anchors_path=anchors_path or default_anchors_path(),
                stop=stop,
                ready=ready,
                reload=read_connections,
            )
            group.cancel_scope.cancel()
