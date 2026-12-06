"""The Connections page's data: everything comes from the broker daemon, over its socket.

The dashboard holds no connection, server or credential of its own, and never reads the store
for this page: the daemon is the only path, as it is for the CLI. Each call opens one short
socket connection from the dashboard's request thread.

- `overview()`: is a daemon running, every connection's state, and the latest events.
- `detail(id)`: one connection's state, thresholds, findings at its last read, recent events.
- `act(id, action)`: `connect` or `disconnect` (with the owner's reason). There is no
  `approve`: re-trusting a definition needs the full review in a terminal (decision D5).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import anyio

from cim.connections.client import BrokerClient, BrokerClientError

FEED = 40  # events in the overview's live feed
RECENT = 20  # events in a connection's panel
MAX_REASON = 200

Action = Literal["connect", "disconnect"]


class ConnectionsUnavailable(RuntimeError):
    """No daemon answered, or it refused; the message says which."""

    def __init__(self, message: str, *, refused: bool = False) -> None:
        super().__init__(message)
        self.refused = refused


async def _ask(path: Path, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
    async with BrokerClient.connect(path) as client:
        return [await client.request(method, params) for method, params in calls]


@dataclass(frozen=True)
class ConnectionsSource:
    """The daemon at `socket`."""

    socket: Path

    def _call(self, *calls: tuple[str, dict[str, Any]]) -> list[Any]:
        try:
            return anyio.run(_ask, self.socket, list(calls))
        except BrokerClientError as exc:
            raise ConnectionsUnavailable(str(exc), refused=exc.code != -1) from None

    def overview(self) -> dict[str, Any]:
        """The page's live state. Without a daemon it says so instead of failing."""
        try:
            status, states, feed = self._call(
                ("broker.status", {}),
                ("connections.list", {}),
                ("connections.history", {"limit": FEED}),
            )
        except ConnectionsUnavailable as exc:
            return {"daemon": False, "error": str(exc), "connections": [], "events": []}
        return {
            "daemon": True,
            "broker": {key: status[key] for key in ("pid", "sessions", "store")},
            "connections": states,
            "events": feed,
        }

    def detail(self, cid: str) -> dict[str, Any]:
        state, history = self._call(
            ("connections.status", {"id": cid}),
            ("connections.history", {"id": cid, "limit": RECENT}),
        )
        discovered = [h for h in history if h["event"]["event"] == "connection.discovered"]
        findings = discovered[-1]["event"].get("findings", []) if discovered else []
        return {"state": state, "findings": findings, "events": history}

    def act(self, cid: str, action: Action, reason: str = "") -> dict[str, Any]:
        if action == "connect":
            (state,) = self._call(("connections.connect", {"id": cid}))
        else:
            detail = f"dashboard: {reason.strip()[:MAX_REASON]}" if reason.strip() else "dashboard"
            (state,) = self._call(("connections.disconnect", {"id": cid, "detail": detail}))
        found: dict[str, Any] = {"state": state}
        if state.get("status") == "quarantined":
            found["next"] = f"Review and approve it in a terminal: cim connections review {cid}"
        return found
