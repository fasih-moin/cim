"""Serve the status board on localhost. The page polls /api/board.

Write endpoints (`POST /api/call`) are off unless ``demo=True``. Demo mode also
requires a per-run token and rejects unexpected Host/Origin (X1).

The Connections page (`/connections`, Phase 2) reads the broker daemon through
`cim.dashboard.connections`: `GET /api/connections` and `GET /api/connections/<id>`.
`POST /api/connections/<id>/connect|disconnect` is off unless ``actions=True``, and then needs
its own per-run token (header ``X-CIM-Token``) and the same Host/Origin checks. Approve is
not offered (decision D5).
"""

from __future__ import annotations

import json
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

from cim.dashboard.board import as_dict, read_board
from cim.dashboard.call_demo import (
    clear_demo,
    read_connected,
    run_demo_call,
    tamper_log,
)
from cim.dashboard.connections import ConnectionsSource, ConnectionsUnavailable
from cim.dashboard.connections_page import render_connections_page
from cim.dashboard.page import render_page
from cim.mcp.envelope import WARMUP

DETAIL = re.compile(r"^/api/connections/([a-z][a-z0-9-]{0,23})$")
ACTION = re.compile(r"^/api/connections/([a-z][a-z0-9-]{0,23})/(connect|disconnect)$")
MAX_BODY = 16 * 1024
PAGE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


def make_server(
    db: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    demo: bool = False,
    demo_token: str | None = None,
    connections: ConnectionsSource | None = None,
    actions: bool = False,
) -> ThreadingHTTPServer:
    """Bind a server that answers the page and the live JSON feed.

    When ``demo`` is False the board is read-only: ``POST /api/call`` returns 404.
    When ``demo`` is True a token is required on every write (header
    ``X-CIM-Demo-Token``, or query/body ``token``).
    """
    store = db
    token = (demo_token or "").strip() if demo else ""
    if demo and not token:
        token = secrets.token_urlsafe(18)
    actions_token = secrets.token_urlsafe(18) if actions else ""

    class Handler(BaseHTTPRequestHandler):
        def _send(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: object) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8", PAGE_HEADERS)

        def _connections_get(self, path: str) -> bool:
            """The Connections page and its reads; False when `path` is not one of them."""
            if path == "/connections":
                nonce = secrets.token_urlsafe(16)
                page = render_connections_page(nonce=nonce, token=actions_token, actions=actions)
                policy = (
                    f"default-src 'none'; script-src 'nonce-{nonce}'; "
                    f"style-src 'nonce-{nonce}'; connect-src 'self'; base-uri 'none'; "
                    "form-action 'none'; frame-ancestors 'none'"
                )
                headers = {**PAGE_HEADERS, "Content-Security-Policy": policy}
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", headers)
                return True
            if path == "/api/connections":
                if connections is None:
                    self._json(200, _no_source())
                else:
                    self._json(200, connections.overview())
                return True
            match = DETAIL.match(path)
            if match is None:
                return False
            if connections is None:
                self._json(503, {"error": "no broker socket configured"})
                return True
            try:
                self._json(200, connections.detail(match.group(1)))
            except ConnectionsUnavailable as exc:
                self._json(404 if exc.refused else 503, {"error": str(exc)})
            return True

        def _connections_post(self, path: str) -> bool:
            match = ACTION.match(path)
            if match is None:
                return False
            if not actions or connections is None:
                self._json(404, {"error": "dashboard actions are off; start it with --actions"})
                return True
            refused = _client_allowed(
                self.headers, listen_host=host, token=actions_token, header="X-CIM-Token"
            )
            if refused is not None:
                self._json(401, {"error": refused})
                return True
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > MAX_BODY:
                self._json(413, {"error": "request too large"})
                return True
            try:
                incoming = json.loads((self.rfile.read(length) if length else b"{}") or b"{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._json(400, {"error": "the body must be JSON"})
                return True
            reason = incoming.get("reason", "") if isinstance(incoming, dict) else ""
            cid, action = match.group(1), match.group(2)
            try:
                found = connections.act(
                    cid,
                    "connect" if action == "connect" else "disconnect",
                    reason if isinstance(reason, str) else "",
                )
            except ConnectionsUnavailable as exc:
                self._json(409 if exc.refused else 503, {"error": str(exc)})
                return True
            self._json(200, found)
            return True

        def do_GET(self) -> None:
            # M5: Host check on reads too (DNS rebinding must not see /api/board).
            refused = _host_allowed(self.headers, listen_host=host)
            if refused is not None:
                self.send_error(401, refused)
                return
            path = urlparse(self.path).path
            if self._connections_get(path):
                return
            connected = read_connected(store)
            if path in {"/", "/index.html"}:
                body = render_page(
                    read_board(store),
                    connected=connected,
                    demo=demo,
                    demo_token=token if demo else "",
                ).encode("utf-8")
                content_type = "text/html; charset=utf-8"
            elif path == "/api/board":
                payload = as_dict(read_board(store))
                payload["warmup"] = WARMUP
                payload["connected"] = connected
                payload["demo"] = demo
                body = json.dumps(payload).encode("utf-8")
                content_type = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if self._connections_post(path):
                return
            if path != "/api/call":
                self.send_error(404)
                return
            if not demo:
                self.send_error(404, "demo actions disabled; pass --demo")
                return
            refused = _client_allowed(self.headers, listen_host=host, token=token)
            if refused is not None:
                self.send_error(401, refused)
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            try:
                incoming = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                self.send_error(400)
                return
            action = "call"
            if isinstance(incoming, dict):
                raw_action = incoming.get("action")
                if isinstance(raw_action, str):
                    action = raw_action
                elif incoming.get("unusual") is True:
                    action = "change"
            if action == "clear":
                payload = clear_demo(store)
            elif action == "tamper":
                payload = tamper_log(store)
            else:
                unusual = action == "change"
                connect_only = action == "connect"
                payload = run_demo_call(store, unusual, connect_only=connect_only)
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer((host, port), Handler)
    server.cim_demo_token = token  # type: ignore[attr-defined]
    server.cim_actions_token = actions_token  # type: ignore[attr-defined]
    return server


def _no_source() -> dict[str, object]:
    return {
        "daemon": False,
        "error": "no broker socket configured (set XDG_RUNTIME_DIR or pass --socket)",
        "connections": [],
        "events": [],
    }


def _header(headers: object, name: str) -> str:
    items = getattr(headers, "items", None)
    if items is None:
        return ""
    want = name.lower()
    for key, value in items():
        if str(key).lower() == want:
            return str(value)
    return ""


def _host_allowed(headers: object, *, listen_host: str) -> str | None:
    """Return a refusal reason when Host is not a local listen name (M5)."""
    host = _header(headers, "Host")
    host_only = host.split(":", 1)[0].strip().lower()
    expected = {listen_host.lower(), "127.0.0.1", "localhost", "::1"}
    if host_only and host_only not in expected:
        return "invalid Host"
    return None


def _client_allowed(
    headers: object, *, listen_host: str, token: str, header: str = "X-CIM-Demo-Token"
) -> str | None:
    """Return a refusal reason, or None when the write is allowed."""
    refused = _host_allowed(headers, listen_host=listen_host)
    if refused is not None:
        return refused
    origin = _header(headers, "Origin").strip()
    if origin:
        origin_host = urlsplit(origin).hostname or ""
        if origin == "null" or origin_host.lower() not in {"127.0.0.1", "localhost", "::1"}:
            return "invalid Origin"
    provided = _header(headers, header).strip()
    if not provided or not secrets.compare_digest(provided, token):
        return "missing or wrong token"
    return None
