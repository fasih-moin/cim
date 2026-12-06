"""The evidence key and content HMACs (design §5.2, decision D3).

Every broker event's full payload, before redaction, is committed by
`HMAC-SHA256(evidence key, canonical JSON of the payload)`.
- **Why keyed:** a plain SHA-256 of a payload that held a low-entropy secret (a password)
  would let anyone holding the log confirm a guess offline. With the key, that needs the key.
- **Where the key lives:** outside the store, by default `~/.config/cim/evidence.key`
  (`$XDG_CONFIG_HOME`), mode 0600. It is created on first use and refused if group or others
  can read it.
- **What it does and does not do:** the key is **not** needed to verify the hash chain
  (`cim log verify`). It is only needed to prove that a given full payload (for example, from
  a worker transcript) is the one that was logged (`verify_content`).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cim.common.schema.canonical import canonical_json
from cim.mcp.inventory import hashable

KEY_BYTES = 32
KEY_FILE = "evidence.key"


class EvidenceKeyError(RuntimeError):
    """The evidence key cannot be read, created or trusted. The message says why."""


def default_key_path(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    base = source.get("XDG_CONFIG_HOME", "").strip()
    root = Path(base) if base else Path(source.get("HOME", "~")).expanduser() / ".config"
    return root / "cim" / KEY_FILE


def load_or_create_key(path: Path) -> bytes:
    """The key at `path`, created (0600, in a 0700 folder) if there is none yet."""
    if path.exists():
        info = path.stat()
        if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise EvidenceKeyError(f"{path} can be read by others; run: chmod 600 {path}")
        text = path.read_text(encoding="ascii").strip()
        try:
            key = bytes.fromhex(text)
        except ValueError:
            raise EvidenceKeyError(f"{path} does not hold a hex key") from None
        if len(key) != KEY_BYTES:
            raise EvidenceKeyError(f"{path} must hold {KEY_BYTES} bytes, not {len(key)}")
        return key
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = secrets.token_bytes(KEY_BYTES)
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another process created it first: use theirs
        return load_or_create_key(path)
    with os.fdopen(handle, "w", encoding="ascii") as out:
        out.write(key.hex() + "\n")
    return key


def content_hmac(key: bytes, payload: Any) -> str:
    """HMAC-SHA256 over the canonical JSON of `payload` (decimals as text, as when hashing)."""
    text = canonical_json(hashable(payload))
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_content(key: bytes, payload: Any, expected: str) -> bool:
    """True if `payload` is the full payload a stored event's `content.hmac_sha256` commits to."""
    return hmac.compare_digest(content_hmac(key, payload), expected)
