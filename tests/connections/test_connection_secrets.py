"""`${secret:NAME}` references: parsing, lookup order, `.env` files, and never showing values."""

from __future__ import annotations

from pathlib import Path

import pytest

from cim.connections.secrets import (
    Resolved,
    SecretError,
    SecretSource,
    check_references,
    parse_dotenv,
    references,
    resolve,
)


def test_references_in_order_without_repeats() -> None:
    value = "Bearer ${secret:TOKEN_A} and ${secret:B2} and ${secret:TOKEN_A}"
    assert references(value) == ("TOKEN_A", "B2")
    assert references("no references here") == ()


@pytest.mark.parametrize(
    "value",
    ["${secret:lower}", "${secret:}", "${secret:1ABC}", "${secret:A B}", "x ${secret:OPEN"],
)
def test_malformed_references_are_refused(value: str) -> None:
    with pytest.raises(SecretError):
        check_references(value)


def test_resolve_from_environment_before_dotenv() -> None:
    source = SecretSource(
        env={"CIM_SECRET_TOKEN": "from-env"},
        dotenv={"CIM_SECRET_TOKEN": "from-file", "CIM_SECRET_OTHER": "other"},
    )
    resolved = resolve("a=${secret:TOKEN} b=${secret:OTHER}", source)
    assert resolved.text == "a=from-env b=other"
    assert resolved.secrets == ("from-env", "other")
    assert resolved.names == ("TOKEN", "OTHER")


def test_missing_and_empty_secrets_are_named_not_shown() -> None:
    source = SecretSource(env={"CIM_SECRET_EMPTY": ""}, dotenv={})
    with pytest.raises(SecretError) as caught:
        resolve("${secret:MISSING} ${secret:EMPTY}", source)
    assert "CIM_SECRET_MISSING" in str(caught.value)
    assert "CIM_SECRET_EMPTY" in str(caught.value)


def test_resolved_values_never_appear_in_repr_or_str() -> None:
    resolved = resolve("Bearer ${secret:T}", SecretSource(env={"CIM_SECRET_T": "s3cr3t-value"}))
    assert isinstance(resolved, Resolved)
    assert "s3cr3t-value" not in repr(resolved)
    assert "s3cr3t-value" not in str(resolved)
    assert "s3cr3t-value" not in repr(SecretSource(env={"CIM_SECRET_T": "s3cr3t-value"}))


def test_value_without_references_resolves_to_itself() -> None:
    resolved = resolve("plain", SecretSource())
    assert (resolved.text, resolved.secrets) == ("plain", ())


def test_parse_dotenv() -> None:
    text = """
# a comment
CIM_SECRET_A=alpha
export CIM_SECRET_B = "two words"
CIM_SECRET_C='single'
EMPTY=

"""
    assert parse_dotenv(text) == {
        "CIM_SECRET_A": "alpha",
        "CIM_SECRET_B": "two words",
        "CIM_SECRET_C": "single",
        "EMPTY": "",
    }


@pytest.mark.parametrize("line", ["no equals sign", "1BAD=x", "=value", "bad key=x"])
def test_dotenv_bad_line_names_its_number_not_its_content(line: str) -> None:
    with pytest.raises(SecretError) as caught:
        parse_dotenv(f"OK=1\n{line}\n")
    assert "line 2" in str(caught.value)
    assert line not in str(caught.value)


def test_load_reads_dotenv_file_when_present(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("CIM_SECRET_X=from-dotenv\n", encoding="utf-8")
    source = SecretSource.load(env={}, dotenv_path=dotenv)
    assert source.lookup("X") == "from-dotenv"
    assert SecretSource.load(env={}, dotenv_path=tmp_path / "absent").lookup("X") is None
