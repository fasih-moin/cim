# CLAUDE.md

Guidance for Claude (and any other contributor) working in this repository. Phase 2 of CIM
(Continuous Integrity Monitor) is a final-year project developed by one person, Fasih
(GitHub `fasih-moin`). See `README.md` for what CIM does.

## Working rules (from the owner, always apply)

- **Explain git/gh commands.** Before running any `git` or `gh` command, show it and say in one
  line what it does. The owner is new to git.
- **Production quality.** Clean Conventional Commits, tests for every change, no shortcuts.
- **Never force-push.** Ask before anything destructive or irreversible: deleting files or
  branches, rewriting history, changing repo settings or rulesets, publishing anything.
- **Branches and PRs only.** `main` changes only through PRs that the owner merges. Never push to
  `main` and never merge a PR yourself.
- **Status updates.** After each milestone, give a short status (done / in progress / blocked /
  next) and append an entry to `docs/phase2/PROGRESS.md`.
- **Secrets.** Never print or commit API keys or tokens. Keys come from environment variables or
  a gitignored `.env`; `.env.example` lists names only. Ask before any connection that needs an
  API key or the owner's accounts.
- **Phase 1 repo is read-only.** `~/Desktop/Final_Year_Project` must not be changed (files,
  branches, remotes). Read it, never write to it.

## Project layout

```
src/cim/            Python package (src layout), entry point `cim = cim.cli:app`
  common/           event contract (schema/: envelope, canonical JSON), store + chain.py,
                    config, scorer, watchdog (collector supervisor), status
  mcp/              MCP side: stdio capture proxy, HTTP gateway, inventory, drift
  skills/           skills side: runner, per-invocation systemd scopes (scoped.py),
                    execute, collector, watcher
  connections/      Phase 2: connections.toml, registry, MCP and skill adapters, sandbox,
                    the broker and its daemon (`cim broker serve`), event log, auto-disconnect
  worker/           Phase 2: the worker model's tool loop (Claude), only through the broker
  dashboard/        local HTML dashboard (`cim dashboard`, read-only unless --demo)
  adjudicator/, attestation/, correlation/, scanners/   FYP II placeholders
tests/              common/, mcp/, skills/ unit tests; sys/ system tests; lab tests need VMs
scripts/            bootstrap.sh, check-env.sh, guards (check_*.py), generators, demo, lab, report
corpora/            skill corpus (+ _attacks/ fixtures) and the HexStrike pin
docs/phase2/        Phase 2: PROGRESS.md, research/, design/, LIVE_TEST_REPORT.md
docs/               FYP I report, ADRs (decisions/), threat model, runbooks (Phase 1 record)
progress/, history/ Phase 1 task status and audit log: frozen, do not update for Phase 2 work
```

`DIRECTORY.md` is generated: edit `scripts/gen_directory.py`, then run
`python scripts/gen_directory.py`. Never hand-edit `DIRECTORY.md` (merge-gate checks it).
The root `ACTION.md`, `CONTEXT.md` and `PROJECT_STATUS.md` are Phase 1 team-coordination
records; Phase 2 progress goes in `docs/phase2/PROGRESS.md` instead.

## Dev setup

Fedora or Ubuntu with a systemd user session, `strace`, Docker Engine, and `uv`.

```bash
bash scripts/bootstrap.sh          # .venv (Python 3.12), uv sync --all-extras, pre-commit hooks
source .venv/bin/activate
bash scripts/check-env.sh --dev    # must end with "OK: environment checks passed (--dev)"
```

Dependencies are locked in `uv.lock`. Change them with `uv add` / `uv lock`, never by hand.

## Tests, lint and types

Run the same checks CI runs before every push:

```bash
ruff format --check . && ruff check . && mypy src/cim
pytest -m "not lab" --cov=cim --cov-fail-under=60
python scripts/check_ai_coauthor.py --rev HEAD
python scripts/gen_directory.py && git diff --exit-code -- DIRECTORY.md
```

- Pytest markers: `sys` (system tests, run in merge-gate), `lab` (need lab VMs, never in CI),
  `slow`.
- mypy runs in `strict` mode on `src/cim`. Ruff line length is 100.
- Every script in `scripts/` must answer `--help` (CI smoke-tests this).
- CI stays offline: no live MCP servers, no network services, no API keys. Integration tests
  use local fake servers. Live tests are run by hand and reported in
  `docs/phase2/LIVE_TEST_REPORT.md`.
- Pre-commit runs the **locked** ruff (from `uv.lock`, through `uv run`) with exactly CI's
  `ruff check .` and `ruff format --check .`, plus gitleaks, on each commit. The hooks only check;
  fix with `ruff check --fix .` and `ruff format .`. Ruff also formats Python code blocks in
  Markdown files, so run the full gate on docs-only changes too.

CI jobs (required in the `main` ruleset): **`push-gate`** (every push) and **`merge-gate`**
(every PR to `main`).

## Branch and PR workflow

1. Start from an up-to-date `main`: `git switch main && git pull --ff-only`.
2. Branch: `git switch -c <type>/<short-slug>`, e.g. `feat/connections-registry`.
3. Make small commits, run the checks above, then push: `git push -u origin <branch>`.
4. Open the PR: `gh pr create`. The **title must be a Conventional Commit** (checked by
   `scripts/check_pr_title.py`) because PRs are squash-merged and the title becomes the commit
   subject on `main`. The body says what changed, why, and how it was tested.
5. Wait for `push-gate` and `merge-gate` to pass (`gh pr checks --watch`), then tell the owner
   the PR is ready. The owner merges.

## Commit style

[Conventional Commits](https://www.conventionalcommits.org/):
`type(scope): description`, where type is one of `feat fix docs test refactor perf build ci chore
style revert`. Use the imperative mood, no trailing period, and keep the subject at 72 characters
or fewer. Add a body for the why. Use `!` and a `BREAKING CHANGE:` footer for breaking changes.

**No AI author or co-author credit in commits.** No `Co-authored-by:` trailer naming Claude,
Cursor, Copilot and so on, and no AI identity as author or committer.
`scripts/check_ai_coauthor.py` fails CI on the whole history, and since history is never
rewritten, one bad commit on `main` would break CI permanently.
