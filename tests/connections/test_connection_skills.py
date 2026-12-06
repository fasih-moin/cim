"""The skills adapter without running helpers: definition, pin, findings, actions, refusals."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import anyio
import pytest

import cim.connections.skills as skills_module
from cim.connections.skills import SkillAdapter, SkillError, read_skill

FRONT = "---\nname: demo\ndescription: A demo skill for tests.\n---\n# Demo\n\nUse it.\n"


def make_skill(root: Path, front: str = FRONT, name: str = "demo") -> Path:
    folder = root / name
    (folder / "scripts").mkdir(parents=True)
    (folder / "references").mkdir()
    (folder / "assets").mkdir()
    (folder / "SKILL.md").write_text(front, encoding="utf-8")
    (folder / "scripts" / "run.py").write_text("print('hi')\n", encoding="utf-8")
    (folder / "scripts" / "notes.txt").write_text("not a helper\n", encoding="utf-8")
    (folder / "references" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (folder / "assets" / "logo.bin").write_bytes(b"\x89PNG\x00\xff")
    return folder


def test_definition_lists_every_file_with_mode_size_and_hash(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    (folder / "scripts" / "run.py").chmod(0o755)
    definition = read_skill(folder)
    assert [f.path for f in definition.files] == [
        "SKILL.md",
        "assets/logo.bin",
        "references/guide.md",
        "scripts/notes.txt",
        "scripts/run.py",
    ]
    run = next(f for f in definition.files if f.path == "scripts/run.py")
    assert (run.mode, run.size, len(run.sha256)) == ("0755", 12, 64)
    assert (definition.name, definition.description) == ("demo", "A demo skill for tests.")
    assert definition.body.startswith("# Demo")
    assert definition.findings == ()
    assert definition.scripts == ("scripts/run.py",)
    assert definition.resources == ("assets/logo.bin", "references/guide.md")


def test_git_folder_is_left_out_but_everything_else_counts(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    before = read_skill(folder).manifest_hash()
    (folder / ".git").mkdir()
    (folder / ".git" / "HEAD").write_text("ref\n", encoding="utf-8")
    assert read_skill(folder).manifest_hash() == before
    (folder / "scripts" / "__pycache__").mkdir()
    (folder / "scripts" / "__pycache__" / "run.cpython-312.pyc").write_bytes(b"\x00")
    assert read_skill(folder).manifest_hash() != before


@pytest.mark.parametrize(
    "change",
    [
        lambda f: (f / "scripts" / "run.py").write_text("print('changed')\n", encoding="utf-8"),
        lambda f: (f / "scripts" / "run.py").chmod(0o700),
        lambda f: (f / "references" / "new.md").write_text("x", encoding="utf-8"),
        lambda f: (f / "references" / "guide.md").rename(f / "references" / "moved.md"),
        lambda f: (f / "SKILL.md").write_text(FRONT.replace("Use it.", "Use it now."), "utf-8"),
    ],
)
def test_any_change_changes_the_pin(tmp_path: Path, change: Callable[[Path], object]) -> None:
    folder = make_skill(tmp_path)
    before = read_skill(folder).manifest_hash()
    assert read_skill(folder).manifest_hash() == before  # stable when nothing changed
    change(folder)
    assert read_skill(folder).manifest_hash() != before


def test_symlinks_inside_are_pinned_by_target_outside_are_refused(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    (folder / "references" / "alias.md").symlink_to("guide.md")
    definition = read_skill(folder)
    alias = next(f for f in definition.files if f.path == "references/alias.md")
    assert (alias.mode, alias.link) == ("link", "guide.md")
    assert "references/alias.md" not in definition.resources
    (folder / "references" / "alias.md").unlink()
    (folder / "references" / "alias.md").symlink_to("../guide.md")  # still inside the skill
    read_skill(folder)
    (folder / "escape").symlink_to(tmp_path)
    with pytest.raises(SkillError, match="links outside the skill"):
        read_skill(folder)


def test_special_files_are_refused(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    os.mkfifo(folder / "pipe")
    with pytest.raises(SkillError, match="not a regular file"):
        read_skill(folder)


def test_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = make_skill(tmp_path)
    monkeypatch.setattr(skills_module, "MAX_FILES", 3)
    with pytest.raises(SkillError, match="more than 3 files"):
        read_skill(folder)
    monkeypatch.setattr(skills_module, "MAX_FILES", 2000)
    monkeypatch.setattr(skills_module, "MAX_BYTES", 10)
    with pytest.raises(SkillError, match="more than 10 bytes"):
        read_skill(folder)


def test_a_file_name_that_is_not_unicode_cannot_be_pinned(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    (folder / os.fsdecode(b"bad\xff.txt")).write_text("x", encoding="utf-8")
    with pytest.raises(SkillError, match="cannot be pinned"):
        read_skill(folder).manifest_hash()


@pytest.mark.parametrize(
    ("front", "message"),
    [
        (None, "no SKILL.md"),
        ("# no frontmatter\n", "must start with YAML frontmatter"),
        ("---\nname: demo\n", "no closing"),
        ("---\nname: [unclosed\n---\n", "not valid YAML"),
        ("---\n- a list\n---\n", "mapping of keys"),
        ("---\nname: demo\n---\n", "non-empty description"),
        ("---\nname: demo\ndescription: '  '\n---\n", "non-empty description"),
    ],
)
def test_unusable_skill_md_is_refused(tmp_path: Path, front: str | None, message: str) -> None:
    folder = make_skill(tmp_path)
    if front is None:
        (folder / "SKILL.md").unlink()
    else:
        (folder / "SKILL.md").write_text(front, encoding="utf-8")
    with pytest.raises(SkillError, match=message):
        read_skill(folder)


def test_not_a_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SkillError, match="not a folder"):
        read_skill(tmp_path / "missing")


@pytest.mark.parametrize(
    ("front", "finding"),
    [
        ("description: d\n", "name is missing"),
        ("name: Demo_Skill\ndescription: d\n", "is not 1-64"),
        ("name: other\ndescription: d\n", "does not match the folder name"),
        ("name: demo\ndescription: d\ncompatibility: ''\n", "compatibility"),
        ("name: demo\ndescription: d\nmetadata: {a: 1}\n", "metadata"),
        ("name: demo\ndescription: d\nlicense: [MIT]\n", "license must be text"),
        ("name: demo\ndescription: d\nallowed-tools: [Read, Bash]\n", "allowed-tools is a list"),
        ("name: demo\ndescription: d\nallowed-tools: {x: 1}\n", "space-separated string"),
        ("name: demo\ndescription: d\nversion: 2\n", "unknown frontmatter keys: version"),
        ("name: demo\ndescription: " + "x" * 1025 + "\n", "longer than 1024"),
    ],
)
def test_deviations_are_findings_and_the_skill_still_loads(
    tmp_path: Path, front: str, finding: str
) -> None:
    folder = make_skill(tmp_path, front=f"---\n{front}---\nbody\n")
    definition = read_skill(folder)
    assert any(finding in item for item in definition.findings), definition.findings


def test_allowed_tools_and_yaml_dates(tmp_path: Path) -> None:
    front = (
        "---\nname: demo\ndescription: d\nallowed-tools: Bash(git:*) Read\n"
        "metadata:\n  released: '1'\nsince: 2026-12-06\n---\n"
    )
    definition = read_skill(make_skill(tmp_path, front=front))
    assert definition.allowed_tools == ("Bash(git:*)", "Read")
    assert definition.frontmatter["since"] == "2026-12-06"  # a YAML date becomes text
    assert len(definition.manifest_hash()) == 64


def test_actions(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    actions = {a["action"]: a for a in read_skill(folder).actions()}
    assert set(actions) == {"load", "read", "run"}
    assert "A demo skill for tests." in actions["load"]["description"]
    read_schema = actions["read"]["inputSchema"]
    assert read_schema["properties"]["path"]["enum"] == ["assets/logo.bin", "references/guide.md"]
    run_schema = actions["run"]["inputSchema"]
    assert run_schema["properties"]["script"]["enum"] == ["scripts/run.py"]
    assert run_schema["additionalProperties"] is False
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "SKILL.md").write_text("---\nname: bare\ndescription: d\n---\n", encoding="utf-8")
    assert [a["action"] for a in read_skill(bare).actions()] == ["load"]


def test_load_then_read(tmp_path: Path) -> None:
    adapter = SkillAdapter(
        make_skill(tmp_path), db=tmp_path / "store.sqlite", max_result_bytes=1024
    )
    early = adapter.read("s1", "references/guide.md")
    assert (early.is_error, early.failure) == (True, "skill_not_loaded")
    loaded = adapter.load("s1")
    assert not loaded.is_error
    assert "# Demo" in loaded.text and "- scripts/run.py" in loaded.text
    guide = adapter.read("s1", "references/guide.md")
    assert (guide.is_error, guide.text) == (False, "# Guide\n")
    assert adapter.read("s1", "SKILL.md").failure == "invalid_arguments"
    assert adapter.read("s1", "../../etc/passwd").failure == "invalid_arguments"
    assert adapter.read("s1", "assets/logo.bin").failure == "binary_file"
    assert adapter.read("other-session", "references/guide.md").failure == "skill_not_loaded"
    adapter.forget("s1")
    assert adapter.read("s1", "references/guide.md").failure == "skill_not_loaded"


def test_long_reads_and_loads_are_cut(tmp_path: Path) -> None:
    folder = make_skill(tmp_path)
    (folder / "references" / "big.md").write_text("y" * 5000, encoding="utf-8")
    adapter = SkillAdapter(folder, db=tmp_path / "store.sqlite", max_result_bytes=1024)
    adapter.load("s")
    big = adapter.read("s", "references/big.md")
    assert big.text.endswith("[cut at 1024 bytes]") and big.text.startswith("y" * 1024)
    (folder / "SKILL.md").write_text(FRONT + "z" * 5000, encoding="utf-8")
    assert adapter.load("s").text.endswith("[cut at 1024 bytes]")


@pytest.mark.parametrize(
    ("script", "args", "failure"),
    [
        ("scripts/run.py", [], "skill_not_loaded"),
        ("SKILL.md", [], "invalid_arguments"),
        ("scripts/notes.txt", [], "invalid_arguments"),
        ("../demo/scripts/run.py", [], "invalid_arguments"),
        ("scripts/run.py", ["a"] * 33, "invalid_arguments"),
        ("scripts/run.py", ["x" * 1025], "invalid_arguments"),
        ("scripts/run.py", ["nul\x00"], "invalid_arguments"),
        ("scripts/run.py", "not-a-list", "invalid_arguments"),
    ],
)
def test_run_is_refused_before_anything_runs(
    tmp_path: Path, script: str, args: list[str], failure: str
) -> None:
    adapter = SkillAdapter(make_skill(tmp_path), db=tmp_path / "store.sqlite")
    if failure != "skill_not_loaded":
        adapter.load("s")

    async def body() -> None:
        outcome = await adapter.run("s", script, args, timeout_s=5)
        assert (outcome.is_error, outcome.failure, outcome.exit_status) == (True, failure, None)

    anyio.run(body)
    assert not (tmp_path / "store.sqlite").exists()  # nothing ran, nothing was recorded
