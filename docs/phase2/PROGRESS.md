# Phase 2 progress log

Newest entry last. Each entry: date, milestone, then done / in progress / blocked / next.

## 2026-12-06: Part 1, fresh start in the new repo

**Done**
- Inspected the Phase 1 clone (`~/Desktop/Final_Year_Project`, left unchanged). It has two
  remotes with **unrelated histories**: `org` = ContinuousIntegrityMonitor/Final_Year_Project
  (default `main`, the canonical one) and `origin` = HamzaFarooq3333/Final_Year_Project (the
  older fork, default `t01-project-infrastructure`). Every Fasih commit on the old fork is
  already in `org/main` in a newer form, checked by comparing file contents.
- Working tree was clean. Unmerged work at the time: Fasih's open PRs #87 and #88, the
  `fyp1-date-dec-w1` branch, and Hamza's open asks #77 and #86.
- Export base: `org/main` @ `ca7008f` (2026-12-04), with PRs **#88** (short FYP I report),
  **#86** (FYP II learned-IDS research and ask) and **#77** (evaluation auto-disconnect and
  CIM-facade ask) merged in a scratch clone. Log-table conflicts in `ACTION.md` were resolved by
  keeping all rows in date order; for `CONTEXT.md` and `PROJECT_STATUS.md` the newer `main` side
  was kept. Exported 369 tracked files with `git archive`.
- Pre-commit scan: gitleaks v8.24.0 found no leaks. The only `.env` files are `.env.example` (no
  values) and three lab `vm.env` files (VM settings). Nothing is larger than 400 KB (6.3 MB in
  total). The only personal data is email addresses that are already public in the org repo.
- `git init -b main`, commit `ca7d026` "chore: initial commit", pushed to
  `fasih-moin/cim` (private).
- Fresh `.venv` via `scripts/bootstrap.sh`: `check-env.sh --dev` 7/7 PASS. Locally: ruff format,
  ruff lint and mypy (61 files) clean; **540 passed**, coverage **90.06%**; AI-co-author guard,
  scripts `--help` smoke and DIRECTORY freshness all pass.
- GitHub Actions on `main`: `push-gate` **success** in 1m20s (run 47580214927).
- CI job names for the ruleset: **`push-gate`** and **`merge-gate`**.

**Notes**
- The repo's CI rejects AI co-author trailers in any commit (`scripts/check_ai_coauthor.py`), so
  commits carry no AI credit.
- The locked MCP Python SDK is `mcp` 1.30.0 (`mcp>=1.6.0,<2`); Phase 2 research covers v2.

## 2026-12-06: Part 2, repo housekeeping (branch `chore/repo-setup`)

**Done**
- Repo references point at `fasih-moin/cim`: `scripts/lab/lab.sh` (now overridable with
  `CIM_REPO_URL`), the demo video caption, `docs/setup/cim-pipeline.md`,
  `docs/setup/vm-mon.md`. Historical records (ADRs, history/, progress/, the FYP I report) are
  left as written.
- `CODEOWNERS`: `* @fasih-moin` only.
- `README.md` rewritten: "CIM — Phase 2", CI badges, setup, tests, Phase 1 credits and link.
- `CLAUDE.md` added: rules, layout, setup, checks, branch/PR workflow, commit style.
- merge-gate PR-title rule changed from `T-XX:` to Conventional Commits
  (`scripts/check_pr_title.py` + tests).
- GitHub Actions pinned to commit SHAs on Node 24 releases: `actions/checkout` v7.0.1,
  `astral-sh/setup-uv` v10.4.2 (v4/v5 ran on the deprecated Node 20).
- `docs/phase2/` added to the `DIRECTORY.md` map.

**In progress**
- PR for `chore/repo-setup`, waiting for CI.

**Next**
- Owner merges the PR; Part 3a research (`docs/phase2/research/connections.md`).
