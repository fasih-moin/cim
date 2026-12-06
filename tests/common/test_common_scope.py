"""The shared systemd-scope primitives (moved from cim.skills.scoped)."""

from __future__ import annotations

from pathlib import Path

from cim.common import scope
from cim.skills import scoped


def test_unit_name_is_systemd_safe_and_kinded() -> None:
    assert scope.unit_name("mcp", "fs", "inv-1") == "cim-mcp-fs-inv-1"
    assert scope.unit_name("mcp", "a b/c", "inv:2") == "cim-mcp-a_b_c-inv_2"
    long = scope.unit_name("mcp", "x" * 300, "inv-3")
    assert long == "cim-mcp-" + "x" * scope.MAX_NAME_CHARS + "-inv-3"


def test_skills_unit_names_are_unchanged() -> None:
    assert scoped.scope_unit_name("word-count", "inv-abc") == "cim-skill-word-count-inv-abc"


def test_skills_module_still_exports_the_moved_names() -> None:
    assert scoped.ScopeError is scope.ScopeError
    assert scoped.Member is scope.Member
    assert scoped.scope_available is scope.scope_available
    assert scoped.CGROUP_ROOT == scope.CGROUP_ROOT


def test_cgroup_path_from_proc() -> None:
    text = "0::/user.slice/user-1000.slice/app.slice/cim-mcp-fs-inv.scope\n"
    assert scope.cgroup_path_from_proc(text) == scope.CGROUP_ROOT / (
        "user.slice/user-1000.slice/app.slice/cim-mcp-fs-inv.scope"
    )
    assert scope.cgroup_path_from_proc("1:name=systemd:/x\n") is None


def test_read_proc_never_raises(tmp_path: Path) -> None:
    assert scope.read_proc(tmp_path / "missing") is None
    (tmp_path / "f").write_bytes(b"ok \xff")
    assert scope.read_proc(tmp_path / "f") == "ok �"


def test_scope_cgroup_of_an_unknown_unit_is_none() -> None:
    assert scope.scope_cgroup("cim-test-no-such-unit-inv-0") is None


def test_kill_and_wait_on_a_cgroup_that_is_gone(tmp_path: Path) -> None:
    gone = tmp_path / "gone.scope"
    scope.kill_scope(gone, "gone")  # nothing to kill: returns quietly
    scope.wait_empty(gone)
    assert scope.read_members(gone) == []
