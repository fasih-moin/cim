"""`cim connections add | remove` edits: the owner's text kept, one entry changed, or nothing."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from cim.connections.config import load_connections
from cim.connections.editing import (
    EditError,
    add_connection,
    remove_connection,
    render_entry,
)

FILE = """\
# My connections. This comment must survive every edit.
[defaults]
idle_timeout_s = 600

[[connection]]
id = "fs"            # the filesystem server
type = "mcp-stdio"
command = ["npx", "-y", "server-filesystem"]

[connection.thresholds]
calls_per_minute = 10

# the docs server
[[connection]]
id = "docs"
type = "mcp-http"
url = "https://docs.example.com/mcp"
headers = { Authorization = "Bearer ${secret:DOCS_TOKEN}" }
"""


@pytest.fixture
def toml(tmp_path: Path) -> Path:
    path = tmp_path / "connections.toml"
    path.write_text(FILE, encoding="utf-8")
    path.chmod(0o640)
    return path


def test_entries_render_as_toml_that_reads_back_the_same() -> None:
    entry = {
        "type": "mcp-stdio",
        "id": "odd",
        "command": ["sh", "-c", 'echo "quoted" \\ back\tslash ünïcode'],
        "env": {"TOKEN": "${secret:T}", "MODE": "a=b"},
        "network": True,
        "tools": [],
        "thresholds": {"calls_per_minute": 5},
    }
    text = render_entry(entry)
    assert text.splitlines()[:3] == ["[[connection]]", 'id = "odd"', 'type = "mcp-stdio"']
    assert tomllib.loads(text)["connection"][0] == entry


def test_add_appends_one_block_keeps_the_text_and_backs_up(toml: Path) -> None:
    backup = add_connection(toml, {"id": "wc", "type": "skill", "path": "skills/wc"})
    text = toml.read_text(encoding="utf-8")
    assert text.startswith(FILE)  # every byte of the owner's file, comments included
    assert text.endswith('[[connection]]\nid = "wc"\ntype = "skill"\npath = "skills/wc"\n')
    assert backup is not None and backup.read_text(encoding="utf-8") == FILE
    assert backup.name.startswith("connections.toml.") and backup.suffix == ".bak"
    assert toml.stat().st_mode & 0o777 == 0o640
    assert load_connections(toml).ids == ("fs", "docs", "wc")


def test_quick_edits_never_overwrite_an_older_backup(toml: Path) -> None:
    backups = [
        add_connection(toml, {"id": "a", "type": "skill", "path": "/a"}),
        add_connection(toml, {"id": "b", "type": "skill", "path": "/b"}),
        remove_connection(toml, "a"),
    ]
    assert len({b for b in backups if b is not None}) == 3
    assert backups[0] is not None and backups[0].read_text(encoding="utf-8") == FILE


def test_add_creates_a_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "new" / "connections.toml"
    assert add_connection(path, {"id": "wc", "type": "skill", "path": "/x"}) is None
    assert load_connections(path).ids == ("wc",)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"id": "fs", "type": "skill", "path": "/x"}, "already a connection 'fs'"),
        ({"id": "bad", "type": "mcp-stdio"}, "command"),
        ({"id": "Bad Id", "type": "skill", "path": "/x"}, "Bad Id"),
        ({"id": "web", "type": "mcp-http", "url": "http://example.com/mcp"}, "https"),
        (
            {
                "id": "leak",
                "type": "mcp-http",
                "url": "https://a.example/mcp",
                "headers": {"Authorization": "Bearer plain-text-token"},
            },
            "secret",
        ),
    ],
)
def test_a_bad_entry_is_refused_and_the_file_untouched(
    toml: Path, entry: dict[str, object], message: str
) -> None:
    with pytest.raises(EditError, match=message):
        add_connection(toml, entry)
    assert toml.read_text(encoding="utf-8") == FILE
    assert not list(toml.parent.glob("*.bak"))


def test_remove_cuts_one_block_with_its_tables_and_keeps_the_rest(toml: Path) -> None:
    backup = remove_connection(toml, "fs")
    text = toml.read_text(encoding="utf-8")
    assert backup.read_text(encoding="utf-8") == FILE
    assert "# My connections. This comment must survive every edit." in text
    assert "# the docs server" in text and "server-filesystem" not in text
    assert "calls_per_minute" not in text  # fs's own thresholds table went with it
    found = load_connections(toml)
    assert found.ids == ("docs",) and found.defaults.idle_timeout_s == 600
    remove_connection(toml, "docs")  # its own comment, right above it, goes with it
    assert load_connections(toml).ids == ()
    assert "# the docs server" not in toml.read_text(encoding="utf-8")
    assert "# My connections." in toml.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "cid", "message"),
    [
        (FILE, "ghost", "no connection 'ghost'"),
        ("this is = = not toml", "fs", "not valid TOML"),
        (  # an inline array of tables: no block to cut out
            'connection = [{ id = "fs", type = "skill", path = "/x" }]\n',
            "fs",
            "could not find the \\[\\[connection\\]\\] block",
        ),
    ],
)
def test_a_remove_that_cannot_be_done_cleanly_is_refused(
    tmp_path: Path, text: str, cid: str, message: str
) -> None:
    path = tmp_path / "connections.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(EditError, match=message):
        remove_connection(path, cid)
    assert path.read_text(encoding="utf-8") == text


def test_values_toml_cannot_hold_are_refused() -> None:
    with pytest.raises(EditError, match="cannot write a float"):
        render_entry({"id": "x", "limit": 1.5})
