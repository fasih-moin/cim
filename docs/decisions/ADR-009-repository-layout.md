# ADR-009: One consistent layout for docs/ and scripts/

- **Date:** 2026-12-02
- **Status:** Proposed (Fasih). Needs Hamza's agreement: most of the files moved are joint, and some are his. **To be carried out after the FYP I presentation**, not before: the demo runbooks, the VM-MON procedure and the report sent to the advisor all cite today's paths.
- **Decided by:** Fasih and Hamza (pending)

## Context

The code layout (`src/cim/<side>/`, `tests/<side>/`, `corpora/<side>/`) is clean and consistent. Everything around it grew one PR at a time and is not:

- **`docs/` root has 16 files of four different kinds**: design notes (threat model, contract, T-13 pipeline, T-16 scorer, U1 board shape), reviews and test reports, asks and handovers between the two members, and a research brief with its answer. Names use four styles: `FASIH_ASK_2026-11-19.md`, `T16_SHARED_SCORER_DESIGN.md`, `cim-pipeline.md`, `SETUP_STATUS.md`. The evaluation report sits outside `docs/report/`.
- **`scripts/` root mixes four roles**: developer tools (`bootstrap.sh`, `check-env.sh`, `prepush_local.sh`, `check_ai_coauthor.py`, `gen_*.py`), demo scripts (`demo_mcp_beat.py`, `demo_skills_beat.sh`, next to an existing `scripts/demo/`), measurement and live checks (`proxy_overhead.py`, `scorer_sweep.py`, `live_t16_stdio.py`, `live_t16b_http.py`), and one lab tool (`provision_mcp_lab.py`, while the lab has `scripts/lab/`). Shell names mix `check-env.sh` and `demo_skills_beat.sh`.
- **One task file breaks the pattern**: `progress/tasks/T-16b-http-mcp-gateway.md` (every other file is `T-NN.md`), and T-16 has no task file.

## Decision (proposed)

**Naming rules.**

1. Documents in `docs/`: lowercase, words joined by hyphens (`threat-model.md`). A dated document puts the date first (`2026-11-19-fasih-ask.md`) so a listing sorts by time. ADRs keep `ADR-NNN-slug.md`.
2. Scripts: lowercase with underscores (`check_env.sh`, `demo_mcp_beat.py`), for both Python and shell, since most of them already are. The cloud-init files under `scripts/lab/<vm>/` keep the names their tools expect.
3. Root files stay as they are: `README.md`, `DECISIONS.md`, `PROJECT_STATUS.md`, `CONTEXT.md`, `ACTION.md` and `DIRECTORY.md` are named by the plan and by the assistant exchange.

**`docs/`**

| Today | Proposed |
|---|---|
| `THREAT_MODEL.md` | `design/threat-model.md` |
| `CONTRACT_V1_1.md` | `design/contract-v1.1.md` |
| `T13_PIPELINE_DESIGN.md` | `design/t13-pipeline.md` |
| `T16_SHARED_SCORER_DESIGN.md` | `design/t16-scorer.md` |
| `U1_SKILLS_BOARD_SHAPE.md` | `design/u1-skills-board.md` |
| `DASHBOARD_RESEARCH_NOTES.md` | `design/dashboard-research.md` |
| `HAMZA_REVIEW.md` | `reviews/review-of-mcp-side.md` |
| `FASIH_MCP_TEST_REPORT.md` | `reviews/mcp-test-report.md` |
| `FASIH_VERIFY_2026-11-25.md` | `reviews/2026-11-25-verify-checklist.md` |
| `FASIH_DASHBOARD_RESEARCH.md` | `coordination/2026-11-12-dashboard-research-brief.md` |
| `FASIH_ASK_2026-11-19.md`, `FASIH_ASK_2026-11-25.md` | `coordination/2026-11-19-ask-to-fasih.md`, `coordination/2026-11-25-ask-to-fasih.md` |
| `FASIH_REVIEW.md`, `HAMZA_HANDOVER.md` | `coordination/fasih-review-guide.md`, `coordination/hamza-handover.md` |
| `SKILLS_MANIFEST.txt` | `coordination/assistant-skills.txt` |
| `EVALUATION_REPORT.md` | `report/evaluation-report.md` |
| `demo/T18_mcp_beat.md`, `demo/T18_skills_beat.md`, `demo/FULL_DEMO_VIDEO.md` | `demo/t18-mcp-beat.md`, `demo/t18-skills-beat.md`, `demo/full-demo-video.md` |
| `setup/SETUP_STATUS.md` | `setup/setup-status.md` |

`report/`, `decisions/`, `results/`, `plan/`, `mockups/` and the rest of `setup/` stay as they are.

**`scripts/`**

| Today | Proposed |
|---|---|
| `bootstrap.sh`, `check-env.sh`, `prepush_local.sh`, `check_ai_coauthor.py`, `gen_directory.py`, `gen_tracker.py` | `dev/` (`check-env.sh` → `check_env.sh`) |
| `demo_mcp_beat.py`, `demo_skills_beat.sh` | `demo/` |
| `proxy_overhead.py`, `scorer_sweep.py`, `live_t16_stdio.py`, `live_t16b_http.py` | `eval/` |
| `provision_mcp_lab.py` | `lab/` |
| `report/build.py`, `lab/`, `demo/` (existing) | unchanged |

**`progress/`**: `tasks/T-16b-http-mcp-gateway.md` → `tasks/T-16b.md`; add `tasks/T-16.md` (scorer; PRs #42–#49).

## How it is carried out

- One PR, moves only (`git mv`, so history follows each file), plus the reference updates in the same PR. No content changes mixed in.
- Every reference is updated in the same PR: CI (`.github/workflows/`, which calls `check_ai_coauthor.py`, `check-env.sh` and `gen_directory.py`, and loops over `scripts/*`), tests that run the demo scripts, the runbooks, `docs/setup/vm-mon.md`, the report chapters, `CONTEXT.md`, `PROJECT_STATUS.md`, `DECISIONS.md`, `README.md`, and `scripts/gen_directory.py`. Entries in `history/` and lines in `ACTION.md` are records of their date and keep the old paths.
- CI's "scripts --help smoke" step loops over `scripts/*` only, so it is widened to `scripts/{dev,demo,eval}/*` in the same PR; otherwise the moved scripts would silently drop out of it.
- Checked before merging: the Markdown link check finds no broken link, `git grep` finds no old path outside `history/` and `ACTION.md`, the full suite and `merge-gate` pass, both demo scripts pass, and VM-MON is updated by the documented procedure and `check_lab.sh` passes.

## Consequences

- A reader finds a document by its kind, and every name follows one rule.
- Old links in closed PRs, issues and `history/` point to old paths. GitHub shows those files at the commit the link was made, so they still resolve there.
- About 100 references change at once. That is why it waits until after the presentation, and why it is one move-only PR that is easy to review.
