"""The dashboard's Connections page and API, against a real daemon and a real HTTP server."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import anyio
import pytest
from test_connection_cli import running

from cim.connections.events import Disconnected
from cim.dashboard.board import read_board
from cim.dashboard.connections import ConnectionsSource
from cim.dashboard.connections_page import render_connections_page
from cim.dashboard.page import render_page
from cim.dashboard.serve import make_server


@contextmanager
def dashboard(
    db: Path, source: ConnectionsSource | None, *, actions: bool = False
) -> Iterator[tuple[str, ThreadingHTTPServer]]:
    server = make_server(db, "127.0.0.1", 0, connections=source, actions=actions)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", server
    finally:
        server.shutdown()
        server.server_close()


def http(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    request = Request(url, data=body, method=method, headers=headers or {})
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, dict(response.headers), response.read()
    except HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


async def get(url: str, **kwargs: Any) -> tuple[int, dict[str, str], bytes]:
    return await anyio.to_thread.run_sync(lambda: http(url, **kwargs))


def _run(body: Any) -> None:
    anyio.run(body)


def test_the_page_is_locked_down_and_builds_nothing_from_markup(tmp_path: Path) -> None:
    with dashboard(tmp_path / "store.sqlite", None) as (base, _server):
        status, headers, body = http(base + "/connections")
    page = body.decode("utf-8")
    assert status == 200
    nonce = re.search(r"script-src 'nonce-([^']+)'", headers["Content-Security-Policy"])
    assert nonce is not None
    assert f'<script nonce="{nonce.group(1)}">' in page
    assert f'<style nonce="{nonce.group(1)}">' in page
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY" and headers["X-Content-Type-Options"] == "nosniff"
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page  # textContent only
    assert '<meta name="cim-token"' not in page and "Read-only" in page
    assert "Approve" not in page  # re-trust stays in the terminal (D5)


def test_the_token_is_on_the_page_only_with_actions() -> None:
    page = render_connections_page(nonce="n", token='t"<>', actions=True)
    assert '<meta name="cim-token" content="t&quot;&lt;&gt;">' in page
    assert '<meta name="cim-token"' not in render_connections_page(
        nonce="n", token="t", actions=False
    )


def test_the_board_links_to_the_page(tmp_path: Path) -> None:
    assert 'href="/connections"' in render_page(read_board(tmp_path / "none.sqlite"))


def test_the_api_shows_the_daemons_connections_and_events(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            s.broker.adapters.flags["fs"] = ["--poison"]  # type: ignore[attr-defined]
            await s.broker.connect("fs")
            with dashboard(tmp_path / "store.sqlite", ConnectionsSource(s.sock)) as (base, _):
                status, _h, raw = await get(base + "/api/connections")
                found = json.loads(raw)
                assert status == 200 and found["daemon"] is True
                assert found["broker"]["sessions"] == 0
                states = {c["id"]: c for c in found["connections"]}
                assert states["fs"]["status"] == "quarantined"
                assert states["fs"]["status_reason"] == "suspicious_definition"
                kinds = [e["event"]["event"] for e in found["events"]]
                assert kinds[0] == "connection.added" and kinds[-1] == "connection.quarantined"

                status, _h, raw = await get(base + "/api/connections/fs")
                detail = json.loads(raw)
                assert status == 200
                assert detail["state"]["thresholds"]["idle_timeout_s"] == 900
                assert any("inject." in f for f in detail["findings"])  # the poisoned echo
                assert detail["events"][-1]["event"]["event"] == "connection.quarantined"

                assert (await get(base + "/api/connections/ghost"))[0] == 404
                assert (await get(base + "/api/connections/Not-An-Id"))[0] == 404

    _run(body)


def test_actions_are_off_by_default(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            with dashboard(tmp_path / "store.sqlite", ConnectionsSource(s.sock)) as (base, _):
                status, _h, raw = await get(
                    base + "/api/connections/fs/connect", method="POST", body=b"{}"
                )
                assert status == 404 and "--actions" in json.loads(raw)["error"]
            assert s.broker.state("fs").status.value == "disconnected"

    _run(body)


def test_connect_and_disconnect_need_the_token_and_a_local_origin(tmp_path: Path) -> None:
    async def body() -> None:
        async with running(tmp_path) as s:
            source = ConnectionsSource(s.sock)
            with dashboard(tmp_path / "store.sqlite", source, actions=True) as (base, server):
                token = server.cim_actions_token  # type: ignore[attr-defined]
                url = base + "/api/connections/fs/connect"
                good = {"X-CIM-Token": token, "Content-Type": "application/json"}
                for headers in (
                    {},
                    {"X-CIM-Token": "wrong"},
                    {**good, "Origin": "https://evil.example"},
                    {**good, "Origin": "null"},
                    {**good, "Host": "evil.example"},
                ):
                    status, _h, _raw = await get(url, method="POST", body=b"{}", headers=headers)
                    assert status == 401, headers
                assert s.broker.state("fs").status.value == "disconnected"  # nothing happened

                local = {**good, "Origin": base}
                status, _h, raw = await get(url, method="POST", body=b"{}", headers=local)
                found = json.loads(raw)
                assert status == 200 and found["state"]["status"] == "quarantined"
                assert found["next"] == (
                    "Review and approve it in a terminal: cim connections review fs"
                )
                reason = json.dumps({"reason": "  checking the page  "}).encode()
                status, _h, raw = await get(
                    base + "/api/connections/fs/disconnect", method="POST", body=reason,
                    headers=local,
                )  # fmt: skip
                assert status == 200 and json.loads(raw)["state"]["status"] == "disconnected"
                assert s.events(Disconnected)[-1].detail == "dashboard: checking the page"

                ghost = base + "/api/connections/ghost/connect"
                assert (await get(ghost, method="POST", body=b"{}", headers=local))[0] == 409
                bad = await get(url, method="POST", body=b"not json", headers=local)
                assert bad[0] == 400
                huge = await get(url, method="POST", body=b"x" * 20_000, headers=local)
                assert huge[0] == 413

    _run(body)


def test_without_a_daemon_the_page_says_so(tmp_path: Path) -> None:
    gone = ConnectionsSource(tmp_path / "none.sock")
    with dashboard(tmp_path / "store.sqlite", gone, actions=True) as (base, server):
        found = json.loads(http(base + "/api/connections")[2])
        assert found["daemon"] is False and "no broker daemon" in found["error"]
        assert http(base + "/api/connections/fs")[0] == 503
        token = server.cim_actions_token  # type: ignore[attr-defined]
        posted = http(
            base + "/api/connections/fs/connect",
            method="POST",
            body=b"{}",
            headers={"X-CIM-Token": token},
        )
        assert posted[0] == 503
    with dashboard(tmp_path / "store.sqlite", None, actions=True) as (base, _server):
        assert "no broker socket" in json.loads(http(base + "/api/connections")[2])["error"]
        assert http(base + "/api/connections/fs")[0] == 503
        assert http(base + "/api/connections/fs/connect", method="POST", body=b"{}")[0] == 404


@pytest.mark.parametrize("path", ["/connections", "/api/connections"])
def test_reads_refuse_a_foreign_host(tmp_path: Path, path: str) -> None:
    with dashboard(tmp_path / "store.sqlite", None) as (base, _server):
        assert http(base + path, headers={"Host": "evil.example"})[0] == 401
