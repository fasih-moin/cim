# CIM — Continuous Integrity Monitor

Final Year Project, Information Technology University, Lahore (2026–2027). Advisor: Dr. Adnan Noor Mian; co-advisor: Mr. Sheryar.

AI agents such as Cursor and Claude are extended by **MCP servers** (tools the agent calls) and **agent skills** (folders of instructions and helper scripts the agent runs). Both are approved once and trusted afterwards. CIM watches for the moment that trust stops being deserved:

- **Integrity:** it fingerprints every tool schema and every skill file, and records each later change with a readable diff (an MCP *rug pull*, an edited skill).
- **Behaviour:** it captures every MCP tool call through a transparent proxy and traces every skill-helper run in its own cgroup, learns what normal use looks like, and raises an alert that names the feature that moved, even when every hash is unchanged (a *trigger*).
- **Evidence:** everything goes into one append-only store whose records are linked by a SHA-256 hash chain, checked by `cim verify-chain`.

![CIM architecture](docs/report/figures/architecture.svg)

**FYP I report:** [`docs/report/`](docs/report/) (chapters, filled into the university's report template by `scripts/report/build_thesis.py`; a short version from [`docs/report/short/`](docs/report/short/) with `--short`); **SRS:** [`docs/report/srs/`](docs/report/srs/) (`scripts/report/build_srs.py`). Group ID 58. **Demo runbooks:** [`docs/demo/`](docs/demo/). **Lab:** [`docs/setup/lab.md`](docs/setup/lab.md). Plan: [`docs/plan/Final_Year_Project_Latest.pdf`](docs/plan/Final_Year_Project_Latest.pdf).

**Status:** [`PROJECT_STATUS.md`](PROJECT_STATUS.md) · **Decisions:** [`DECISIONS.md`](DECISIONS.md) · **Context:** [`CONTEXT.md`](CONTEXT.md)

## Try it

```bash
git clone https://github.com/ContinuousIntegrityMonitor/Final_Year_Project.git
cd Final_Year_Project
bash scripts/bootstrap.sh && source .venv/bin/activate
pytest -m "not lab"                                   # 500+ unit and system tests
uv run python scripts/demo_mcp_beat.py --no-pause all # MCP half of the demo (stand-in)
bash scripts/demo_skills_beat.sh --no-pause           # skills half of the demo (Linux, strace)
```

The main commands: `cim init`, `cim inventory`, `cim watch`, `cim proxy`, `cim skills exec`, `cim status`, `cim events`, `cim verify-chain`, `cim dashboard` (`cim --help` for all of them).

## Repository layout

| Folder | What is in it |
|---|---|
| `src/cim/` | The Python package: `mcp/` (MCP side), `skills/` (skills side), `common/` (contract, store, scorer, config, supervisor), `dashboard/` |
| `tests/` | Unit tests per side, system tests (`sys`), lab tests (`lab`, need the VMs) |
| `scripts/` | Executables, playing the role of `bin/`: bootstrap, lab build, demo, report build, generators |
| `docs/` | Report, plan, decision records (ADRs), threat model, runbooks, results |
| `corpora/` | The skill corpus and the HexStrike pin used in tests and the lab |
| `progress/`, `history/` | Task status and the audit log |

## Members

| Role | GitHub |
|------|--------|
| Muhammad Hamza Farooq (MCP) | [@HamzaFarooq3333](https://github.com/HamzaFarooq3333) |
| Muhammad Fasih Ud Din (Skills) | [@fasih-moin](https://github.com/fasih-moin) |

Org / committee home: [ContinuousIntegrityMonitor/Final_Year_Project](https://github.com/ContinuousIntegrityMonitor/Final_Year_Project)  
Day-to-day + PR history: [HamzaFarooq3333/Final_Year_Project](https://github.com/HamzaFarooq3333/Final_Year_Project)

Either member may push from their own laptop. Every push runs **ci-push**; every PR to `main` runs **merge-gate**. Push accepted work to **both** remotes (ADR-002).

## Developer setup (Linux or WSL2 Ubuntu)

```bash
git clone https://github.com/HamzaFarooq3333/Final_Year_Project.git
cd Final_Year_Project
git remote add org https://github.com/ContinuousIntegrityMonitor/Final_Year_Project.git
# Install uv: https://docs.astral.sh/uv/
bash scripts/bootstrap.sh
source .venv/bin/activate
bash scripts/check-env.sh --dev
pytest -m "not lab"
```

Windows: develop inside **WSL2 Ubuntu** (Docker/cgroups need Linux). Install **Docker Engine + CLI inside Ubuntu** (not Docker Desktop). Verify with `docker run --rm hello-world`.

### Fasih (other laptop)

1. Accept the GitHub collaborator invite (personal and/or org).
2. Clone on Linux or WSL2 Ubuntu; add the `org` remote as above.
3. Run `scripts/bootstrap.sh` then `scripts/check-env.sh --dev`.
4. Work on a task branch `tXX-slug`, push, open a PR titled `T-XX: ...`.
5. CI evaluates your push the same as Hamza’s — no special setup beyond write access.

## Workflows

- `.github/workflows/ci-push.yml` — every push, every branch
- `.github/workflows/merge-gate.yml` — PRs to `main` (title lint, DIRECTORY freshness, sys tests)

Same workflow files ship to both remotes so the org repo runs the same pipeline after the first push.

## Ownership map

See [`DIRECTORY.md`](DIRECTORY.md) (generated) and [`CONTEXT.md`](CONTEXT.md). Agent skill names used in this workspace: [`docs/SKILLS_MANIFEST.txt`](docs/SKILLS_MANIFEST.txt).

