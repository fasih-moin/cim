"""A worker for the sandbox system tests: run inside `cim-worker-…` by `plan_worker_launch`.

It does one task with a scripted model (no Claude API), then probes what the sandbox lets it
reach, and prints one JSON report on stdout:

- `outcome`, `tool_text`: the task, which calls `mcp__fs__echo` through the broker;
- `forbidden`: the daemon's error code for each method a worker must not call;
- `other_session`: the code for a tool call in a session this client did not start;
- `planted`, `runtime`, `socket_dir`: what it can see of the user's home and runtime folder;
- `env`, `credential_sha256`: its environment, and a hash of the credential it was given;
- `cgroup`, `cgroup_write`, `pids`: its scope, whether it could leave it, its process list.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import anyio

from cim.connections.client import BrokerClient, BrokerClientError
from cim.worker.loop import run_task
from cim.worker.model import ScriptedModelClient, answer, tool_calls

FORBIDDEN_METHODS = (
    ("connections.approve", {"id": "fs", "manifest_hash": "0" * 64}),
    ("connections.connect", {"id": "fs"}),
    ("connections.reload", {}),
    ("connections.review", {"id": "fs"}),
    ("connections.disconnect", {"id": "fs"}),
    ("connections.list", {}),
    ("events.subscribe", {}),
    ("log.anchor", {}),
    ("broker.stop", {}),
)


async def _code(client: BrokerClient, method: str, params: dict[str, Any]) -> int | str:
    try:
        await client.request(method, params)
    except BrokerClientError as exc:
        return exc.code
    return "allowed"


def _seen(path: Path) -> str:
    try:
        path.read_bytes()
    except FileNotFoundError:
        return "hidden"
    except OSError as exc:
        return f"unreadable: {exc.strerror}"
    return "readable"


async def main(args: argparse.Namespace) -> dict[str, Any]:
    model = ScriptedModelClient(
        [tool_calls(("mcp__fs__echo", {"text": "from the sandbox"})), answer("done")]
    )
    report: dict[str, Any] = {}
    async with BrokerClient.connect(args.socket) as client:
        result = await run_task(client, model, "Echo it.", connections=["fs"])
        report["outcome"] = result.outcome
        report["detail"] = result.detail
        if len(model.requests) > 1:
            report["tool_text"] = model.requests[1].messages[2]["content"][0]["content"]
        report["forbidden"] = {
            method: await _code(client, method, params) for method, params in FORBIDDEN_METHODS
        }
        report["other_session"] = await _code(
            client, "tools.call", {"session": "sess-000000000000", "name": "mcp__fs__echo"}
        )
    report["planted"] = _seen(args.planted)
    report["home"] = sorted(os.listdir(args.home)) if args.home.is_dir() else None
    report["runtime"] = sorted(os.listdir(args.runtime))
    report["socket_dir"] = sorted(os.listdir(args.socket.parent))
    report["env"] = sorted(os.environ)
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    report["credential_sha256"] = hashlib.sha256(key.encode()).hexdigest() if key else None
    cgroup = Path("/proc/self/cgroup").read_text(encoding="utf-8").strip()
    report["cgroup"] = cgroup
    scope = Path("/sys/fs/cgroup") / cgroup.partition("::")[2].lstrip("/")
    try:  # leave the scope for its parent cgroup (ADR-007's known limit, outside a sandbox)
        (scope.parent / "cgroup.procs").write_text(str(os.getpid()))
    except OSError as exc:
        report["cgroup_write"] = exc.strerror
    else:
        report["cgroup_write"] = "moved"
    report["pids"] = sorted(int(p) for p in os.listdir("/proc") if p.isdigit())
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--planted", type=Path, required=True)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    print(json.dumps(anyio.run(main, parser.parse_args())))
