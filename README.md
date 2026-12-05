# CIM — Phase 2

[![ci-push](https://github.com/fasih-moin/cim/actions/workflows/ci-push.yml/badge.svg?branch=main)](https://github.com/fasih-moin/cim/actions/workflows/ci-push.yml)
[![merge-gate](https://github.com/fasih-moin/cim/actions/workflows/merge-gate.yml/badge.svg)](https://github.com/fasih-moin/cim/actions/workflows/merge-gate.yml)

**CIM (Continuous Integrity Monitor)** watches the tools an AI agent is allowed to use, namely
**MCP servers** and **Agent Skills**, and records what they do in a tamper-evident log. An MCP
server or a skill is approved once and trusted afterwards. CIM notices when that trust stops
being deserved:

- **Integrity:** it fingerprints every MCP tool definition and every skill file, and records each
  later change (an MCP *rug pull*, an edited skill).
- **Behaviour:** it captures MCP tool calls through a proxy and traces every skill-helper run in
  its own systemd scope, and alerts when behaviour drifts even though every hash is unchanged.
- **Evidence:** every record goes into one append-only store linked by a SHA-256 hash chain
  (`cim verify-chain`).

Phase 2 (FYP II) turns the monitor into a **broker**. A worker model reaches MCP servers and skills
only through CIM. Every request, response and lifecycle event is logged and hash-chained, and a
connection that drifts or misbehaves is disconnected automatically. Plans, research, designs and
the running progress log are in [`docs/phase2/`](docs/phase2/).

## Requirements

- Linux with a systemd **user** session (`systemctl --user status` works). Each helper run gets its
  own cgroup scope.
- `strace` (skill-helper tracing) and Docker Engine (`docker run --rm hello-world` works).
- [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you.

## Setup

```bash
git clone https://github.com/fasih-moin/cim.git
cd cim
bash scripts/bootstrap.sh          # .venv, locked dependencies, pre-commit hooks
source .venv/bin/activate
bash scripts/check-env.sh --dev    # must print "OK: environment checks passed"
cim --help
```

## Tests and checks

```bash
pytest -m "not lab"                # unit, contract and system tests (what merge-gate runs)
pytest -m "not sys and not lab"    # the faster set that push-gate runs
ruff format --check . && ruff check . && mypy src/cim
```

Tests marked `lab` need the Phase 1 lab VMs ([`docs/setup/lab.md`](docs/setup/lab.md)) and never
run in CI. CI has two jobs:

| Job | Workflow | Runs on | Adds |
|---|---|---|---|
| `push-gate` | `.github/workflows/ci-push.yml` | every push, every branch | lint, types, gitleaks, unit tests, coverage ≥ 60% |
| `merge-gate` | `.github/workflows/merge-gate.yml` | every PR to `main` | Conventional Commit PR title, system tests, `DIRECTORY.md` freshness |

## Main commands

`cim init`, `cim inventory`, `cim watch`, `cim proxy`, `cim skills exec`, `cim status`,
`cim events`, `cim verify-chain`, `cim dashboard`. `cim --help` lists all of them.

## Repository layout

| Folder | What is in it |
|---|---|
| `src/cim/` | The Python package: `mcp/` (MCP side), `skills/` (skills side), `common/` (event contract, store, scorer, config, supervisor), `dashboard/` |
| `tests/` | Unit tests per side, system tests (`sys`), lab tests (`lab`) |
| `scripts/` | Bootstrap, checks, generators, demo, lab and report scripts |
| `docs/` | Phase 2 docs (`phase2/`), FYP I report, decision records, threat model, runbooks |
| `corpora/` | The skill corpus and the HexStrike pin used in tests and the lab |
| `progress/`, `history/` | Phase 1 task status and audit log (kept as a record) |

[`DIRECTORY.md`](DIRECTORY.md) maps every folder. Contributor and agent rules are in
[`CLAUDE.md`](CLAUDE.md).

## Phase 1 credits

Phase 1 (FYP I, 2026) was built by **Muhammad Hamza Farooq** ([@HamzaFarooq3333](https://github.com/HamzaFarooq3333),
MCP side) and **Muhammad Fasih Ud Din** ([@fasih-moin](https://github.com/fasih-moin), skills side)
at Information Technology University, Lahore. Advisor: Dr. Adnan Noor Mian; co-advisor:
Mr. Sheryar. Its full commit and review history is in
[ContinuousIntegrityMonitor/Final_Year_Project](https://github.com/ContinuousIntegrityMonitor/Final_Year_Project).
This repository started from that repository's `main` at `ca7008f` (2026-12-04). The FYP I report
is in [`docs/report/`](docs/report/).

Phase 2 is developed by Muhammad Fasih Ud Din.
