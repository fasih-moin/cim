"""MCP client adapters: the broker's end of one connection (design §4.3).

One `McpAdapter` per connected server, on the MCP SDK v2 `Client`:
- **Protocol negotiation:** `mode="auto"` sends `server/discover`. A 2026-07-28 server
  answers it; an older server errors and the SDK falls back to `initialize`. The era is part
  of the `Definition`.
- **Raw definitions:** the SDK drops fields it does not know from typed results, and a pin
  must cover every field the server sent. So the transport is wrapped in a *tee*. It notes the
  method of each outgoing request by id, and keeps the raw result of the newest request of
  each tracked method. A late reply to an older request (one that timed out) is dropped, never
  mistaken for the current one.
- **One call at a time per connection:** the broker runs a worker's calls in order, and the
  lock makes "the newest `tools/call` result" unambiguous.
- **No cache:** `tools/list` is always fetched fresh, so a pin re-check sees what the server
  says now.
- **No server-initiated input:** an `input_required` result (sampling, elicitation, roots in
  2026-07-28) is refused, never answered (`input_required_max_rounds=0`).
- **Tool-list changes:** the tee notes every `notifications/tools/list_changed`, so the broker
  can re-check the pin at once (`take_list_changed`). A legacy server sends it unasked; a
  2026-07-28 server sends it only on a `subscriptions/listen` stream, which `watching()` opens
  when the server says it announces changes.
- **Closing** ends the session, then runs the connection's close hook: kill the stdio
  server's scope and remove its HOME, or close the HTTP client, which the SDK leaves open.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from importlib.metadata import version
from types import TracebackType
from typing import IO, Any, Literal, Self

import anyio
import httpx2
from mcp import Client, InputRequiredRoundsExceededError, MCPError, StdioServerParameters
from mcp.client import Transport
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.client.subscriptions import SubscriptionLost
from mcp.shared.message import SessionMessage
from mcp.types import (
    CONNECTION_CLOSED,
    REQUEST_TIMEOUT,
    Implementation,
    JSONRPCError,
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
)
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from cim.common.scope import kill_scope, scope_cgroup, wait_empty
from cim.connections.sandbox import LaunchPlan

TRACKED = frozenset({"server/discover", "initialize", "tools/list", "tools/call"})
MAX_TOOLS = 1000
MAX_DEFINITION_BYTES = 2 * 1024 * 1024
MAX_PAGES = 100
STDERR_TAIL_BYTES = 4096
LISTEN_TIMEOUT_S = 10.0
TOOLS_LIST_CHANGED = "notifications/tools/list_changed"
SERVER_INFO_KEY = "io.modelcontextprotocol/serverInfo"

Era = Literal["modern", "legacy"]
Failure = Literal["timeout", "connection_lost", "protocol_error", "input_required_refused"]


class AdapterError(RuntimeError):
    """The server could not be connected to, or its definition cannot be used."""


@dataclass(frozen=True)
class Definition:
    """What the server says it is, raw: the input to a manifest and its pin."""

    era: Era
    protocol_version: str
    server_name: str
    server_version: str
    instructions: str | None
    tools: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class CallOutcome:
    """One `tools/call`: the raw result, or why there is none."""

    result: dict[str, Any] | None
    is_error: bool
    duration_ms: int
    failure: Failure | None = None
    code: int | None = None
    message: str = ""


class RawTee:
    """Raw results of tracked requests, as they came off the wire."""

    def __init__(self) -> None:
        self._methods: dict[str | int, str] = {}
        self._newest: dict[str, str | int] = {}
        self._results: dict[str, dict[str, Any]] = {}
        self.closed = False
        self.list_changed = False  # a notifications/tools/list_changed arrived since last taken

    def sent(self, item: SessionMessage) -> None:
        message = item.message
        if isinstance(message, JSONRPCRequest) and message.method in TRACKED:
            self._methods[message.id] = message.method
            self._newest[message.method] = message.id
            self._results.pop(message.method, None)

    def received(self, item: SessionMessage | Exception) -> None:
        if not isinstance(item, SessionMessage):
            return
        message = item.message
        if isinstance(message, JSONRPCNotification) and message.method == TOOLS_LIST_CHANGED:
            self.list_changed = True
            return
        if isinstance(message, JSONRPCResponse | JSONRPCError) and message.id is not None:
            method = self._methods.pop(message.id, None)
            if method is None or self._newest.get(method) != message.id:
                return  # untracked, or a late reply to an older request
            if isinstance(message, JSONRPCResponse):
                self._results[method] = message.result

    def take(self, method: str) -> dict[str, Any] | None:
        """The raw result of the newest `method` request, once."""
        return self._results.pop(method, None)


class _TeeRead:
    def __init__(self, inner: Any, tee: RawTee) -> None:
        self._inner = inner
        self._tee = tee

    async def receive(self) -> SessionMessage | Exception:
        try:
            item: SessionMessage | Exception = await self._inner.receive()
        except (anyio.EndOfStream, anyio.ClosedResourceError):
            self._tee.closed = True
            raise
        self._tee.received(item)
        return item

    def __aiter__(self) -> _TeeRead:
        return self

    async def __anext__(self) -> SessionMessage | Exception:
        try:
            return await self.receive()
        except anyio.EndOfStream:
            raise StopAsyncIteration from None

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def __aenter__(self) -> Self:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        result: bool | None = await self._inner.__aexit__(exc_type, exc_val, exc_tb)
        return result

    @property
    def last_context(self) -> Any:  # the SDK's dispatcher reads it if present
        return getattr(self._inner, "last_context", None)


class _TeeWrite:
    def __init__(self, inner: Any, tee: RawTee) -> None:
        self._inner = inner
        self._tee = tee

    async def send(self, item: SessionMessage, /) -> None:
        self._tee.sent(item)
        await self._inner.send(item)

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def __aenter__(self) -> Self:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        result: bool | None = await self._inner.__aexit__(exc_type, exc_val, exc_tb)
        return result


@asynccontextmanager
async def teed(transport: Transport, tee: RawTee) -> AsyncIterator[tuple[Any, Any]]:
    """`transport` with its messages shown to `tee` on the way through, unchanged."""
    async with transport as (read, write):
        yield _TeeRead(read, tee), _TeeWrite(write, tee)


CloseHook = Callable[[], Awaitable[None]]


class McpAdapter:
    """One live connection to one MCP server. Use as `async with adapter: ...`."""

    def __init__(
        self,
        transport: Callable[[], Transport],
        *,
        connect_timeout_s: float = 30.0,
        on_close: CloseHook | None = None,
        stderr: IO[str] | None = None,
    ) -> None:
        self._transport = transport
        self._connect_timeout_s = connect_timeout_s
        self._on_close = on_close
        self._stderr = stderr
        self._tee = RawTee()
        self._lock = anyio.Lock()
        self._stack: AsyncExitStack | None = None
        self._client: Client | None = None
        self._handshake: dict[str, Any] = {}
        self.listening = False  # a subscriptions/listen stream for tool-list changes is open

    async def __aenter__(self) -> Self:
        stack = AsyncExitStack()
        client = Client(
            teed(self._transport(), self._tee),
            mode="auto",
            cache=None,
            read_timeout_seconds=self._connect_timeout_s,
            input_required_max_rounds=0,
            client_info=Implementation(name="cim-broker", version=version("cim")),
        )
        try:
            self._client = await stack.enter_async_context(client)
        except BaseException as exc:
            await stack.aclose()
            await self._close_hook()
            if isinstance(exc, Exception):
                raise AdapterError(f"connect failed: {_describe(exc)}") from None
            raise
        self._stack = stack
        method = "server/discover" if self.era == "modern" else "initialize"
        self._handshake = self._tee.take(method) or {}
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        stack, self._stack, self._client = self._stack, None, None
        try:
            if stack is not None:
                # Not shielded: the SDK's task groups were opened outside any scope made here,
                # and anyio refuses to close them from inside one.
                await stack.aclose()
        finally:
            await self._close_hook()

    async def _close_hook(self) -> None:
        hook, self._on_close = self._on_close, None
        if hook is not None:
            with anyio.CancelScope(shield=True):
                await hook()

    @property
    def client(self) -> Client:
        if self._client is None:
            raise AdapterError("not connected")
        return self._client

    @property
    def era(self) -> Era:
        return "modern" if self.client.protocol_version in MODERN_PROTOCOL_VERSIONS else "legacy"

    @property
    def announces_changes(self) -> bool:
        """The server says it sends `notifications/tools/list_changed`."""
        capabilities = self._handshake.get("capabilities")
        tools = capabilities.get("tools") if isinstance(capabilities, dict) else None
        return isinstance(tools, dict) and tools.get("listChanged") is True

    @asynccontextmanager
    async def watching(self) -> AsyncIterator[None]:
        """Ask the server to announce tool-list changes while inside, where it can.

        A legacy server sends them unasked. A 2026-07-28 server sends them only on a
        `subscriptions/listen` stream; if it refuses or never acknowledges one, `listening`
        stays False and the broker's timer and pre-call re-checks still catch a change.
        """
        async with AsyncExitStack() as stack:
            if self.era == "modern" and self.announces_changes:
                with anyio.move_on_after(LISTEN_TIMEOUT_S):
                    try:
                        await stack.enter_async_context(self.client.listen(tools_list_changed=True))
                        self.listening = True
                    except (MCPError, SubscriptionLost, TimeoutError):
                        self.listening = False
            try:
                yield
            finally:
                self.listening = False

    def take_list_changed(self) -> bool:
        """Whether the server announced a tool-list change since the last call."""
        changed, self._tee.list_changed = self._tee.list_changed, False
        return changed

    @property
    def alive(self) -> bool:
        """False once the transport has ended: the server exited or the stream broke."""
        return self._client is not None and not self._tee.closed

    def stderr_tail(self) -> str:
        """The last few KB the stdio server wrote to stderr (empty for HTTP)."""
        if self._stderr is None:
            return ""
        self._stderr.flush()
        self._stderr.seek(0)
        return self._stderr.read()[-STDERR_TAIL_BYTES:]

    async def definition(self) -> Definition:
        """The server's identity, instructions and every tool, fetched now."""
        async with self._lock:
            client = self.client
            if self.era == "modern":
                try:
                    server = await client.session.send_discover(client.protocol_version)
                except MCPError as exc:
                    raise AdapterError(f"server/discover failed: {_describe(exc)}") from None
                except (anyio.BrokenResourceError, anyio.ClosedResourceError):
                    raise AdapterError("server/discover failed: the transport is closed") from None
                self._tee.take("server/discover")
                info = server.get("_meta", {}).get(SERVER_INFO_KEY, {})
            else:
                server = self._handshake
                info = server.get("serverInfo", {})
            tools = await self._all_tools(client)
        if not isinstance(info, dict):
            info = {}
        instructions = server.get("instructions")
        return Definition(
            era=self.era,
            protocol_version=client.protocol_version,
            server_name=_text(info.get("name")),
            server_version=_text(info.get("version")),
            instructions=instructions if isinstance(instructions, str) else None,
            tools=tools,
        )

    async def _all_tools(self, client: Client) -> tuple[dict[str, Any], ...]:
        tools: list[dict[str, Any]] = []
        size = 0
        cursor: str | None = None
        seen: set[str] = set()
        for _page in range(MAX_PAGES):
            try:
                await client.list_tools(cursor=cursor)
            except MCPError as exc:
                raise AdapterError(f"tools/list failed: {_describe(exc)}") from None
            except Exception as exc:  # a result the SDK could not accept
                raise AdapterError(f"tools/list result is invalid: {_describe(exc)}") from None
            raw = self._tee.take("tools/list")
            page = raw.get("tools") if raw is not None else None
            if not isinstance(page, list) or not all(isinstance(t, dict) for t in page):
                raise AdapterError("tools/list result has no list of tool objects")
            tools.extend(page)
            size += len(json.dumps(raw, ensure_ascii=False))
            if len(tools) > MAX_TOOLS or size > MAX_DEFINITION_BYTES:
                raise AdapterError(
                    f"definition too large: more than {MAX_TOOLS} tools or "
                    f"{MAX_DEFINITION_BYTES} bytes"
                )
            more = raw.get("nextCursor") if raw is not None else None
            if not isinstance(more, str) or not more:
                return tuple(tools)
            if more in seen:
                raise AdapterError("tools/list paging repeats a cursor")
            seen.add(more)
            cursor = more
        raise AdapterError(f"tools/list needs more than {MAX_PAGES} pages")

    async def call(
        self, tool: str, arguments: Mapping[str, Any] | None, *, timeout_s: float
    ) -> CallOutcome:
        """One `tools/call`. Never raises for what the server does; the outcome says it."""
        async with self._lock:
            client = self.client
            started = time.monotonic()
            failure: Failure | None = None
            code: int | None = None
            message = ""
            try:
                await client.call_tool(tool, dict(arguments or {}), read_timeout_seconds=timeout_s)
            except InputRequiredRoundsExceededError:
                failure, message = "input_required_refused", "the server asked for input"
            except MCPError as exc:
                code, message = exc.code, exc.error.message
                if exc.code == REQUEST_TIMEOUT:
                    failure = "timeout"
                elif exc.code == CONNECTION_CLOSED or self._tee.closed:
                    failure = "connection_lost"
                else:
                    failure = "protocol_error"
            except anyio.BrokenResourceError:
                failure, message = "connection_lost", "the transport is closed"
            elapsed = int((time.monotonic() - started) * 1000)
            raw = self._tee.take("tools/call")
        if failure is not None:
            raw = None
        is_error = raw is None or bool(raw.get("isError"))
        return CallOutcome(raw, is_error, elapsed, failure, code, message)


def stdio_adapter(plan: LaunchPlan, *, connect_timeout_s: float = 30.0) -> McpAdapter:
    """An adapter that launches `plan` and talks to it over stdin/stdout."""
    errlog = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
    params = StdioServerParameters(
        command=plan.argv[0],
        args=list(plan.argv[1:]),
        env=dict(plan.env),
        cwd=plan.cwd,
    )

    async def close() -> None:
        if plan.unit is not None:
            await anyio.to_thread.run_sync(_end_scope, plan.unit)
        if plan.home is not None:
            await anyio.to_thread.run_sync(shutil.rmtree, plan.home, True)

    return McpAdapter(
        lambda: stdio_client(params, errlog=errlog),
        connect_timeout_s=connect_timeout_s,
        on_close=close,
        stderr=errlog,
    )


def http_adapter(
    url: str,
    headers: Mapping[str, str],
    *,
    connect_timeout_s: float = 30.0,
    read_timeout_s: float = 300.0,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> McpAdapter:
    """An adapter for a Streamable HTTP server. `headers` may hold resolved secrets."""
    http = httpx2.AsyncClient(
        headers=dict(headers),
        timeout=httpx2.Timeout(connect_timeout_s, read=read_timeout_s),
        transport=transport,
    )

    async def close() -> None:
        await http.aclose()

    return McpAdapter(
        lambda: streamable_http_client(url, http_client=http),
        connect_timeout_s=connect_timeout_s,
        on_close=close,
    )


def _end_scope(unit: str) -> None:
    cgroup = scope_cgroup(unit)
    if cgroup is not None:
        kill_scope(cgroup, unit)
        wait_empty(cgroup)


def _describe(exc: BaseException) -> str:
    if isinstance(exc, MCPError):
        return f"{exc.error.message} (code {exc.code})"
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(_describe(inner) for inner in exc.exceptions)
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _text(value: object) -> str:
    return value if isinstance(value, str) and value else "unknown"
