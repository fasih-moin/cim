"""`cim connections add | remove`: edit `connections.toml` and keep the owner's own text.

`add` appends one `[[connection]]` block; `remove` cuts out exactly one. The rest of the file,
comments included, is left as it was. The new text is then parsed and validated as a whole, and
must differ from the old by that one connection only; anything else is refused and the file is
not touched. Before the new file replaces the old (atomically, with the same mode), the old one
is kept as a timestamped backup beside it.

Nothing here is logged: the daemon is the only store writer, and it logs `connection.added` and
`connection.removed` when it reloads the file (or, if it is not running, when it next starts).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
import tomllib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cim.connections.config import ConnectionsError, ConnectionsFile, parse_connections

HEADER = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_.\"' -]+?)\s*\]\]?\s*(#.*)?$")
KEY_ORDER = ("id", "type", "command", "url", "path", "cwd", "env", "headers", "network")


class EditError(ValueError):
    """The edit was refused; the file is unchanged. The message says why."""


def render_entry(entry: Mapping[str, Any]) -> str:
    """`entry` as one `[[connection]]` block. Strings are TOML basic strings."""
    keys = [k for k in KEY_ORDER if k in entry] + sorted(k for k in entry if k not in KEY_ORDER)
    lines = ["[[connection]]"]
    for key in keys:
        lines.append(f"{key} = {_value(entry[key])}")
    return "\n".join(lines) + "\n"


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)  # a JSON string is a TOML basic string
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    if isinstance(value, Mapping):
        pairs = ", ".join(f"{json.dumps(str(k))} = {_value(v)}" for k, v in value.items())
        return "{ " + pairs + " }" if pairs else "{}"
    raise EditError(f"cannot write a {type(value).__name__} to connections.toml")


def add_connection(path: Path, entry: Mapping[str, Any]) -> Path | None:
    """Append `entry` to `path` (created if missing). Returns the backup, if there was a file."""
    text = _read(path)
    before = _parse(text, path)
    cid = str(entry.get("id", ""))
    if cid in before.ids:
        raise EditError(f"there is already a connection {cid!r}; remove it first")
    joined = text.rstrip("\n")
    after_text = (joined + "\n\n" if joined else "") + render_entry(entry)
    after = _parse(after_text, path)
    if after.ids != (*before.ids, cid) or after.connections[:-1] != before.connections:
        raise EditError("adding the entry would change other connections; edit the file by hand")
    return _write(path, after_text)


def remove_connection(path: Path, cid: str) -> Path:
    """Cut `cid`'s block out of `path`. Returns the backup."""
    text = _read(path)
    before = _parse(text, path)
    if cid not in before.ids:
        raise EditError(f"no connection {cid!r} in {path}")
    lines = text.splitlines(keepends=True)
    start, end = _block(lines, cid)
    kept = lines[:start] + lines[end:]
    after_text = re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip("\n")
    after_text = after_text + "\n" if after_text else ""
    after = _parse(after_text, path)
    remaining = tuple(item for item in before.connections if item.id != cid)
    if after.connections != remaining or after.defaults != before.defaults:
        raise EditError(f"could not cut out {cid!r} cleanly; edit the file by hand")
    backup = _write(path, after_text)
    assert backup is not None  # the file existed: it had the connection
    return backup


def _block(lines: list[str], cid: str) -> tuple[int, int]:
    """The line range of `cid`'s `[[connection]]` block, with its `[connection.*]` tables."""
    headers = [(i, m.group(1)) for i, line in enumerate(lines) if (m := HEADER.match(line))]
    for n, (start, name) in enumerate(headers):
        if name != "connection" or not lines[start].lstrip().startswith("[["):
            continue
        end = len(lines)
        for later, later_name in headers[n + 1 :]:
            if not later_name.startswith("connection."):
                end = later
                break
        try:
            parsed = tomllib.loads("".join(lines[start:end]))
        except tomllib.TOMLDecodeError:
            continue
        found = parsed.get("connection", [{}])
        if isinstance(found, list) and found and found[0].get("id") == cid:
            return _attached(lines, start, end)
    raise EditError(f"could not find the [[connection]] block of {cid!r}; edit the file by hand")


def _attached(lines: list[str], start: int, end: int) -> tuple[int, int]:
    """Comment lines right above a header belong to it: take the block's own, leave the next's."""
    while end > start + 1 and lines[end - 1].lstrip().startswith("#"):
        end -= 1
    while start > 0 and lines[start - 1].lstrip().startswith("#"):
        start -= 1
    return start, end


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.exists() else ""
    except OSError as exc:
        raise EditError(f"{path}: cannot read: {exc.strerror or exc}") from None


def _parse(text: str, path: Path) -> ConnectionsFile:
    try:
        return parse_connections(tomllib.loads(text), source=path)
    except tomllib.TOMLDecodeError as exc:
        raise EditError(f"{path}: not valid TOML: {exc}") from None
    except ConnectionsError as exc:
        raise EditError(str(exc)) from None


def _write(path: Path, text: str) -> Path | None:
    """Back up `path` (if it exists), then replace it with `text` atomically; the backup."""
    backup = None
    mode = 0o600
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup = path.with_name(f"{path.name}.{stamp}.bak")
        n = 1
        while backup.exists():  # two edits in one second: never overwrite an older backup
            n += 1
            backup = path.with_name(f"{path.name}.{stamp}-{n}.bak")
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return backup
