"""The evidence key and content HMACs."""

from __future__ import annotations

from pathlib import Path

import pytest

from cim.connections.evidence import (
    EvidenceKeyError,
    content_hmac,
    default_key_path,
    load_or_create_key,
    verify_content,
)


def test_key_is_created_private_and_then_reused(tmp_path: Path) -> None:
    path = tmp_path / "cfg" / "cim" / "evidence.key"
    key = load_or_create_key(path)
    assert len(key) == 32
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert load_or_create_key(path) == key


@pytest.mark.parametrize(
    ("content", "mode", "message"),
    [
        ("00" * 32, 0o644, "can be read by others"),
        ("not hex", 0o600, "does not hold a hex key"),
        ("00" * 8, 0o600, "must hold 32 bytes"),
    ],
)
def test_untrusted_keys_are_refused(tmp_path: Path, content: str, mode: int, message: str) -> None:
    path = tmp_path / "evidence.key"
    path.write_text(content, encoding="ascii")
    path.chmod(mode)
    with pytest.raises(EvidenceKeyError, match=message):
        load_or_create_key(path)


def test_default_key_path() -> None:
    assert default_key_path({"XDG_CONFIG_HOME": "/x"}) == Path("/x/cim/evidence.key")
    assert default_key_path({"HOME": "/home/u"}) == Path("/home/u/.config/cim/evidence.key")


def test_hmac_is_keyed_canonical_and_verifiable() -> None:
    key, other = b"k" * 32, b"o" * 32
    payload = {"b": 1, "a": [1.5, "x"]}
    mac = content_hmac(key, payload)
    assert mac == content_hmac(key, {"a": [1.5, "x"], "b": 1})  # key order does not matter
    assert mac != content_hmac(other, payload)
    assert mac != content_hmac(key, {"b": 2, "a": [1.5, "x"]})
    assert verify_content(key, payload, mac)
    assert not verify_content(other, payload, mac)
