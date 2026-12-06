"""Broker event payloads: parsing by `event`, closed reason sets, strictness."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from cim.connections.events import (
    ERROR_REASONS,
    CallResponse,
    Disconnected,
    EventRecord,
    Quarantined,
    parse_event,
)

H = "a" * 64


def test_parse_picks_the_model_by_event_name() -> None:
    event = parse_event(
        {"event": "connection.quarantined", "connection": "fs", "reason": "definition_drift"}
    )
    assert isinstance(event, Quarantined)
    assert event.reason == "definition_drift"
    response = parse_event(
        {
            "event": "call.response",
            "connection": "fs",
            "call_id": "c1",
            "duration_ms": 12,
            "is_error": False,
        }
    )
    assert isinstance(response, CallResponse)


@pytest.mark.parametrize(
    "payload",
    [
        {"event": "connection.unknown", "connection": "fs"},
        {"event": "connection.disconnected", "connection": "fs", "reason": "felt_like_it"},
        {"event": "connection.quarantined", "connection": "fs", "reason": "manual"},
        {"event": "connection.connected", "connection": "fs", "manifest_hash": "not-a-hash"},
        {"event": "connection.connected", "connection": "FS", "manifest_hash": H},
        {"event": "connection.removed", "connection": "fs", "extra": 1},
        {
            "event": "call.response",
            "connection": "fs",
            "call_id": "c",
            "duration_ms": -1,
            "is_error": False,
        },
        {
            "event": "call.response",
            "connection": "fs",
            "call_id": "c",
            "duration_ms": 1.5,
            "is_error": False,
        },
    ],
)
def test_invalid_payloads_are_refused(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_event(payload)


def test_error_reasons_are_disconnect_reasons() -> None:
    for reason in ERROR_REASONS:
        Disconnected(connection="fs", reason=reason)  # type: ignore[arg-type]


def test_event_record_needs_a_zulu_second_timestamp() -> None:
    event = Disconnected(connection="fs", reason="manual")
    EventRecord(ts="2026-12-06T10:00:00Z", event=event)
    with pytest.raises(ValidationError):
        EventRecord(ts="2026-12-06 10:00:00", event=event)


def test_worker_events_have_no_connection_and_content_is_bounded() -> None:
    from cim.connections.events import Content, WorkerSessionEnded, connection_of

    ended = parse_event(
        {
            "event": "worker.session_ended",
            "session": "w1",
            "reason": "completed",
            "turns": 3,
            "input_tokens": 10,
            "output_tokens": 5,
        }
    )
    assert isinstance(ended, WorkerSessionEnded)
    assert connection_of(ended) is None
    assert connection_of(Disconnected(connection="fs", reason="manual")) == "fs"
    with pytest.raises(ValidationError):
        Content(hmac_sha256=H, full_bytes=1, stored_bytes=1, truncated=False, redactions=["x"] * 51)
