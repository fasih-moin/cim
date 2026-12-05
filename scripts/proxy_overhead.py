"""SYS-04 proxy overhead, measured: the round-trip latency `cim proxy` adds to a tools/call.

`tests/mcp/test_proxy.py` only checks that the added p95 stays under 50 ms. This prints the
numbers themselves, for the report (chapter 8.3):

    uv run python scripts/proxy_overhead.py --calls 200 --rounds 5

Each round sends `--calls` echo calls, one at a time, to the line server the tests use
(tests/mcp/fake_line_server.py), first directly and then through `cim proxy` with a fresh
store, and compares the two. The first 5 calls of each run are warm-up and not counted.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = [sys.executable, str(ROOT / "tests" / "mcp" / "fake_line_server.py")]
WARMUP = 5


def _call(message_id: int) -> bytes:
    body = {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": "tools/call",
        "params": {"name": "echo", "arguments": {"text": "ping"}},
    }
    return (json.dumps(body) + "\n").encode()


def round_trips(command: list[str], count: int) -> list[float]:
    """Seconds per call, waiting for each reply before sending the next."""
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdin is not None and proc.stdout is not None
    timings: list[float] = []
    try:
        for n in range(count + WARMUP):
            started = time.perf_counter()
            proc.stdin.write(_call(n))
            proc.stdin.flush()
            if json.loads(proc.stdout.readline())["id"] != n:
                raise RuntimeError(f"reply out of order at call {n}")
            if n >= WARMUP:
                timings.append(time.perf_counter() - started)
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)
    return timings


def p95(values: list[float]) -> float:
    return statistics.quantiles(values, n=20)[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--calls", type=int, default=200, help="calls per run")
    parser.add_argument("--rounds", type=int, default=5, help="direct/proxied pairs")
    args = parser.parse_args()
    direct: list[float] = []
    proxied: list[float] = []
    with tempfile.TemporaryDirectory(prefix="cim-overhead-") as tmp:
        for index in range(args.rounds):
            store = str(Path(tmp) / f"store-{index}.sqlite")
            direct += round_trips(SERVER, args.calls)
            proxied += round_trips(
                [sys.executable, "-m", "cim", "proxy", "--db", store, "--", *SERVER], args.calls
            )
    ms = 1000.0
    print(f"# {platform.system()} {platform.release()}, Python {platform.python_version()}")
    print(f"# {args.rounds} rounds x {args.calls} calls each way")
    print("| | median (ms) | p95 (ms) |")
    print("|---|---|---|")
    print(f"| direct | {statistics.median(direct) * ms:.2f} | {p95(direct) * ms:.2f} |")
    proxied_ms = f"{statistics.median(proxied) * ms:.2f} | {p95(proxied) * ms:.2f}"
    print(f"| through `cim proxy` | {proxied_ms} |")
    added_median = (statistics.median(proxied) - statistics.median(direct)) * ms
    added_p95 = (p95(proxied) - p95(direct)) * ms
    print(f"| added | {added_median:.2f} | {added_p95:.2f} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
