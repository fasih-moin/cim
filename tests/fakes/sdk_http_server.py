"""A real MCP SDK v2 server over Streamable HTTP, for the HTTP adapter tests.

usage: python sdk_http_server.py PORT   (serves http://127.0.0.1:PORT/mcp)

`headers` returns the HTTP request headers the server received, so a test can check what
the broker sent (for example its Authorization header).
"""

from __future__ import annotations

import sys

from mcp.server import MCPServer
from mcp.server.mcpserver import Context

server = MCPServer("cim-http-test", instructions="HTTP test server")


@server.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@server.tool()
def headers(ctx: Context) -> dict[str, str]:  # type: ignore[type-arg]
    """The headers of the HTTP request that carried this call."""
    request = ctx.request_context.request
    found = getattr(request, "headers", None)
    return {key.lower(): value for key, value in found.items()} if found is not None else {}


if __name__ == "__main__":
    server.run(transport="streamable-http", host="127.0.0.1", port=int(sys.argv[1]))
