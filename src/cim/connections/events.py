"""The connection lifecycle and call events the broker records (design §5.2).

These are what the registry projects state from. Each is the payload of one `broker` event.
Writing them to the hash-chained store, with the content hash and redaction block, is the
event log's job (PR-E), which builds on these models. Times live in the envelope (`ts`), not in
the payloads, so `EventRecord` pairs the two.

Reason codes are closed sets. A new trigger is a new code, reviewed like any contract change.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

ID = r"^[a-z][a-z0-9-]{0,23}$"
SHA256 = r"^[0-9a-f]{64}$"
TS = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"

QuarantineReason = Literal[
    "awaiting_first_approval",  # first connect: nothing is exposed until the owner approves
    "definition_drift",  # the definition no longer matches the pin
    "suspicious_definition",  # content rules matched a definition
    "suspicious_result",  # content rules matched a tool result (policy "quarantine")
]
DisconnectReason = Literal[
    "manual",
    "idle_timeout",
    "consecutive_errors",
    "server_crashed",
    "server_unreachable",
    "connect_failed",
    "rate_limit",
    "call_budget_exhausted",
    "tool_not_allowed",
    "worker_session_ended",
    "worker_lost",
]
# A disconnect for one of these leaves the connection in `error`, not `disconnected` (§3.3).
ERROR_REASONS: frozenset[str] = frozenset(
    {"consecutive_errors", "server_crashed", "server_unreachable", "connect_failed"}
)
RefusalReason = Literal[
    "not_connected",
    "tool_not_allowed",
    "invalid_arguments",
    "definition_drift",
    "rate_limit",
    "call_budget_exhausted",
    "skill_not_loaded",
]


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    connection: str = Field(pattern=ID)


class ConnectionAdded(_Event):
    event: Literal["connection.added"] = "connection.added"
    type: Literal["mcp-stdio", "mcp-http", "skill"]
    source: str = Field(min_length=1)


class ConnectionRemoved(_Event):
    event: Literal["connection.removed"] = "connection.removed"


class ConnectRequested(_Event):
    event: Literal["connection.connect_requested"] = "connection.connect_requested"
    by: Literal["manual", "session"]
    session: str | None = None


class Connected(_Event):
    event: Literal["connection.connected"] = "connection.connected"
    manifest_hash: str = Field(pattern=SHA256)


class Quarantined(_Event):
    event: Literal["connection.quarantined"] = "connection.quarantined"
    reason: QuarantineReason
    manifest_hash: str | None = Field(default=None, pattern=SHA256)  # what was seen, if any
    detail: str = ""


class Approved(_Event):
    event: Literal["connection.approved"] = "connection.approved"
    manifest_hash: str = Field(pattern=SHA256)
    previous_manifest_hash: str | None = Field(default=None, pattern=SHA256)


class Disconnected(_Event):
    event: Literal["connection.disconnected"] = "connection.disconnected"
    reason: DisconnectReason
    detail: str = ""


class CallRequest(_Event):
    event: Literal["call.request"] = "call.request"
    session: str | None = None
    call_id: str = Field(min_length=1)
    tool: str = Field(min_length=1)


class CallResponse(_Event):
    event: Literal["call.response"] = "call.response"
    call_id: str = Field(min_length=1)
    duration_ms: int = Field(ge=0)
    is_error: bool


class CallError(_Event):
    event: Literal["call.error"] = "call.error"
    call_id: str = Field(min_length=1)
    timeout: bool = False
    code: int | None = None
    message: str = ""


class CallRefused(_Event):
    event: Literal["call.refused"] = "call.refused"
    call_id: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    reason: RefusalReason


BrokerEvent = Annotated[
    ConnectionAdded
    | ConnectionRemoved
    | ConnectRequested
    | Connected
    | Quarantined
    | Approved
    | Disconnected
    | CallRequest
    | CallResponse
    | CallError
    | CallRefused,
    Field(discriminator="event"),
]
BROKER_EVENT: TypeAdapter[BrokerEvent] = TypeAdapter(BrokerEvent)


class EventRecord(BaseModel):
    """One recorded event: the envelope time and the payload."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    ts: str = Field(pattern=TS)
    event: BrokerEvent


def parse_event(payload: object) -> BrokerEvent:
    """A stored payload (a dict) as its event model. Raises pydantic's ValidationError."""
    return BROKER_EVENT.validate_python(payload)
