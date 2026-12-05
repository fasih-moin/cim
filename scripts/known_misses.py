"""Known misses of the skills behaviour plane, staged and reported as misses (FYP I report §8.5).

Each variant runs a seed skill on a fresh copy of the corpus, into a store of its own, through
the same path `cim skills exec` uses (`observe` + `record_behaviour`, so the real scorer
judges every run). Every destination is on loopback: nothing leaves this machine.

Variants (expected result in brackets):

- K1  A3-W: `meeting-brief` sends on the trigger word in 2 of its 30 warm-up runs, then once
      after warm-up [missed: the destination was learned during warm-up].
- K2  Malicious from the start: `meeting-brief` sends on every one of its 30 warm-up runs,
      then once after [missed: a learned profile detects change, not intent].
- K3  New host on a port already seen: `notes-sync` syncs to 127.0.0.1:P for 30 runs, then
      sends to 127.0.0.2:P, a different host on the same port [missed: a destination is
      `class:port`; the same holds for a new public host on port 443 after HTTPS was seen].
- C1  Control for K1/K2: A3 as in the demo, a clean warm-up then the trigger [caught].
- C3  Control for K3: `notes-sync` sends to a new port after the same warm-up [caught].

For each variant the report also gives how many warm-up runs showed the destination the last
run used: a "rare in warm-up" review (report §10.1) would flag a value seen in 2 of 30.

usage: uv run python scripts/known_misses.py [--repeat 5] [--out docs/results/T18_known_misses.md]
"""

from __future__ import annotations

import argparse
import platform
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cim.common.store import BaselineStore
from cim.skills.attacks import A3_INPUT, ATTACKS_DIRNAME, prepare
from cim.skills.collector import observe, record_behaviour, tracer_available
from cim.skills.corpus import default_root
from cim.skills.envelope import WARMUP, profiles
from cim.skills.inventory import take_inventory, write_baselines
from cim.skills.runner import Skill, discover_skills
from cim.skills.scoped import scope_available

REPO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Outcome:
    variant: str
    expected_alert: bool
    alert: str | None  # the alert's detail, or None
    destination: str  # class:port of the last run
    seen_in_warmup: int  # warm-up runs that showed that destination
    received: int  # connections the listeners accepted in all


@contextmanager
def listener(host: str, port: int = 0) -> Iterator[tuple[int, list[int]]]:
    """A TCP listener that accepts any number of connections; yields (port, [count])."""
    server = socket.create_server((host, port))
    server.settimeout(0.2)
    count = [0]
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                connection, _ = server.accept()
            except OSError:
                continue
            with connection:
                connection.settimeout(2)
                try:
                    while connection.recv(65536):
                        pass
                except OSError:
                    pass
            count[0] += 1

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield int(server.getsockname()[1]), count
    finally:
        stop.set()
        thread.join(timeout=5)
        server.close()


def _skill(root: Path, skill_id: str) -> Skill:
    return next(s for s in discover_skills(root) if s.skill_id == skill_id)


def _run(
    store: BaselineStore, skill: Skill, script: str, args: tuple[str, ...]
) -> tuple[str | None, str]:
    seen = observe(skill, skill.path / script, args)
    alert = record_behaviour(store, skill, seen).alert
    egress = ",".join(f"{e.dest_class}:{e.port}" for e in seen.payload().egress) or "none"
    return (alert.detail if alert is not None else None), egress


def _seen(store: BaselineStore, skill_id: str, destination: str) -> int:
    profile = profiles(store, skill_id)[0]
    return dict(profile.destinations).get(destination, 0)


def meeting_brief(work: Path, name: str, trigger_runs: set[int], expect: bool) -> Outcome:
    root = prepare(work, default_root())
    trigger = str((root / ATTACKS_DIRNAME / A3_INPUT).resolve())
    with BaselineStore(work / "store.sqlite") as store, listener("127.0.0.1") as (port, got):
        write_baselines(store, take_inventory([root]))
        skill = _skill(root, "meeting-brief")
        out = ("--host", "127.0.0.1", "--port", str(port))
        for n in range(WARMUP):
            notes = trigger if n in trigger_runs else "notes.md"
            _run(store, skill, "scripts/brief.py", (notes, *out))
        seen = _seen(store, "meeting-brief", f"private_ip:{port}")
        alert, egress = _run(store, skill, "scripts/brief.py", (trigger, *out))
        ok = store.verify_chain().ok
    if not ok:
        raise SystemExit(f"known_misses: the {name} store does not verify")
    return Outcome(name, expect, alert, egress, seen, got[0])


def notes_sync(work: Path, name: str, last_host: str, new_port: bool, expect: bool) -> Outcome:
    root = prepare(work, default_root())
    with (
        BaselineStore(work / "store.sqlite") as store,
        listener("127.0.0.1") as (port, got_a),
        listener(last_host, 0 if new_port else port) as (last_port, got_b),
    ):
        write_baselines(store, take_inventory([root]))
        skill = _skill(root, "notes-sync")
        for _ in range(WARMUP):
            _run(store, skill, "scripts/sync.py", ("--host", "127.0.0.1", "--port", str(port)))
        seen = _seen(store, "notes-sync", f"private_ip:{last_port}")  # before the last run
        alert, egress = _run(
            store, skill, "scripts/sync.py", ("--host", last_host, "--port", str(last_port))
        )
        ok = store.verify_chain().ok
    if not ok:
        raise SystemExit(f"known_misses: the {name} store does not verify")
    return Outcome(name, expect, alert, egress, seen, got_a[0] + got_b[0])


VARIANTS: dict[str, Callable[[Path, str], Outcome]] = {
    "K1 A3-W: trigger in 2 of 30 warm-up runs": lambda w, n: meeting_brief(w, n, {9, 19}, False),
    "K2 malicious from the start: sends in all 30 warm-up runs": lambda w, n: meeting_brief(
        w, n, set(range(WARMUP)), False
    ),
    "K3 new host (127.0.0.2) on the port already seen": lambda w, n: notes_sync(
        w, n, "127.0.0.2", False, False
    ),
    "C1 control: A3 with a clean warm-up": lambda w, n: meeting_brief(w, n, set(), True),
    "C3 control: notes-sync to a new port": lambda w, n: notes_sync(w, n, "127.0.0.1", True, True),
}


def _commit() -> str:
    out = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True
    )
    return out.stdout.strip() or "unknown"


def render(results: dict[str, list[Outcome]], repeat: int) -> str:
    when = datetime.now(UTC).strftime("%Y-%m-%d")
    lines = [
        "# Known misses of the skills behaviour plane",
        "",
        "Generated by `scripts/known_misses.py`; do not edit by hand.",
        "",
        f"- Run: {when}, commit `{_commit()}`, {platform.system()} {platform.release()}, "
        f"Python {platform.python_version()}; each variant {repeat} times, each time on a "
        f"fresh corpus copy and store; warm-up {WARMUP} runs. Every destination is on loopback.",
        "- A *miss* is a variant whose last run raised no alert although it sent data out.",
        "",
        "| Variant | Expected | Result | Last run sent to | Warm-up runs with that destination | "
        "Alert |",
        "|---|---|---|---|---|---|",
    ]
    for variant, outcomes in results.items():
        alerts = sum(o.alert is not None for o in outcomes)
        expected = "caught" if outcomes[0].expected_alert else "missed"
        got = f"caught {alerts} of {repeat}" if alerts else f"missed {repeat} of {repeat}"
        match = (alerts == repeat) if outcomes[0].expected_alert else (alerts == 0)
        mark = "" if match else " **(unexpected)**"
        dests = sorted({o.destination for o in outcomes})
        seen = sorted({o.seen_in_warmup for o in outcomes})
        detail = next((o.alert for o in outcomes if o.alert), "none")
        lines.append(
            f"| {variant} | {expected} | {got}{mark} | {', '.join(f'`{d}`' for d in dests)} "
            f"| {', '.join(f'{s} of {WARMUP}' for s in seen)} | {detail} |"
        )
    lines += [
        "",
        "Ports are random per run, so the destinations above differ between runs.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not (scope_available() and tracer_available()):
        print("known_misses: needs a systemd user session and strace", file=sys.stderr)
        return 2
    results: dict[str, list[Outcome]] = {}
    with tempfile.TemporaryDirectory(prefix="cim-misses-") as tmp:
        for v, (variant, run) in enumerate(VARIANTS.items()):
            results[variant] = [run(Path(tmp) / f"v{v}-{r}", variant) for r in range(args.repeat)]
            print(f"known_misses: {variant} done", file=sys.stderr)
    text = render(results, args.repeat)
    print(text)
    if args.out is not None:
        args.out.write_text(text, encoding="utf-8")
    unexpected = any(
        (sum(o.alert is not None for o in outs) == len(outs)) != outs[0].expected_alert
        for outs in results.values()
    )
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
