"""The broker's hash-chained event log, its anchors, and `cim log verify` (design §5.2, §5.3).

**Writing** (`EventLog.append`), for one broker event:
1. The full payload, with decimals as text, is committed by an HMAC under the evidence key.
2. A redacted, size-capped copy is made (`cim.connections.redact`):
   - free-form trees (`args`, `result`) are redacted by key, pattern and value;
   - every other text field by pattern and value, with long text cut;
   - if the copy is still over the cap (32 KiB), free-form fields are replaced by a marker,
     then lists are shortened.
3. The copy, with its `content` block, is validated twice: as a broker event, and through the
   envelope with its artefact. It is then appended as one `broker` record on the Phase 1 hash
   chain. The record hash covers the stored payload, so it covers the HMAC too.

A connection's events sit under its `mcp_server` or `skill` artefact, worker events under the
`monitor` artefact `worker`, all with origin `broker`.

**Anchors.** A hash chain alone cannot show that its tail was cut off or that the whole store
was rebuilt. `write_anchor` appends the store's verified `(count, tip)` to an anchors file
*outside* the store (default `~/.local/state/cim/anchors.jsonl`). `verify_log` then checks
that every anchor is still a prefix of the store. Anchors kept only on the same machine stop
an editor of the store, not an attacker who can also rewrite the anchors file. Copy them off
the machine for that.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from cim.common.schema.canonical import canonical_json
from cim.common.schema.envelope import WORKER_COMPONENT, Artefact, Event
from cim.common.store import BaselineStore, ChainStatus
from cim.connections.events import BrokerEvent, EventRecord, connection_of, parse_event
from cim.connections.evidence import content_hmac
from cim.connections.redact import Redactor
from cim.mcp.inventory import hashable

ORIGIN = "broker"
KIND: Literal["broker"] = "broker"
MAX_STORED_BYTES = 32 * 1024
FREE_FORM = ("args", "result")  # trees whose keys come from servers and the model
CUT_FIRST = ("args", "result", "instructions", "stderr_tail", "task")
ANCHORS_FILE = "anchors.jsonl"

ArtefactType = Literal["mcp_server", "skill"]


class EventLogError(RuntimeError):
    """An event could not be recorded, or the log cannot be anchored. Nothing was written."""


def now_ts() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Written:
    record_id: int
    record: EventRecord  # the stored (redacted) version


class EventLog:
    """Appends broker events to a store and reads them back."""

    def __init__(
        self,
        store: BaselineStore,
        *,
        key: bytes,
        artefact_type: Callable[[str], ArtefactType],
        secrets: Callable[[], Iterable[str]] = tuple,
        origin: str = ORIGIN,
        max_stored_bytes: int = MAX_STORED_BYTES,
        clock: Callable[[], str] = now_ts,
    ) -> None:
        self._store = store
        self._key = key
        self._artefact_type = artefact_type
        self._secrets = secrets
        self._origin = origin
        self._max = max_stored_bytes
        self._clock = clock

    def append(self, event: BrokerEvent, *, ts: str | None = None) -> Written:
        when = ts or self._clock()
        full = hashable(event.model_dump(mode="json", exclude={"content"}))
        mac = content_hmac(self._key, full)
        redactor = Redactor.for_secrets(self._secrets())
        stored = {
            name: (
                redactor.tree(value, f"$.{name}")
                if name in FREE_FORM
                else _texts(redactor, value, f"$.{name}")
            )
            for name, value in full.items()
        }
        stored, cut = _fit(stored, self._max)
        stored["content"] = {
            "hmac_sha256": mac,
            "full_bytes": len(canonical_json(full).encode("utf-8")),
            "stored_bytes": 0,
            "truncated": redactor.truncated or cut,
            "redactions": _capped(redactor.redactions),
        }
        stored["content"]["stored_bytes"] = len(canonical_json(stored).encode("utf-8"))
        try:
            kept = parse_event(stored)
        except ValidationError as exc:
            raise EventLogError(
                f"redacted event no longer valid: {exc.errors()[0]['msg']}"
            ) from None
        artefact = self._artefact(event)
        try:
            Event(ts=when, artefact=artefact, kind=KIND, payload=stored)
        except ValidationError as exc:
            raise EventLogError(
                f"event rejected by the envelope: {exc.errors()[0]['msg']}"
            ) from None
        name = artefact.component or artefact.server or artefact.skill or ""
        aid = self._store.get_or_create_artefact(artefact.type, name, self._origin)
        rid = self._store.append_record(aid, KIND, stored, when)
        return Written(rid, EventRecord(ts=when, event=kept))

    def _artefact(self, event: BrokerEvent) -> Artefact:
        owner = connection_of(event)
        if owner is None:
            return Artefact(type="monitor", component=WORKER_COMPONENT)
        if self._artefact_type(owner) == "skill":
            return Artefact(type="skill", skill=owner)
        return Artefact(type="mcp_server", server=owner)

    def records(self) -> Iterator[EventRecord]:
        """Every broker event in the store, in chain order."""
        yield from read_records(self._store)


def read_records(store: BaselineStore) -> Iterator[EventRecord]:
    for record in store.read_records():
        if record.kind == KIND:
            yield EventRecord(ts=record.ts, event=parse_event(json.loads(record.payload)))


def _texts(redactor: Redactor, value: Any, path: str) -> Any:
    """Pattern and value redaction for event fields: texts only, never by key."""
    if isinstance(value, str):
        return redactor.text(value, path)
    if isinstance(value, list):
        return [_texts(redactor, item, f"{path}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: _texts(redactor, item, f"{path}.{key}") for key, item in value.items()}
    return value


def _fit(stored: dict[str, Any], limit: int) -> tuple[dict[str, Any], bool]:
    def size() -> int:
        return len(canonical_json(stored).encode("utf-8")) + 512  # room for the content block

    if size() <= limit:
        return stored, False
    for name in CUT_FIRST:
        if name in stored and stored[name] not in (None, "", {}, []):
            marker = f"[cut: the stored event is capped at {limit} bytes]"
            stored[name] = {"[cut]": marker} if name == "args" else marker
            if size() <= limit:
                return stored, True
    while size() > limit:
        lists = [k for k, v in stored.items() if isinstance(v, list) and len(v) > 1]
        if not lists:
            raise EventLogError(f"event does not fit in {limit} bytes even when cut")
        longest = max(lists, key=lambda k: len(canonical_json(stored[k])))
        stored[longest] = stored[longest][: len(stored[longest]) // 2]
    return stored, True


def _capped(found: Sequence[str]) -> list[str]:
    unique = list(dict.fromkeys(found))
    if len(unique) <= 50:
        return unique
    return unique[:49] + [f"… +{len(unique) - 49} more"]


# ---------------------------------------------------------------------------------- anchors


@dataclass(frozen=True)
class Anchor:
    store: str
    count: int
    tip: str
    ts: str


def default_anchors_path(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    base = source.get("XDG_STATE_HOME", "").strip()
    root = Path(base) if base else Path(source.get("HOME", "~")).expanduser() / ".local/state"
    return root / "cim" / ANCHORS_FILE


def write_anchor(store_path: Path, anchors_path: Path, *, ts: str | None = None) -> Anchor:
    """Append the store's verified `(count, tip)` to `anchors_path`. A broken chain is refused."""
    with BaselineStore(store_path) as store:
        status = store.verify_chain()
    if not status.ok:
        raise EventLogError(f"the chain is broken ({status.reason}); not anchoring it")
    anchor = Anchor(str(store_path.resolve()), status.count, status.tip, ts or now_ts())
    anchors_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = os.open(anchors_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(handle, "a", encoding="utf-8") as out:
        out.write(json.dumps(anchor.__dict__, sort_keys=True) + "\n")
    return anchor


def read_anchors(anchors_path: Path) -> list[Anchor]:
    """Every anchor in the file; a line that is not an anchor is an error naming its number."""
    if not anchors_path.is_file():
        return []
    found: list[Anchor] = []
    for number, line in enumerate(anchors_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            found.append(
                Anchor(str(raw["store"]), int(raw["count"]), str(raw["tip"]), str(raw["ts"]))
            )
        except (ValueError, KeyError, TypeError):
            raise EventLogError(f"{anchors_path} line {number}: not an anchor") from None
    return found


@dataclass(frozen=True)
class Verification:
    """What `cim log verify` found."""

    chain: ChainStatus
    broker_records: int
    anchors_checked: int
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return self.chain.ok and not self.problems


def verify_log(
    store_path: Path, anchors_path: Path | None = None, *, anchored_as: Path | None = None
) -> Verification:
    """Chain, broker payloads and anchors.

    Anchors are matched to the store by its resolved path, or by `anchored_as` (to check a
    copy of a store against the original's anchors).
    """
    problems: list[str] = []
    with BaselineStore(store_path) as store:
        chain = store.verify_chain()
        broker = 0
        for record in store.read_records():
            if record.kind != KIND:
                continue
            broker += 1
            try:
                event = parse_event(json.loads(record.payload))
            except (ValueError, ValidationError):
                problems.append(f"record {record.id}: not a valid broker event")
                continue
            if event.content is None:
                problems.append(f"record {record.id}: broker event without its content block")
        target = str((anchored_as or store_path).resolve())
        anchors = (
            [a for a in read_anchors(anchors_path) if a.store == target] if anchors_path else []
        )
        for anchor in anchors:
            if chain.count < anchor.count:
                problems.append(
                    f"records are missing: {anchor.count} were anchored at {anchor.ts}, "
                    f"the store holds {chain.count}"
                )
            elif store.record_hash(anchor.count) != anchor.tip:
                problems.append(
                    f"record {anchor.count} is not the one anchored at {anchor.ts} "
                    "(the store was rewritten or rebuilt)"
                )
    return Verification(chain, broker, len(anchors), tuple(problems))
