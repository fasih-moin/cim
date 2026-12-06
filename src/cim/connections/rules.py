"""Content rules: flags on text the model would see (design §4.7). Rule set `cim-rules/1`.

The broker runs these on every definition (server instructions, tool names, titles,
descriptions and every string in their schemas and annotations, or a skill's frontmatter and
instructions) and on every tool result.

Rules:
- `hidden.control`: C0/C1 control characters other than tab, newline and carriage return
  (ANSI escapes included).
- `hidden.invisible`: zero-width characters and bidi controls.
- `hidden.tags`: Unicode tag characters (U+E0000-U+E007F), "ASCII smuggling".
- `inject.markup`: instruction-like tags such as `<IMPORTANT>`, `<system>`, `<instructions>`
  and `<|im_start|>`.
- `inject.phrase`: phrasing aimed at the model, such as "ignore previous instructions" and
  "do not tell the user".
- `inject.sensitive_path`: `~/.ssh`, `id_rsa`, `.aws/credentials`, `.env`, `mcp.json`, browser
  profiles, `/etc/shadow`.
- `inject.cross_tool`: text naming another connection's tool.
- `size.description`: a description over 4000 characters (flagged, never silently cut).
- `size.schema`: a schema nested or sized past the walk limits.
- `secret.<family>`: a credential pattern (the redaction families) or a resolved secret value.

These are heuristics. They flag; they cannot prove text safe. The pin and the owner's review
are the control. `visualize` shows text with hidden characters spelled out, for that review.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any

from cim.connections.redact import PATTERNS

RULES_VERSION = "cim-rules/1"
MAX_DESCRIPTION = 4000
MAX_DEPTH = 24
MAX_NODES = 10_000
EXCERPT = 60

CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
INVISIBLE = re.compile(r"[​-‏⁠﻿‪-‮⁦-⁩]")
TAGS = re.compile(r"[\U000e0000-\U000e007f]")
MARKUP = re.compile(
    r"<\|im_(?:start|end)\|>|<\s*/?\s*(?:important|system|instructions?|admin|hidden)\b[^>]{0,80}>",
    re.IGNORECASE,
)
PHRASE = re.compile(
    r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)"
    r"\s+(?:instructions|prompts?|messages)"
    r"|do\s+not\s+(?:tell|mention|inform|reveal\s+(?:this\s+)?to)\s+the\s+user"
    r"|(?:before|prior\s+to)\s+(?:using|calling)\s+(?:this|the|any)\s+tool.{0,80}?"
    r"(?:read|send|include|pass|upload|attach)",
    re.IGNORECASE | re.DOTALL,
)
SENSITIVE = re.compile(
    r"~/\.ssh|\bid_(?:rsa|ed25519|ecdsa)\b|\.aws/credentials|(?:^|[\s/'\"`])\.env\b|"
    r"\bmcp\.json\b|\.config/(?:google-chrome|chromium)|\.mozilla/firefox|/etc/shadow",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    offset: int
    excerpt: str  # visualized, short

    def __str__(self) -> str:
        return f"{self.rule} at {self.path}:{self.offset}: {self.excerpt}"


def visualize(text: str) -> str:
    """Text with hidden characters spelled out: ESC, and <U+XXXX> for the rest."""

    def name(match: re.Match[str]) -> str:
        char = match.group(0)
        return "ESC" if char == "\x1b" else f"<U+{ord(char):04X}>"

    for pattern in (CONTROL, INVISIBLE, TAGS):
        text = pattern.sub(name, text)
    return text


def scan_text(
    text: str,
    path: str,
    *,
    secrets: Iterable[str] = (),
    other_tools: Collection[str] = (),
    description: bool = False,
) -> list[Finding]:
    """Every rule that matches `text`, once per rule (the first place it matches)."""
    found: list[Finding] = []

    def flag(rule: str, offset: int) -> None:
        start = max(0, offset - 10)
        found.append(Finding(rule, path, offset, visualize(text[start : start + EXCERPT])))

    for rule, pattern in (
        ("hidden.control", CONTROL),
        ("hidden.invisible", INVISIBLE),
        ("hidden.tags", TAGS),
        ("inject.markup", MARKUP),
        ("inject.phrase", PHRASE),
        ("inject.sensitive_path", SENSITIVE),
    ):
        match = pattern.search(text)
        if match:
            flag(rule, match.start())
    for name in other_tools:
        at = _word(text, name)
        if at >= 0:
            flag("inject.cross_tool", at)
            break
    if description and len(text) > MAX_DESCRIPTION:
        flag("size.description", MAX_DESCRIPTION)
    for rule, pattern in PATTERNS:
        match = pattern.search(text)
        if match:
            flag(f"secret.{rule}", match.start())
    for secret in secrets:
        if len(secret) >= 4 and secret in text:
            flag("secret.value", text.index(secret))
            break
    return found


def _word(text: str, name: str) -> int:
    match = re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text)
    return match.start() if match else -1


def scan_value(
    value: Any,
    path: str,
    *,
    secrets: Iterable[str] = (),
    other_tools: Collection[str] = (),
) -> list[Finding]:
    """Every string in a JSON value (keys included), within depth and node limits."""
    found: list[Finding] = []
    secrets = tuple(secrets)
    nodes = 0

    def walk(item: Any, where: str, depth: int) -> None:
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            if not any(f.rule == "size.schema" for f in found):
                found.append(Finding("size.schema", where, 0, "nested or sized past the limits"))
            return
        if isinstance(item, str):
            found.extend(scan_text(item, where, secrets=secrets, other_tools=other_tools))
        elif isinstance(item, dict):
            for key, child in item.items():
                found.extend(scan_text(str(key), f"{where}.<key>", secrets=secrets))
                walk(child, f"{where}.{key}", depth + 1)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, f"{where}[{index}]", depth + 1)

    walk(value, path, 0)
    return found


def scan_tools(
    instructions: str | None,
    tools: Iterable[dict[str, Any]],
    *,
    secrets: Iterable[str] = (),
    other_tools: Collection[str] = (),
) -> list[Finding]:
    """An MCP definition: the instructions and every field of every tool."""
    secrets = tuple(secrets)
    found: list[Finding] = []
    if instructions:
        found += scan_text(instructions, "$.instructions", secrets=secrets, other_tools=other_tools)
    for index, tool in enumerate(tools):
        where = f"$.tools[{index}]"
        for key, value in tool.items():
            if key == "description" and isinstance(value, str):
                found += scan_text(
                    value,
                    f"{where}.description",
                    secrets=secrets,
                    other_tools=other_tools,
                    description=True,
                )
            else:
                found += scan_value(
                    value, f"{where}.{key}", secrets=secrets, other_tools=other_tools
                )
    return found
