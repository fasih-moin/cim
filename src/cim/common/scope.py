"""systemd user scopes: one cgroup per run, shared by skill helpers and MCP servers.

Moved here from `cim.skills.scoped` (T-05) so the Phase 2 broker launches stdio MCP servers
with the same primitives the skills runner uses for helpers. `cim.skills.scoped` re-exports
the names it always had. Every process a run starts, double-forked grandchildren included,
stays in the scope's cgroup. That is how a run is attributed, and how everything it left
behind is found and killed.

Known limit (ADR-007): the scope belongs to the same user as what runs in it, so a process
that writes its PID into a cgroup outside its scope leaves it. ADR-007 option C (a root-owned
launcher) closes that in a later phase.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")
POLL_INTERVAL_S = 0.02
SETTLE_TIMEOUT_S = 2.0
MAX_NAME_CHARS = 100  # a unit name is limited to 255 characters
_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")


class ScopeError(RuntimeError):
    """systemd did not create the scope. Nothing ran inside it."""


@dataclass(frozen=True)
class Member:
    """One process observed inside a run's cgroup."""

    pid: int
    comm: str


@functools.cache
def scope_available() -> bool:
    """True if this session can create transient user scopes (needs a user systemd session)."""
    try:
        proc = subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "true"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def new_invocation_id() -> str:
    return f"inv-{uuid.uuid4().hex[:12]}"


def unit_name(kind: str, name: str, invocation_id: str) -> str:
    """systemd-safe unit name (without the .scope suffix): `cim-<kind>-<name>-<invocation>`."""
    safe_name = _UNSAFE.sub("_", name)[:MAX_NAME_CHARS]
    return f"cim-{_UNSAFE.sub('_', kind)}-{safe_name}-{_UNSAFE.sub('_', invocation_id)}"


def cgroup_path_from_proc(text: str) -> Path | None:
    """Extract the cgroup v2 path from /proc/<pid>/cgroup content ('0::/some/path')."""
    for line in text.splitlines():
        hierarchy, _, rest = line.partition(":")
        if hierarchy == "0":
            _, _, path = rest.partition(":")
            return CGROUP_ROOT / path.lstrip("/")
    return None


def read_proc(path: Path) -> str | None:
    """Read a /proc or cgroup file. What runs in a scope controls some of these bytes (its
    comm, the names of cgroups it creates), so nothing here may raise on what it finds."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def own_scope(pid: int, unit: str) -> Path | None:
    """The cgroup of `pid` if that is the scope `unit`, else None."""
    text = read_proc(Path(f"/proc/{pid}/cgroup"))
    path = cgroup_path_from_proc(text) if text is not None else None
    if path is not None and path.name == f"{unit}.scope":
        return path
    return None


def scope_cgroup(unit: str) -> Path | None:
    """The cgroup of the running scope `unit`, asked from systemd; None once it is gone."""
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "show", "--property=ControlGroup", "--value", f"{unit}.scope"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    group = proc.stdout.strip()
    if proc.returncode != 0 or not group:
        return None
    return CGROUP_ROOT / group.lstrip("/")


def read_members(cgroup: Path) -> list[Member]:
    """Processes in the cgroup and in every sub-cgroup created beneath it."""
    members: list[Member] = []
    for directory, _dirs, _files in os.walk(cgroup):
        procs = read_proc(Path(directory, "cgroup.procs"))
        for token in (procs or "").split():
            if not token.isdigit():
                continue
            comm = read_proc(Path(f"/proc/{token}/comm"))
            if comm is not None:
                members.append(Member(int(token), comm.strip()))
    return members


def kill_scope(cgroup: Path, unit: str) -> None:
    """SIGKILL everything in the scope, sub-cgroups included."""
    try:
        (cgroup / "cgroup.kill").write_text("1")
        return
    except OSError:
        if not cgroup.exists():
            return  # nothing left to kill
    try:  # kernel older than 5.14 has no cgroup.kill
        subprocess.run(
            ["systemctl", "--user", "kill", "--signal=KILL", f"{unit}.scope"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def wait_empty(cgroup: Path) -> None:
    """Wait until killed members are really gone; the kernel reaps them asynchronously."""
    deadline = time.monotonic() + SETTLE_TIMEOUT_S
    while time.monotonic() < deadline:
        events = read_proc(cgroup / "cgroup.events")
        if events is None or "populated 0" in events:
            return
        time.sleep(POLL_INTERVAL_S)
