# PROJECT_STATUS — CIM (Layer-1 snapshot)

- **Updated:** 2026-12-03 (everything re-run for the presentation; report, evaluation report and slides checked against each other)
- **Phase:** FYP I / Phase 1 (SEE) — ends in the **first week of Dec 2026** with a presentation and an Open House poster ([ADR-008](docs/decisions/ADR-008-fyp1-committee-date.md); the advisor answered on 2026-12-02: research-outline report, cloud and the product items in FYP II)
- **Milestone:** December 2026 demo (C1–C6), the FYP I targets the advisor confirmed. **All six met.** C1–C5 live on VM-MON against real HexStrike (2026-12-02, and again 2026-12-03: PASS 5/5 twice); C6: the whole demo recorded live (2026-12-02)
- **Org `main` tip:** `ca7008f` (through **#85**: SRS + university report + short report; also #82–#84). **VM-MON last at `ca99d1c`**. Open on org: **#77** only (Hamza eval ask; ADR-008 = FYP II)
- **Findings:** [`docs/HAMZA_REVIEW.md`](docs/HAMZA_REVIEW.md) · Exchange: [`CONTEXT.md`](CONTEXT.md) · Log: [`ACTION.md`](ACTION.md)

## Remotes

| Remote | URL | Role |
|--------|-----|------|
| `origin` | https://github.com/HamzaFarooq3333/Final_Year_Project | Day-to-day + PR history |
| `org` | https://github.com/ContinuousIntegrityMonitor/Final_Year_Project | Committee / project home |

## Checked on 2026-12-03 (code at `dca1eb7`; VM-MON at `3fbb4f2`, same `src/`)

| What | Result | Where written up |
|------|--------|------------------|
| `pytest -m "not lab"` | 527 passed, 0 failed, 0 skipped; coverage 89.73%; ruff, ruff format, strict mypy clean; DIRECTORY fresh; no AI co-author | report §8.3, evaluation §5 |
| Attacks A1–A4, 10 runs each (laptop) | 40 of 40 as expected | report §8.1, evaluation §3.1 |
| Threshold sweep | identical to 25 Nov and 2 Dec: 0 of 680 at z ≥ 4; 7 of 7 injected changes | `docs/results/T16_threshold_sweep.md` |
| Proxy / tracing overhead | +0.09 ms median, 0.50 ms p95 / +30 ms median per helper run | report §8.3 |
| Known misses K1–K3 | missed 5 of 5 each, controls caught 5 of 5 (as before) | `docs/results/T18_known_misses.md` |
| Demo scripts (laptop) | MCP beat 6/6 twice; skills beat 8/8 | report §8.4 |
| Lab: `check_lab.sh`; `live-hexstrike.sh` ×2; skills beat on VM-MON; benign HexStrike session | PASS; PASS 5/5 twice; 17/17 checks; 3 of 300 false alarms at z ≥ 4 again (K4 missed again) | report §8.2, §8.4; evaluation §3.2, §4.3, §6 |

## Open / next

| Item | Owner | Status |
|------|-------|--------|
| Report draft to the advisor (due 3 Dec) | Fasih | Built to Word + PDF (`scripts/report/build.py`); send |
| Hand review and signature of the 28 test cases (report ch. 9) and of each chapter | Each member, own side | Open (committee requirement) |
| MCP wording of #78 on `main` (report §3.4, §3.6, §7.3, §8.1–§8.2, §8.6, §10.1) | Hamza | Open (CONTEXT item 00) |
| A joint rehearsal of both halves with both presenters | Both | Open |
| Open House poster | Both | Open (no file in the repo yet) |
| Repo collaborators (`undergradoffice.fos@itu.edu.pk` + advisor accounts, still to be given) | Whoever holds `fyp26_cim@gmail.com` | Open |
| PR #77 (evaluation auto-disconnect + facade) | Fasih decides; ADR-008 says FYP II | Open |
| ADR-009 repository layout | Hamza agrees or amends, after the presentation | Proposed |
| FYP II (advisor 2026-12-02): desktop app, agent bridge with no bypass, auto-disconnect, monitor as own user, cloud, full adversarial evaluation | — | Deferred |
| FYP II learned runtime IDS / fine-tune direction (advisor novelty feedback) | Fasih chooses package; Hamza MCP help after | Ask open: `docs/FYP2_LEARNED_RUNTIME_IDS.md`, `docs/FASIH_ASK_2026-12-04_fyp2_direction.md` |

## Done on org `main` (selected)

| Task | Summary | Evidence |
|------|---------|----------|
| T-13 | config → CLI → status/events → watch → acceptance | #51, #55–#59 |
| Lab VMs | VM-MON, VM-TGT, listener | #60 |
| T-17 | A1–A4, all four also run in the lab | #23, #62, #66 |
| T-18 | both beats, live HexStrike C2–C5, whole-demo video | #61–#63, #66, #68, #75 |
| Report + evaluation report | research outline, 10 chapters + 2 appendices; one evaluation report | #69, #70, #78 |
| Dashboard redesign, repo tidy | page.py; DIRECTORY maps every folder; ADR-009 proposed | #71, #74 |

## Decisions index

See [`DECISIONS.md`](DECISIONS.md). Agent skill names: [`docs/SKILLS_MANIFEST.txt`](docs/SKILLS_MANIFEST.txt).
