# CIM Phase 2: handoff

**What this is:** where Phase 2 of CIM (Continuous Integrity Monitor) stands on 7 December
2026, what is left, and how to pick the work up. Phase 2 is developed by Fasih
(`fasih-moin`).

**State in one line:** Part 3 of the brief (the Connections layer) is **complete and
merged**. Research, design, build, live tests and the report are all done; `main` is at
`807e43f`. The only item left from the brief is a live run of `cim worker run`, which needs
Claude API credits.

## 1. What CIM Phase 2 does

A worker model reaches MCP servers and Agent Skills **only through the CIM broker**.

- **Pinning:** a server or skill exposes nothing until the owner reviews its definition and
  pins it. A later change to that definition is quarantined until the owner approves it
  again.
- **Checks on every call:** each call is checked against the pinned definition, an
  allow-list, rate and call budgets, and content rules. A credential in a result is
  redacted, and a hostile result is withheld.
- **Logging:** every request, response and lifecycle event is a hash-chained event in the
  store, with anchors kept outside it. `cim log verify` detects any edit, deletion or
  truncation.
- **Automatic disconnects:** on idle, drift, consecutive errors, a crash, a rate or budget
  breach, a disallowed tool, or the end of the worker's session.
- **Sandbox:** stdio servers run in a systemd scope under bubblewrap. They have no network
  unless allowed, the filesystem is read-only, and the user's home and runtime folder are
  hidden.
  `cim worker run` runs the worker the same way, in a `cim-worker-…` scope. The daemon then
  lets it call only the session and tool methods (design §4.2).
- **Two kinds of worker:**
  - `cim worker run`: Claude Sonnet 5.5 through the Claude API;
  - `cim broker mcp`: any MCP client, such as Claude Code, uses CIM as its only MCP server.

## 2. What is done

| Part | What | Where |
|---|---|---|
| 1 | Fresh start: a new private repo, with Phase 1 brought over and the old repo left read-only | #1 |
| 2 | Housekeeping: CI gates (`push-gate`, `merge-gate`), pre-commit, PR-title and AI-co-author checks, `CLAUDE.md` | #1, #4 |
| 3a | Research: MCP spec 2026-07-28, MCP SDK 2.x, Agent Skills, sandboxing | `docs/phase2/research/connections.md` (#2) |
| 3b | Design, approved by the owner (D1–D10), with "As built" notes added as each PR landed | `docs/phase2/design/connections.md` (#2) |
| 3c | Build: all 9 planned PRs (A–I), plus the `cim broker mcp` follow-up | #3, #5–#15 |
| 3d | Live tests: real servers, skills and Claude Code; 8 scenarios; 2 defects found and fixed | #16, #17; evidence in `~/cim-live/evidence/` |
| 3e | Live test report | `docs/phase2/LIVE_TEST_REPORT.md` (#18) |

### Every PR

| PR | Title |
|---|---|
| #1 | chore: set up the Phase 2 repository |
| #2 | docs(phase2): connections layer research and design |
| #3 | build(deps): move to the MCP Python SDK 2.x *(plan A)* |
| #4 | chore(pre-commit): run the locked ruff with CI's commands |
| #5 | feat(connections): add the connection registry *(B)* |
| #6 | feat(connections): add stdio and HTTP MCP client adapters *(C)* |
| #7 | feat(connections): add the skills adapter *(D)* |
| #8 | feat(broker): add the hash-chained broker event log *(E1)* |
| #9 | feat(broker): add the broker core *(E2a)* |
| #10 | feat(broker): serve the broker on a local socket *(E2b)* |
| #11 | feat(broker): add auto-disconnect *(F)* |
| #12 | feat(worker): add the worker model tool loop *(G)* |
| #13 | feat(cli): add cim connections and worker commands *(H)* |
| #14 | feat(dashboard): add the Connections page *(I)* |
| #15 | feat(broker): serve the broker's tools as an MCP server *(J, the "#77 facade")* |
| #16 | fix(broker): end the facade's session when its client stops it *(found live)* |
| #17 | fix(sandbox): hide user files and the broker socket from servers *(found live, critical)* |
| #18 | docs(phase2): add the live test report |

**Quality at handoff:**
- 1007 tests (`pytest -m "not lab" --cov=cim`), about 92.6% coverage, mypy strict;
- both CI gates green on every PR;
- gitleaks clean over the whole history;
- every bug found and fixed along the way is recorded in `docs/phase2/PROGRESS.md`.

### Owner decisions in force

- **Worker model:** Claude Sonnet 5.5 (`claude-sonnet-5-5`), effort `low`, with server-side
  refusal fallbacks on (they can be switched off).
- **MCP SDK:** `mcp>=2.3,<3`. The Phase 1 proxy and gateway stay observe-only.
- **Design decisions:** D1–D10 (design §12). Among them:
  - one daemon is the only store writer;
  - approval happens only in the CLI, never on the dashboard;
  - a worker session's tool list is fixed for the session.
- **Merging:** the owner merges PRs. Claude merged one only when the owner asked, and only
  once it was green.

## 3. What is left

### From the brief

1. **A live run of `cim worker run`**, the Claude API worker. It is built and tested in CI
   with a scripted model, and the request is checked field by field. It has not run live,
   because the owner has no API credits yet. To do it:

   ```bash
   # put ANTHROPIC_API_KEY in the gitignored .env next to cim.toml (the sandboxed worker
   # cannot use an `ant auth login` profile)
   cim broker serve --config ~/cim-live/cim.toml &
   cim worker run --config ~/cim-live/cim.toml --task "What time is it in Tokyo?" --connections time
   ```

   The worker runs sandboxed. The sandbox hides an `ant auth login` profile, so use
   `ANTHROPIC_API_KEY` (in the environment or the `.env`) or `ANTHROPIC_AUTH_TOKEN`.
   `--no-sandbox` can use the profile, but the run is then logged as a warning.

   Then add the result to `LIVE_TEST_REPORT.md`, under "Not tested live".

   If Claude Code warns that its own `/login` is expiring, run `/login` first. Otherwise
   Claude Code may switch to the `ant` sign-in and bill its conversation to that Console
   organization.

### The worker sandbox (in progress)

Brief: run `cim worker run` in a sandbox, in two stages, one PR each.

| Stage | What | State |
|---|---|---|
| 1 | The worker in a `cim-worker-…` scope under bubblewrap; the daemon allows that scope only `sessions.start/turn/end` and `tools.list/call`, and logs each refusal | PR open |
| 2 | Network limited to `api.anthropic.com:443` (today it is fully on) | Next: options to be proposed to the owner first |

### Suggested follow-ups (from the report; not required by the brief)

| # | Follow-up | Why |
|---|---|---|
| 1 | **Run skills under bubblewrap too** | Skills still use the Phase 1 exec path (a scope plus strace, no bwrap), so a skill script can read the user's files. The broker already refuses skills; the files are the gap. Residual risk in design §9 |
| 2 | Let `cim broker mcp` start with only the usable connections, and report the rest | Today one unapproved connection makes the whole facade refuse to start (report O1) |
| 3 | A `cim connections reload` command | A hand edit to `connections.toml` is logged only at the next daemon start (O3) |
| 4 | Re-check less often on a long-running daemon, or log only failed re-checks | 76 timed integrity events in 30 minutes for five connections (O4) |
| 5 | Copy anchors off the machine routinely (`cim log anchor --to …`) | Anchors on the same account can be rewritten by whoever has that account |
| 6 | Live tests of remote HTTP servers | HTTP is tested only in CI. Remote servers that need accounts need the owner's OK |

### Housekeeping

- **Merged branches** (`feat/*`, `fix/*`, `docs/*`) still exist on GitHub and locally.
  Deleting them needs the owner's OK.
- **`~/cim-live/`** is outside the repo and holds the live test workspace, store and raw
  evidence. Keep it as long as the raw evidence is wanted.
- **The repo is private on GitHub Free,** so rulesets and branch protection return 403 and CI
  checks can't be made "required". The owner merges only green PRs by hand.

## 4. Where things are

```
src/cim/connections/   config, secrets, registry, manifest, sandbox, mcp_client, skills,
                       rules, redact, evidence, events, eventlog, broker, watchdog, daemon,
                       client, editing, facade, cli
src/cim/worker/        model (AnthropicModelClient, ScriptedModelClient), loop, sandbox, cli
src/cim/dashboard/     connections.py, connections_page.py (+ the Phase 1 board)
docs/phase2/           research/, design/, PROGRESS.md, LIVE_TEST_REPORT.md
connections.example.toml   an annotated example
```

**Commands:**

```bash
cim broker serve | status | stop | mcp
cim connections list | status | add | remove | connect | disconnect | review | approve | watch
cim worker run --task "…" [--connections a,b] [--effort low] [--max-turns 30] [--token-budget 200000] [--no-sandbox]
cim log verify | anchor
cim dashboard --db <store> [--actions]          # /connections
```

**Files on the owner's machine:**
- `~/.config/cim/evidence.key`: the HMAC key, mode 0600, never in the store.
- `~/.local/state/cim/anchors.jsonl`: the anchors.
- `$XDG_RUNTIME_DIR/cim/broker.sock`: the daemon's socket.

## 5. Picking it up

1. **Read the rules:** `CLAUDE.md` (working rules, commands, PR workflow).
2. **Read the record:**
   - `docs/phase2/PROGRESS.md`: the running log, newest at the bottom;
   - `docs/phase2/LIVE_TEST_REPORT.md`;
   - design §11 (the plan) and §12 (the decisions).
3. **Set up the environment:**
   ```bash
   bash scripts/bootstrap.sh && source .venv/bin/activate
   bash scripts/check-env.sh --dev
   ```
4. **Before every push,** run the gate from `CLAUDE.md`: ruff, mypy, pytest with `--cov`,
   the AI-co-author check, and DIRECTORY freshness. Then open a PR with a
   Conventional-Commit title and let the owner merge it.

**Gotchas worth knowing:**
- **gitleaks:** a realistic fake secret in a test needs `# gitleaks:allow (fake)`. A refused
  commit leaves its files staged.
- **Markdown:** ruff also formats Python code blocks in Markdown, so run the gate on doc-only
  changes too.
- **SQLite threads:** the daemon's store connection belongs to the event-loop thread. Never
  read `broker.log` from a worker thread.
- **SIGINT:** Claude Code stops its MCP servers with SIGINT, and the MCP SDK reads stdin in a
  thread that can't be cancelled.
- **The sandbox hides `$HOME`:** a server that needs files there (an `npx` cache, data) lists
  them in `readable = [...]` in `connections.toml`.
- **No Node on the test machine:** use the Python reference servers (`uvx`/`uv pip`), as the
  live tests did.
