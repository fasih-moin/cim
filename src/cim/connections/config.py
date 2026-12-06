"""`connections.toml`: the MCP servers and skills the broker may open (design §3.1).

Its own file, named by `[connections] file` in `cim.toml` (default: next to `cim.toml`), kept
apart from `[mcp.servers]`, which lists servers Phase 1 only *observes*. Rules, as in `cim.toml`:
- **No silent typos:** unknown keys are refused, with their place (`connection[fs].comand`).
- **No secrets in the file:** a header or environment value whose name looks secret
  (`Authorization`, `*_TOKEN`, `*_API_KEY`, ...) must be a `${secret:NAME}` reference
  (`cim.connections.secrets`), never the value itself.
- **Paths** (`cwd`, `writable`, `readable`, a skill's `path`) are relative to the file's own
  folder, and `~` is expanded. In a stdio `command`, `~` at the start of an argument is expanded
  too, because there is no shell to do it; nothing else in the command line is touched.

The broker refuses to spawn anything this file does not list (MCP security best practices:
a proxy MUST NOT be a generic spawner).
"""

from __future__ import annotations

import ipaddress
import re
import shlex
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from cim.common.config import CONNECTIONS_FILE_NAME as FILE_NAME
from cim.connections.secrets import SecretError, check_references, references

ID_PATTERN = r"^[a-z][a-z0-9-]{0,23}$"  # keeps `mcp__<id>__<tool>` within 128 characters
ConnectionType = Literal["mcp-stdio", "mcp-http", "skill"]

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")  # RFC 9110 token
_SECRET_NAME = re.compile(
    r"authori[sz]ation|cookie|token|secret|pass(word|wd)?|api[-_]?key|credential|private[-_]?key",
    re.IGNORECASE,
)
# Headers the MCP transport sets itself; a connection may not override them.
_TRANSPORT_HEADERS = frozenset(
    {
        "accept",
        "content-length",
        "content-type",
        "host",
        "mcp-method",
        "mcp-name",
        "mcp-protocol-version",
        "mcp-session-id",
        "transfer-encoding",
    }
)
_TOP_KEYS = ("defaults", "connection")


class ConnectionsError(ValueError):
    """The connections file could not be read or accepted. The message says where and why."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Thresholds(_Strict):
    """Auto-disconnect thresholds and policies (design §6). `[defaults]`, then per connection."""

    idle_timeout_s: int = Field(default=900, ge=1)
    call_timeout_s: int = Field(default=30, ge=1, le=3600)
    max_consecutive_errors: int = Field(default=3, ge=1)
    calls_per_minute: int = Field(default=30, ge=1)
    max_calls_per_session: int = Field(default=200, ge=1)
    max_result_bytes: int = Field(default=65_536, ge=1024, le=16 * 1024 * 1024)
    recheck: Literal["every_call", "timer_only"] = "every_call"
    recheck_interval_s: int = Field(default=60, ge=1)
    on_suspicious_result: Literal["quarantine", "withhold"] = "quarantine"
    persist_after_session: bool = False


class Limits(_Strict):
    """systemd scope limits for one stdio server (`systemd-run -p ...`)."""

    memory_max: str = Field(default="1G", pattern=r"^[1-9][0-9]*[KMGT]?$")
    tasks_max: int = Field(default=256, ge=1, le=65_536)
    cpu_quota: str = Field(default="100%", pattern=r"^[1-9][0-9]{0,3}%$")


class _Connection(_Strict):
    id: str = Field(pattern=ID_PATTERN)
    thresholds: Mapping[str, int | str | bool] = Field(default_factory=dict)

    @property
    def source(self) -> str:  # pragma: no cover - every subclass defines it
        raise NotImplementedError


class _McpConnection(_Connection):
    tools: tuple[str, ...] | None = None  # allow-list of tool names; None = every approved tool

    @field_validator("tools")
    @classmethod
    def _tools(cls, tools: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if tools is None:
            return None
        if not tools or any(not name for name in tools):
            raise ValueError("tools must list at least one non-empty tool name, or be left out")
        repeated = sorted({name for name in tools if tools.count(name) > 1})
        if repeated:
            raise ValueError(f"tools are listed twice: {', '.join(repeated)}")
        return tools


class McpStdioConnection(_McpConnection):
    type: Literal["mcp-stdio"]
    command: tuple[str, ...] = Field(min_length=1)
    cwd: Path | None = None
    env: Mapping[str, str] = Field(default_factory=dict)
    network: bool = False  # False: the server runs with no network (bwrap --unshare-net)
    writable: tuple[Path, ...] = ()  # everything else is read-only inside the sandbox
    # Under the user's home, the sandbox shows only what the server needs (its own command,
    # cwd and writable paths); `readable` adds more, read-only (a package cache, data).
    readable: tuple[Path, ...] = ()
    limits: Limits = Limits()

    @field_validator("command")
    @classmethod
    def _command(cls, command: tuple[str, ...]) -> tuple[str, ...]:
        if not command[0].strip():
            raise ValueError("the command's first item (the program) must not be empty")
        if any("\x00" in part for part in command):
            raise ValueError("the command must not contain NUL characters")
        return command

    @field_validator("env")
    @classmethod
    def _env(cls, env: Mapping[str, str]) -> dict[str, str]:
        bad = sorted(name for name in env if _ENV_NAME.fullmatch(name) is None)
        if bad:
            raise ValueError(f"environment variable names must match {_ENV_NAME.pattern}: {bad}")
        _secrets_are_references("env", env)
        return dict(sorted(env.items()))

    @property
    def source(self) -> str:
        return shlex.join(self.command)


class McpHttpConnection(_McpConnection):
    type: Literal["mcp-http"]
    url: str
    headers: Mapping[str, str] = Field(default_factory=dict)

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        check_url(url)
        return url

    @field_validator("headers")
    @classmethod
    def _headers(cls, headers: Mapping[str, str]) -> dict[str, str]:
        bad = sorted(name for name in headers if _HEADER_NAME.fullmatch(name) is None)
        if bad:
            raise ValueError(f"header names must be HTTP tokens: {bad}")
        owned = sorted(name for name in headers if name.lower() in _TRANSPORT_HEADERS)
        if owned:
            raise ValueError(f"headers the MCP transport sets itself cannot be set: {owned}")
        _secrets_are_references("headers", headers)
        return dict(sorted(headers.items()))

    @property
    def source(self) -> str:
        return self.url


class SkillConnection(_Connection):
    type: Literal["skill"]
    path: Path

    @property
    def source(self) -> str:
        return str(self.path)


Connection = Annotated[
    McpStdioConnection | McpHttpConnection | SkillConnection, Field(discriminator="type")
]


class ConnectionsFile(_Strict):
    """Everything `connections.toml` says. Look connections up with `get()`."""

    source: Path | None = None  # the file it came from; None: no file, so no connections
    defaults: Thresholds = Thresholds()
    connections: tuple[Connection, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> ConnectionsFile:
        ids = [item.id for item in self.connections]
        repeated = sorted({cid for cid in ids if ids.count(cid) > 1})
        if repeated:
            raise ValueError(f"connection ids must be unique: {', '.join(repeated)}")
        for item in self.connections:
            self.thresholds(item.id)  # a bad override is an error now, not at connect time
        return self

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(item.id for item in self.connections)

    def get(self, connection_id: str) -> McpStdioConnection | McpHttpConnection | SkillConnection:
        for item in self.connections:
            if item.id == connection_id:
                return item
        raise KeyError(connection_id)

    def thresholds(self, connection_id: str) -> Thresholds:
        """`[defaults]` with this connection's own `thresholds` laid over them."""
        overrides = dict(self.get(connection_id).thresholds)
        try:
            return Thresholds.model_validate({**self.defaults.model_dump(), **overrides})
        except ValidationError as exc:
            problems = "; ".join(_problems(exc, prefix=f"connection[{connection_id}].thresholds"))
            raise ValueError(problems) from None


def check_url(url: str) -> None:
    """An MCP endpoint URL: https, or http only to a loopback host; no credentials in it."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("url must start with https:// (or http:// to a loopback host)")
    if not parts.hostname:
        raise ValueError("url must name a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("url must not carry credentials; use a header with ${secret:NAME}")
    if parts.scheme == "http" and not _is_loopback(parts.hostname):
        raise ValueError("plain http is only allowed to a loopback host; use https://")
    check_references(url)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _secrets_are_references(where: str, values: Mapping[str, str]) -> None:
    for name, value in values.items():
        try:
            refs = references(value)
        except SecretError as exc:
            raise ValueError(f"{where}.{name}: {exc}") from None
        if _SECRET_NAME.search(name) and not refs:
            raise ValueError(
                f"{where}.{name} looks like a secret: write ${{secret:NAME}} and set "
                "CIM_SECRET_NAME in the environment or .env, never the value itself"
            )


def load_connections(path: Path, *, required: bool = False) -> ConnectionsFile:
    """Read `path`. A missing file means no connections, unless the file was named explicitly."""
    if not path.is_file():
        if required:
            raise ConnectionsError(f"{path}: no such file")
        return ConnectionsFile()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConnectionsError(f"{path}: cannot read: {exc.strerror or exc}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConnectionsError(f"{path}: not valid TOML: {exc}") from None
    return parse_connections(raw, source=path)


def parse_connections(raw: Mapping[str, Any], *, source: Path | None = None) -> ConnectionsFile:
    """A parsed TOML document as a `ConnectionsFile`; paths are taken from `source`'s folder."""
    where = str(source) if source is not None else FILE_NAME
    unknown = sorted(key for key in raw if key not in _TOP_KEYS)
    if unknown:
        raise ConnectionsError(f"{where}: unknown section or key: {', '.join(unknown)}")
    items = raw.get("connection", [])
    if not isinstance(items, list):
        raise ConnectionsError(f"{where}: connection must be an array of tables ([[connection]])")
    base = source.parent if source is not None else None
    document = {
        "source": source,
        "defaults": raw.get("defaults", {}),
        "connections": tuple(_with_paths(item, base) for item in items),
    }
    try:
        return ConnectionsFile.model_validate(document)
    except ValidationError as exc:
        names = [item.get("id") if isinstance(item, Mapping) else None for item in items]
        raise ConnectionsError(f"{where}: " + "; ".join(_problems(exc, names=names))) from None


def _with_paths(item: Any, base: Path | None) -> Any:
    if not isinstance(item, Mapping):
        return item  # validation names the problem
    out = dict(item)
    for key in ("cwd", "path"):
        if isinstance(out.get(key), str):
            out[key] = _resolve(out[key], base)
    for key in ("writable", "readable"):
        if isinstance(out.get(key), list):
            out[key] = tuple(
                _resolve(entry, base) if isinstance(entry, str) else entry for entry in out[key]
            )
    if isinstance(out.get("command"), list):
        out["command"] = tuple(
            _home(arg) if isinstance(arg, str) else arg for arg in out["command"]
        )
    if isinstance(out.get("tools"), list):
        out["tools"] = tuple(out["tools"])
    if isinstance(out.get("limits"), Mapping):
        out["limits"] = dict(out["limits"])
    return out


def _resolve(value: str, base: Path | None) -> Path:
    path = Path(value).expanduser()
    return path if base is None or path.is_absolute() else base / path


def _home(arg: str) -> str:
    return str(Path(arg).expanduser()) if arg == "~" or arg.startswith("~/") else arg


def _problems(
    exc: ValidationError, *, prefix: str | None = None, names: list[Any] | None = None
) -> list[str]:
    problems = []
    for error in exc.errors():
        loc = [str(part) for part in error["loc"]]
        message = str(error["msg"]).removeprefix("Value error, ")
        if not loc and prefix is None:  # a whole-file check: its message says where
            problems.append(message)
            continue
        if prefix is not None:
            where = ".".join([prefix, *loc]) if loc else prefix
        elif len(loc) >= 2 and loc[0] == "connections":
            index = int(loc[1])
            label = names[index] if names and index < len(names) and names[index] else index
            rest = loc[2:]
            if rest and rest[0] in ("mcp-stdio", "mcp-http", "skill"):
                rest = rest[1:]  # the discriminator tag pydantic puts in the location
            where = ".".join([f"connection[{label}]", *rest])
        else:
            where = ".".join(loc)
        if error["type"] == "extra_forbidden":
            message = "unknown key"
        problems.append(f"{where}: {message}")
    return problems
