"""`cim broker serve | status | stop` through the CLI (no connections: no sandbox needed)."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from cim.cli import app

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep the evidence key and anchors out of the real home folder."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    (tmp_path / "cim.toml").write_text('[store]\npath = "store.sqlite"\n', encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    return tmp_path


def test_serve_status_and_stop(home: Path) -> None:
    sock = home / "run" / "broker.sock"
    served: list[Result] = []
    serve_args = ["broker", "serve", "--config", str(home / "cim.toml"), "--socket", str(sock)]
    thread = threading.Thread(target=lambda: served.append(runner.invoke(app, serve_args)))
    thread.start()
    deadline = time.monotonic() + 20
    while not sock.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    status = runner.invoke(app, ["broker", "status", "--socket", str(sock)])
    assert status.exit_code == 0, status.output
    assert "broker: running" in status.output and "connections: none" in status.output
    stopped = runner.invoke(app, ["broker", "stop", "--socket", str(sock)])
    assert stopped.exit_code == 0 and "stopping" in stopped.output
    thread.join(timeout=20)
    assert served and served[0].exit_code == 0, served[0].output if served else "no result"
    assert "serving on" in served[0].output and "broker: stopped" in served[0].output
    assert (home / "config" / "cim" / "evidence.key").exists()
    assert (home / "state" / "cim" / "anchors.jsonl").exists()  # anchored at shutdown


def test_serve_refuses_a_broken_config_and_a_second_daemon(home: Path) -> None:
    broken = home / "broken.toml"
    broken.write_text("[nope]\n", encoding="utf-8")
    sock = home / "run" / "broker.sock"
    bad = runner.invoke(app, ["broker", "serve", "--config", str(broken), "--socket", str(sock)])
    assert bad.exit_code == 2 and "unknown section" in bad.output
    with socket.socket(socket.AF_UNIX) as other:  # someone already listens on the socket
        other.bind(str(sock))
        other.listen(1)
        args = ["broker", "serve", "--config", str(home / "cim.toml"), "--socket", str(sock)]
        second = runner.invoke(app, args)
    assert second.exit_code == 2 and "already listening" in second.output


@pytest.mark.parametrize("command", ["serve", "status", "stop"])
def test_no_runtime_folder_and_no_socket(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("CIM_BROKER_SOCKET", raising=False)
    result = runner.invoke(app, ["broker", command])
    assert result.exit_code == 2 and "XDG_RUNTIME_DIR" in result.output


def test_stop_without_a_daemon(tmp_path: Path) -> None:
    result = runner.invoke(app, ["broker", "stop", "--socket", str(tmp_path / "none.sock")])
    assert result.exit_code == 1 and "no broker daemon" in result.output
