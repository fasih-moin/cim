"""A client of the broker daemon (`cim.connections.daemon`).

`BrokerClient.connect(path)` opens a request connection: each `request` sends one JSON-RPC
request and reads its one response. `events(path)` opens a separate connection that
subscribes and then yields each broker event as it is recorded.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
from anyio.abc import SocketStream
from anyio.streams.buffered import BufferedByteReceiveStream

from cim.connections.daemon import MAX_FRAME

CLOSED = "the broker daemon closed the connection"


class BrokerClientError(RuntimeError):
    """The daemon answered with an error, or could not be reached."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class BrokerClient:
    def __init__(self, stream: SocketStream) -> None:
        self._stream = stream
        self._reader = BufferedByteReceiveStream(stream)
        self._ids = itertools.count(1)

    @classmethod
    @asynccontextmanager
    async def connect(cls, path: Path) -> AsyncIterator[BrokerClient]:
        try:
            stream = await anyio.connect_unix(path)
        except OSError as exc:
            raise BrokerClientError(
                -1, f"no broker daemon at {path} ({exc.strerror or exc})"
            ) from None
        async with stream:
            yield cls(stream)

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        rid = next(self._ids)
        message = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        try:
            await self._stream.send((json.dumps(message) + "\n").encode("utf-8"))
        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
            raise BrokerClientError(-1, CLOSED) from None
        reply = await _read(self._reader)
        if "error" in reply:
            error = reply["error"]
            raise BrokerClientError(int(error.get("code", -1)), str(error.get("message", "")))
        return reply.get("result")


async def events(path: Path) -> AsyncIterator[dict[str, Any]]:
    """Every broker event from now on, as `{"ts": ..., "event": {...}}`."""
    async with BrokerClient.connect(path) as client:
        await client.request("events.subscribe")
        while True:
            try:
                note = await _read(client._reader)
            except BrokerClientError:
                return
            if note.get("method") == "events.event":
                yield dict(note.get("params") or {})


async def _read(reader: BufferedByteReceiveStream) -> dict[str, Any]:
    try:
        line = await reader.receive_until(b"\n", MAX_FRAME)
    except (anyio.EndOfStream, anyio.IncompleteRead, anyio.BrokenResourceError):
        raise BrokerClientError(-1, CLOSED) from None
    found = json.loads(line)
    if not isinstance(found, dict):
        raise BrokerClientError(-1, "the broker daemon sent something that is not a message")
    return found
