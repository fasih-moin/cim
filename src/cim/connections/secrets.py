"""Secret references in `connections.toml`: `${secret:NAME}` (design §3.1).

A value in `connections.toml` never holds a secret. It may hold references, `${secret:NAME}`,
which only the broker resolves, when it connects:
- first from the environment variable `CIM_SECRET_<NAME>`;
- then from the `.env` file it was given (gitignored, never committed).

The resolved text goes to the transport, nowhere else. `Resolved.secrets` lists the values
so the event-log redactor can treat them as exact-match secrets. Neither `repr()` nor `str()`
of a `Resolved` shows them.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

ENV_PREFIX = "CIM_SECRET_"
NAME_PATTERN = r"[A-Z][A-Z0-9_]{0,63}"
REFERENCE = re.compile(r"\$\{secret:(" + NAME_PATTERN + r")\}")
_ANY_REFERENCE = re.compile(r"\$\{secret:([^}]*)\}")
_OPENED = "${secret:"
_DOTENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SecretError(ValueError):
    """A reference is malformed, or names a secret that is not set. Names only, never values."""


def references(value: str) -> tuple[str, ...]:
    """The secret names `value` refers to, in order of appearance (repeats kept once)."""
    check_references(value)
    seen: dict[str, None] = {}
    for match in REFERENCE.finditer(value):
        seen.setdefault(match.group(1), None)
    return tuple(seen)


def check_references(value: str) -> None:
    """Refuse a malformed reference, such as `${secret:lower}` or an unclosed `${secret:`."""
    for match in _ANY_REFERENCE.finditer(value):
        name = match.group(1)
        if re.fullmatch(NAME_PATTERN, name) is None:
            raise SecretError(
                f"secret reference ${{secret:{name}}}: the name must match {NAME_PATTERN}"
            )
    if value.count(_OPENED) != len(_ANY_REFERENCE.findall(value)):
        raise SecretError("unclosed secret reference: '${secret:' without a closing '}'")


def parse_dotenv(text: str) -> dict[str, str]:
    """`KEY=VALUE` lines, as a `.env` file holds them.

    Blank lines and `#` comments are skipped, and an `export ` prefix is allowed. A value may be
    wrapped in single or double quotes, which are removed; nothing inside is interpolated.
    A line that is none of these is an error that names its line number, not its content.
    """
    found: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or _DOTENV_KEY.fullmatch(key) is None:
            raise SecretError(f".env line {number}: expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        found[key] = value
    return found


@dataclass(frozen=True)
class SecretSource:
    """Where secret values come from: the environment first, then a `.env` file."""

    env: Mapping[str, str] = field(default_factory=dict, repr=False)
    dotenv: Mapping[str, str] = field(default_factory=dict, repr=False)

    @classmethod
    def load(
        cls, env: Mapping[str, str] | None = None, dotenv_path: Path | None = None
    ) -> SecretSource:
        """The process environment (or `env`) and, when the file exists, `dotenv_path`."""
        dotenv: dict[str, str] = {}
        if dotenv_path is not None and dotenv_path.is_file():
            dotenv = parse_dotenv(dotenv_path.read_text(encoding="utf-8"))
        return cls(env=dict(os.environ if env is None else env), dotenv=dotenv)

    def lookup(self, name: str) -> str | None:
        key = ENV_PREFIX + name
        value = self.env.get(key)
        return value if value is not None else self.dotenv.get(key)


@dataclass(frozen=True)
class Resolved:
    """A config value with its references replaced. `repr()` and `str()` hide the result."""

    text: str = field(repr=False)
    secrets: tuple[str, ...] = field(repr=False)
    names: tuple[str, ...]

    def __str__(self) -> str:
        return repr(self)


def resolve(value: str, source: SecretSource) -> Resolved:
    """`value` with every `${secret:NAME}` replaced, or SecretError naming what is missing."""
    names = references(value)
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in names:
        secret = source.lookup(name)
        if not secret:  # unset, or set to the empty string: both are mistakes
            missing.append(ENV_PREFIX + name)
        else:
            found[name] = secret
    if missing:
        raise SecretError(f"secret not set (environment or .env): {', '.join(missing)}")
    text = REFERENCE.sub(lambda match: found[match.group(1)], value)
    return Resolved(text=text, secrets=tuple(found[name] for name in names), names=names)
