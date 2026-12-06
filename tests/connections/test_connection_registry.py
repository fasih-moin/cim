"""The connection state machine (design §3.3) and the registry projected from events."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from cim.connections.config import parse_connections
from cim.connections.events import (
    Approved,
    BrokerEvent,
    CallError,
    CallRefused,
    CallRequest,
    CallResponse,
    Connected,
    ConnectionAdded,
    ConnectionRemoved,
    ConnectRequested,
    Disconnected,
    EventRecord,
    Quarantined,
)
from cim.connections.registry import (
    ConnectionState,
    InMemoryEventLog,
    Registry,
    Status,
    TransitionError,
    transition,
)

PIN = "1" * 64
NEW = "2" * 64
CID = "fs"


def _ts(n: int) -> str:
    return f"2026-12-06T10:{n // 60:02d}:{n % 60:02d}Z"


def _rec(event: BrokerEvent, n: int = 0) -> EventRecord:
    return EventRecord(ts=_ts(n), event=event)


def _state(status: Status, pin: str | None = PIN) -> ConnectionState:
    return ConnectionState(
        id=CID, type="mcp-stdio", source="srv", status=status, pinned_manifest_hash=pin
    )


def connect() -> ConnectRequested:
    return ConnectRequested(connection=CID, by="manual")


def connected(manifest: str = PIN) -> Connected:
    return Connected(connection=CID, manifest_hash=manifest)


def quarantined(reason: str = "definition_drift") -> Quarantined:
    return Quarantined(connection=CID, reason=reason)  # type: ignore[arg-type]


def approved(manifest: str = NEW, previous: str | None = PIN) -> Approved:
    return Approved(connection=CID, manifest_hash=manifest, previous_manifest_hash=previous)


def disconnected(reason: str = "manual") -> Disconnected:
    return Disconnected(connection=CID, reason=reason)  # type: ignore[arg-type]


# Every row of the design's transition table (§3.3): from, event, to, status_reason.
ALLOWED: list[tuple[Status, Callable[[], BrokerEvent], Status, str | None]] = [
    (Status.DISCONNECTED, connect, Status.CONNECTING, "manual"),
    (Status.ERROR, connect, Status.CONNECTING, "manual"),
    (Status.CONNECTING, connected, Status.CONNECTED, None),
    (Status.CONNECTING, lambda: quarantined("awaiting_first_approval"), Status.QUARANTINED,
     "awaiting_first_approval"),
    (Status.CONNECTING, quarantined, Status.QUARANTINED, "definition_drift"),
    (Status.CONNECTING, lambda: quarantined("suspicious_definition"), Status.QUARANTINED,
     "suspicious_definition"),
    (Status.CONNECTING, lambda: disconnected("connect_failed"), Status.ERROR, "connect_failed"),
    (Status.CONNECTED, quarantined, Status.QUARANTINED, "definition_drift"),
    (Status.CONNECTED, lambda: quarantined("suspicious_result"), Status.QUARANTINED,
     "suspicious_result"),
    (Status.CONNECTED, lambda: disconnected("idle_timeout"), Status.DISCONNECTED, "idle_timeout"),
    (Status.CONNECTED, lambda: disconnected("rate_limit"), Status.DISCONNECTED, "rate_limit"),
    (Status.CONNECTED, lambda: disconnected("call_budget_exhausted"), Status.DISCONNECTED,
     "call_budget_exhausted"),
    (Status.CONNECTED, lambda: disconnected("tool_not_allowed"), Status.DISCONNECTED,
     "tool_not_allowed"),
    (Status.CONNECTED, lambda: disconnected("worker_session_ended"), Status.DISCONNECTED,
     "worker_session_ended"),
    (Status.CONNECTED, lambda: disconnected("worker_lost"), Status.DISCONNECTED, "worker_lost"),
    (Status.CONNECTED, disconnected, Status.DISCONNECTED, "manual"),
    (Status.CONNECTED, lambda: disconnected("consecutive_errors"), Status.ERROR,
     "consecutive_errors"),
    (Status.CONNECTED, lambda: disconnected("server_crashed"), Status.ERROR, "server_crashed"),
    (Status.CONNECTED, lambda: disconnected("server_unreachable"), Status.ERROR,
     "server_unreachable"),
    (Status.QUARANTINED, approved, Status.CONNECTING, "approved"),
    (Status.QUARANTINED, disconnected, Status.DISCONNECTED, "manual"),
    (Status.ERROR, disconnected, Status.DISCONNECTED, "manual"),
]  # fmt: skip


@pytest.mark.parametrize(("before", "make", "after", "reason"), ALLOWED)
def test_allowed_transitions(
    before: Status, make: Callable[[], BrokerEvent], after: Status, reason: str | None
) -> None:
    new = transition(_state(before), _rec(make(), 5))
    assert new.status is after
    assert new.status_reason == reason


REFUSED: list[tuple[Status, Callable[[], BrokerEvent]]] = [
    (Status.CONNECTING, connect),
    (Status.CONNECTED, connect),
    (Status.QUARANTINED, connect),  # only approval leaves quarantine towards a connection
    (Status.DISCONNECTED, connected),
    (Status.CONNECTED, connected),
    (Status.DISCONNECTED, quarantined),
    (Status.QUARANTINED, quarantined),
    (Status.ERROR, quarantined),
    (Status.DISCONNECTED, approved),
    (Status.CONNECTED, approved),
    (Status.DISCONNECTED, disconnected),
    (Status.QUARANTINED, lambda: disconnected("idle_timeout")),
    (Status.ERROR, lambda: disconnected("server_crashed")),
    (Status.CONNECTED, lambda: disconnected("connect_failed")),
    (Status.DISCONNECTED, lambda: CallRequest(connection=CID, call_id="c", tool="t")),
    (Status.QUARANTINED, lambda: CallRequest(connection=CID, call_id="c", tool="t")),
    (Status.CONNECTED, lambda: ConnectionRemoved(connection=CID)),
    (Status.CONNECTING, lambda: ConnectionRemoved(connection=CID)),
]


@pytest.mark.parametrize(("before", "make"), REFUSED)
def test_refused_transitions(before: Status, make: Callable[[], BrokerEvent]) -> None:
    with pytest.raises(TransitionError, match="not allowed while"):
        transition(_state(before), _rec(make()))


def test_connected_must_match_the_pin() -> None:
    with pytest.raises(TransitionError, match="not the pin"):
        transition(_state(Status.CONNECTING), _rec(connected(NEW)))
    with pytest.raises(TransitionError, match="not the pin"):  # no pin yet: must be approved first
        transition(_state(Status.CONNECTING, pin=None), _rec(connected(PIN)))


def test_approval_must_name_the_current_pin() -> None:
    with pytest.raises(TransitionError, match="previous pin"):
        transition(_state(Status.QUARANTINED), _rec(approved(previous=NEW)))
    first = transition(_state(Status.QUARANTINED, pin=None), _rec(approved(previous=None), 9))
    assert first.pinned_manifest_hash == NEW
    assert first.approved_at == _ts(9)


def test_event_for_another_connection_is_refused() -> None:
    other = Disconnected(connection="other", reason="manual")
    with pytest.raises(TransitionError, match="applied to"):
        transition(_state(Status.CONNECTED), _rec(other))


def test_counters_and_activity() -> None:
    state = transition(_state(Status.CONNECTING), _rec(connected(), 1))
    assert (state.connected_at, state.last_activity) == (_ts(1), _ts(1))
    events: list[BrokerEvent] = [
        CallRequest(connection=CID, call_id="1", tool="read"),
        CallResponse(connection=CID, call_id="1", duration_ms=3, is_error=True),
        CallRequest(connection=CID, call_id="2", tool="read"),
        CallError(connection=CID, call_id="2", timeout=True),
        CallRequest(connection=CID, call_id="3", tool="read"),
        CallResponse(connection=CID, call_id="3", duration_ms=4, is_error=False),
        CallRefused(connection=CID, call_id="4", tool="write", reason="tool_not_allowed"),
    ]
    for n, event in enumerate(events, start=2):
        state = transition(state, _rec(event, n))
    assert (state.calls, state.errors, state.consecutive_errors, state.refused) == (3, 2, 0, 1)
    assert (state.total_calls, state.total_errors) == (3, 2)
    assert state.last_activity == _ts(8)


def test_a_call_refused_for_invalid_arguments_counts_as_an_error() -> None:
    state = transition(_state(Status.CONNECTING), _rec(connected()))
    bad = CallRefused(connection=CID, call_id="1", tool="read", reason="invalid_arguments")
    state = transition(state, _rec(bad))
    assert (state.refused, state.errors, state.consecutive_errors, state.total_errors) == (
        1,
        1,
        1,
        1,
    )
    other = CallRefused(connection=CID, call_id="2", tool="read", reason="rate_limit")
    state = transition(state, _rec(other))
    assert (state.refused, state.errors, state.consecutive_errors) == (2, 1, 1)
    closed = transition(_state(Status.DISCONNECTED), _rec(bad))
    assert (closed.refused, closed.errors, closed.consecutive_errors) == (1, 0, 0)


def test_consecutive_errors_reset_on_success_and_on_reconnect() -> None:
    state = transition(_state(Status.CONNECTING), _rec(connected()))
    for n in range(2):
        state = transition(state, _rec(CallRequest(connection=CID, call_id=f"{n}", tool="t")))
        state = transition(state, _rec(CallError(connection=CID, call_id=f"{n}")))
    assert state.consecutive_errors == 2
    state = transition(state, _rec(disconnected("consecutive_errors")))
    state = transition(state, _rec(connect()))
    state = transition(state, _rec(connected()))
    assert (state.calls, state.errors, state.consecutive_errors) == (0, 0, 0)
    assert state.total_errors == 2


def test_a_reply_racing_a_disconnect_only_counts_in_totals() -> None:
    state = transition(_state(Status.CONNECTED), _rec(disconnected("idle_timeout"), 1))
    late = CallResponse(connection=CID, call_id="9", duration_ms=1, is_error=True)
    after = transition(state, _rec(late, 2))
    assert after.status is Status.DISCONNECTED
    assert after.total_errors == 1
    assert after.last_activity == state.last_activity


def test_session_is_kept_while_attached_and_cleared_on_disconnect() -> None:
    by_session = ConnectRequested(connection=CID, by="session", session="w-1")
    state = transition(_state(Status.DISCONNECTED), _rec(by_session))
    assert (state.status_reason, state.session) == ("session_start", "w-1")
    state = transition(transition(state, _rec(connected())), _rec(disconnected("worker_lost")))
    assert state.session is None


CONFIG = parse_connections(
    {
        "connection": [
            {"id": "fs", "type": "mcp-stdio", "command": ["srv"]},
            {"id": "wc", "type": "skill", "path": "/skills/wc"},
        ]
    }
)


def _history() -> list[EventRecord]:
    events: list[BrokerEvent] = [
        connect(),
        quarantined("awaiting_first_approval"),
        approved(manifest=PIN, previous=None),
        connected(),
        CallRequest(connection=CID, call_id="1", tool="read"),
        CallResponse(connection=CID, call_id="1", duration_ms=5, is_error=False),
        quarantined("definition_drift"),
        approved(manifest=NEW, previous=PIN),
        connected(NEW),
        disconnected("idle_timeout"),
        ConnectionAdded(connection="old", type="mcp-http", source="https://x/mcp"),
        ConnectionRemoved(connection="old"),
    ]
    return [_rec(event, n) for n, event in enumerate(events)]


def test_replay_equals_applying_one_by_one() -> None:
    log = InMemoryEventLog(_history())
    replayed = Registry.replay(CONFIG, log)
    stepwise = Registry(CONFIG)
    for record in _history():
        stepwise.apply(record)
    assert list(replayed) == list(stepwise)
    assert len(log) == 12
    fs = replayed.get("fs")
    assert fs.status is Status.DISCONNECTED
    assert fs.status_reason == "idle_timeout"
    assert fs.pinned_manifest_hash == NEW
    assert fs.total_calls == 1


def test_registry_lists_configured_and_history_only_connections() -> None:
    registry = Registry(CONFIG)
    assert [state.id for state in registry] == ["fs", "wc"]
    wc = registry.get("wc")
    assert (wc.type, wc.source, wc.status) == ("skill", "/skills/wc", Status.DISCONNECTED)
    registry.apply(_rec(ConnectionAdded(connection="gone", type="skill", source="/s/gone")))
    gone = registry.get("gone")
    assert (gone.configured, gone.type) == (False, "skill")
    assert "gone" in registry
    registry.apply(_rec(ConnectionRemoved(connection="gone")))
    assert [state.id for state in registry] == ["fs", "wc"]


def test_with_status_and_a_failed_apply_leaves_state_unchanged() -> None:
    registry = Registry(CONFIG)
    registry.apply(_rec(connect()))
    assert [s.id for s in registry.with_status(Status.CONNECTING)] == ["fs"]
    before = registry.get("fs")
    with pytest.raises(TransitionError):
        registry.apply(_rec(connected()))  # no pin: the broker must quarantine first
    assert registry.get("fs") == before


def test_in_memory_log_appends_in_order_and_iterates_a_snapshot() -> None:
    log = InMemoryEventLog()
    first, second = _rec(connect(), 1), _rec(disconnected(), 2)
    log.append(first)
    snapshot = iter(log)
    log.append(second)
    assert list(snapshot) == [first]
    assert list(log) == [first, second]


def test_evidence_events_change_nothing_and_worker_events_are_skipped() -> None:
    from cim.connections.events import (
        Discovered,
        IntegrityChecked,
        PolicyViolation,
        ProcessExited,
        ProcessStarted,
        WorkerTurn,
    )

    connected_state = _state(Status.CONNECTED)
    for event in [
        ProcessStarted(connection=CID, unit="cim-mcp-fs-inv"),
        ProcessExited(connection=CID, exit_code=0),
        Discovered(connection=CID, era="modern", manifest_hash=PIN),
        IntegrityChecked(connection=CID, trigger="timer", manifest_hash=PIN, ok=True),
        PolicyViolation(connection=CID, rule="tool_not_allowed", action="refused"),
    ]:
        assert transition(connected_state, _rec(event)) == connected_state
    worker = WorkerTurn(
        session="w", turn=1, model="m", stop_reason="end_turn", input_tokens=1, output_tokens=1
    )
    registry = Registry(CONFIG)
    assert registry.apply(_rec(worker)) is None
    with pytest.raises(TransitionError, match="applied to"):
        transition(connected_state, _rec(worker))
