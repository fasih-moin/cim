"""The broker on its production path: LocalAdapters, the real sandbox, real secrets, real skills.

Skips where there is no user systemd session, bubblewrap or strace.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import anyio
import pytest

from cim.common.scope import scope_available, scope_cgroup
from cim.common.store import BaselineStore
from cim.connections.broker import Broker, LocalAdapters
from cim.connections.config import parse_connections
from cim.connections.eventlog import EventLog, verify_log
from cim.connections.events import PolicyViolation, ProcessExited, ProcessStarted
from cim.connections.registry import Status
from cim.connections.sandbox import find_bwrap
from cim.connections.secrets import SecretSource
from cim.skills.collector import tracer_available
from cim.skills.corpus import default_root

FAKE = str(Path(__file__).resolve().parents[1] / "fakes" / "fake_mcp_server.py")
SECRET = "s3cr3t-value-for-the-broker-sys-test"

pytestmark = [
    pytest.mark.sys,
    pytest.mark.skipif(
        not scope_available() or find_bwrap() is None or not tracer_available(),
        reason="needs a systemd user session, bubblewrap and strace",
    ),
]


def test_production_path_end_to_end(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "word-count"
    shutil.copytree(default_root() / "word-count", skill)
    (tmp_path / "input.txt").write_text("one two three\nfour\n", encoding="utf-8")
    config = parse_connections(
        {
            "connection": [
                {
                    "id": "fs",
                    "type": "mcp-stdio",
                    "command": [sys.executable, FAKE],
                    "env": {"API_TOKEN": "${secret:T}"},
                },
                {"id": "wc", "type": "skill", "path": str(skill)},
            ]
        }
    )
    db = tmp_path / "store.sqlite"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or tmp_path) / f"cim-test-{os.getpid()}"
    adapters = LocalAdapters(
        store=db,
        source=SecretSource(env={"CIM_SECRET_T": SECRET}),
        runtime_dir=runtime,
    )
    units: list[str] = []

    async def body() -> None:
        with BaselineStore(db) as store:
            log = EventLog(
                store,
                key=b"k" * 32,
                artefact_type=lambda cid: "skill" if cid == "wc" else "mcp_server",
                secrets=adapters.secrets,
            )
            async with Broker.running(config, log, adapters) as b:
                for cid in ("fs", "wc"):
                    await b.connect(cid)
                    review = await b.review(cid)
                    assert (await b.approve(cid, review.manifest_hash)).status is Status.CONNECTED
                started = [r.event for r in log.records() if isinstance(r.event, ProcessStarted)]
                assert started and started[-1].sandbox is not None
                assert (started[-1].sandbox.bwrap, started[-1].sandbox.network) == (True, False)
                assert "API_TOKEN" in started[-1].env_names
                unit = started[-1].unit
                assert unit is not None and scope_cgroup(unit) is not None
                units.append(unit)

                env = await b.call("mcp__fs__env", {}, session="s")
                assert SECRET not in env.text  # the server has it; the model never sees it
                assert "[REDACTED:secret]" in env.text
                flagged = [r.event for r in log.records() if isinstance(r.event, PolicyViolation)]
                assert flagged[-1].rule == "secret_in_result"

                await b.call("skill__wc__load", {}, session="s")
                ran = await b.call(
                    "skill__wc__run",
                    {"script": "scripts/count.py", "args": [str(tmp_path / "input.txt")]},
                    session="s",
                )
                assert not ran.is_error and "words=4" in ran.text

                await b.disconnect("fs")
                assert any(isinstance(r.event, ProcessExited) for r in log.records())

    anyio.run(body)
    assert scope_cgroup(units[0]) is None  # the server's scope is gone
    # Nowhere in the store, redacted or not: the database, its WAL/SHM files, and the runtime
    # folder Phase 1 exec keeps beside it.
    stored = [f for root in tmp_path.glob("store.sqlite*") for f in [root, *root.rglob("*")]]
    files = [f for f in stored if f.is_file()]
    assert any(f.name == "store.sqlite" for f in files)
    for part in files:
        assert SECRET.encode() not in part.read_bytes(), part.name
    assert verify_log(db).ok
    shutil.rmtree(runtime, ignore_errors=True)


def test_a_sandboxed_server_that_dies_is_found_and_its_scope_is_gone(tmp_path: Path) -> None:
    command = [sys.executable, FAKE, "--exit-after", "1"]
    config = parse_connections(
        {"connection": [{"id": "fs", "type": "mcp-stdio", "command": command}]}
    )
    db = tmp_path / "store.sqlite"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or tmp_path) / f"cim-test-{os.getpid()}-dies"
    adapters = LocalAdapters(store=db, source=SecretSource(env={}), runtime_dir=runtime)
    units: list[str] = []

    async def body() -> None:
        with BaselineStore(db) as store:
            log = EventLog(
                store,
                key=b"k" * 32,
                artefact_type=lambda cid: "mcp_server",
                secrets=adapters.secrets,
            )
            async with Broker.running(config, log, adapters, watch_interval_s=0.1) as b:
                await b.connect("fs")
                review = await b.review("fs")
                assert (await b.approve("fs", review.manifest_hash)).status is Status.CONNECTED
                started = [r.event for r in log.records() if isinstance(r.event, ProcessStarted)]
                unit = started[-1].unit
                assert unit is not None
                units.append(unit)
                assert not (await b.call("mcp__fs__echo", {"text": "last"}, session="s")).is_error
                with anyio.fail_after(20):  # the watchdog finds it; nobody calls
                    while b.state("fs").status is Status.CONNECTED:
                        await anyio.sleep(0.05)
                    # The broker logs the disconnect, then awaits the server's exit, then logs
                    # process_exited: under load the status changes well before the last event.
                    # (An earlier process_exited is in the log already, from the first connect.)
                    while not isinstance(list(log.records())[-1].event, ProcessExited):
                        await anyio.sleep(0.05)
                state = b.state("fs")
                assert (state.status, state.status_reason) == (Status.ERROR, "server_crashed")
                kinds = [r.event.event for r in log.records()]
                assert kinds[-2:] == ["connection.disconnected", "connection.process_exited"]

    anyio.run(body)
    assert scope_cgroup(units[0]) is None
    assert verify_log(db).ok
    shutil.rmtree(runtime, ignore_errors=True)
