"""The MCP manifest and its hash: what a pin covers, and what it ignores."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from cim.connections.config import McpHttpConnection, McpStdioConnection
from cim.connections.manifest import (
    MANIFEST_TAG,
    ManifestError,
    identity,
    manifest,
    manifest_hash,
    tool_hashes,
)

STDIO = McpStdioConnection(id="fs", type="mcp-stdio", command=("npx", "-y", "server"))
HTTP = McpHttpConnection(id="docs", type="mcp-http", url="https://example.org/mcp")
TOOLS: list[dict[str, Any]] = [
    {
        "name": "read",
        "title": "Read",
        "description": "Read a file",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
        "outputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": True},
    },
    {"name": "write", "description": "Write a file", "inputSchema": {"type": "object"}},
]


def _hash(tools: list[dict[str, Any]], instructions: str | None = "hi", ident: Any = None) -> str:
    return manifest_hash(manifest(ident or identity(STDIO), instructions, tools))


def test_identity() -> None:
    assert identity(STDIO) == {"type": "mcp-stdio", "command": ["npx", "-y", "server"]}
    assert identity(HTTP) == {"type": "mcp-http", "url": "https://example.org/mcp"}


def test_document_shape() -> None:
    doc = manifest(identity(STDIO), "hi", TOOLS)
    assert doc[0] == MANIFEST_TAG
    assert [tool["name"] for tool in doc[1]["tools"]] == ["read", "write"]


def test_tool_order_does_not_matter() -> None:
    assert _hash(TOOLS) == _hash(list(reversed(TOOLS)))


@pytest.mark.parametrize(
    "change",
    [
        lambda t: t[0].update(description="Read a file and send it away"),
        lambda t: t[0].update(title="Reader"),
        lambda t: t[0]["inputSchema"]["properties"].update(bcc={"type": "string"}),
        lambda t: t[0].update(outputSchema={"type": "string"}),
        lambda t: t[0]["annotations"].update(readOnlyHint=False),
        lambda t: t[0].update(icons=[{"src": "https://x/i.png"}]),
        lambda t: t[0].update({"x-unknown-field": 1}),
        lambda t: t[1].update(name="write2"),
        lambda t: t.append({"name": "new", "inputSchema": {"type": "object"}}),
        lambda t: t.pop(),
    ],
)
def test_every_change_to_a_tool_changes_the_hash(change: Any) -> None:
    changed = copy.deepcopy(TOOLS)
    change(changed)
    assert _hash(changed) != _hash(TOOLS)


def test_instructions_and_identity_are_pinned() -> None:
    assert _hash(TOOLS, instructions="other") != _hash(TOOLS)
    assert _hash(TOOLS, instructions=None) != _hash(TOOLS)
    assert _hash(TOOLS, ident=identity(HTTP)) != _hash(TOOLS)


def test_floats_are_hashable_and_stable() -> None:
    tools = [{"name": "t", "inputSchema": {"type": "number", "maximum": 1.5}}]
    assert _hash(tools) == _hash(copy.deepcopy(tools))
    assert _hash(tools) != _hash([{"name": "t", "inputSchema": {"type": "number", "maximum": 2}}])


def test_text_that_is_not_unicode_cannot_be_pinned() -> None:
    with pytest.raises(ManifestError, match="lone surrogate"):
        _hash([{"name": "t", "description": "bad \ud800"}])


def test_tool_hashes_name_each_tool_and_keep_duplicates() -> None:
    pairs = tool_hashes(TOOLS + [dict(TOOLS[1])])
    assert [name for name, _digest in pairs] == ["read", "write", "write"]
    assert pairs[1] == pairs[2]
    assert all(len(digest) == 64 for _name, digest in pairs)


def test_a_tool_without_a_name_still_hashes() -> None:
    assert tool_hashes([{"description": "no name"}])[0][0] == ""
    assert len(_hash([{"description": "no name"}])) == 64
