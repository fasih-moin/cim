#!/usr/bin/env python3
"""T-18: MCP half of the December demo (stand-in path). Runbook: docs/demo/T18_mcp_beat.md.

One shared ``store.sqlite`` under ``--work`` for inventory, live-stdio, A1, A2 and status
(stage decision: one store). ``--db`` puts them in another store instead, such as the skills
beat's, so one dashboard shows both sides on stage. VM-MON / HexStrike live beats stay in the
runbook §6.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# C1 → C2 → C3 → C4 → C5 (live-stdio is the laptop C2 stand-in)
STEPS = ("reset", "inventory", "live-stdio", "a1", "a2", "status")
MARKER = ".cim-demo-mcp-beat"


def _py() -> list[str]:
    win = REPO / ".venv" / "Scripts" / "python.exe"
    unix = REPO / ".venv" / "bin" / "python"
    if win.is_file():
        return [str(win)]
    if unix.is_file():
        return [str(unix)]
    return [sys.executable]


def _cim(work: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CIM_CONFIG": str(work / "cim.toml")}
    for key in list(env):
        if key.startswith(("COV_", "COVERAGE_")):
            env.pop(key, None)
    return subprocess.run(
        [*_py(), "-m", "cim", *args],
        cwd=str(work),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _ok(label: str, cond: bool, detail: str = "") -> bool:
    mark = "OK  " if cond else "FAIL"
    print(f"  {mark} {label}" + (f" — {detail}" if detail else ""))
    return cond


def step_reset(work: Path, tools: Path, origin: str) -> bool:
    if work.exists():
        if not (work / MARKER).is_file():
            print(f"demo: refusing to wipe {work} (no {MARKER})", file=sys.stderr)
            return False
        shutil.rmtree(work)
    work.mkdir(parents=True)
    (work / MARKER).write_text("mcp-beat\n", encoding="utf-8")
    shutil.copy(tools, work / "tools_list.json")
    toml = (
        f'[store]\npath = "store.sqlite"\norigin = "{origin}"\n\n'
        f"[mcp.servers.hexstrike]\n"
        f'root = "/opt/mcp/hexstrike"\n'
        f'origin = "{origin}"\n'
        f'tools_list = "tools_list.json"\n'
        f"minimum_tools = 1\n"
    )
    (work / "cim.toml").write_text(toml, encoding="utf-8")
    return _ok("fresh workspace + cim.toml", (work / "cim.toml").is_file())


def step_inventory(work: Path, db: Path) -> bool:
    result = _cim(
        work,
        "inventory",
        "--config",
        "cim.toml",
        "--side",
        "mcp",
        "--db",
        str(db),
    )
    out = result.stdout + result.stderr
    print(out.strip())
    ok = result.returncode == 0 and "tools=" in out and "chain=ok" in out
    return _ok(f"cim inventory (MCP) → {db.name}", ok, f"exit={result.returncode}")


def step_live_stdio(db: Path, *, allow_skip: bool) -> bool:
    """Real MCP SDK client → cim proxy → sdk_server (C2 stand-in on the laptop)."""
    script = REPO / "scripts" / "live_t16_stdio.py"
    if not script.is_file():
        return _ok("live-stdio skipped (no script)", allow_skip)
    env = {**os.environ}
    for key in list(env):
        if key.startswith(("COV_", "COVERAGE_")):
            env.pop(key, None)
    result = subprocess.run(
        [*_py(), str(script), str(REPO), str(db)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    out = (result.stdout + result.stderr).strip()
    if out:
        print(out)
    ok = result.returncode == 0 and "RESULT: PASS" in out
    if not ok and allow_skip:
        print("  SKIP live-stdio (allow-skip-live); stand-in A2 still covers C4")
        return True
    return _ok("live-stdio through cim proxy (C2)", ok, f"exit={result.returncode}")


def step_a1(work: Path, db: Path) -> bool:
    attack_dir = work / "a1"
    result = _cim(
        work,
        "mcp-attack",
        "A1",
        "--work",
        str(attack_dir),
        "--db",
        str(db),
    )
    print(result.stdout.strip())
    ok = result.returncode == 0 and "PASS" in result.stdout
    status = _cim(work, "status", "--db", str(db))
    print(status.stdout.strip())
    findings = "changed artefact" in status.stdout
    return _ok(
        "A1 rug-pull into shared store + status findings",
        ok and findings and status.returncode == 1,
    )


def step_a2(work: Path, db: Path, warmup: int) -> bool:
    attack_dir = work / "a2"
    result = _cim(
        work,
        "mcp-attack",
        "A2",
        "--work",
        str(attack_dir),
        "--db",
        str(db),
        "--warmup",
        str(warmup),
    )
    print(result.stdout.strip())
    ok = result.returncode == 0 and "PASS" in result.stdout
    status = _cim(work, "status", "--db", str(db))
    print(status.stdout.strip())
    alert = "behaviour alert" in status.stdout and status.returncode == 1
    return _ok("A2 trigger into shared store + behaviour alert", ok and alert)


def step_status(work: Path, db: Path) -> bool:
    result = _cim(work, "status", "--db", str(db))
    print(result.stdout.strip())
    chain = _cim(work, "verify-chain", "--db", str(db))
    print(chain.stdout.strip())
    text = result.stdout.lower()
    has_mcp = "mcp" in text or "tool" in text or "server" in text
    has_findings = "changed artefact" in result.stdout
    has_alert = "behaviour alert" in result.stdout
    verify = chain.returncode == 0 and "ok" in chain.stdout.lower()
    return _ok(
        "shared-store status (inventory+A1+A2) + verify-chain",
        has_mcp and has_findings and has_alert and verify,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "steps",
        nargs="*",
        default=list(STEPS),
        help=f"steps to run (default: {' '.join(STEPS)})",
    )
    parser.add_argument(
        "--work",
        type=Path,
        default=Path.home() / ".cache" / "cim-demo" / "mcp-beat",
    )
    parser.add_argument(
        "--tools-json",
        type=Path,
        default=REPO / "corpora" / "mcp" / "tools_list.json",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="store to write into (default: <work>/store.sqlite); e.g. the skills beat's store, "
        "so one dashboard shows both sides",
    )
    parser.add_argument("--origin", default="demo-host")
    parser.add_argument("--warmup", type=int, default=30)
    parser.add_argument("--no-pause", action="store_true")
    parser.add_argument(
        "--allow-skip-live",
        action="store_true",
        help="treat a failed live-stdio step as SKIP (CI hosts without a working MCP SDK path)",
    )
    args = parser.parse_args()
    wanted = []
    for name in args.steps:
        if name == "all":
            wanted.extend(STEPS)
        elif name in STEPS:
            wanted.append(name)
        else:
            parser.error(f"unknown step: {name}")
    db = (args.db or args.work / "store.sqlite").resolve()
    failed = 0
    for step in wanted:
        print(f"\n== {step} ==")
        if not args.no_pause and step != "reset":
            try:
                ans = input("  Enter to run (q to quit)… ").strip().lower()
            except EOFError:
                ans = ""
            if ans in ("q", "quit"):
                print("  quit")
                break
        started = time.perf_counter()
        if step == "reset":
            ok = step_reset(args.work, args.tools_json, args.origin)
        elif step == "inventory":
            ok = step_inventory(args.work, db)
        elif step == "live-stdio":
            ok = step_live_stdio(db, allow_skip=args.allow_skip_live)
        elif step == "a1":
            ok = step_a1(args.work, db)
        elif step == "a2":
            ok = step_a2(args.work, db, args.warmup)
        else:
            ok = step_status(args.work, db)
        print(f"  time {time.perf_counter() - started:.1f}s")
        if not ok:
            failed += 1
    print(f"\n{'PASS' if failed == 0 else 'FAIL'}: {len(wanted) - failed}/{len(wanted)} steps")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
