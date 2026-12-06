"""Redaction of stored payloads: by key in free-form trees, by pattern and value everywhere."""

from __future__ import annotations

import pytest

from cim.connections import redact as redact_module
from cim.connections.redact import Redactor

# Fake credentials that only look real, so the patterns match them. The marked lines are
# allowed by gitleaks; no other line is.
SAMPLES = {
    "anthropic_key": "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123",
    "openai_key": "sk-proj-abcdefghijklmnopqrstuvwxyz0123",
    "github_token": "ghp_" + "a" * 36,
    "aws_access_key": "AKIAABCDEFGHIJKLMNOP",  # gitleaks:allow (fake)
    "slack_token": "xoxb-1234567890-abcdefgh",  # gitleaks:allow (fake)
    "google_api_key": "AIza" + "B" * 35,
    "jwt": "eyJhbGciOiJI.eyJzdWIiOiIx.c2lnbmF0dXJl",  # gitleaks:allow (fake)
    "bearer": "Bearer abcdefghijklmnopqrstuvwxyz",
    "private_key": "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----",
}


@pytest.mark.parametrize(("rule", "sample"), sorted(SAMPLES.items()))
def test_patterns_redact_every_secret_family(rule: str, sample: str) -> None:
    redactor = Redactor()
    out = redactor.text(f"before {sample} after", "$.x")
    assert sample not in out
    assert f"[REDACTED:{rule}]" in out
    assert out.startswith("before ") and out.endswith(" after")
    assert redactor.redactions == [f"$.x:{rule}"]


def test_known_secret_values_are_redacted_longest_first() -> None:
    redactor = Redactor.for_secrets(["abc", "s3cr3t", "s3cr3t-longer"])  # "abc" is too short
    out = redactor.text("x s3cr3t-longer y s3cr3t z abc", "$.t")
    assert out == "x [REDACTED:secret] y [REDACTED:secret] z abc"
    assert redactor.redactions == ["$.t:secret"]


def test_keys_are_redacted_only_in_trees() -> None:
    redactor = Redactor()
    tree = {
        "path": "/x",
        "password": "pw",
        "api_key": 12345,
        "Authorization": "Bearer short",
        "nested": {"session_id": "abc", "fine": [{"token": "t"}]},
        "empty_secret": None,
    }
    out = redactor.tree(tree, "$.args")
    assert out == {
        "path": "/x",
        "password": "[REDACTED:key]",
        "api_key": "[REDACTED:key]",
        "Authorization": "[REDACTED:key]",
        "nested": {"session_id": "[REDACTED:key]", "fine": [{"token": "[REDACTED:key]"}]},
        "empty_secret": None,
    }
    assert redactor.redactions == [
        "$.args.password",
        "$.args.api_key",
        "$.args.Authorization",
        "$.args.nested.session_id",
        "$.args.nested.fine[0].token",
    ]
    assert Redactor().text("input_tokens", "$.f") == "input_tokens"  # text alone never by key


def test_odd_keys_get_a_quoted_path() -> None:
    redactor = Redactor()
    redactor.tree({"x-api-key": "v"}, "$.args")
    assert redactor.redactions == ['$.args["x-api-key"]']


def test_caps_on_strings_lists_objects_and_depth() -> None:
    redactor = Redactor()
    long = redactor.text("é" * 2000, "$.s")  # 4000 bytes
    assert long.startswith("é" * 1024) and long.endswith("…[+1952 bytes]")
    items = redactor.tree(list(range(150)), "$.l")
    assert items[:100] == list(range(100)) and items[100] == "[cut: +50 items]"
    keys = redactor.tree({f"k{i}": i for i in range(120)}, "$.d")
    assert len(keys) == 101 and keys["[cut]"] == "+20 keys"
    deep: object = "leaf"
    for _ in range(redact_module.MAX_DEPTH + 5):
        deep = [deep]
    assert "[cut: nested too deep]" in repr(redactor.tree(deep, "$.deep"))
    assert redactor.truncated


def test_numbers_and_booleans_pass_through() -> None:
    assert Redactor().tree({"n": 3, "b": True, "z": None}, "$") == {"n": 3, "b": True, "z": None}
