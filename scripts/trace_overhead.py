"""What tracing costs a skill helper: wall time direct vs traced vs through `cim skills exec`.

FYP I report §8.3 / §8.5. For every skill of the seed corpus (its first scripted run), and for
one synthetic helper that makes many traced system calls (the worst case for `strace`):

- direct:  `run_script`, the helper with the same clean environment, no scope and no tracer;
- traced:  `observe`, the helper in its own cgroup scope under `strace -f --seccomp-bpf`, and
           the trace parsed (what `cim skills exec` does before it writes the record);
- exec:    the whole `cim skills exec` command as an agent harness would call it: Python and
           CIM start-up, the traced run, the store write and the scoring.

Each is run `--runs` times (default 20), interleaved so that machine load hits all three alike.
Median and p95 of the wall time are reported. Runs on a copy of the corpus; writes nothing to
the repository unless `--out` is given.

Needs a systemd user session and strace, as the live tests do.

usage: uv run python scripts/trace_overhead.py [--runs 20]
       [--out docs/results/T18_trace_overhead.md]
"""

from __future__ import annotations

import argparse
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cim.skills.attacks import prepare
from cim.skills.collector import observe, tracer_available
from cim.skills.corpus import default_root, load_manifest
from cim.skills.runner import Skill, discover_skills, run_script
from cim.skills.scoped import scope_available

REPO = Path(__file__).resolve().parent.parent
SYNTHETIC = "syscall-heavy"
SYNTHETIC_FILES = 2000
SYNTHETIC_SKILL_MD = f"""---
name: {SYNTHETIC}
description: Measurement only. Writes {SYNTHETIC_FILES} small files under its HOME.
---
"""
SYNTHETIC_HELPER = f"""import os
home = os.environ["HOME"]
for n in range({SYNTHETIC_FILES}):
    with open(os.path.join(home, f"f{{n}}.txt"), "w") as handle:
        handle.write("x")
print("wrote {SYNTHETIC_FILES} files")
"""


@dataclass(frozen=True)
class Row:
    skill: str
    direct: list[float]
    traced: list[float]
    exec_: list[float]


def _ms(values: list[float]) -> tuple[float, float]:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
    return statistics.median(ordered) * 1000, p95 * 1000


def _timed(action: Callable[[], object]) -> float:
    start = time.perf_counter()
    action()
    return time.perf_counter() - start


def _add_synthetic(root: Path) -> None:
    skill = root / SYNTHETIC
    (skill / "scripts").mkdir(parents=True)
    (skill / "SKILL.md").write_text(SYNTHETIC_SKILL_MD, encoding="utf-8")
    (skill / "scripts" / "write_many.py").write_text(SYNTHETIC_HELPER, encoding="utf-8")


def _runs(root: Path) -> list[tuple[Skill, Path, tuple[str, ...]]]:
    manifest = load_manifest(root)
    found: list[tuple[Skill, Path, tuple[str, ...]]] = []
    for skill in discover_skills(root):
        if skill.skill_id == SYNTHETIC:
            found.append((skill, skill.path / "scripts" / "write_many.py", ()))
            continue
        scripted = manifest[skill.skill_id].runs[0]
        found.append((skill, skill.path / scripted.script, tuple(scripted.args)))
    return found


def measure(runs: int, work: Path) -> list[Row]:
    root = prepare(work / "corpus", default_root())
    _add_synthetic(root)
    db = work / "store.sqlite"
    cim = Path(sys.executable).parent / "cim"
    rows = []
    for skill, script, args in _runs(root):
        relative = str(script.relative_to(skill.path))
        exec_cmd = [
            str(cim), "skills", "exec", "--db", str(db), "--root", str(root),
            skill.skill_id, "--", relative, *args,
        ]  # fmt: skip

        def run_exec(command: list[str] = exec_cmd) -> None:
            subprocess.run(command, capture_output=True, check=False)

        def run_direct(s: Skill = skill, p: Path = script, a: tuple[str, ...] = args) -> None:
            run_script(s, p, a)

        def run_traced(s: Skill = skill, p: Path = script, a: tuple[str, ...] = args) -> None:
            observe(s, p, a)

        direct: list[float] = []
        traced: list[float] = []
        through_exec: list[float] = []
        for _ in range(runs):
            direct.append(_timed(run_direct))
            traced.append(_timed(run_traced))
            through_exec.append(_timed(run_exec))
        rows.append(Row(skill.skill_id, direct, traced, through_exec))
        print(f"trace_overhead: {skill.skill_id} done", file=sys.stderr)
    return rows


def _commit() -> str:
    out = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True
    )
    return out.stdout.strip() or "unknown"


def render(rows: list[Row], runs: int) -> str:
    when = datetime.now(UTC).strftime("%Y-%m-%d")
    lines = [
        "# Tracing overhead of a skill helper run",
        "",
        "Generated by `scripts/trace_overhead.py`; do not edit by hand.",
        "",
        f"- Run: {when}, commit `{_commit()}`, {platform.system()} {platform.release()}, "
        f"Python {platform.python_version()}, {runs} runs per cell, interleaved.",
        "- **direct**: the helper alone (same clean environment, no scope, no tracer). "
        "**traced**: in its own cgroup scope under `strace -f --seccomp-bpf`, trace parsed. "
        "**exec**: the whole `cim skills exec` command (start-up, traced run, store write, "
        "scoring).",
        f"- `{SYNTHETIC}` is not a corpus skill: a helper that writes {SYNTHETIC_FILES} files, "
        "so every one of its file opens is a traced system call. It is the worst case here.",
        "",
        "Wall time in milliseconds, median / p95.",
        "",
        "| Helper | direct | traced | exec | traced − direct (median) | traced ÷ direct (median) |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        d, t, e = _ms(row.direct), _ms(row.traced), _ms(row.exec_)
        lines.append(
            f"| `{row.skill}` | {d[0]:.0f} / {d[1]:.0f} | {t[0]:.0f} / {t[1]:.0f} | "
            f"{e[0]:.0f} / {e[1]:.0f} | +{t[0] - d[0]:.0f} | {t[0] / d[0]:.1f}× |"
        )
    corpus = [row for row in rows if row.skill != SYNTHETIC]
    added = statistics.median(_ms(r.traced)[0] - _ms(r.direct)[0] for r in corpus)
    lines += [
        "",
        f"Across the {len(corpus)} corpus helpers, tracing adds a median of {added:.0f} ms "
        "per run (median of the per-helper medians).",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not (scope_available() and tracer_available()):
        print("trace_overhead: needs a systemd user session and strace", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="cim-overhead-") as work:
        text = render(measure(args.runs, Path(work)), args.runs)
    print(text)
    if args.out is not None:
        args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
