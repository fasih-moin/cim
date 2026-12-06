"""The skills adapter: a skill connection's definition, its pin, and its three tools.

Design §4.4 and §5.1; Agent Skills specification (agentskills.io/specification).

**Definition and pin.** `read_skill` reads the whole folder now. The manifest,
`cim-skill-manifest/1`, covers the parsed frontmatter and every file: relative path, mode,
size and SHA-256.
- A symlink is pinned as its target text. One that points outside the folder refuses the
  skill. Other special files (fifos, sockets, devices) refuse it too.
- `.git/` is left out. Agents never load it and the adapter's tools cannot reach it, so a git
  checkout of a skill does not drift with every fetch.
- Everything else counts, so a new `__pycache__/*.pyc` is drift, on purpose.
- Limits: 2000 files, 50 MB.

**Frontmatter** is real YAML (`yaml.safe_load`), validated against the specification.
- A missing or empty `description`, or YAML that does not parse, refuses the skill.
- Other deviations (a `name` that is not the folder's name, an over-long `compatibility`, an
  unknown key, ...) are *findings*: the skill loads and the owner sees them at review. The
  specification asks clients to be lenient here.

**Tools.** The broker exposes up to three per skill, named from the connection id:
- `load` returns the `SKILL.md` instructions and the list of bundled files.
- `read {path}` returns one text file under `references/` or `assets/`.
- `run {script, args}` runs one `.py`/`.sh` helper under `scripts/` through the Phase 1 exec
  path (`cim.skills.execute`): its own systemd scope, strace, a clean environment, a
  behaviour record and Phase 1 scoring. With no user systemd session or no strace, the helper
  does not run.

`read` and `run` are refused until `load` was called in the same worker session
(progressive disclosure). `allowed-tools` is parsed, pinned and shown at review. The broker
has no Bash or Read tool for it to grant, so it cannot widen anything.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import anyio
import yaml

from cim.common.schema.canonical import canonical_json
from cim.mcp.inventory import hashable
from cim.skills.execute import (
    EXIT_NOT_TRACED,
    EXIT_REFUSED,
    EXIT_UNKNOWN_SKILL,
    Request,
)
from cim.skills.execute import run as exec_run
from cim.skills.inventory import DEFAULT_ORIGIN
from cim.skills.runner import HELPER_SUFFIXES, TIMEOUT_RETURNCODE

MANIFEST_TAG = "cim-skill-manifest/1"
MAX_FILES = 2000
MAX_BYTES = 50 * 1024 * 1024
MAX_ARGS = 32
MAX_ARG_BYTES = 1024
SKILL_FILE = "SKILL.md"
SCRIPTS = "scripts"
RESOURCES = ("references", "assets")
EXCLUDED = frozenset({".git"})
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
KNOWN_KEYS = frozenset(
    {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
)
_CHUNK = 1 << 16

Action = Literal["load", "read", "run"]
Failure = Literal[
    "skill_not_loaded",
    "invalid_arguments",
    "binary_file",
    "timeout",
    "not_traced",
    "refused_by_exec",
]


class SkillError(ValueError):
    """The folder cannot be used as a skill. The message says why; nothing was run."""


@dataclass(frozen=True)
class SkillFile:
    path: str  # relative, with forward slashes
    mode: str  # permission bits in octal, or "link"
    size: int
    sha256: str  # of the content, or of the link target's text
    link: str | None = None

    def as_json(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "path": self.path,
            "mode": self.mode,
            "size": self.size,
            "sha256": self.sha256,
        }
        if self.link is not None:
            found["link"] = self.link
        return found


@dataclass(frozen=True)
class SkillDefinition:
    """What a skill folder holds now: the input to its manifest and pin."""

    folder: Path
    name: str
    description: str
    frontmatter: dict[str, Any]
    body: str
    allowed_tools: tuple[str, ...]
    files: tuple[SkillFile, ...]
    findings: tuple[str, ...] = ()

    @property
    def scripts(self) -> tuple[str, ...]:
        """Helpers `run` may start: `.py`/`.sh` files under scripts/ (not symlinks)."""
        return tuple(
            f.path
            for f in self.files
            if f.link is None
            and f.path.startswith(f"{SCRIPTS}/")
            and Path(f.path).suffix in HELPER_SUFFIXES
        )

    @property
    def resources(self) -> tuple[str, ...]:
        """Files `read` may return: under references/ or assets/ (not symlinks)."""
        return tuple(
            f.path for f in self.files if f.link is None and f.path.split("/", 1)[0] in RESOURCES
        )

    def manifest(self) -> list[Any]:
        return [
            MANIFEST_TAG,
            {
                "frontmatter": hashable(self.frontmatter),
                "files": [f.as_json() for f in self.files],
            },
        ]

    def manifest_hash(self) -> str:
        try:
            text = canonical_json(self.manifest())
        except ValueError as exc:  # a file name that is not valid Unicode, say
            raise SkillError(f"{self.folder}: cannot be pinned: {exc}") from None
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def actions(self) -> list[dict[str, Any]]:
        """The tools this skill offers: `load`, plus `read` and `run` when it has files for them."""
        found: list[dict[str, Any]] = [
            {
                "action": "load",
                "description": f"Load the skill '{self.name}': {self.description}",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            }
        ]
        if self.resources:
            found.append(
                {
                    "action": "read",
                    "description": f"Read one reference or asset file of the skill '{self.name}'.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"path": {"type": "string", "enum": list(self.resources)}},
                        "required": ["path"],
                        "additionalProperties": False,
                    },
                }
            )
        if self.scripts:
            found.append(
                {
                    "action": "run",
                    "description": f"Run one helper script of the skill '{self.name}'.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "script": {"type": "string", "enum": list(self.scripts)},
                            "args": {
                                "type": "array",
                                "items": {"type": "string", "maxLength": MAX_ARG_BYTES},
                                "maxItems": MAX_ARGS,
                            },
                        },
                        "required": ["script"],
                        "additionalProperties": False,
                    },
                }
            )
        return found


def read_skill(folder: Path) -> SkillDefinition:
    """The skill in `folder` as it is now, or SkillError."""
    if not folder.is_dir():
        raise SkillError(f"{folder}: not a folder")
    skill_md = folder / SKILL_FILE
    if not skill_md.is_file() or skill_md.is_symlink():
        raise SkillError(f"{folder}: no {SKILL_FILE} (a regular file) in the folder")
    files = _walk(folder)
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    frontmatter, body = _split(text, folder)
    findings: list[str] = []
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        raise SkillError(f"{folder}: {SKILL_FILE} needs a non-empty description")
    if len(description) > 1024:
        findings.append("description is longer than 1024 characters")
    name = frontmatter.get("name")
    if not isinstance(name, str) or not name:
        findings.append("name is missing")
        name = folder.name
    elif len(name) > 64 or NAME.fullmatch(name) is None:
        findings.append(f"name {name!r} is not 1-64 of a-z, 0-9 and single hyphens")
    elif name != folder.name:
        findings.append(f"name {name!r} does not match the folder name {folder.name!r}")
    compatibility = frontmatter.get("compatibility")
    if compatibility is not None and (
        not isinstance(compatibility, str) or not 1 <= len(compatibility) <= 500
    ):
        findings.append("compatibility must be text of 1-500 characters")
    metadata = frontmatter.get("metadata")
    if metadata is not None and not (
        isinstance(metadata, dict)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in metadata.items())
    ):
        findings.append("metadata must map text keys to text values")
    licence = frontmatter.get("license")
    if licence is not None and not isinstance(licence, str):
        findings.append("license must be text")
    allowed = _allowed_tools(frontmatter.get("allowed-tools"), findings)
    unknown = sorted(str(key) for key in frontmatter if key not in KNOWN_KEYS)
    if unknown:
        findings.append(f"unknown frontmatter keys: {', '.join(unknown)}")
    return SkillDefinition(
        folder=folder,
        name=name,
        description=description,
        frontmatter=frontmatter,
        body=body,
        allowed_tools=allowed,
        files=files,
        findings=tuple(findings),
    )


def _split(text: str, folder: Path) -> tuple[dict[str, Any], str]:
    lines = text.removeprefix("﻿").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SkillError(f"{folder}: {SKILL_FILE} must start with YAML frontmatter ('---')")
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            block = "".join(lines[1:index])
            body = "".join(lines[index + 1 :])
            break
    else:
        raise SkillError(f"{folder}: {SKILL_FILE} frontmatter has no closing '---'")
    try:
        parsed = yaml.safe_load(block)
    except yaml.YAMLError as exc:
        problem = getattr(exc, "problem", None) or type(exc).__name__
        raise SkillError(
            f"{folder}: {SKILL_FILE} frontmatter is not valid YAML: {problem}"
        ) from None
    if not isinstance(parsed, dict):
        raise SkillError(f"{folder}: {SKILL_FILE} frontmatter must be a mapping of keys")
    return {str(key): _jsonable(value) for key, value in parsed.items()}, body


def _jsonable(value: Any) -> Any:
    """YAML can hold dates and other types JSON cannot; they become text."""
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if value is None or isinstance(value, str | bool | int | float):
        return value
    return str(value)


def _allowed_tools(value: Any, findings: list[str]) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(value.split())
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        findings.append("allowed-tools is a list; the specification uses a space-separated string")
        return tuple(value)
    findings.append("allowed-tools must be a space-separated string")
    return ()


def _walk(folder: Path) -> tuple[SkillFile, ...]:
    base = folder.resolve()
    files: list[SkillFile] = []
    total = 0
    for directory, dirnames, filenames in os.walk(folder, followlinks=False):
        here = Path(directory)
        dirnames[:] = sorted(d for d in dirnames if not (here == folder and d in EXCLUDED))
        entries = sorted(filenames) + [d for d in dirnames if (here / d).is_symlink()]
        for name in entries:
            path = here / name
            rel = path.relative_to(folder).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                try:
                    path.resolve(strict=False).relative_to(base)
                except ValueError:
                    raise SkillError(
                        f"{folder}: {rel} links outside the skill ({target})"
                    ) from None
                digest = hashlib.sha256(target.encode("utf-8", "surrogateescape")).hexdigest()
                files.append(SkillFile(rel, "link", 0, digest, link=target))
            elif stat.S_ISREG(info.st_mode):
                total += info.st_size
                if total > MAX_BYTES:
                    raise SkillError(f"{folder}: more than {MAX_BYTES} bytes")
                mode = format(stat.S_IMODE(info.st_mode), "04o")
                files.append(SkillFile(rel, mode, info.st_size, _sha256(path)))
            else:
                raise SkillError(f"{folder}: {rel} is not a regular file, folder or symlink")
            if len(files) > MAX_FILES:
                raise SkillError(f"{folder}: more than {MAX_FILES} files")
    return tuple(sorted(files, key=lambda item: item.path))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class ActionOutcome:
    """One skill action. `text` is what the model gets; the rest is for the event log."""

    action: Action
    text: str
    is_error: bool
    duration_ms: int = 0
    failure: Failure | None = None
    exit_status: int | None = None
    stdout: str = ""
    stderr: str = ""


@dataclass
class SkillAdapter:
    """One skill connection. Its folder is read fresh for every definition and action."""

    folder: Path
    db: Path  # the Phase 1 store `run` records behaviour in
    origin: str = DEFAULT_ORIGIN
    max_result_bytes: int = 65_536
    _loaded: set[str] = field(default_factory=set, init=False, repr=False)

    def definition(self) -> SkillDefinition:
        return read_skill(self.folder)

    def load(self, session: str) -> ActionOutcome:
        started = time.monotonic()
        definition = self.definition()
        self._loaded.add(session)
        listed = "\n".join(f"- {f.path}" for f in definition.files) or "- (none)"
        text = f"{definition.body.strip()}\n\nFiles in this skill:\n{listed}\n"
        return ActionOutcome("load", self._cap(text), False, _ms(started))

    def read(self, session: str, path: str) -> ActionOutcome:
        started = time.monotonic()
        if session not in self._loaded:
            return _refused("read", "skill_not_loaded", "load the skill before reading its files")
        definition = self.definition()
        if path not in definition.resources:
            return _refused("read", "invalid_arguments", f"not a reference or asset file: {path}")
        with (self.folder / path).open("rb") as handle:
            raw = handle.read(self.max_result_bytes + 1)
        try:
            text = raw[: self.max_result_bytes].decode("utf-8")
        except UnicodeDecodeError:
            return _refused("read", "binary_file", f"{path} is not UTF-8 text")
        if len(raw) > self.max_result_bytes:
            text += f"\n[cut at {self.max_result_bytes} bytes]"
        return ActionOutcome("read", text, False, _ms(started))

    async def run(
        self, session: str, script: str, args: Sequence[str], *, timeout_s: float
    ) -> ActionOutcome:
        started = time.monotonic()
        if session not in self._loaded:
            return _refused("run", "skill_not_loaded", "load the skill before running its helpers")
        definition = self.definition()
        if script not in definition.scripts:
            return _refused("run", "invalid_arguments", f"not a helper under scripts/: {script}")
        problem = _check_args(args)
        if problem:
            return _refused("run", "invalid_arguments", problem)
        request = Request(
            db=self.db,
            roots=(self.folder.parent,),
            skill_id=self.folder.name,
            script=script,
            args=tuple(args),
            timeout=timeout_s,
            origin=self.origin,
        )
        out, err = io.BytesIO(), io.BytesIO()
        status = await anyio.to_thread.run_sync(exec_run, request, out, err)
        stdout = out.getvalue().decode("utf-8", "replace")
        stderr = err.getvalue().decode("utf-8", "replace")
        failure: Failure | None = None
        if status == TIMEOUT_RETURNCODE:
            failure = "timeout"
        elif status == EXIT_NOT_TRACED:
            failure = "not_traced"
        elif status in (EXIT_REFUSED, EXIT_UNKNOWN_SKILL):
            failure = "refused_by_exec"
        text = f"exit status {status}\n--- stdout ---\n{stdout}"
        if stderr:
            text += f"\n--- stderr ---\n{stderr}"
        return ActionOutcome(
            "run",
            self._cap(text),
            status != 0,
            _ms(started),
            failure,
            status,
            stdout,
            stderr,
        )

    def forget(self, session: str) -> None:
        """The session ended: a new one must load the skill again."""
        self._loaded.discard(session)

    def _cap(self, text: str) -> str:
        data = text.encode("utf-8")
        if len(data) <= self.max_result_bytes:
            return text
        kept = data[: self.max_result_bytes].decode("utf-8", "ignore")
        return f"{kept}\n[cut at {self.max_result_bytes} bytes]"


def _check_args(args: Sequence[str]) -> str | None:
    if isinstance(args, str) or not all(isinstance(arg, str) for arg in args):
        return "args must be a list of strings"
    if len(args) > MAX_ARGS:
        return f"at most {MAX_ARGS} args"
    if any(len(arg.encode("utf-8")) > MAX_ARG_BYTES or "\x00" in arg for arg in args):
        return f"each arg must be at most {MAX_ARG_BYTES} bytes, without NUL"
    return None


def _refused(action: Action, failure: Failure, text: str) -> ActionOutcome:
    return ActionOutcome(action, text, True, 0, failure)


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
