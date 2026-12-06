"""Connection state, derived from the broker's events (design §3.2, §3.3).

The event log is the source of truth. There is no separate state file that could drift from
the evidence or be edited unnoticed. The broker rebuilds the registry at start-up by replaying
its events (`Registry.replay`), then applies each new event as it records it (`Registry.apply`).

`transition()` is the state machine as a pure function. An event the machine does not allow
from the current state raises `TransitionError`. That is a broker bug, never a reason to guess.
Call outcomes after a disconnect (a reply racing the disconnect) are counted in the lifetime
totals and change nothing else. A call refused for invalid arguments counts as an error
(design §4.6), so a worker that keeps sending bad arguments runs into `max_consecutive_errors`.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from enum import StrEnum

from cim.connections.config import ConnectionsFile
from cim.connections.events import (
    ERROR_REASONS,
    Approved,
    CallError,
    CallRefused,
    CallRequest,
    CallResponse,
    Connected,
    ConnectionAdded,
    ConnectionRemoved,
    ConnectRequested,
    Disconnected,
    Discovered,
    EventRecord,
    IntegrityChecked,
    PolicyViolation,
    ProcessExited,
    ProcessStarted,
    Quarantined,
    connection_of,
)


class Status(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    QUARANTINED = "quarantined"
    ERROR = "error"


class TransitionError(ValueError):
    """An event the state machine does not allow from the connection's current state."""


@dataclass(frozen=True)
class ConnectionState:
    """One connection as the owner sees it (design §3.2)."""

    id: str
    type: str
    source: str
    status: Status = Status.DISCONNECTED
    status_reason: str | None = None
    connected_at: str | None = None
    last_activity: str | None = None
    calls: int = 0  # since the last connect
    errors: int = 0
    consecutive_errors: int = 0
    refused: int = 0
    total_calls: int = 0  # over the connection's whole history
    total_errors: int = 0
    pinned_manifest_hash: str | None = None
    approved_at: str | None = None
    session: str | None = None
    configured: bool = True  # listed in connections.toml now
    removed: bool = False


def transition(state: ConnectionState, record: EventRecord) -> ConnectionState:
    """The state after `record`. Pure: the same inputs always give the same state."""
    event, ts = record.event, record.ts
    owner = connection_of(event)
    if owner != state.id:
        raise TransitionError(f"event for {owner!r} applied to {state.id!r}")
    status = state.status
    refused = TransitionError(f"{state.id}: {event.event} is not allowed while {status.value}")

    match event:
        case ProcessStarted() | ProcessExited() | Discovered() | IntegrityChecked():
            return state  # evidence only: what the broker saw, not a change of state
        case PolicyViolation():
            return state  # the refusal, disconnect or quarantine it led to is its own event
        case ConnectionAdded():
            return replace(state, type=event.type, source=event.source, removed=False)
        case ConnectionRemoved():
            if status in (Status.CONNECTING, Status.CONNECTED):
                raise refused
            return replace(state, removed=True)
        case ConnectRequested():
            if status not in (Status.DISCONNECTED, Status.ERROR):
                raise refused
            reason = "manual" if event.by == "manual" else "session_start"
            return replace(
                state, status=Status.CONNECTING, status_reason=reason, session=event.session
            )
        case Connected():
            if status is not Status.CONNECTING:
                raise refused
            if state.pinned_manifest_hash != event.manifest_hash:
                raise TransitionError(
                    f"{state.id}: connected with a manifest that is not the pin "
                    "(a definition that differs from the pin is quarantined, not connected)"
                )
            return replace(
                state,
                status=Status.CONNECTED,
                status_reason=None,
                connected_at=ts,
                last_activity=ts,
                calls=0,
                errors=0,
                consecutive_errors=0,
                refused=0,
            )
        case Quarantined():
            if status not in (Status.CONNECTING, Status.CONNECTED):
                raise refused
            return replace(state, status=Status.QUARANTINED, status_reason=event.reason)
        case Approved():
            if status is not Status.QUARANTINED:
                raise refused
            if event.previous_manifest_hash != state.pinned_manifest_hash:
                raise TransitionError(
                    f"{state.id}: approval names a previous pin that is not the current one"
                )
            return replace(
                state,
                status=Status.CONNECTING,
                status_reason="approved",
                pinned_manifest_hash=event.manifest_hash,
                approved_at=ts,
            )
        case Disconnected():
            if not _may_disconnect(status, event.reason):
                raise refused
            after = Status.ERROR if event.reason in ERROR_REASONS else Status.DISCONNECTED
            return replace(state, status=after, status_reason=event.reason, session=None)
        case CallRequest():
            if status is not Status.CONNECTED:
                raise refused
            return replace(
                state, calls=state.calls + 1, total_calls=state.total_calls + 1, last_activity=ts
            )
        case CallResponse() | CallError():
            failed = isinstance(event, CallError) or event.is_error
            if status is not Status.CONNECTED:  # a reply that raced a disconnect
                return replace(state, total_errors=state.total_errors + int(failed))
            if failed:
                return replace(
                    state,
                    errors=state.errors + 1,
                    consecutive_errors=state.consecutive_errors + 1,
                    total_errors=state.total_errors + 1,
                    last_activity=ts,
                )
            return replace(state, consecutive_errors=0, last_activity=ts)
        case CallRefused():
            if event.reason == "invalid_arguments" and status is Status.CONNECTED:
                return replace(  # the worker's own mistake: refused, and it counts as an error
                    state,
                    refused=state.refused + 1,
                    errors=state.errors + 1,
                    consecutive_errors=state.consecutive_errors + 1,
                    total_errors=state.total_errors + 1,
                    last_activity=ts,
                )
            return replace(state, refused=state.refused + 1, last_activity=ts)
    raise TransitionError(f"unhandled event {event!r}")  # pragma: no cover - exhaustive match


def _may_disconnect(status: Status, reason: str) -> bool:
    """`connect_failed` ends a connect attempt; from quarantine or error only the owner may."""
    if reason == "connect_failed":
        return status is Status.CONNECTING
    if status in (Status.CONNECTING, Status.CONNECTED):
        return True
    return status in (Status.QUARANTINED, Status.ERROR) and reason == "manual"


class Registry:
    """Every connection's state: the configured ones, plus any the events still mention."""

    def __init__(self, configured: ConnectionsFile) -> None:
        self._states: dict[str, ConnectionState] = {
            item.id: ConnectionState(id=item.id, type=item.type, source=item.source)
            for item in configured.connections
        }

    def reconfigure(self, configured: ConnectionsFile) -> None:
        """Follow a new `connections.toml`: a new id gets a state; `configured` follows the file."""
        ids = set(configured.ids)
        for item in configured.connections:
            if item.id not in self._states:
                self._states[item.id] = ConnectionState(
                    id=item.id, type=item.type, source=item.source
                )
        for cid, state in list(self._states.items()):
            self._states[cid] = replace(state, configured=cid in ids)

    @classmethod
    def replay(cls, configured: ConnectionsFile, records: Iterable[EventRecord]) -> Registry:
        """The registry after every event in `records`, in order."""
        registry = cls(configured)
        for record in records:
            registry.apply(record)
        return registry

    def apply(self, record: EventRecord) -> ConnectionState | None:
        """Apply one event and return the connection's new state (None for a worker event)."""
        cid = connection_of(record.event)
        if cid is None:
            return None
        current = self._states.get(cid)
        if current is None:  # history of a connection no longer in connections.toml
            current = ConnectionState(id=cid, type="unknown", source="", configured=False)
        new = transition(current, record)
        self._states[cid] = new
        return new

    def get(self, connection_id: str) -> ConnectionState:
        return self._states[connection_id]

    def __contains__(self, connection_id: object) -> bool:
        return connection_id in self._states

    def __iter__(self) -> Iterator[ConnectionState]:
        """Every known connection that has not been removed, by id."""
        return iter(sorted((s for s in self._states.values() if not s.removed), key=_by_id))

    def with_status(self, status: Status) -> list[ConnectionState]:
        return [state for state in self if state.status is status]


def _by_id(state: ConnectionState) -> str:
    return state.id


class InMemoryEventLog:
    """An ordered list of events. Tests use it; the broker uses the store-backed log (PR-E)."""

    def __init__(self, records: Iterable[EventRecord] = ()) -> None:
        self._records: list[EventRecord] = list(records)

    def append(self, record: EventRecord) -> None:
        self._records.append(record)

    def __iter__(self) -> Iterator[EventRecord]:
        return iter(list(self._records))

    def __len__(self) -> int:
        return len(self._records)
