"""The MCP manifest: what a connection's pin covers (design §5.1).

```
["cim-mcp-manifest/1",
 {"identity": {"type": "mcp-stdio", "command": [...]} | {"type": "mcp-http", "url": "..."},
  "instructions": "<server instructions>" | null,
  "tools": [<every tool object exactly as the server sent it, sorted>]}]
```

The hash is SHA-256 over Phase 1's canonical JSON (`cim.common.schema.canonical`).
- **Every field of every tool is covered**: `name`, `title`, `description`, `inputSchema`,
  `outputSchema`, `annotations`, `icons`, `_meta`, and any field CIM has never heard of. The
  model sees the definition, and a flipped annotation changes how a client treats a tool
  (OWASP MCP cheat sheet).
- **Order does not matter:** tools are sorted by name, then by their canonical text, so two
  tools with one name still sort the same way every time.
- **Not covered:** the server's version (a version bump that changes no definition is not
  drift) and `tools/list` paging or caching fields (`nextCursor`, `ttlMs`, ...), which are
  transport detail.
- **Decimal numbers** become strings first (`cim.mcp.inventory.hashable`), because floats are
  not allowed in hashed payloads.
- **Text that is not valid Unicode** (a lone surrogate) cannot be hashed. That is a
  `ManifestError`, and the broker does not connect what it cannot pin.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from cim.common.schema.canonical import canonical_json
from cim.connections.config import McpHttpConnection, McpStdioConnection
from cim.mcp.inventory import hashable

MANIFEST_TAG = "cim-mcp-manifest/1"


class ManifestError(ValueError):
    """The definition cannot be pinned (for example, text that is not valid Unicode)."""


def identity(connection: McpStdioConnection | McpHttpConnection) -> dict[str, Any]:
    """What the server is: its type and its exact command line or URL (references unresolved)."""
    if isinstance(connection, McpStdioConnection):
        return {"type": connection.type, "command": list(connection.command)}
    return {"type": connection.type, "url": connection.url}


def _canonical(value: Any) -> str:
    try:
        return canonical_json(hashable(value))
    except ValueError as exc:
        raise ManifestError(str(exc)) from None


def _sort_key(tool: Mapping[str, Any]) -> tuple[str, str]:
    name = tool.get("name")
    return (name if isinstance(name, str) else "", _canonical(tool))


def manifest(
    ident: Mapping[str, Any], instructions: str | None, tools: Sequence[Mapping[str, Any]]
) -> list[Any]:
    """The manifest document. `tools` are the raw objects from `tools/list`, every page."""
    ordered = sorted(tools, key=_sort_key)
    return [
        MANIFEST_TAG,
        {
            "identity": dict(ident),
            "instructions": instructions,
            "tools": [hashable(dict(tool)) for tool in ordered],
        },
    ]


def manifest_hash(document: Sequence[Any]) -> str:
    """SHA-256 hex of the manifest's canonical JSON."""
    return hashlib.sha256(_canonical(list(document)).encode("utf-8")).hexdigest()


def tool_hashes(tools: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """`(name, sha256)` for every tool, sorted, so a review can say which tool changed.

    A list, not a dict: a server that lists one name twice keeps both entries.
    """
    pairs = []
    for tool in sorted(tools, key=_sort_key):
        name = tool.get("name")
        digest = hashlib.sha256(_canonical(dict(tool)).encode("utf-8")).hexdigest()
        pairs.append((name if isinstance(name, str) else "", digest))
    return pairs
