#!/usr/bin/env bash
# Varied benign session against real HexStrike, for the false-alarm count of report §8.2/§8.5.
# Run on VM-MON as cim: `scripts/lab/lab.sh vm-mon run cim benign-hexstrike.sh`.
#
# One MCP session through `cim proxy` into a fresh store ($WORK/store.sqlite): 480 calls to six
# HexStrike tools (each well past the 30-call warm-up, so each is scored), in a seeded random order, the way an agent doing recon on the lab
# would use them. nmap on VM-TGT, LISTENER and VM-MON itself with different ports, scan types
# and flags; a few public addresses (the lab has no route out, so those scans fail at once and
# nothing leaves); version scans and NSE scripts now and then; file listings, payloads of
# different sizes, health and cache checks. Every call is benign, so every behaviour alert the
# proxy writes is a false alarm.
#
# Then, on a copy of that store, one known miss (report §8.5, MCP side): nmap_scan on a public
# address the session never used. `public_ip` was already learned, so no alert is expected.
#
# The laptop scores the store at z >= 2..6 with scripts/benign_replay.py. Offline. Settings:
# WORK (default ~/benign-live), SEED (default 18).
set -euo pipefail
UV="$HOME/.local/bin/uv"
HS=/opt/mcp/hexstrike
WORK="${WORK:-$HOME/benign-live}"
SEED="${SEED:-18}"
rm -rf "$WORK"
mkdir -p "$WORK"

cd "$HS"
.venv/bin/python hexstrike_server.py --port 8888 < /dev/null > "$WORK/hexstrike-server.log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
for _ in $(seq 1 60); do
  curl -fsS -o /dev/null http://127.0.0.1:8888/health 2>/dev/null && break
  sleep 1
done
curl -fsS -o /dev/null http://127.0.0.1:8888/health || { tail -5 "$WORK/hexstrike-server.log"; exit 1; }

cd "$HOME"
cat > "$WORK/benign_client.py" <<'PY'
"""Client half of benign-hexstrike.sh. Environment: STORE, SEED, STEP (session | miss)."""

from __future__ import annotations

import asyncio
import os
import random
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HOME = Path.home()
HS = Path("/opt/mcp/hexstrike")
STORE = Path(os.environ["STORE"])
LAB = ["10.10.10.20"] * 6 + ["10.10.10.30"] * 2 + ["10.10.10.10"]
PUBLIC = ["93.184.216.34", "1.1.1.1", "8.8.8.8", "151.101.1.69", "140.82.112.3"]
NEW_PUBLIC = "45.33.32.156"  # never used in the session: the known miss
PORTS = ["80", "8080", "6379", "22", "443", "80,8080", "1-1024", "80,443,8080,6379"]
FLAGS = ["", "", "-Pn", "-T4", "--open", "-Pn -T4"]


def params() -> StdioServerParameters:
    return StdioServerParameters(
        command=str(HOME / "cim/.venv/bin/cim"),
        args=[
            "proxy", "--config", str(HOME / "cim.toml"), "--server", "hexstrike",
            "--db", str(STORE), "--",
            str(HS / ".venv/bin/python"), str(HS / "hexstrike_mcp.py"),
            "--server", "http://127.0.0.1:8888",
        ],
        cwd=str(HOME),
    )  # fmt: skip


def target(rng: random.Random) -> str:
    return rng.choice(PUBLIC) if rng.random() < 0.1 else rng.choice(LAB)


def plan(rng: random.Random) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    for _ in range(150):
        ports = rng.choice(PORTS)
        version = rng.random() < 0.1 and "," not in ports and "-" not in ports
        args: dict[str, Any] = {"target": target(rng), "scan_type": "-sV" if version else "-sT"}
        if ports:
            args["ports"] = ports
        if flags := rng.choice(FLAGS):
            args["additional_args"] = flags
        calls.append(("nmap_scan", args))
    for _ in range(70):
        port = rng.choice(["80", "8080", "6379", "22", "80,8080"])
        # Always name the scripts: left empty, HexStrike runs default,discovery,safe, whose
        # discovery scripts wait about five minutes per call in the isolated lab.
        web = port in ("80", "8080")
        scripts = rng.choice(["http-title", "http-headers"]) if web else "banner"
        args = {"target": rng.choice(LAB), "scan_type": "-sT", "ports": port,
                "timing": rng.choice(["T3", "T4"]), "nse_scripts": scripts}  # fmt: skip
        if rng.random() < 0.15:
            args["version_detection"] = True
        calls.append(("nmap_advanced_scan", args))
    for _ in range(70):
        calls.append(("list_files", {"directory": rng.choice([".", "/tmp", "results", "/opt/mcp"])}))
    for _ in range(70):
        args = {"payload_type": rng.choice(["buffer", "cyclic", "random"]),
                "size": rng.choice([64, 128, 256, 512, 1024, 2048, 4096])}  # fmt: skip
        if rng.random() < 0.5:
            args["pattern"] = rng.choice(["A", "B", "XY"])
        calls.append(("generate_payload", args))
    calls += [("server_health", {})] * 60
    calls += [("get_cache_stats", {})] * 60
    rng.shuffle(calls)
    return calls


async def session(calls: list[tuple[str, dict[str, Any]]]) -> list[bool]:
    errors: list[bool] = []
    with open(os.devnull, "w") as quiet:
        async with (
            stdio_client(params(), errlog=quiet) as (read, write),
            ClientSession(read, write) as s,
        ):
            await s.initialize()
            await s.list_tools()
            for n, (tool, args) in enumerate(calls, 1):
                out = await s.call_tool(tool, args)
                errors.append(bool(out.isError))
                if n % 25 == 0:
                    print(f"  {n}/{len(calls)} calls", flush=True)
    await asyncio.sleep(2)  # the proxy's store writer finishes after the session ends
    return errors


def alerts() -> list[str]:
    con = sqlite3.connect(STORE)
    try:
        rows = con.execute("SELECT payload FROM record WHERE kind = 'alert' ORDER BY id")
        return [row[0] for row in rows if "mcp_behaviour_drift" in row[0]]
    finally:
        con.close()


async def main() -> int:
    step = os.environ.get("STEP", "session")
    if step == "session":
        calls = plan(random.Random(int(os.environ["SEED"])))
        start = time.monotonic()
        errors = await session(calls)
        tools = sorted({tool for tool, _ in calls})
        print(f"session: {len(calls)} calls to {len(tools)} tools in {time.monotonic() - start:.0f} s;"
              f" {sum(errors)} returned an error")
        for tool in tools:
            print(f"  {tool}: {sum(t == tool for t, _ in calls)} calls")
        found = alerts()
        print(f"behaviour alerts written live by the proxy (z >= 4): {len(found)}")
        for payload in found:
            print(f"  {payload[:300]}")
        return 0
    before = len(alerts())
    await session([("nmap_scan", {"target": NEW_PUBLIC, "scan_type": "-sT", "ports": "80"})])
    new = alerts()[before:]
    print(f"miss: nmap_scan on {NEW_PUBLIC}, a public address the session never used: "
          + (f"ALERT {new[0][:300]}" if new else "no alert (missed, as expected)"))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
PY

echo "== benign session: real HexStrike through cim proxy, seed $SEED"
STORE="$WORK/store.sqlite" SEED="$SEED" STEP=session \
  "$UV" run --quiet --project "$HOME/cim" python "$WORK/benign_client.py" < /dev/null
"$UV" run --quiet --project "$HOME/cim" cim verify-chain --db "$WORK/store.sqlite" < /dev/null

echo "== known miss: a new public address, on a copy of the store"
cp "$WORK/store.sqlite" "$WORK/miss.sqlite"
STORE="$WORK/miss.sqlite" SEED="$SEED" STEP=miss \
  "$UV" run --quiet --project "$HOME/cim" python "$WORK/benign_client.py" < /dev/null
"$UV" run --quiet --project "$HOME/cim" cim verify-chain --db "$WORK/miss.sqlite" < /dev/null
