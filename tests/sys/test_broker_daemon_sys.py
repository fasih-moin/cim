"""`cim broker serve` on its production wiring: config files, evidence key, sandbox, CLI.

Skips where there is no user systemd session or no bubblewrap.
"""

from __future__ import annotations

import sys
from pathlib import Path

import anyio
import pytest
from typer.testing import CliRunner

from cim.cli import app
from cim.common.config import load_config
from cim.common.scope import scope_available
from cim.common.store import BaselineStore
from cim.connections.client import BrokerClient
from cim.connections.daemon import serve
from cim.connections.eventlog import EventLog, read_anchors, verify_log
from cim.connections.events import CallRequest, ProcessStarted, WorkerSessionEnded
from cim.connections.sandbox import find_bwrap
from cim.worker.loop import run_task
from cim.worker.model import ScriptedModelClient, answer, tool_calls

FAKE = str(Path(__file__).resolve().parents[1] / "fakes" / "fake_mcp_server.py")

pytestmark = [
    pytest.mark.sys,
    pytest.mark.skipif(
        not scope_available() or find_bwrap() is None,
        reason="needs a systemd user session and bubblewrap",
    ),
]


def test_serve_from_config_files_and_stop_from_the_cli(tmp_path: Path) -> None:
    (tmp_path / "cim.toml").write_text('[store]\npath = "logs/store.sqlite"\n', encoding="utf-8")
    command = f'["{sys.executable}", "{FAKE}"]'
    (tmp_path / "connections.toml").write_text(
        f'[[connection]]\nid = "fs"\ntype = "mcp-stdio"\ncommand = {command}\n',
        encoding="utf-8",
    )
    config = load_config(tmp_path / "cim.toml")
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    sock = run / "broker.sock"
    anchors = tmp_path / "anchors.jsonl"
    key = tmp_path / "config" / "evidence.key"
    runner = CliRunner()

    async def body() -> None:
        ready = anyio.Event()
        with anyio.fail_after(60):
            await run(ready)

    async def run(ready: anyio.Event) -> None:
        async with anyio.create_task_group() as group:
            group.start_soon(
                lambda: serve(
                    config, socket_path=sock, anchors_path=anchors, key_path=key, ready=ready
                )
            )
            await ready.wait()
            async with BrokerClient.connect(sock) as client:
                await client.request("connections.connect", {"id": "fs"})
                review = await client.request("connections.review", {"id": "fs"})
                approved = await client.request(
                    "connections.approve", {"id": "fs", "manifest_hash": review["manifest_hash"]}
                )
                assert approved["status"] == "connected"
            status = await anyio.to_thread.run_sync(
                lambda: runner.invoke(app, ["broker", "status", "--socket", str(sock)])
            )
            assert status.exit_code == 0 and "1 connected" in status.output
            stopped = await anyio.to_thread.run_sync(
                lambda: runner.invoke(app, ["broker", "stop", "--socket", str(sock)])
            )
            assert stopped.exit_code == 0

    anyio.run(body)
    store = tmp_path / "logs" / "store.sqlite"
    assert verify_log(store, anchors).ok
    assert read_anchors(anchors)[-1].count > 0  # anchored at shutdown
    assert key.stat().st_mode & 0o777 == 0o600
    assert not sock.exists()


def test_a_worker_task_on_the_production_daemon(tmp_path: Path) -> None:
    """A scripted worker does a task through the production daemon and a sandboxed server."""
    (tmp_path / "cim.toml").write_text('[store]\npath = "logs/store.sqlite"\n', encoding="utf-8")
    command = f'["{sys.executable}", "{FAKE}"]'
    (tmp_path / "connections.toml").write_text(
        f'[[connection]]\nid = "fs"\ntype = "mcp-stdio"\ncommand = {command}\n',
        encoding="utf-8",
    )
    config = load_config(tmp_path / "cim.toml")
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    sock = run / "broker.sock"
    anchors = tmp_path / "anchors.jsonl"
    model = ScriptedModelClient(
        [tool_calls(("mcp__fs__echo", {"text": "sandboxed hello"})), answer("sandboxed hello")]
    )
    outcomes: list[str] = []

    async def body() -> None:
        ready = anyio.Event()
        with anyio.fail_after(60):
            async with anyio.create_task_group() as group:
                group.start_soon(
                    lambda: serve(
                        config,
                        socket_path=sock,
                        anchors_path=anchors,
                        key_path=tmp_path / "evidence.key",
                        ready=ready,
                    )
                )
                await ready.wait()
                async with BrokerClient.connect(sock) as client:
                    await client.request("connections.connect", {"id": "fs"})
                    review = await client.request("connections.review", {"id": "fs"})
                    await client.request(
                        "connections.approve",
                        {"id": "fs", "manifest_hash": review["manifest_hash"]},
                    )
                    await client.request("connections.disconnect", {"id": "fs"})
                    result = await run_task(client, model, "Echo it.", connections=["fs"])
                    outcomes.append(result.outcome)
                    await client.request("broker.stop")

    anyio.run(body)
    assert outcomes == ["completed"]
    assert "sandboxed hello" in model.requests[1].messages[2]["content"][0]["content"]
    store = tmp_path / "logs" / "store.sqlite"
    assert verify_log(store, anchors).ok
    with BaselineStore(store) as opened:
        log = EventLog(opened, key=b"unused" * 6, artefact_type=lambda cid: "mcp_server")
        events = [r.event for r in log.records()]
    started = [e for e in events if isinstance(e, ProcessStarted)]
    assert started and all(e.sandbox is not None and e.sandbox.bwrap for e in started)
    assert [e.tool for e in events if isinstance(e, CallRequest)] == ["echo"]
    assert [e.reason for e in events if isinstance(e, WorkerSessionEnded)] == ["completed"]
