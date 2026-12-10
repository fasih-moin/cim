"""The events the broker records: every lifecycle step, call and worker turn (design §5.2).

Each event is the payload of one `broker` record in the Phase 1 store (envelope v1.2). Times
live in the envelope (`ts`), not in the payloads, so `EventRecord` pairs the two.

- **Connection events** (`connection`, the connection id) sit under the connection's artefact.
- **Worker events** (`session`) sit under the `monitor` artefact named `worker`.
- **Broker events** (`broker.client_refused`: a client the daemon refused, named by its CIM
  scope) have neither, and sit under the same `monitor` artefact.
- **Content block:** the event log (`cim.connections.eventlog`) stores a redacted,
  size-capped copy of each payload. It adds `content`: an HMAC-SHA256 of the full payload as it
  was before redaction, the sizes, and where it redacted. An event built in code has
  `content = None` until it is written.

Sequences are lists, not tuples, so a payload read back from the store's JSON validates under
strict mode. Reason codes are closed sets: a new trigger is a new code, reviewed like any
contract change.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

ID = r"^[a-z][a-z0-9-]{0,23}$"
SHA256 = r"^[0-9a-f]{64}$"
TS = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
MAX_REDACTIONS = 50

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
    "broker_stopped",  # the broker shut down, or restarted and found it half-open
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
IntegrityTrigger = Literal["connect", "pre_call", "timer", "list_changed", "inotify", "manual"]
ViolationRule = Literal[
    "tool_not_allowed",
    "suspicious_definition",
    "suspicious_result",
    "secret_in_result",
    "rate_limit",
    "call_budget",
    "invalid_arguments",
]
ViolationAction = Literal["refused", "disconnected", "quarantined", "withheld", "flagged"]
WorkerEndReason = Literal[
    "completed",
    "max_turns",
    "token_budget_exhausted",
    "refusal",
    "error",
    "interrupted",
    "worker_lost",
]
WorkerWarningCode = Literal[
    "sandbox_disabled",  # `cim worker run --no-sandbox`: the worker ran outside its sandbox
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Content(_Strict):
    """How the stored payload relates to the full one the broker saw."""

    hmac_sha256: str = Field(pattern=SHA256)  # of the full payload, keyed (decision D3)
    full_bytes: int = Field(ge=0)
    stored_bytes: int = Field(ge=0)
    truncated: bool
    redactions: list[str] = Field(default_factory=list, max_length=MAX_REDACTIONS)


class _Base(_Strict):
    content: Content | None = None


class _Event(_Base):
    connection: str = Field(pattern=ID)


class _WorkerEvent(_Base):
    session: str = Field(min_length=1)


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


class Sandbox(_Strict):
    bwrap: bool
    network: bool
    memory_max: str | None = None
    tasks_max: int | None = None
    cpu_quota: str | None = None


class ProcessStarted(_Event):
    event: Literal["connection.process_started"] = "connection.process_started"
    unit: str | None = None
    sandbox: Sandbox | None = None
    env_names: list[str] = Field(default_factory=list)  # names only, never values


class ProcessExited(_Event):
    event: Literal["connection.process_exited"] = "connection.process_exited"
    exit_code: int | None = None
    signal: int | None = None
    stderr_tail: str = ""


class ToolHash(_Strict):
    name: str
    sha256: str = Field(pattern=SHA256)


class Discovered(_Event):
    """What a connection's server or skill folder said it is, when it was read."""

    event: Literal["connection.discovered"] = "connection.discovered"
    era: Literal["modern", "legacy", "skill"]
    protocol_version: str | None = None
    server_name: str = ""
    server_version: str = ""
    instructions: str | None = None
    tool_names: list[str] = Field(default_factory=list)
    tool_hashes: list[ToolHash] = Field(default_factory=list)
    manifest_hash: str = Field(pattern=SHA256)
    findings: list[str] = Field(default_factory=list)
    unexposed: list[str] = Field(default_factory=list)  # tools the model cannot get, and why


class Connected(_Event):
    event: Literal["connection.connected"] = "connection.connected"
    manifest_hash: str = Field(pattern=SHA256)


class Quarantined(_Event):
    event: Literal["connection.quarantined"] = "connection.quarantined"
    reason: QuarantineReason
    manifest_hash: str | None = Field(default=None, pattern=SHA256)  # what was seen, if any
    detail: str = ""
    diff: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)


class Approved(_Event):
    event: Literal["connection.approved"] = "connection.approved"
    manifest_hash: str = Field(pattern=SHA256)
    previous_manifest_hash: str | None = Field(default=None, pattern=SHA256)


class IntegrityChecked(_Event):
    event: Literal["connection.integrity_checked"] = "connection.integrity_checked"
    trigger: IntegrityTrigger
    manifest_hash: str | None = Field(default=None, pattern=SHA256)
    ok: bool


class Disconnected(_Event):
    event: Literal["connection.disconnected"] = "connection.disconnected"
    reason: DisconnectReason
    detail: str = ""
    counters: dict[str, int] = Field(default_factory=dict)
    thresholds: dict[str, int | str | bool] = Field(default_factory=dict)


class CallRequest(_Event):
    event: Literal["call.request"] = "call.request"
    session: str | None = None
    call_id: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    args: dict[str, Any] | None = None  # the stored copy is redacted and capped


class CallResponse(_Event):
    event: Literal["call.response"] = "call.response"
    call_id: str = Field(min_length=1)
    duration_ms: int = Field(ge=0)
    is_error: bool
    result: Any = None  # the stored copy is redacted and capped
    findings: list[str] = Field(default_factory=list)
    withheld: bool = False  # the model did not get the result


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
    detail: str = ""


class PolicyViolation(_Event):
    event: Literal["policy.violation"] = "policy.violation"
    rule: ViolationRule
    action: ViolationAction
    detail: str = ""
    call_id: str | None = None


class WorkerSessionStarted(_WorkerEvent):
    event: Literal["worker.session_started"] = "worker.session_started"
    model: str = Field(min_length=1)
    effort: str = Field(min_length=1)
    task: str = ""  # the stored copy is redacted and capped
    connections: list[str] = Field(default_factory=list)
    # The CIM scope the client runs in, read by the daemon from the kernel (SO_PEERCRED and
    # /proc/<pid>/cgroup): `cim-worker-….scope` for a sandboxed worker, None outside one.
    scope: str | None = None


class WorkerTurn(_WorkerEvent):
    event: Literal["worker.turn"] = "worker.turn"
    turn: int = Field(ge=1)
    model: str = Field(min_length=1)  # the model that answered (a fallback may differ)
    stop_reason: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)


class WorkerWarning(_WorkerEvent):
    event: Literal["worker.warning"] = "worker.warning"
    warning: WorkerWarningCode
    detail: str = ""


class WorkerSessionEnded(_WorkerEvent):
    event: Literal["worker.session_ended"] = "worker.session_ended"
    reason: WorkerEndReason
    turns: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    detail: str = ""


class ClientRefused(_Base):
    """The daemon refused a client in a CIM scope: at connect (`method` None), or one method."""

    event: Literal["broker.client_refused"] = "broker.client_refused"
    scope: str = Field(min_length=1)  # e.g. cim-worker-inv-….scope, cim-mcp-<id>-….scope
    method: str | None = None
    detail: str = ""


ConnectionEvent = (
    ConnectionAdded
    | ConnectionRemoved
    | ConnectRequested
    | ProcessStarted
    | ProcessExited
    | Discovered
    | Connected
    | Quarantined
    | Approved
    | IntegrityChecked
    | Disconnected
    | CallRequest
    | CallResponse
    | CallError
    | CallRefused
    | PolicyViolation
)
WorkerEvent = WorkerSessionStarted | WorkerTurn | WorkerWarning | WorkerSessionEnded
BrokerEvent = Annotated[ConnectionEvent | WorkerEvent | ClientRefused, Field(discriminator="event")]
BROKER_EVENT: TypeAdapter[BrokerEvent] = TypeAdapter(BrokerEvent)


class EventRecord(_Strict):
    """One recorded event: the envelope time and the payload."""

    ts: str = Field(pattern=TS)
    event: BrokerEvent


def parse_event(payload: object) -> BrokerEvent:
    """A stored payload (a dict) as its event model. Raises pydantic's ValidationError."""
    return BROKER_EVENT.validate_python(payload)


def connection_of(event: BrokerEvent) -> str | None:
    """The connection an event belongs to, or None for a worker or broker event."""
    return event.connection if isinstance(event, _Event) else None
