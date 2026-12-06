"""`cim connections ...` against a real daemon on a socket, with a real connections.toml.

The daemon runs in the test's event loop; each command runs in a worker thread, as a separate
process would.
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from test_connection_broker import FakeAdapters
from typer.testing import CliRunner, Result

from cim.cli import app
from cim.common.store import BaselineStore
from cim.connections.broker import Broker
from cim.connections.client import BrokerClient, BrokerClientError
from cim.connections.config import load_connections
from cim.connections.daemon import serve_broker
from cim.connections.eventlog import EventLog, verify_log
from cim.connections.events import ConnectionAdded, ConnectionRemoved, Disconnected
from cim.skills.corpus import default_root

runner = CliRunner()


@dataclass
class Setup:
    folder: Path
    sock: Path
    broker: Broker

    @property
    def cim_toml(self) -> Path:
        return self.folder / "cim.toml"

    async def cli(self, *args: str, socket: bool = True) -> Result:
        extra = ["--socket", str(self.sock)] if socket else []
        return await anyio.to_thread.run_sync(lambda: runner.invoke(app, [*args, *extra]))

    def events(self, kind: type) -> list[Any]:
        return [r.event for r in self.broker.log.records() if isinstance(r.event, kind)]


def _files(folder: Path) -> None:
    skill = folder / "skills" / "word-count"
    shutil.copytree(default_root() / "word-count", skill)
    (folder / "cim.toml").write_text('[store]\npath = "store.sqlite"\n', encoding="utf-8")
    (folder / "connections.toml").write_text(
        "# the owner's connections\n"
        '[[connection]]\nid = "fs"\ntype = "mcp-stdio"\ncommand = ["fake"]\n\n'
        f'[[connection]]\nid = "wc"\ntype = "skill"\npath = "{skill}"\n',
        encoding="utf-8",
    )


@asynccontextmanager
async def running(folder: Path) -> AsyncIterator[Setup]:
    _files(folder)
    run = folder / "run"
    run.mkdir(mode=0o700)
    db = folder / "store.sqlite"
    adapters = FakeAdapters(db)
    connections = folder / "connections.toml"
    initial = load_connections(connections)
    with BaselineStore(db) as store:
        broker_box: list[Broker] = []

        def kind(cid: str) -> Any:  # as serve() does: the broker's config once it exists
            config = broker_box[0].config if broker_box else initial
            return (
                "skill" if cid in config.ids and config.get(cid).type == "skill" else "mcp_server"
            )

        log = EventLog(store, key=b"k" * 32, artefact_type=kind, secrets=adapters.secrets)
        async with Broker.running(initial, log, adapters) as broker:
            broker_box.append(broker)
            stop, ready = anyio.Event(), anyio.Event()
            async with anyio.create_task_group() as group:
                group.start_soon(
                    lambda: serve_broker(
                        broker,
                        socket_path=run / "broker.sock",
                        store_path=db,
                        anchors_path=folder / "anchors.jsonl",
                        stop=stop,
                        ready=ready,
                        reload=lambda: load_connections(connections),
                    )
                )
                await ready.wait()
                yield Setup(folder, run / "broker.sock", broker)
                stop.set()
    assert verify_log(db).ok


def _run(body: Any) -> None:
    anyio.run(body)


def test_the_owner_connects_reviews_approves_and_disconnects(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            listed = await s.cli("connections", "list")
            assert listed.exit_code == 0, listed.output
            assert listed.output.splitlines()[0].split()[:3] == ["ID", "TYPE", "STATUS"]
            assert "fs " in listed.output and "disconnected" in listed.output

            connected = await s.cli("connections", "connect", "fs")
            assert connected.exit_code == 0
            assert "fs: quarantined (awaiting_first_approval)" in connected.output
            assert "cim connections review fs" in connected.output

            review = await s.cli("connections", "review", "fs")
            assert review.exit_code == 0 and "tool echo" in review.output
            command = review.output.strip().splitlines()[-1].split(": ", 1)[1]
            assert command.startswith("cim connections approve fs --manifest ")
            manifest = command.split()[-1]

            wrong = await s.cli("connections", "approve", "fs", "--manifest", "abc")
            assert wrong.exit_code == 1 and "full manifest hash" in wrong.output
            approved = await s.cli("connections", "approve", "fs", "--manifest", manifest)
            assert approved.exit_code == 0 and "fs: connected" in approved.output

            status = await s.cli("connections", "status", "fs", "--events", "5")
            assert status.exit_code == 0
            assert f"pin: {manifest}" in status.output
            assert "thresholds: idle_timeout_s=900" in status.output
            assert "findings at the last read: 0" in status.output
            assert "connection.connected" in status.output

            gone = await s.cli("connections", "disconnect", "fs", "--reason", "done for today")
            assert gone.exit_code == 0 and "fs: disconnected" in gone.output
            assert s.events(Disconnected)[-1].detail == "done for today"

            ghost = await s.cli("connections", "status", "ghost")
            assert ghost.exit_code == 1 and "no connection 'ghost'" in ghost.output

    _run(body)


def test_add_and_remove_edit_the_file_and_the_daemon_logs_it(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            assert [e.connection for e in s.events(ConnectionAdded)] == ["fs", "wc"]  # at start
            config = ["--config", str(s.cim_toml)]
            added = await s.cli(
                "connections", "add", "time", "--type", "mcp-stdio",
                "--command", "uvx mcp-server-time --local-timezone 'Europe/London'",
                "--env", "TZ=UTC", "--tool", "get_current_time", *config,
            )  # fmt: skip
            assert added.exit_code == 0, added.output
            assert "logged: added time" in added.output
            entry = load_connections(s.folder / "connections.toml").get("time")
            assert entry.command[-1] == "Europe/London"  # type: ignore[union-attr]
            assert entry.tools == ("get_current_time",)  # type: ignore[union-attr]
            assert "# the owner's connections" in (s.folder / "connections.toml").read_text()
            assert s.events(ConnectionAdded)[-1].connection == "time"

            again = await s.cli("connections", "add", "time", "--type", "skill", *config)
            assert again.exit_code == 2 and "already a connection" in again.output
            bad = await s.cli("connections", "add", "x", "--type", "mcp-stdio", "--env", "NOEQ")
            assert bad.exit_code == 2 and "NAME=VALUE" in bad.output

            await s.cli("connections", "connect", "fs")
            review = await s.broker.review("fs")
            await s.broker.approve("fs", review.manifest_hash)
            removed = await s.cli("connections", "remove", "fs", *config)
            assert removed.exit_code == 0, removed.output
            assert "logged: removed fs" in removed.output
            dropped = [e for e in s.events(Disconnected) if e.connection == "fs"][-1]
            assert (dropped.reason, dropped.detail) == ("manual", "removed from connections.toml")
            assert s.events(ConnectionRemoved)[-1].connection == "fs"
            listed = await s.cli("connections", "list")
            assert "fs " not in listed.output and "time" in listed.output
            assert len(list(s.folder.glob("connections.toml.*.bak"))) == 2

    _run(body)


def test_watch_prints_each_event_as_it_happens(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            results: list[Result] = []

            async def watch() -> None:
                results.append(await s.cli("connections", "watch", "--count", "3"))

            async with anyio.create_task_group() as group:
                group.start_soon(watch)
                await anyio.sleep(0.5)  # subscribed
                await s.broker.connect("fs")
            output = results[0].output.splitlines()
            assert results[0].exit_code == 0
            assert [line.split()[1] for line in output] == [
                "connection.connect_requested",
                "connection.discovered",
                "connection.quarantined",
            ]
            assert "reason=awaiting_first_approval" in output[-1]
            assert all(line.split()[2] == "fs" for line in output)

    _run(body)


@pytest.mark.parametrize(
    "args",
    [
        ["connections", "list"],
        ["connections", "status", "fs"],
        ["connections", "connect", "fs"],
        ["connections", "watch"],
    ],
)
def test_without_a_daemon_commands_say_so(tmp_path: Path, args: list[str]) -> None:
    result = runner.invoke(app, [*args, "--socket", str(tmp_path / "none.sock")])
    assert result.exit_code == 1 and "no broker daemon" in result.output


def test_add_without_a_daemon_edits_and_says_the_log_follows(tmp_path: Path) -> None:
    _files(tmp_path)
    result = runner.invoke(
        app,
        [
            "connections", "add", "docs", "--type", "mcp-http",
            "--url", "https://docs.example.com/mcp",
            "--header", "Authorization=Bearer ${secret:DOCS_TOKEN}",
            "--config", str(tmp_path / "cim.toml"), "--socket", str(tmp_path / "none.sock"),
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "the daemon logs the change when it next starts" in result.output
    assert load_connections(tmp_path / "connections.toml").ids == ("fs", "wc", "docs")
    removed = runner.invoke(
        app,
        ["connections", "remove", "nope", "--config", str(tmp_path / "cim.toml")],
    )
    assert removed.exit_code == 2 and "no connection 'nope'" in removed.output


def test_history_and_reload_refuse_what_they_cannot_do(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s, BrokerClient.connect(s.sock) as client:
            for method, params, code in [
                ("connections.history", {"id": "ghost"}, -32000),
                ("connections.history", {"id": "fs", "limit": 0}, -32602),
                ("connections.history", {"id": "fs", "limit": 501}, -32602),
            ]:
                with pytest.raises(BrokerClientError) as caught:
                    await client.request(method, params)
                assert caught.value.code == code, (method, params)
            (s.folder / "connections.toml").write_text("[nope]\n", encoding="utf-8")
            with pytest.raises(BrokerClientError, match="connections.toml not reloaded"):
                await client.request("connections.reload")
            assert {state.id for state in s.broker.registry} == {"fs", "wc"}  # unchanged

    _run(body)
