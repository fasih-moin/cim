"""Redaction for stored event payloads (design §5.2).

The event log keeps a redacted, size-capped copy of every payload. The full payload is
committed only through its HMAC (`cim.connections.evidence`). Three kinds of redaction apply:

- **By key**, only inside free-form trees (tool arguments and results), whose keys come from
  servers and the model. A key that looks secret (`password`, `api_key`, `Authorization`,
  `session_id`, ...) has its whole value replaced. Event fields are never redacted by key: an
  event's own `input_tokens` is a count, not a token.
- **By pattern**, in every text value: private keys, Anthropic/OpenAI/GitHub/AWS/Slack/Google
  keys, JWTs and bearer tokens become `[REDACTED:<rule>]`. The families follow gitleaks;
  patterns are heuristics and cannot prove text clean.
- **By value**, in every text value: each secret the broker resolved from a `${secret:NAME}`
  reference becomes `[REDACTED:secret]`.

Caps: a string keeps its first 2 KiB, a list or object its first 100 items, a tree 24
levels. Each cut is marked in place, and `truncated` says that one happened. `redactions`
lists where, as `$.path` (by key) or `$.path:rule` (by pattern or value).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

SECRET_KEY = re.compile(
    r"pass(word|wd)?|secret|token|api[-_]?key|authori[sz]ation|cookie|private[-_]?key|"
    r"session[-_]?id|credential",
    re.IGNORECASE,
)
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
            re.DOTALL,
        ),
    ),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*", re.IGNORECASE)),
)
MAX_STRING_BYTES = 2048
MAX_ITEMS = 100
MAX_DEPTH = 24
MIN_SECRET_CHARS = 4  # shorter "secrets" would redact ordinary text


@dataclass
class Redactor:
    """Redacts values, collecting where it did and whether it cut anything."""

    secrets: tuple[str, ...] = ()
    redactions: list[str] = field(default_factory=list)
    truncated: bool = False

    @classmethod
    def for_secrets(cls, secrets: Iterable[str]) -> Redactor:
        usable = {s for s in secrets if isinstance(s, str) and len(s) >= MIN_SECRET_CHARS}
        return cls(secrets=tuple(sorted(usable, key=len, reverse=True)))

    def _note(self, where: str) -> None:
        if where not in self.redactions:
            self.redactions.append(where)

    def text(self, value: str, path: str) -> str:
        """Pattern and value redaction, then the length cap."""
        for secret in self.secrets:
            if secret in value:
                value = value.replace(secret, "[REDACTED:secret]")
                self._note(f"{path}:secret")
        for rule, pattern in PATTERNS:
            value, count = pattern.subn(f"[REDACTED:{rule}]", value)
            if count:
                self._note(f"{path}:{rule}")
        data = value.encode("utf-8")
        if len(data) > MAX_STRING_BYTES:
            kept = data[:MAX_STRING_BYTES].decode("utf-8", "ignore")
            value = f"{kept}…[+{len(data) - len(kept.encode('utf-8'))} bytes]"
            self.truncated = True
        return value

    def tree(self, value: Any, path: str, depth: int = 0) -> Any:
        """A free-form JSON tree: key redaction too, and caps on size and depth."""
        if depth > MAX_DEPTH:
            self.truncated = True
            return "[cut: nested too deep]"
        if isinstance(value, str):
            return self.text(value, path)
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for index, (key, item) in enumerate(value.items()):
                if index == MAX_ITEMS:
                    out["[cut]"] = f"+{len(value) - MAX_ITEMS} keys"
                    self.truncated = True
                    break
                where = _join(path, str(key))
                if SECRET_KEY.search(str(key)) and item is not None:
                    out[str(key)] = "[REDACTED:key]"
                    self._note(where)
                else:
                    out[str(key)] = self.tree(item, where, depth + 1)
            return out
        if isinstance(value, list):
            kept = [
                self.tree(item, f"{path}[{i}]", depth + 1)
                for i, item in enumerate(value[:MAX_ITEMS])
            ]
            if len(value) > MAX_ITEMS:
                kept.append(f"[cut: +{len(value) - MAX_ITEMS} items]")
                self.truncated = True
            return kept
        return value  # numbers, booleans, null


def _join(path: str, key: str) -> str:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        return f"{path}.{key}"
    return f"{path}[{json.dumps(key, ensure_ascii=False)}]"
