"""The worker in its sandbox, on the real machine: a `cim-worker-…` scope plus bubblewrap.

A production daemon serves a sandboxed fake MCP server. The worker runs exactly as `cim worker
run` launches it (`plan_worker_launch`): first a scripted worker that probes what it can
reach (`tests/fakes/fake_worker.py`), then the real `cim worker run`, outer and inner. Skips
where there is no user systemd session or no bubblewrap.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest

from cim.common.config import WorkerLimits, load_config
from cim.common.scope import new_invocation_id, scope_available, scope_cgroup
from cim.common.store import BaselineStore
from cim.connections.client import BrokerClient
from cim.connections.daemon import serve
from cim.connections.eventlog import EventLog, verify_log
from cim.connections.events import (
    BrokerEvent,
    ClientRefused,
    WorkerSessionEnded,
    WorkerSessionStarted,
)
from cim.connections.sandbox import LaunchPlan, find_bwrap
from cim.worker.sandbox import plan_worker_launch

FAKES = Path(__file__).resolve().parents[1] / "fakes"
FAKE_SERVER = str(FAKES / "fake_mcp_server.py")
FAKE_WORKER = FAKES / "fake_worker.py"
FAKE_KEY = "sk-ant-fake-key-for-the-worker-sandbox-test"  # gitleaks:allow (fake)

pytestmark = [
    pytest.mark.sys,
    pytest.mark.skipif(
        not scope_available() or find_bwrap() is None,
        reason="needs a systemd user session and bubblewrap",
    ),
]


@pytest.fixture
def runtime() -> Iterator[Path]:
    """A private folder in the user's runtime folder, for the socket (hidden in the sandbox)."""
    base = os.environ.get("XDG_RUNTIME_DIR") or None
    path = Path(tempfile.mkdtemp(prefix="cim-worker-test-", dir=base))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def planted() -> Iterator[Path]:
    """A file in the user's real home, which the worker must not see. Removed afterwards."""
    handle, name = tempfile.mkstemp(prefix=".cim-worker-sys-test-", dir=Path.home())
    os.write(handle, b"not for the worker")
    os.close(handle)
    try:
        yield Path(name)
    finally:
        Path(name).unlink(missing_ok=True)


def _files(tmp_path: Path) -> Path:
    (tmp_path / "cim.toml").write_text('[store]\npath = "logs/store.sqlite"\n', encoding="utf-8")
    command = f'["{sys.executable}", "{FAKE_SERVER}"]'
    (tmp_path / "connections.toml").write_text(
        f'[[connection]]\nid = "fs"\ntype = "mcp-stdio"\ncommand = {command}\n',
        encoding="utf-8",
    )
    return tmp_path / "cim.toml"


@asynccontextmanager
async def _daemon(tmp_path: Path, sock: Path) -> AsyncIterator[None]:
    """The production daemon of `_files`, with `fs` approved and closed again."""
    config = load_config(tmp_path / "cim.toml")
    ready = anyio.Event()
    async with anyio.create_task_group() as group:
        group.start_soon(
            lambda: serve(
                config,
                socket_path=sock,
                anchors_path=tmp_path / "anchors.jsonl",
                key_path=tmp_path / "evidence.key",
                ready=ready,
            )
        )
        await ready.wait()
        async with BrokerClient.connect(sock) as client:
            await client.request("connections.connect", {"id": "fs"})
            review = await client.request("connections.review", {"id": "fs"})
            await client.request(
                "connections.approve", {"id": "fs", "manifest_hash": review["manifest_hash"]}
            )
            await client.request("connections.disconnect", {"id": "fs"})
        try:
            yield
        finally:
            async with BrokerClient.connect(sock) as client:
                await client.request("broker.stop")


def _events(tmp_path: Path) -> list[BrokerEvent]:
    store = tmp_path / "logs" / "store.sqlite"
    assert verify_log(store, tmp_path / "anchors.jsonl").ok
    with BaselineStore(store) as opened:
        log = EventLog(opened, key=b"unused" * 6, artefact_type=lambda cid: "mcp_server")
        return [record.event for record in log.records()]


def test_a_sandboxed_worker_calls_tools_and_reaches_nothing_else(
    tmp_path: Path, runtime: Path, planted: Path
) -> None:
    sock = runtime / "broker.sock"
    (runtime / "not-the-socket").write_text("hidden too", encoding="utf-8")
    _files(tmp_path)
    xdg = Path(os.environ["XDG_RUNTIME_DIR"])
    ran: list[tuple[LaunchPlan, subprocess.CompletedProcess[bytes]]] = []

    async def body() -> None:
        with anyio.fail_after(90):
            async with _daemon(tmp_path, sock):
                plan = plan_worker_launch(
                    [
                        sys.executable,
                        "-I",
                        str(FAKE_WORKER),
                        "--socket",
                        str(sock),
                        "--planted",
                        str(planted),
                        "--home",
                        str(Path.home()),
                        "--runtime",
                        str(xdg),
                    ],  # fmt: skip
                    socket=sock,
                    config=tmp_path / "cim.toml",
                    limits=WorkerLimits(memory_max="512M", tasks_max=64),
                    credentials={"ANTHROPIC_API_KEY": FAKE_KEY},
                    invocation_id=new_invocation_id(),
                    bwrap=find_bwrap(),
                    host_env=dict(os.environ),
                    readable=[FAKE_WORKER],
                )
                done = await anyio.run_process(list(plan.argv), env=dict(plan.env), check=False)
                ran.append((plan, done))

    anyio.run(body)
    plan, done = ran[0]
    assert all(FAKE_KEY not in arg for arg in plan.argv)
    assert done.returncode == 0, done.stderr.decode()
    report = json.loads(done.stdout.decode())

    # It did its task through the broker.
    assert report["outcome"] == "completed", report["detail"]
    assert "from the sandbox" in report["tool_text"]
    # Everything but its own sessions and the tools is forbidden.
    assert set(report["forbidden"].values()) == {-32001}, report["forbidden"]
    assert report["other_session"] == -32001
    # The user's home and runtime folder are empty but for what it needs.
    assert report["planted"] == "hidden"
    assert not {planted.name, ".ssh", ".bashrc", ".config", ".env"} & set(report["home"])
    assert report["runtime"] == [runtime.name]
    assert report["socket_dir"] == ["broker.sock"]
    # Exactly the planned environment, with the credential passed in it, not on a command line.
    assert report["env"] == list(plan.server_env_names)
    assert report["credential_sha256"] == hashlib.sha256(FAKE_KEY.encode()).hexdigest()
    # Its own scope, which it cannot leave, and its own process list.
    assert report["cgroup"].endswith(f"/{plan.unit}.scope")
    assert report["cgroup_write"] != "moved"
    assert len(report["pids"]) <= 3, report["pids"]
    assert plan.unit is not None and scope_cgroup(plan.unit) is None

    events = _events(tmp_path)
    started = [e for e in events if isinstance(e, WorkerSessionStarted)]
    assert [e.scope for e in started] == [f"{plan.unit}.scope"]
    refused = [e for e in events if isinstance(e, ClientRefused)]
    assert {e.method for e in refused} >= {
        "connections.approve",
        "connections.connect",
        "connections.reload",
        "connections.review",
        "broker.stop",
    }
    assert {e.scope for e in refused} == {f"{plan.unit}.scope"}
    assert planted.read_text(encoding="utf-8") == "not for the worker"


def test_cim_worker_run_runs_the_worker_in_its_sandbox(tmp_path: Path, runtime: Path) -> None:
    """The real command, outer and inner. With no credential it fails at the first turn, after
    it reached the broker from inside its scope: the session says where it ran."""
    sock = runtime / "broker.sock"
    _files(tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CIM_"))}
    ran: list[subprocess.CompletedProcess[bytes]] = []

    async def body() -> None:
        with anyio.fail_after(90):
            async with _daemon(tmp_path, sock):
                done = await anyio.run_process(
                    [
                        sys.executable,
                        "-m",
                        "cim",
                        "worker",
                        "run",
                        "--task",
                        "What time?",
                        "--connections",
                        "fs",
                        "--config",
                        str(tmp_path / "cim.toml"),
                        "--socket",
                        str(sock),
                    ],  # fmt: skip
                    env=env,
                    check=False,
                )
                ran.append(done)

    anyio.run(body)
    done = ran[0]
    out, err = done.stdout.decode(), done.stderr.decode()
    assert done.returncode == 1, err
    assert "worker: error after 0 turns" in out and "no Claude API credentials" in out
    assert "cannot use an `ant auth login` profile" in err

    events = _events(tmp_path)
    started = [e for e in events if isinstance(e, WorkerSessionStarted)]
    assert len(started) == 1 and started[0].scope is not None
    assert started[0].scope.startswith("cim-worker-inv-")
    ended = [e for e in events if isinstance(e, WorkerSessionEnded)]
    assert [e.reason for e in ended] == ["error"]
    unit = started[0].scope.removesuffix(".scope")
    assert scope_cgroup(unit) is None
