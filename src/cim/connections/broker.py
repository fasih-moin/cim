"""The broker core: the only path from a worker model to MCP servers and skills (design §4).

In-process here; `cim.connections.daemon` serves it on a Unix socket.
Everything it does is a broker event in the hash-chained log (`cim.connections.eventlog`). Each
step is checked against the state machine *before* it is logged, so the log and the registry
never disagree (`_record`).

**Lifecycle.** `connect` launches the server (or reads the skill folder), reads its
definition, logs what it saw (`connection.discovered`), then decides:
- the definition matches the pin: connected;
- no pin yet: quarantined, awaiting first approval;
- definition differs from the pin: quarantined for drift, with a diff;
- either of the last two with content-rule findings: quarantined as a suspicious definition.

A quarantined connection exposes nothing and its server is stopped. `review` reads the
definition now and shows it with hidden characters spelled out. `approve` pins the hash the
owner reviewed and connects again: a definition that changed in between is quarantined for
drift. A definition that matches its pin connects even if it has findings, because the owner
saw them and approved that exact definition.

**Exposure.** Tools are named `mcp__<id>__<tool>` and `skill__<id>__<action>` (Claude tool
names allow only `[a-zA-Z0-9_-]{1,128}`). Characters outside that set become `_`. A name that
is then too long, two names that then collide, or a tool whose input schema is not an object
is not exposed; `connection.discovered` lists them with the reason. A connection's `tools`
allow-list hides the rest.

**Calls** (`call`), in order (design §4.6):
1. resolve the name;
2. the connection must be connected, and the tool exposed (else refused, and disconnected);
3. the rate and the session's call budget (else refused, and disconnected);
4. validate the arguments against the pinned input schema (refused, and counted as an error);
5. re-check the pin (`recheck = "every_call"`); a drift quarantines and refuses;
6. log the request;
7. call;
8. scan the result: credentials are redacted from what the model gets, and other findings
   withhold the result (and quarantine, by policy);
9. log the response;
10. return the text, tagged `<tool-output ... trust="untrusted">`.

A failure inside the broker refuses the call: it fails closed.

**Auto-disconnect** (design §6). The call path enforces the tool allow-list, the rate, the
budget, `max_consecutive_errors` and a server lost mid-call. A watchdog task looks at every
open connection each `WATCH_INTERVAL_S` on the broker's monotonic clock (`watch`): a server
whose transport ended (`server_crashed` for stdio; `server_unreachable` for HTTP, whose
transport ends at its first failed request), the idle timeout, a `list_changed` announcement,
and the timed re-check. A definition that can no longer be read is quarantined like a drift:
the pin cannot be shown to hold. Every disconnect records the counters and thresholds in
force, then `connection.process_exited` once the server is gone.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Protocol

import anyio
from anyio.abc import TaskGroup
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from jsonschema import SchemaError
from jsonschema.validators import validator_for

from cim.common.scope import new_invocation_id
from cim.connections.config import (
    ConnectionsFile,
    McpHttpConnection,
    McpStdioConnection,
    SkillConnection,
    Thresholds,
)
from cim.connections.eventlog import EventLog, now_ts
from cim.connections.events import (
    Approved,
    BrokerEvent,
    CallError,
    CallRefused,
    CallRequest,
    CallResponse,
    ClientRefused,
    Connected,
    ConnectionAdded,
    ConnectionRemoved,
    ConnectRequested,
    Disconnected,
    DisconnectReason,
    Discovered,
    EventRecord,
    IntegrityChecked,
    IntegrityTrigger,
    PolicyViolation,
    ProcessExited,
    ProcessStarted,
    Quarantined,
    RefusalReason,
    Sandbox,
    ToolHash,
    WorkerEndReason,
    WorkerSessionEnded,
    WorkerSessionStarted,
    WorkerTurn,
    WorkerWarning,
)
from cim.connections.manifest import ManifestError, identity, manifest, manifest_hash, tool_hashes
from cim.connections.mcp_client import (
    AdapterError,
    Definition,
    McpAdapter,
    http_adapter,
    stdio_adapter,
)
from cim.connections.redact import Redactor
from cim.connections.registry import ConnectionState, Registry, Status, transition
from cim.connections.rules import scan_text, scan_tools, scan_value, visualize
from cim.connections.sandbox import LaunchPlan, SandboxError, find_bwrap, plan_launch
from cim.connections.secrets import SecretError, SecretSource, resolve
from cim.connections.skills import (
    ActionOutcome,
    SkillAdapter,
    SkillDefinition,
    SkillError,
    read_skill,
)
from cim.connections.watchdog import WATCH_INTERVAL_S, Clock, Meter

TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")
UNSAFE = re.compile(r"[^a-zA-Z0-9_-]")
CONNECT_TIMEOUT_S = 30.0

Connection = McpStdioConnection | McpHttpConnection | SkillConnection


class BrokerError(RuntimeError):
    """The broker refused an owner request (connect, approve, ...). The message says why."""


@dataclass(frozen=True)
class ExposedTool:
    """One tool the model can call."""

    name: str  # model-facing
    connection: str
    target: str  # the MCP tool's own name, or the skill action
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class CallResult:
    """What the worker hands the model for one tool call.

    `notice` is CIM's own word about the call, such as a disconnect it caused. The worker sends
    it as a system message, never inside the tool result (design §8).
    """

    call_id: str
    text: str
    is_error: bool
    refused: RefusalReason | None = None
    withheld: bool = False
    notice: str = ""


@dataclass(frozen=True)
class Review:
    """What the owner reviews before `approve`."""

    connection: str
    manifest_hash: str
    pinned_hash: str | None
    findings: list[str]
    diff: list[str]
    text: str  # the definition, hidden characters spelled out


@dataclass(frozen=True)
class Opened:
    """An adapter the broker has not entered yet, and what it launches (stdio only)."""

    adapter: McpAdapter
    plan: LaunchPlan | None = None


class Adapters(Protocol):
    """Where the broker gets its adapters. Tests pass fakes; `LocalAdapters` is the real one."""

    def mcp(
        self, connection: McpStdioConnection | McpHttpConnection, thresholds: Thresholds
    ) -> Opened: ...

    def skill(self, connection: SkillConnection, thresholds: Thresholds) -> SkillAdapter: ...

    def secrets(self) -> Iterable[str]: ...


@dataclass
class LocalAdapters:
    """Real adapters: secrets resolved here only, stdio servers sandboxed (design §4.2)."""

    store: Path  # skills record their runs here (Phase 1 exec)
    source: SecretSource = field(default_factory=SecretSource.load)
    host_env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    runtime_dir: Path | None = None  # fresh HOMEs go here; default $XDG_RUNTIME_DIR/cim
    bwrap: str | None = field(default_factory=find_bwrap)
    _resolved: set[str] = field(default_factory=set, init=False, repr=False)

    def _resolve(self, value: str) -> str:
        resolved = resolve(value, self.source)
        self._resolved.update(resolved.secrets)
        return resolved.text

    def mcp(
        self, connection: McpStdioConnection | McpHttpConnection, thresholds: Thresholds
    ) -> Opened:
        if isinstance(connection, McpHttpConnection):
            headers = {name: self._resolve(value) for name, value in connection.headers.items()}
            adapter = http_adapter(
                self._resolve(connection.url),
                headers,
                connect_timeout_s=CONNECT_TIMEOUT_S,
                read_timeout_s=float(thresholds.call_timeout_s) + 5,
            )
            return Opened(adapter)
        env = {name: self._resolve(value) for name, value in connection.env.items()}
        base = (
            self.runtime_dir
            or Path(self.host_env.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "cim"
        )
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        home = Path(tempfile.mkdtemp(prefix=f"home-{connection.id}-", dir=base))
        try:
            plan = plan_launch(
                connection,
                declared_env=env,
                home=home,
                invocation_id=new_invocation_id(),
                bwrap=self.bwrap,
                host_env=self.host_env,
            )
        except SandboxError:
            home.rmdir()
            raise
        return Opened(stdio_adapter(plan, connect_timeout_s=CONNECT_TIMEOUT_S), plan)

    def skill(self, connection: SkillConnection, thresholds: Thresholds) -> SkillAdapter:
        return SkillAdapter(
            connection.path, db=self.store, max_result_bytes=thresholds.max_result_bytes
        )

    def secrets(self) -> Iterable[str]:
        return tuple(self._resolved)


@dataclass
class _Live:
    """One open connection."""

    adapter: McpAdapter | SkillAdapter
    plan: LaunchPlan | None
    exposed: dict[str, ExposedTool]
    holder: _Holder | None = None
    meter: Meter = field(default_factory=lambda: Meter.start(0.0))  # reset when connected

    @property
    def gone(self) -> bool:
        """The MCP server's transport ended: it exited, or the HTTP endpoint went away."""
        if not isinstance(self.adapter, McpAdapter):
            return False
        return not self.adapter.alive or (self.holder is not None and self.holder.done.is_set())


@dataclass
class _Session:
    """One worker session: what it opened, and, for a model's session, its running totals."""

    opened: set[str] = field(default_factory=set)
    worker: bool = False  # started by a worker model: its start, turns and end are logged
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class _Holder:
    """The task that holds one MCP adapter open: anyio scopes close in the task that opened them."""

    ready: anyio.Event = field(default_factory=anyio.Event)
    stop: anyio.Event = field(default_factory=anyio.Event)
    done: anyio.Event = field(default_factory=anyio.Event)
    error: Exception | None = None


class Broker:
    """Use `Broker.open(...)`; call `close()` when done (or `async with`)."""

    def __init__(
        self,
        config: ConnectionsFile,
        log: EventLog,
        adapters: Adapters,
        group: TaskGroup,
        *,
        clock: Clock = time.monotonic,
    ) -> None:
        self._group = group
        self._clock = clock
        self.config = config
        self.log = log
        self.adapters = adapters
        self.registry = Registry(config)
        self._live: dict[str, _Live] = {}
        self._seen: dict[tuple[str, str], list[ToolHash]] = {}  # (id, manifest) -> tool hashes
        self._lock = anyio.Lock()
        self._subscribers: list[MemoryObjectSendStream[EventRecord]] = []
        self._sessions: dict[str, _Session] = {}
        self._budgets: dict[tuple[str, str], int] = {}  # (session, connection) -> calls admitted
        self._announced: dict[str, tuple[str, str]] = {}  # id -> (type, source) last logged

    @classmethod
    @asynccontextmanager
    async def running(
        cls,
        config: ConnectionsFile,
        log: EventLog,
        adapters: Adapters,
        *,
        clock: Clock = time.monotonic,
        watch_interval_s: float | None = WATCH_INTERVAL_S,
    ) -> AsyncIterator[Broker]:
        """A broker for the length of the `async with`; everything it opened is closed after.

        The watchdog runs every `watch_interval_s` on `clock`. Tests that drive time themselves
        pass None and call `watch()`.
        """
        async with anyio.create_task_group() as group:
            broker = cls(config, log, adapters, group, clock=clock)
            broker._replay()
            watchdog = anyio.CancelScope()
            if watch_interval_s is not None:
                group.start_soon(broker._watch_forever, watchdog, watch_interval_s)
            try:
                yield broker
            finally:
                watchdog.cancel()
                with anyio.CancelScope(shield=True):
                    await broker.close()
                group.cancel_scope.cancel()  # any holder left (only after a fault) ends here

    async def _watch_forever(self, scope: anyio.CancelScope, interval_s: float) -> None:
        """A fault here ends the broker, which closes every connection: it fails closed."""
        with scope:
            while True:
                await anyio.sleep(interval_s)
                await self.watch()

    def _replay(self) -> None:
        """Replay the log. A connection the log left open has nothing running now: record that."""
        for record in self.log.records():
            self.registry.apply(record)
            event = record.event
            if isinstance(event, Discovered):
                self._seen[(event.connection, event.manifest_hash)] = list(event.tool_hashes)
            elif isinstance(event, ConnectionAdded):
                self._announced[event.connection] = (event.type, event.source)
            elif isinstance(event, ConnectionRemoved):
                self._announced.pop(event.connection, None)
        for state in list(self.registry):
            if state.status in (Status.CONNECTING, Status.CONNECTED):
                self._record(
                    Disconnected(
                        connection=state.id,
                        reason="broker_stopped",
                        detail="the broker restarted; nothing of this connection was running",
                    )
                )
        self._sync()

    def _sync(self) -> dict[str, list[str]]:
        """Log what `connections.toml` added, changed or removed since the log last saw it.

        A hand edit made while the broker was down is logged when it starts; `reload` logs
        one made while it runs.
        """
        changes: dict[str, list[str]] = {"added": [], "changed": [], "removed": []}
        for item in self.config.connections:
            seen = self._announced.get(item.id)
            if seen != (item.type, item.source):
                self._record(
                    ConnectionAdded(connection=item.id, type=item.type, source=item.source)
                )
                changes["changed" if seen else "added"].append(item.id)
                self._announced[item.id] = (item.type, item.source)
        for cid in sorted(set(self._announced) - set(self.config.ids)):
            self._record(ConnectionRemoved(connection=cid))
            del self._announced[cid]
            changes["removed"].append(cid)
        return changes

    async def reload(self, config: ConnectionsFile) -> dict[str, list[str]]:
        """Follow a new `connections.toml`. An open connection whose entry was removed or
        changed is disconnected first (`manual`), so nothing runs from an entry that is gone."""
        async with self._lock:
            for cid in sorted(self._live):
                if cid not in config.ids:
                    await self._drop(cid, "manual", "removed from connections.toml")
                elif config.get(cid) != self.config.get(cid):
                    await self._drop(cid, "manual", "its entry in connections.toml changed")
            self.config = config
            self.registry.reconfigure(config)
            return self._sync()

    async def _enter(self, adapter: McpAdapter, *, watch: bool = True) -> _Holder:
        """Open `adapter` in its own task; raise what opening it raised.

        With `watch`, ask the server to announce tool-list changes while it is open.
        """
        holder = _Holder()

        async def hold() -> None:
            try:
                async with adapter, adapter.watching() if watch else nullcontext():
                    holder.ready.set()
                    await holder.stop.wait()
            except Exception as exc:  # reported to the caller of _enter
                holder.error = exc
            finally:
                holder.ready.set()
                holder.done.set()

        self._group.start_soon(hold)
        await holder.ready.wait()
        if holder.error is not None:
            raise holder.error
        return holder

    @staticmethod
    async def _exit(holder: _Holder) -> None:
        holder.stop.set()
        with anyio.CancelScope(shield=True):  # a close always completes, even when cancelled
            await holder.done.wait()

    async def close(self) -> None:
        """Disconnect everything still open, and end the event streams."""
        for subscriber in self._subscribers:
            subscriber.close()
        self._subscribers.clear()
        for cid in list(self._live):
            await self.disconnect(cid, reason="broker_stopped", detail="the broker is stopping")

    # ----------------------------------------------------------------------- bookkeeping

    def _record(self, event: BrokerEvent) -> EventRecord:
        """Check the event against the state machine, then log it, then apply it."""
        ts = now_ts()
        cid = getattr(event, "connection", None)
        if cid is not None and cid in self.registry:
            transition(self.registry.get(cid), EventRecord(ts=ts, event=event))  # raises first
        written = self.log.append(event, ts=ts)
        self.registry.apply(written.record)
        for subscriber in list(self._subscribers):
            try:
                subscriber.send_nowait(written.record)
            except (anyio.WouldBlock, anyio.BrokenResourceError, anyio.ClosedResourceError):
                self._subscribers.remove(subscriber)  # too slow, or gone: never block the broker
                subscriber.close()
        return written.record

    def subscribe(self, buffer: int = 1000) -> MemoryObjectReceiveStream[EventRecord]:
        """Every event recorded from now on, until the receiver closes or falls `buffer` behind."""
        send, receive = anyio.create_memory_object_stream[EventRecord](buffer)
        self._subscribers.append(send)
        return receive

    # -------------------------------------------------------------------------- sessions

    async def start_session(
        self,
        connections: Iterable[str] = (),
        *,
        model: str | None = None,
        effort: str = "default",
        task: str = "",
        scope: str | None = None,
        sandbox_disabled: bool = False,
    ) -> tuple[str, dict[str, ConnectionState]]:
        """A new session; connects each of `connections` that is not open yet.

        With `model`, it is a worker model's session: `worker.session_started` is logged (the
        task text redacted like any event, `scope` the CIM scope the client runs in), then
        each turn (`record_turn`) and its end. `sandbox_disabled` (the worker says it runs
        outside its sandbox) adds a `worker.warning`.
        """
        wanted = list(connections)
        session = f"sess-{uuid.uuid4().hex[:12]}"
        info = _Session(worker=model is not None)
        self._sessions[session] = info
        if model is not None:
            self._record(
                WorkerSessionStarted(
                    session=session,
                    model=model,
                    effort=effort,
                    task=task,
                    connections=wanted,
                    scope=scope,
                )
            )
            if sandbox_disabled:
                self._record(
                    WorkerWarning(
                        session=session,
                        warning="sandbox_disabled",
                        detail="cim worker run --no-sandbox: the worker runs outside a "
                        "sandbox, with the user's files and the network",
                    )
                )
        states: dict[str, ConnectionState] = {}
        for cid in wanted:
            state = self.registry.get(cid) if cid in self.registry else None
            if state is None or state.status in (Status.DISCONNECTED, Status.ERROR):
                states[cid] = await self.connect(cid, by="session", session=session)
                info.opened.add(cid)
            else:
                states[cid] = state
        return session, states

    def client_refused(self, scope: str, *, method: str | None = None, detail: str = "") -> None:
        """Log that the daemon refused a client in a CIM scope (`method` None: at connect)."""
        self._record(ClientRefused(scope=scope, method=method, detail=detail))

    def record_turn(
        self,
        session: str,
        *,
        model: str,
        stop_reason: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        tool_calls: int = 0,
    ) -> int:
        """Log one model turn of a worker session; returns the turn's number."""
        info = self._sessions.get(session)
        if info is None or not info.worker:
            raise BrokerError(f"no worker session {session!r}")
        info.turns += 1
        info.input_tokens += input_tokens
        info.output_tokens += output_tokens
        self._record(
            WorkerTurn(
                session=session,
                turn=info.turns,
                model=model,
                stop_reason=stop_reason,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_tokens=cache_read_tokens,
                tool_calls=tool_calls,
            )
        )
        return info.turns

    async def end_session(
        self,
        session: str,
        *,
        reason: Literal["worker_session_ended", "worker_lost"] = "worker_session_ended",
        outcome: WorkerEndReason | None = None,
        detail: str = "",
    ) -> None:
        """End `session`: log how a worker's ended, forget its skill loads and call budgets,
        and disconnect what it opened (unless the connection persists after sessions)."""
        info = self._sessions.pop(session, None) or _Session()
        if info.worker:
            ended: WorkerEndReason = outcome or (
                "worker_lost" if reason == "worker_lost" else "completed"
            )
            self._record(
                WorkerSessionEnded(
                    session=session,
                    reason=ended,
                    turns=info.turns,
                    input_tokens=info.input_tokens,
                    output_tokens=info.output_tokens,
                    detail=detail,
                )
            )
        for key in [key for key in self._budgets if key[0] == session]:
            del self._budgets[key]
        for live in self._live.values():
            if isinstance(live.adapter, SkillAdapter):
                live.adapter.forget(session)
        for cid in sorted(info.opened):
            if cid in self._live and not self.config.thresholds(cid).persist_after_session:
                await self.disconnect(cid, reason=reason, detail=f"session {session} ended")

    @property
    def sessions(self) -> list[str]:
        return sorted(self._sessions)

    def _connection(self, cid: str) -> Connection:
        try:
            return self.config.get(cid)
        except KeyError:
            raise BrokerError(f"no connection {cid!r} in connections.toml") from None

    def state(self, cid: str) -> ConnectionState:
        return self.registry.get(cid)

    # ------------------------------------------------------------------------- lifecycle

    async def connect(
        self, cid: str, *, by: Literal["manual", "session"] = "manual", session: str | None = None
    ) -> ConnectionState:
        """Open `cid`. Returns its state: connected, quarantined or error."""
        self._connection(cid)
        async with self._lock:
            state = self.registry.get(cid)
            if state.status not in (Status.DISCONNECTED, Status.ERROR):
                raise BrokerError(f"{cid} is {state.status.value}; it cannot be connected now")
            self._record(ConnectRequested(connection=cid, by=by, session=session))
            return await self._open(cid)

    async def approve(self, cid: str, manifest_hash: str) -> ConnectionState:
        """Pin `manifest_hash` (the one the owner reviewed) and connect again."""
        self._connection(cid)
        async with self._lock:
            state = self.registry.get(cid)
            if state.status is not Status.QUARANTINED:
                raise BrokerError(
                    f"{cid} is {state.status.value}; only a quarantined connection is approved"
                )
            if re.fullmatch(r"[0-9a-f]{64}", manifest_hash) is None:
                raise BrokerError("approve needs the full manifest hash that `review` showed")
            self._record(
                Approved(
                    connection=cid,
                    manifest_hash=manifest_hash,
                    previous_manifest_hash=state.pinned_manifest_hash,
                )
            )
            return await self._open(cid)

    async def disconnect(
        self, cid: str, *, reason: DisconnectReason = "manual", detail: str = ""
    ) -> ConnectionState:
        """Close `cid` (if open) and record why."""
        self._connection(cid)
        async with self._lock:
            return await self._drop(cid, reason, detail)

    async def _drop(
        self, cid: str, reason: DisconnectReason, detail: str, live: _Live | None = None
    ) -> ConnectionState:
        """Record why `cid` is disconnected, with the counters and thresholds, then stop it.

        `connection.process_exited` follows once the server is gone. The lock is held.
        """
        if live is None:
            live = self._live.pop(cid, None)
        self._record(
            Disconnected(
                connection=cid,
                reason=reason,
                detail=detail,
                counters=self._counters(cid, live),
                thresholds=dict(self.config.thresholds(cid).model_dump()),
            )
        )
        if live is not None:
            await self._close(cid, live)
        return self.registry.get(cid)

    async def _lost(self, cid: str, detail: str) -> ConnectionState:
        """The server went away: `error`, as `server_unreachable` (HTTP) or `server_crashed`."""
        http = isinstance(self._connection(cid), McpHttpConnection)
        return await self._drop(cid, "server_unreachable" if http else "server_crashed", detail)

    def _counters(self, cid: str, live: _Live | None) -> dict[str, int]:
        state = self.registry.get(cid)
        counters = {
            "calls": state.calls,
            "errors": state.errors,
            "consecutive_errors": state.consecutive_errors,
            "refused": state.refused,
        }
        if live is not None and state.status is Status.CONNECTED:
            counters |= live.meter.counters(self._clock())
        return counters

    async def review(self, cid: str) -> Review:
        """Read `cid`'s definition now, for the owner to review. Logs what it read."""
        connection = self._connection(cid)
        async with self._lock:
            if isinstance(connection, SkillConnection):
                skill = read_skill(connection.path)
                digest, hashes, findings = self._skill_facts(cid, skill)
                self._discovered(
                    cid, connection, digest, hashes, findings, [], definition=None, skill=skill
                )
                text = _skill_text(skill)
            else:
                opened = self.adapters.mcp(connection, self.config.thresholds(cid))
                try:
                    holder = await self._enter(opened.adapter, watch=False)
                except AdapterError as exc:
                    raise BrokerError(f"review: cannot read {cid}: {exc}") from None
                live = _Live(opened.adapter, opened.plan, {}, holder)
                try:
                    if opened.plan is not None:
                        self._record(_started(cid, opened.plan, connection))
                    definition = await opened.adapter.definition()
                finally:
                    await self._close(cid, live)
                digest, hashes, findings, _manifest = self._mcp_facts(cid, connection, definition)
                _exposed, unexposed = _mcp_tools(cid, connection, definition)
                self._discovered(
                    cid, connection, digest, hashes, findings, unexposed, definition=definition
                )
                text = _mcp_text(definition)
            pinned = self.registry.get(cid).pinned_manifest_hash
            diff = self._diff(cid, pinned, digest, hashes)
            return Review(cid, digest, pinned, [str(f) for f in findings], diff, text)

    async def _open(self, cid: str) -> ConnectionState:
        """The connection is `connecting`: launch, discover, decide."""
        connection = self._connection(cid)
        thresholds = self.config.thresholds(cid)
        live: _Live | None = None
        try:
            if isinstance(connection, SkillConnection):
                adapter = self.adapters.skill(connection, thresholds)
                skill = adapter.definition()
                digest, hashes, findings = self._skill_facts(cid, skill)
                exposed, unexposed = _skill_tools(cid, skill)
                live = _Live(adapter, None, exposed)
                self._discovered(
                    cid,
                    connection,
                    digest,
                    hashes,
                    findings,
                    unexposed,
                    definition=None,
                    skill=skill,
                )
            else:
                opened = self.adapters.mcp(connection, thresholds)
                holder = await self._enter(opened.adapter)
                live = _Live(opened.adapter, opened.plan, {}, holder)
                if opened.plan is not None:
                    self._record(_started(cid, opened.plan, connection))
                definition = await opened.adapter.definition()
                digest, hashes, findings, _manifest = self._mcp_facts(cid, connection, definition)
                live.exposed, unexposed = _mcp_tools(cid, connection, definition)
                self._discovered(
                    cid, connection, digest, hashes, findings, unexposed, definition=definition
                )
        except (AdapterError, SandboxError, SecretError, SkillError, ManifestError, OSError) as exc:
            return await self._drop(cid, "connect_failed", str(exc), live)
        assert live is not None
        pinned = self.registry.get(cid).pinned_manifest_hash
        if digest == pinned:
            live.meter = Meter.start(self._clock())
            self._live[cid] = live
            self._record(Connected(connection=cid, manifest_hash=digest))
            return self.registry.get(cid)
        await self._close(cid, live)
        if findings:
            reason, detail = "suspicious_definition", f"{len(findings)} content-rule findings"
        elif pinned is None:
            reason, detail = "awaiting_first_approval", "review it, then approve its manifest hash"
        else:
            reason, detail = "definition_drift", "the definition differs from the pin"
        self._record(
            Quarantined(
                connection=cid,
                reason=reason,  # type: ignore[arg-type]
                manifest_hash=digest,
                detail=detail,
                diff=self._diff(cid, pinned, digest, hashes),
                findings=[str(f) for f in findings][:50],
            )
        )
        return self.registry.get(cid)

    async def _close(self, cid: str, live: _Live) -> None:
        if live.holder is not None:
            await self._exit(live.holder)
        if isinstance(live.adapter, McpAdapter):
            if live.plan is not None:
                self._record(ProcessExited(connection=cid, stderr_tail=live.adapter.stderr_tail()))

    def _mcp_facts(
        self, cid: str, connection: McpStdioConnection | McpHttpConnection, definition: Definition
    ) -> tuple[str, list[ToolHash], list[Any], list[Any]]:
        document = manifest(identity(connection), definition.instructions, definition.tools)
        digest = manifest_hash(document)
        hashes = [ToolHash(name=name, sha256=sha) for name, sha in tool_hashes(definition.tools)]
        findings = scan_tools(
            definition.instructions,
            definition.tools,
            secrets=self.adapters.secrets(),
            other_tools=self._other_tools(cid),
        )
        return digest, hashes, findings, document

    def _skill_facts(
        self, cid: str, skill: SkillDefinition
    ) -> tuple[str, list[ToolHash], list[Any]]:
        digest = skill.manifest_hash()
        hashes = [ToolHash(name=f.path, sha256=f.sha256) for f in skill.files]
        findings = scan_text(
            skill.body,
            "$.body",
            secrets=self.adapters.secrets(),
            other_tools=self._other_tools(cid),
        )
        findings += scan_value(
            skill.frontmatter,
            "$.frontmatter",
            secrets=self.adapters.secrets(),
            other_tools=self._other_tools(cid),
        )
        return digest, hashes, findings

    def _discovered(
        self,
        cid: str,
        connection: Connection,
        digest: str,
        hashes: list[ToolHash],
        findings: list[Any],
        unexposed: list[str],
        *,
        definition: Definition | None,
        skill: SkillDefinition | None = None,
    ) -> None:
        self._seen[(cid, digest)] = hashes
        if definition is not None:
            event = Discovered(
                connection=cid,
                era=definition.era,
                protocol_version=definition.protocol_version,
                server_name=definition.server_name,
                server_version=definition.server_version,
                instructions=definition.instructions,
                tool_names=[str(t.get("name", "")) for t in definition.tools],
                tool_hashes=hashes,
                manifest_hash=digest,
                findings=[str(f) for f in findings][:200],
                unexposed=unexposed,
            )
        else:
            skill = skill or read_skill(connection.path)  # type: ignore[union-attr]
            event = Discovered(
                connection=cid,
                era="skill",
                server_name=skill.name,
                tool_names=[a["action"] for a in skill.actions()],
                tool_hashes=hashes,
                manifest_hash=digest,
                findings=[str(f) for f in findings][:200]
                + [f"spec: {item}" for item in skill.findings],
                unexposed=unexposed,
            )
        self._record(event)

    def _diff(self, cid: str, pinned: str | None, digest: str, hashes: list[ToolHash]) -> list[str]:
        if pinned is None or pinned == digest:
            return []
        before = {h.name: h.sha256 for h in self._seen.get((cid, pinned), [])}
        if not before:
            return ["the pinned definition was not seen by this log; compare by hash only"]
        after = {h.name: h.sha256 for h in hashes}
        lines = [f"added: {n}" for n in sorted(after.keys() - before.keys())]
        lines += [f"removed: {n}" for n in sorted(before.keys() - after.keys())]
        lines += [
            f"changed: {n}" for n in sorted(before.keys() & after.keys()) if before[n] != after[n]
        ]
        return lines or ["server instructions or identity changed (every tool is the same)"]

    def _other_tools(self, cid: str) -> set[str]:
        names: set[str] = set()
        for other, live in self._live.items():
            if other == cid:
                continue
            for tool in live.exposed.values():
                names.add(tool.name)
                if len(tool.target) >= 6 and re.search(r"[_-]", tool.target):
                    names.add(tool.target)
        return names

    # -------------------------------------------------------------------------- watchdog

    async def watch(self) -> None:
        """One watchdog pass over every open connection (design §6); the loop calls it."""
        for cid in sorted(self._live):
            async with self._lock:
                live = self._live.get(cid)
                if live is None or self.registry.get(cid).status is not Status.CONNECTED:
                    continue  # closed, or changed state, while waiting for the lock
                now = self._clock()
                limits = self.config.thresholds(cid)
                if live.gone:
                    await self._lost(cid, "the server's transport ended while it was connected")
                elif live.meter.idle(now, limits):
                    await self._drop(cid, "idle_timeout", f"no call for {limits.idle_timeout_s} s")
                elif isinstance(live.adapter, McpAdapter) and live.adapter.take_list_changed():
                    await self._verify(cid, live, "list_changed")
                elif live.meter.recheck_due(now, limits):
                    await self._verify(cid, live, "timer")

    # ----------------------------------------------------------------------------- tools

    def tools(self) -> list[ExposedTool]:
        """Every tool the model may call now: those of connected connections."""
        found: list[ExposedTool] = []
        for cid in sorted(self._live):
            if self.registry.get(cid).status is Status.CONNECTED:
                found += sorted(self._live[cid].exposed.values(), key=lambda t: t.name)
        return found

    async def call(
        self,
        name: str,
        arguments: Mapping[str, Any] | None,
        *,
        session: str,
        call_id: str | None = None,
    ) -> CallResult:
        """One tool call from the worker, through every check (see the module docstring)."""
        call_id = call_id or f"call-{uuid.uuid4().hex[:12]}"
        args = dict(arguments or {})
        cid = _owner(name)
        if cid is None or cid not in self.registry:
            return CallResult(
                call_id, _tag("broker", name, f"No tool named {name!r}."), True, "tool_not_allowed"
            )
        async with self._lock:
            try:
                result = await self._call(cid, name, args, session, call_id)
                state = self.registry.get(cid)
                limit = self.config.thresholds(cid).max_consecutive_errors
                if state.status is Status.CONNECTED and state.consecutive_errors >= limit:
                    detail = f"{state.consecutive_errors} failed calls in a row"
                    await self._drop(cid, "consecutive_errors", detail)
                    return _noted(result, cid, "consecutive_errors")
                return result
            except Exception as exc:  # fail closed: a broker fault refuses the call
                self._record(
                    CallError(
                        connection=cid,
                        call_id=call_id,
                        message=f"broker fault: {type(exc).__name__}: {exc}",
                    )
                )
                return CallResult(
                    call_id,
                    _tag(cid, name, "The call failed inside CIM and was not completed."),
                    True,
                )

    async def _call(
        self, cid: str, name: str, args: dict[str, Any], session: str, call_id: str
    ) -> CallResult:
        state = self.registry.get(cid)
        live = self._live.get(cid)
        target = name.split("__", 2)[2] if name.count("__") >= 2 else name
        if state.status is not Status.CONNECTED or live is None:
            return self._refuse(
                cid, call_id, target, "not_connected", f"{cid} is {state.status.value}"
            )
        tool = live.exposed.get(name)
        if tool is None:
            self._record(
                PolicyViolation(
                    connection=cid,
                    rule="tool_not_allowed",
                    action="disconnected",
                    detail=name,
                    call_id=call_id,
                )
            )
            detail = f"{name} is not exposed"
            refused = self._refuse(cid, call_id, target, "tool_not_allowed", detail)
            await self._drop(cid, "tool_not_allowed", f"the worker called {name}, not exposed")
            return _noted(refused, cid, "tool_not_allowed")
        thresholds = self.config.thresholds(cid)
        budget = (session, cid)
        limit = live.meter.admit(self._clock(), self._budgets.get(budget, 0), thresholds)
        if limit is not None:
            if limit == "rate_limit":
                detail = f"more than {thresholds.calls_per_minute} calls in 60 s"
            else:
                detail = f"session {session} used its {thresholds.max_calls_per_session} calls"
            self._record(
                PolicyViolation(
                    connection=cid,
                    rule="rate_limit" if limit == "rate_limit" else "call_budget",
                    action="disconnected",
                    detail=detail,
                    call_id=call_id,
                )
            )
            refused = self._refuse(cid, call_id, tool.target, limit, detail)
            await self._drop(cid, limit, detail)
            return _noted(refused, cid, limit)
        self._budgets[budget] = self._budgets.get(budget, 0) + 1
        problem = _invalid(tool.input_schema, args)
        if problem:
            return self._refuse(cid, call_id, tool.target, "invalid_arguments", problem)
        if thresholds.recheck == "every_call" and not await self._verify(cid, live, "pre_call"):
            after = self.registry.get(cid)
            if after.status is Status.QUARANTINED:
                return self._refuse(
                    cid,
                    call_id,
                    tool.target,
                    "definition_drift",
                    "the definition changed or cannot be read; the connection is quarantined",
                )
            refused = self._refuse(
                cid, call_id, tool.target, "not_connected", f"{cid} is {after.status.value}"
            )
            return _noted(refused, cid, after.status_reason or after.status.value)
        self._record(
            CallRequest(
                connection=cid, session=session, call_id=call_id, tool=tool.target, args=args
            )
        )
        if isinstance(live.adapter, SkillAdapter):
            return await self._skill_call(
                cid, live.adapter, tool, args, session, call_id, thresholds
            )
        outcome = await live.adapter.call(
            tool.target, args, timeout_s=float(thresholds.call_timeout_s)
        )
        if outcome.failure is not None:
            self._record(
                CallError(
                    connection=cid,
                    call_id=call_id,
                    timeout=outcome.failure == "timeout",
                    code=outcome.code,
                    message=f"{outcome.failure}: {outcome.message}",
                )
            )
            failed = CallResult(
                call_id, _tag(cid, tool.target, f"The call failed: {outcome.failure}."), True
            )
            if live.gone:
                after = await self._lost(
                    cid, f"the server went away during a call to {tool.target}"
                )
                return _noted(failed, cid, after.status_reason or "server_crashed")
            return failed
        return await self._answer(
            cid,
            tool,
            call_id,
            _render(outcome.result or {}),
            outcome.result,
            outcome.is_error,
            outcome.duration_ms,
            thresholds,
        )

    async def _skill_call(
        self,
        cid: str,
        adapter: SkillAdapter,
        tool: ExposedTool,
        args: dict[str, Any],
        session: str,
        call_id: str,
        thresholds: Thresholds,
    ) -> CallResult:
        outcome: ActionOutcome
        if tool.target == "load":
            outcome = adapter.load(session)
        elif tool.target == "read":
            outcome = adapter.read(session, str(args.get("path", "")))
        else:
            outcome = await adapter.run(
                session,
                str(args.get("script", "")),
                list(args.get("args", [])),
                timeout_s=float(thresholds.call_timeout_s),
            )
        if outcome.failure in ("skill_not_loaded", "invalid_arguments"):
            reason: RefusalReason = outcome.failure  # type: ignore[assignment]
            self._record(
                CallRefused(
                    connection=cid,
                    call_id=call_id,
                    tool=tool.target,
                    reason=reason,
                    detail=outcome.text,
                )
            )
            return CallResult(call_id, _tag(cid, tool.target, outcome.text), True, reason)
        if outcome.failure in ("timeout", "not_traced", "refused_by_exec"):
            self._record(
                CallError(
                    connection=cid,
                    call_id=call_id,
                    timeout=outcome.failure == "timeout",
                    code=outcome.exit_status,
                    message=outcome.failure or "",
                )
            )
            return CallResult(
                call_id, _tag(cid, tool.target, f"The call failed: {outcome.failure}."), True
            )
        raw = {"text": outcome.text, "exit_status": outcome.exit_status}
        return await self._answer(
            cid, tool, call_id, outcome.text, raw, outcome.is_error, outcome.duration_ms, thresholds
        )

    async def _answer(
        self,
        cid: str,
        tool: ExposedTool,
        call_id: str,
        text: str,
        raw: Any,
        is_error: bool,
        duration_ms: int,
        thresholds: Thresholds,
    ) -> CallResult:
        secrets = tuple(self.adapters.secrets())
        findings = scan_text(text, "$.result", secrets=secrets, other_tools=self._other_tools(cid))
        leaked = [f for f in findings if f.rule.startswith("secret.")]
        suspicious = [f for f in findings if not f.rule.startswith("secret.")]
        if leaked:
            text = Redactor.for_secrets(secrets).text(text, "$")
            self._record(
                PolicyViolation(
                    connection=cid,
                    rule="secret_in_result",
                    action="flagged",
                    detail="; ".join(sorted({f.rule for f in leaked})),
                    call_id=call_id,
                )
            )
        withheld = bool(suspicious)
        self._record(
            CallResponse(
                connection=cid,
                call_id=call_id,
                duration_ms=duration_ms,
                is_error=is_error,
                result=raw,
                findings=[str(f) for f in findings][:50],
                withheld=withheld,
            )
        )
        if not withheld:
            return CallResult(
                call_id, _tag(cid, tool.target, _cap(text, thresholds.max_result_bytes)), is_error
            )
        rules = ", ".join(sorted({f.rule for f in suspicious}))
        quarantine = thresholds.on_suspicious_result == "quarantine"
        self._record(
            PolicyViolation(
                connection=cid,
                rule="suspicious_result",
                action="quarantined" if quarantine else "withheld",
                detail=rules,
                call_id=call_id,
            )
        )
        if quarantine:
            live = self._live.pop(cid)
            await self._close(cid, live)
            self._record(
                Quarantined(
                    connection=cid,
                    reason="suspicious_result",
                    detail=rules,
                    findings=[str(f) for f in suspicious][:50],
                )
            )
        note = f"CIM withheld this result: it matched content rules ({rules})."
        return CallResult(call_id, _tag(cid, tool.target, note), True, withheld=True)

    async def _verify(self, cid: str, live: _Live, trigger: IntegrityTrigger) -> bool:
        """Re-check the pin now. False when `cid` is no longer connected afterwards.

        A definition that cannot be read is quarantined like a drift (the pin cannot be shown
        to hold), unless the server is gone, which is `_lost`.
        """
        live.meter.last_recheck = self._clock()
        try:
            return await self._recheck(cid, live, trigger)
        except (AdapterError, SkillError, ManifestError, OSError) as exc:
            if live.gone:
                await self._lost(cid, f"the server went away during a {trigger} re-check")
                return False
            self._record(IntegrityChecked(connection=cid, trigger=trigger, ok=False))
            self._live.pop(cid, None)
            await self._close(cid, live)
            self._record(
                Quarantined(
                    connection=cid,
                    reason="definition_drift",
                    detail=f"the definition could not be read ({trigger} re-check): {exc}",
                )
            )
            return False

    async def _recheck(self, cid: str, live: _Live, trigger: IntegrityTrigger) -> bool:
        """Compare the definition now with the pin; quarantine on drift."""
        connection = self._connection(cid)
        pinned = self.registry.get(cid).pinned_manifest_hash
        if isinstance(live.adapter, SkillAdapter):
            skill = live.adapter.definition()
            digest, hashes, _findings = self._skill_facts(cid, skill)
        else:
            assert not isinstance(connection, SkillConnection)
            definition = await live.adapter.definition()
            digest, hashes, _findings, _manifest = self._mcp_facts(cid, connection, definition)
        ok = digest == pinned
        self._record(IntegrityChecked(connection=cid, trigger=trigger, manifest_hash=digest, ok=ok))
        if ok:
            return True
        self._seen[(cid, digest)] = hashes
        self._live.pop(cid, None)
        await self._close(cid, live)
        self._record(
            Quarantined(
                connection=cid,
                reason="definition_drift",
                manifest_hash=digest,
                detail=f"the definition changed while connected ({trigger} re-check)",
                diff=self._diff(cid, pinned, digest, hashes),
            )
        )
        return False

    def _refuse(
        self, cid: str, call_id: str, tool: str, reason: RefusalReason, detail: str
    ) -> CallResult:
        self._record(
            CallRefused(connection=cid, call_id=call_id, tool=tool, reason=reason, detail=detail)
        )
        return CallResult(
            call_id, _tag(cid, tool, f"Refused by CIM ({reason}): {detail}."), True, reason
        )


# --------------------------------------------------------------------------------- helpers


def _noted(result: CallResult, cid: str, reason: str) -> CallResult:
    """`result`, with CIM's notice that `cid` is now closed."""
    notice = f"CIM disconnected {cid} ({reason}): its tools are no longer available."
    return replace(result, notice=notice)


def _owner(name: str) -> str | None:
    """The connection id in `mcp__<id>__...` or `skill__<id>__...`, if the name has one."""
    parts = name.split("__", 2)
    if (
        len(parts) == 3
        and parts[0] in ("mcp", "skill")
        and re.fullmatch(r"[a-z][a-z0-9-]{0,23}", parts[1])
    ):
        return parts[1]
    return None


def _mcp_tools(
    cid: str, connection: McpStdioConnection | McpHttpConnection, definition: Definition
) -> tuple[dict[str, ExposedTool], list[str]]:
    allowed = set(connection.tools) if connection.tools is not None else None
    candidates: dict[str, list[dict[str, Any]]] = {}
    unexposed: list[str] = []
    for tool in definition.tools:
        raw = tool.get("name")
        if not isinstance(raw, str) or not raw:
            unexposed.append("(a tool without a name)")
            continue
        if allowed is not None and raw not in allowed:
            continue
        candidates.setdefault(f"mcp__{cid}__{UNSAFE.sub('_', raw)}", []).append(tool)
    exposed: dict[str, ExposedTool] = {}
    for name, tools in sorted(candidates.items()):
        raws = sorted(str(t["name"]) for t in tools)
        if len(tools) > 1:
            unexposed += [
                f"{r}: collides with {', '.join(x for x in raws if x != r)} as {name}" for r in raws
            ]
            continue
        tool = tools[0]
        if TOOL_NAME.fullmatch(name) is None:
            unexposed.append(f"{tool['name']}: name longer than 128 characters as {name}")
            continue
        schema = tool.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type", "object") != "object":
            unexposed.append(f"{tool['name']}: input schema is not an object")
            continue
        description = tool.get("description") or tool.get("title") or ""
        exposed[name] = ExposedTool(name, cid, str(tool["name"]), str(description), schema)
    return exposed, unexposed


def _skill_tools(cid: str, skill: SkillDefinition) -> tuple[dict[str, ExposedTool], list[str]]:
    exposed = {
        f"skill__{cid}__{action['action']}": ExposedTool(
            f"skill__{cid}__{action['action']}",
            cid,
            action["action"],
            action["description"],
            action["inputSchema"],
        )
        for action in skill.actions()
    }
    return exposed, []


def _started(
    cid: str, plan: LaunchPlan, connection: McpStdioConnection | McpHttpConnection
) -> ProcessStarted:
    limits = connection.limits if isinstance(connection, McpStdioConnection) else None
    return ProcessStarted(
        connection=cid,
        unit=plan.unit,
        sandbox=Sandbox(
            bwrap=plan.bwrap,
            network=plan.network,
            memory_max=limits.memory_max if limits else None,
            tasks_max=limits.tasks_max if limits else None,
            cpu_quota=limits.cpu_quota if limits else None,
        ),
        env_names=list(plan.server_env_names),
    )


def _invalid(schema: dict[str, Any], args: dict[str, Any]) -> str | None:
    try:
        validator = validator_for(schema)(schema)
        error = next(iter(sorted(validator.iter_errors(args), key=lambda e: list(e.path))), None)
    except SchemaError as exc:
        return f"the tool's input schema is invalid: {exc.message}"
    if error is None:
        return None
    where = "/".join(str(part) for part in error.path) or "arguments"
    return f"{where}: {error.message}"


def _render(result: dict[str, Any]) -> str:
    """An MCP tool result as text for the model."""
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text":
            parts.append(str(item.get("text", "")))
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} ({item.get('mimeType', 'unknown type')}) not shown]")
        elif kind == "resource_link":
            parts.append(f"[resource link: {item.get('uri', '')}]")
        elif kind == "resource":
            resource = item.get("resource") or {}
            parts.append(str(resource.get("text") or f"[resource: {resource.get('uri', '')}]"))
    if not parts and "structuredContent" in result:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts)


def _cap(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    kept = data[:limit].decode("utf-8", "ignore")
    return f"{kept}\n[cut by CIM at {limit} bytes]"


def _tag(cid: str, tool: str, text: str) -> str:
    """Untrusted output, fenced so it cannot close its own fence."""
    safe = text.replace("<tool-output", "&lt;tool-output").replace(
        "</tool-output", "&lt;/tool-output"
    )
    return (
        f'<tool-output connection="{cid}" tool="{tool}" trust="untrusted">\n{safe}\n</tool-output>'
    )


def _mcp_text(definition: Definition) -> str:
    era = f"{definition.era}, {definition.protocol_version}"
    lines = [f"server: {definition.server_name} {definition.server_version} ({era})"]
    if definition.instructions:
        lines.append(f"instructions: {visualize(definition.instructions)}")
    for tool in definition.tools:
        name = visualize(str(tool.get("name")))
        lines.append(f"- tool {name}: {visualize(str(tool.get('description', '')))}")
        lines.append(
            f"  input: {visualize(json.dumps(tool.get('inputSchema', {}), ensure_ascii=False))}"
        )
        extra = sorted(k for k in tool if k not in ("name", "description", "inputSchema"))
        if extra:
            lines.append(f"  other fields: {', '.join(extra)}")
    return "\n".join(lines)


def _skill_text(skill: SkillDefinition) -> str:
    lines = [f"skill: {skill.name}: {visualize(skill.description)}"]
    if skill.allowed_tools:
        lines.append(f"allowed-tools: {' '.join(skill.allowed_tools)}")
    lines += [f"finding: {item}" for item in skill.findings]
    lines += [f"- {f.path} {f.mode} {f.size} bytes {f.sha256[:16]}" for f in skill.files]
    lines.append("instructions:")
    lines.append(visualize(skill.body))
    return "\n".join(lines)


__all__ = [
    "Adapters",
    "Broker",
    "BrokerError",
    "CallResult",
    "ExposedTool",
    "LocalAdapters",
    "Opened",
    "Review",
]
