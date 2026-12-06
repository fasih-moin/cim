"""`connections.toml`: validation, paths, secrets rules, thresholds and its place in cim.toml."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import pytest

from cim.common.config import parse_config
from cim.connections.config import (
    ConnectionsError,
    McpHttpConnection,
    McpStdioConnection,
    SkillConnection,
    Thresholds,
    check_url,
    load_connections,
    parse_connections,
)

ROOT = Path(__file__).resolve().parents[2]


def _stdio(**extra: Any) -> dict[str, Any]:
    return {"id": "fs", "type": "mcp-stdio", "command": ["server", "--flag"], **extra}


def _parse(*items: dict[str, Any], **top: Any) -> Any:
    return parse_connections({"connection": list(items), **top}, source=Path("/cfg/c.toml"))


def test_example_file_parses_and_its_paths_exist() -> None:
    parsed = load_connections(ROOT / "connections.example.toml", required=True)
    assert parsed.ids == ("fs", "word-count")
    fs = parsed.get("fs")
    assert isinstance(fs, McpStdioConnection)
    assert fs.network is False
    assert fs.limits.memory_max == "512M"
    assert parsed.thresholds("fs").idle_timeout_s == 600
    assert parsed.thresholds("word-count").idle_timeout_s == 900
    skill = parsed.get("word-count")
    assert isinstance(skill, SkillConnection)
    assert (skill.path / "SKILL.md").is_file()


def test_missing_file_is_no_connections_unless_required(tmp_path: Path) -> None:
    assert load_connections(tmp_path / "none.toml").connections == ()
    with pytest.raises(ConnectionsError, match="no such file"):
        load_connections(tmp_path / "none.toml", required=True)


def test_invalid_toml_is_reported(tmp_path: Path) -> None:
    bad = tmp_path / "c.toml"
    bad.write_text("[[connection]\n", encoding="utf-8")
    with pytest.raises(ConnectionsError, match="not valid TOML"):
        load_connections(bad)


def test_relative_paths_follow_the_file_and_home_is_expanded() -> None:
    parsed = _parse(
        _stdio(cwd="work", writable=["out", "/abs"], command=["srv", "~/data", "x~/y"]),
        {"id": "sk", "type": "skill", "path": "skills/one"},
    )
    fs = parsed.get("fs")
    assert isinstance(fs, McpStdioConnection)
    assert fs.cwd == Path("/cfg/work")
    assert fs.writable == (Path("/cfg/out"), Path("/abs"))
    assert fs.command == ("srv", str(Path("~/data").expanduser()), "x~/y")
    assert parsed.get("sk").source == "/cfg/skills/one"


@pytest.mark.parametrize(
    ("items", "message"),
    [
        ([_stdio(comand=["x"])], r"connection\[fs\]\.comand: unknown key"),
        ([_stdio(id="Bad_Id")], r"connection\[Bad_Id\]\.id"),
        ([_stdio(id="a" * 25)], r"connection\[a{25}\]\.id"),
        ([_stdio(), _stdio()], "connection ids must be unique: fs"),
        ([{"id": "x", "type": "ftp"}], "does not match any of the expected tags"),
        ([_stdio(command=[])], r"connection\[fs\]\.command"),
        ([_stdio(command=[" "])], "program"),
        ([_stdio(tools=[])], "at least one"),
        ([_stdio(tools=["a", "a"])], "listed twice: a"),
        ([_stdio(env={"1BAD": "x"})], "environment variable names"),
        ([_stdio(limits={"memory_max": "lots"})], r"limits\.memory_max"),
        ([_stdio(thresholds={"idle_timeout_s": 0})], r"thresholds\.idle_timeout_s"),
        ([_stdio(thresholds={"idle_timeot_s": 5})], r"thresholds\.idle_timeot_s: unknown key"),
        ([_stdio(thresholds={"recheck": "never"})], r"thresholds\.recheck"),
    ],
)
def test_invalid_connections_are_refused_with_their_place(
    items: list[dict[str, Any]], message: str
) -> None:
    with pytest.raises(ConnectionsError, match=message):
        _parse(*items)


def test_unknown_top_level_key_and_non_array_connection() -> None:
    with pytest.raises(ConnectionsError, match="unknown section or key: server"):
        parse_connections({"server": {}})
    with pytest.raises(ConnectionsError, match="array of tables"):
        parse_connections({"connection": {"id": "x"}})


@pytest.mark.parametrize(
    "env",
    [
        {"GITHUB_TOKEN": "ghp_literal"},
        {"API_KEY": "abc"},
        {"DB_PASSWORD": "pw"},
        {"MY_SECRET": "s"},
        {"AWS_CREDENTIALS": "c"},
    ],
)
def test_secret_looking_env_values_must_be_references(env: dict[str, str]) -> None:
    with pytest.raises(ConnectionsError, match="looks like a secret"):
        _parse(_stdio(env=env))
    name = next(iter(env))
    parsed = _parse(_stdio(env={name: "${secret:VALUE}", "PLAIN": "ok"}))
    fs = parsed.get("fs")
    assert isinstance(fs, McpStdioConnection)
    assert fs.env[name] == "${secret:VALUE}"


def test_malformed_reference_in_env_is_refused() -> None:
    with pytest.raises(ConnectionsError, match="the name must match"):
        _parse(_stdio(env={"X": "${secret:lower}"}))


def _http(**extra: Any) -> dict[str, Any]:
    return {"id": "docs", "type": "mcp-http", "url": "https://mcp.example.org/mcp", **extra}


def test_http_connection_headers() -> None:
    parsed = _parse(_http(headers={"Authorization": "Bearer ${secret:DOCS}", "X-Team": "cim"}))
    docs = parsed.get("docs")
    assert isinstance(docs, McpHttpConnection)
    assert docs.source == "https://mcp.example.org/mcp"
    with pytest.raises(ConnectionsError, match="looks like a secret"):
        _parse(_http(headers={"Authorization": "Bearer literal"}))
    with pytest.raises(ConnectionsError, match="looks like a secret"):
        _parse(_http(headers={"Cookie": "a=b"}))
    with pytest.raises(ConnectionsError, match="transport sets itself"):
        _parse(_http(headers={"Mcp-Protocol-Version": "2026-07-28"}))
    with pytest.raises(ConnectionsError, match="HTTP tokens"):
        _parse(_http(headers={"Bad Header": "x"}))


@pytest.mark.parametrize(
    "url",
    [
        "https://mcp.example.org/mcp",
        "http://127.0.0.1:9000/mcp",
        "http://localhost:9000/mcp",
        "http://[::1]:9000/mcp",
    ],
)
def test_allowed_urls(url: str) -> None:
    check_url(url)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://mcp.example.org/mcp", "only allowed to a loopback host"),
        ("http://10.0.0.5/mcp", "only allowed to a loopback host"),
        ("ftp://host/x", "must start with https://"),
        ("https:///nohost", "must name a host"),
        ("https://user:pw@host/mcp", "must not carry credentials"),
    ],
)
def test_refused_urls(url: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_url(url)
    with pytest.raises(ConnectionsError, match=message):
        _parse(_http(url=url))


def test_thresholds_merge_over_defaults() -> None:
    parsed = _parse(
        _stdio(thresholds={"calls_per_minute": 5, "on_suspicious_result": "withhold"}),
        defaults={"idle_timeout_s": 120},
    )
    merged = parsed.thresholds("fs")
    assert merged == Thresholds(
        idle_timeout_s=120, calls_per_minute=5, on_suspicious_result="withhold"
    )


def test_unknown_default_is_refused() -> None:
    with pytest.raises(ConnectionsError, match=r"defaults\.idle: unknown key"):
        _parse(_stdio(), defaults={"idle": 1})


def test_get_unknown_id_raises_key_error() -> None:
    with pytest.raises(KeyError):
        _parse(_stdio()).get("nope")


def test_cim_toml_names_the_connections_file(tmp_path: Path) -> None:
    source = tmp_path / "etc" / "cim.toml"
    named = parse_config({"connections": {"file": "conn/c.toml"}}, source=source)
    assert named.connections_path == tmp_path / "etc" / "conn" / "c.toml"
    beside = parse_config({}, source=source)
    assert beside.connections_path == tmp_path / "etc" / "connections.toml"
    assert parse_config({}).connections_path == Path("connections.toml")


def test_cim_example_toml_still_parses() -> None:
    text = (ROOT / "cim.example.toml").read_text(encoding="utf-8")
    config = parse_config(tomllib.loads(text), source=ROOT / "cim.example.toml")
    assert config.connections_path == ROOT / "connections.toml"


def test_nul_in_command_is_refused() -> None:
    with pytest.raises(ConnectionsError, match="NUL"):
        _parse(_stdio(command=["srv", "a\x00b"]))


def test_unreadable_file_is_reported(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root can read a file whatever its mode")
    locked = tmp_path / "c.toml"
    locked.write_text("", encoding="utf-8")
    locked.chmod(0)
    try:
        with pytest.raises(ConnectionsError, match="cannot read"):
            load_connections(locked)
    finally:
        locked.chmod(0o600)


def test_a_connection_that_is_not_a_table_is_refused() -> None:
    with pytest.raises(ConnectionsError, match=r"connection\[0\]"):
        parse_connections({"connection": [1]})


def test_tools_none_means_every_approved_tool() -> None:
    built = McpStdioConnection(id="fs", type="mcp-stdio", command=("srv",), tools=None)
    assert built.tools is None
