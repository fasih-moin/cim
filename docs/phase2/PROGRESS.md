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

## 2026-12-06: Part 2 merged; Part 3a research; Part 3b design

**Done**
- PR #1 squash-merged as `7e04341`. The owner asked Claude to merge it this one time; every
  other PR is merged by the owner.
- Found: the repo is **private on GitHub Free**, where rulesets and branch protection are
  unavailable (API returns 403). `push-gate`/`merge-gate` cannot be required until the repo moves
  to GitHub Pro (free through the GitHub Student Developer Pack) or becomes public.
- 3a research: `docs/phase2/research/connections.md`.
  - MCP `2026-07-28` is stateless: no `initialize`, `server/discover` required.
  - `mcp` 2.3.0 is the current SDK.
  - Covers the Agent Skills spec, the gateway mechanisms to borrow, and a map of the Phase 1
    code to reuse.
  - Claude tool names cannot contain dots.
- Owner decisions:
  - Worker model: Claude Sonnet 5.5 at effort `low`.
  - Move to `mcp>=2.3,<3`.
  - Keep the Phase 1 proxy and gateway as an observe-only path.
- 3b design: `docs/phase2/design/connections.md`, covering:
  - the broker daemon, which is the only path;
  - sandboxed stdio servers (systemd user scope with limits, plus `bwrap`), both checked on
    this machine;
  - full-definition pins with quarantine;
  - the `broker` event kind with HMAC content hashes on the Phase 1 chain, anchors and
    `cim log verify`;
  - auto-disconnect triggers, the worker loop, the CLI and dashboard page, a threat model,
    tests, and the PR plan A–I;
  - decisions D1–D10 for the owner.
- PR-A (`build(deps): move to the MCP Python SDK 2.x`) is ready on its own branch:
  - the test server is on `MCPServer`;
  - the clients are on `Client`;
  - the proxy records `server/discover` sessions;
  - 543 tests pass locally.
- Found: the pre-commit ruff (v0.9.10) and the locked ruff (0.16.10) sort `mcp` imports
  differently, because `tests/mcp/` makes `mcp` look first-party. PR-A sets
  `known-third-party = ["mcp"]` so both versions agree.

**In progress**
- The research and design PR (owner review; merging it approves the design).
- The PR-A PR.

**Blocked**
- Nothing.

**Next**
- After design approval, PR-B (`feat(connections): add the connection registry`).
- Proposed small follow-up: make the pre-commit hook run the locked ruff, so there is only one
  ruff version.

## 2026-12-06: design approved; SDK 2.x merged; one ruff for pre-commit and CI

**Done**
- PR #3 `build(deps): move to the MCP Python SDK 2.x`, squash-merged as `0c81ec7`.
- PR #2 `docs(phase2): connections layer research and design`, squash-merged as `ab59847`.
  **The design and decisions D1–D10 are approved.**
- The owner asked Claude to merge #2 and #3, and each was merged only with `push-gate` and
  `merge-gate` green.
- #2 first failed CI. Ruff 0.16 also formats Python code blocks inside Markdown, and the SDK
  example in the research notes was not in ruff's style. Fixed in the PR. The lesson: run the
  full gate on docs-only changes too (now written in `CLAUDE.md`).
- This PR: the pre-commit ruff hooks run the locked ruff through `uv run` with exactly CI's
  commands. The separately pinned ruff v0.9.10 is gone, and
  `tests/common/test_precommit_config.py` guards against drift. `pytest -m "not lab"`:
  569 passed.

**In progress**
- `chore(pre-commit): run the locked ruff with CI's commands`.

**Next**
- PR-B `feat(connections): add the connection registry`: `connections.toml` model and
  validation, secrets resolution, the state machine, and state projected from events
  (design §3, §11).

## 2026-12-06: PR #4 merged; PR-B, the connection registry

**Done**
- PR #4 squash-merged as `790a2ab` (both gates green; merged at the owner's request).
  Pre-commit now runs the locked ruff with CI's own commands.
- PR-B (`feat(connections): add the connection registry`), design §3 and §11:
  - `connections.toml` (`cim.connections.config`): stdio, HTTP and skill connections, with:
    - `[defaults]` thresholds and per-connection overrides;
    - stdio sandbox options (`network`, `writable`, `limits`);
    - tool allow-lists;
    - paths relative to the file;
    - https for remote MCP URLs;
    - transport-owned headers protected;
    - secret-looking headers and env values must be `${secret:NAME}` references.
    `cim.toml` gains `[connections] file`, defaulting to the folder `cim.toml` is in.
  - `cim.connections.secrets`: references resolved from `CIM_SECRET_<NAME>`, then the
    gitignored `.env`. Values never appear in `repr`/`str` or in errors.
  - `cim.connections.events`: lifecycle and call-outcome payloads, with closed reason sets.
  - `cim.connections.registry`: the design §3.3 state machine as a pure `transition()`, and a
    `Registry` projected from events. The event log is the source of truth, and there is no
    state file.
  - 122 new tests; 100% line and branch coverage of `cim.connections`.

**In progress**
- The PR-B pull request.

**Next**
- PR-C `feat(mcp): add stdio and HTTP client adapters`: shared scope module, scoped and bwrap
  launcher, adapters on the SDK `Client`, raw-definition pins, fake servers.

## 2026-12-06: PR #5 merged; PR-C, MCP client adapters and the sandboxed launch

**Done**
- PR #5 (PR-B, the connection registry) squash-merged as `5171ef9`, both gates green, at the
  owner's request.
- PR-C (design §4.2, §4.3, §5.1):
  - `cim.common.scope`: the systemd-scope primitives moved out of `cim.skills.scoped`, which
    re-exports its old names. All 185 skills and system tests pass unchanged on real scopes.
  - `cim.connections.manifest`: the pin document, `cim-mcp-manifest/1`, hashed with SHA-256
    over Phase 1 canonical JSON. It covers identity, server instructions and every tool field
    as sent (unknown fields included); it is order-independent and leaves out the server
    version and paging fields.
  - `cim.connections.sandbox`: `plan_launch` for stdio servers. Each server gets its own
    systemd user scope (`MemoryMax`/`TasksMax`/`CPUQuota`) and runs under `bwrap`
    (read-only `/`, private `/tmp`, fresh `HOME`, declared writable paths, no network unless
    `network = true`). `network = false` without `bwrap` is refused.
  - Secrets reach the server only through the process environment, never a command line.
    `env --unset` drops `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `INVOCATION_ID` and the
    SDK's host variables.
  - `cim.connections.mcp_client`: `McpAdapter` on the SDK v2 `Client` (protocol negotiation,
    no cache), with a raw-JSON tee so pins see unknown fields. The tee keeps only the newest
    reply of each method. Calls run one at a time per connection, with typed outcomes:
    timeout, connection lost, protocol error, `input_required` refused. Definitions cover
    every page, with page and size limits.
  - Adapter factories: stdio (stderr captured; scope killed and `HOME` removed on close) and
    Streamable HTTP (secret headers on a broker-owned `httpx2` client that the adapter closes).
  - Tests: a configurable stdlib fake MCP server (both eras); a real SDK Streamable HTTP
    server on loopback (it proves the resolved `Authorization` header arrives); `sys` tests on
    the real scope plus `bwrap`. The `sys` tests show the server's environment is exactly the
    planned one, the secret is in no command line, the cgroup limits are applied, there is no
    network (not even host loopback) unless allowed, only writable paths can be written, and
    close kills the scope, even a child the server left running.
- Found and fixed while testing:
  - systemd adds `INVOCATION_ID` to every unit, and `bwrap` sets `PWD`. The first is now
    removed; the second is recorded as part of the planned environment.
  - A shielded cancel scope around the SDK's exit stack broke anyio's scope nesting; it was
    removed.

**Deferred (by design to a later PR)**
- `tools/list_changed` subscriptions, together with the re-check triggers in PR-E/F.
- Tool-name exposure and sanitising (`mcp__<id>__<tool>`), in the broker (PR-E).

**Next**
- PR-D `feat(skills): add the skills adapter`.

## 2026-12-06: PR #6 merged; PR-D, the skills adapter

**Done**
- PR #6 (PR-C, the MCP adapters and the sandboxed launch) squash-merged as `5422867`, both
  gates green, at the owner's request. Its 749 CI tests included the real-sandbox `sys` tests
  (none skipped on the runner).
- PR-D (design §4.4, §5.1), `cim.connections.skills`:
  - **Pin, `cim-skill-manifest/1`:** the parsed frontmatter plus every file (path, mode,
    size, SHA-256). Symlinks are pinned by target, and a symlink out of the folder, or any
    special file, is refused. `.git/` is left out; everything else counts, a new `.pyc`
    included. Limits: 2000 files, 50 MB.
  - **Frontmatter:** real YAML (`yaml.safe_load`; PyYAML is now a runtime dependency). A
    missing description or invalid YAML refuses the skill. Other spec deviations are
    findings, and the skill still loads (the specification asks for leniency).
  - **Actions:** `load` (instructions and file list), `read` (text files under `references/`
    and `assets/` only), and `run` (`.py`/`.sh` helpers under `scripts/` only, at most 32
    args, run through Phase 1's `cim skills exec`: its own systemd scope, strace, clean
    environment, behaviour record and scoring). `read`/`run` are refused until `load` in the
    same session.
  - 43 tests (`sys` ones on real scopes and strace), 98% coverage of the module.

**Next**
- PR-E `feat(broker): add the broker and hash-chained event log`, the largest PR:
  - envelope v1.2 (the `broker` kind);
  - redaction and HMAC content hashes, anchors and `cim log verify`;
  - the broker daemon and socket API, the call path, policy and content rules;
  - pin re-checks, quarantine and approval.

## 2026-12-06: PR #7 merged; PR-E split, E1 the hash-chained event log

**Done**
- PR #7 (PR-D, the skills adapter) squash-merged as `f78d82e`, both gates green (792 tests in
  CI), at the owner's request.
- PR-E is split in two: **E1, the event log** (this PR) and **E2, the broker daemon** (next).
- E1, design §5.2 and §5.3:
  - **Envelope v1.2**, kind `broker`. A connection's events sit under its `mcp_server` or
    `skill` artefact, worker events under `monitor`/`worker`. The record hash formula is
    unchanged, so old stores still verify. All 572 Phase 1 tests pass unchanged.
  - **`cim.connections.events`:** every design §5.2 event (lifecycle, discovery, integrity,
    calls, policy, worker turns), each with the optional `content` block. The registry
    treats evidence-only events as no change and skips worker events.
  - **`cim.connections.redact`:** by key inside free-form trees only (`args`, `result`), by
    pattern (private keys, Anthropic/OpenAI/GitHub/AWS/Slack/Google keys, JWT, bearer) and by
    resolved secret value everywhere. Caps: 2 KiB per string, 100 items, depth 24.
  - **`cim.connections.evidence`:** HMAC-SHA256 over the full payload (decision D3). The key
    is at `~/.config/cim/evidence.key` (0600, refused if others can read it). The key is not
    needed to verify the chain.
  - **`cim.connections.eventlog`:**
    - `EventLog.append`: HMAC, redact, cap at 32 KiB (free-form fields first, then lists),
      validate as an event and through the envelope, then append to the Phase 1 chain.
    - `records()` for registry replay.
    - Anchors outside the store (`~/.local/state/cim/anchors.jsonl`) and `verify_log`
      (chain, broker payloads, anchors).
  - **`cim log verify | anchor`** (`cim.connections.cli`, mounted like the Phase 1 sides).
    `--anchored-as` checks a copy against the original's anchors. `cim events --kind broker`
    words broker records.
  - Tested: edits, deletions, time changes, a cut tail and a rebuilt store are all caught
    (Phase 1 `verify-chain` alone passes a cut tail; the anchors catch it). Broker records
    that skipped the event log are flagged.
  - Design note: calls sit under the connection's artefact, not `mcp_tool` (design §5.2
    updated).

**Next**
- E2 `feat(broker): add the broker daemon`:
  - the socket API, tool naming and exposure;
  - the call path (allow-list, schema validation, pin re-check);
  - content rules, quarantine and approval;
  - auto-anchoring at session end.

## 2026-12-06: PR #8 merged; E2 split, E2a the broker core

**Done**
- PR #8 (E1, the event log) squash-merged as `da4d3fe`. Both gates were green (836 tests,
  CI's gitleaks history scan clean), and it was merged at the owner's request.
- E2 is split: **E2a, the broker core** (this PR) and **E2b, the socket daemon** (next).
- E2a, design §4:
  - **`cim.connections.rules`**, content rules `cim-rules/1`:
    - hidden control, invisible and tag characters; instruction markup and phrases;
      sensitive paths; cross-tool references; over-long descriptions;
    - secret patterns and resolved values;
    - schema walks with depth and node limits;
    - `visualize` for review.
  - **`cim.connections.broker`:**
    - `Broker.running(...)` owns a task group, and each MCP adapter is held open in its own
      task (anyio scopes must close in the task that opened them; found when two connections
      were open at once).
    - **Lifecycle:** first connect → quarantined; review shows the definition with hidden
      characters spelled out; approve pins the reviewed hash and reconnects, so a change in
      between is drift. A definition that matches its pin connects.
    - **Exposure:** model names `mcp__<id>__<tool>` and `skill__<id>__<action>`; allow-lists;
      unexposable names recorded.
    - **Calls:** resolve → connected → exposed → JSON-schema argument check → pin re-check
      (drift quarantines and refuses) → logged request → call → result scan (credentials
      redacted from the model's text and flagged; other findings withhold and, by policy,
      quarantine) → logged response → `<tool-output … trust="untrusted">` fence. Fails closed.
    - **Restart:** replay from the log; anything left open is closed as `broker_stopped`.
    - **`LocalAdapters`:** production secrets, sandbox, fresh `HOME`s, skills over Phase 1 exec.
  - `jsonschema` is now a declared dependency (with `types-jsonschema` for mypy).
  - Events: the `broker_stopped` disconnect reason and `Discovered.unexposed`.
  - Tests:
    - 40 new tests, including every refusal, drift (mid-session, between sessions, after
      review), a poisoned definition, an injected result, a leaked credential, a crash, a
      timeout and a fault;
    - a `sys` test of the full production path (sandboxed server, resolved secret, traced
      skill run). It proves the secret reaches the server, is redacted for the model, and
      appears in **no** store file.

**Next**
- E2b `feat(broker): serve the broker on a local socket`: `cim broker serve`, JSON-RPC over
  a Unix socket (owner-only, peer uid checked), sessions, an event stream, auto-anchoring.

## 2026-12-06: PR #9 merged; E2b, the broker daemon

**Done**
- PR #9 (E2a, the broker core) squash-merged as `058c77b`. Both gates were green (876 tests,
  the production-path `sys` test passing on the CI runner), and it was merged at the owner's
  request.
- E2b, design §2:
  - **`cim.connections.daemon`**, `cim broker serve`:
    - one daemon serves the broker on `$XDG_RUNTIME_DIR/cim/broker.sock` (folder 0700,
      socket 0600); **every client's uid is checked with `SO_PEERCRED`**;
    - JSON-RPC 2.0 over newline-delimited frames (4 MiB cap), with methods for the broker,
      connections (list, status, connect, disconnect, review, approve), sessions, tools,
      `log.anchor` and `events.subscribe` (a live event stream);
    - sessions a client started end as `worker_lost` if it drops;
    - anchors at every session end, every 10 minutes if the log grew, and at shutdown;
    - a stale socket is cleaned up, and a live daemon is never displaced.
  - **`cim.connections.client`:** `BrokerClient` for requests, and `events()` for the stream.
  - **Broker:** sessions (`start_session` connects what a session needs; `end_session` forgets
    its skill loads and disconnects what it opened unless `persist_after_session`), and
    `subscribe()` (bounded; a slow subscriber is dropped, never blocking the broker).
  - **CLI:** `cim broker serve | status | stop`. Start-up errors are reported in one line with
    exit 2.
  - Found and fixed:
    - `broker.stop` cut off its own reply (it now stops after replying);
    - start-up errors arrived wrapped in exception groups (the socket is now checked before
      anything opens, and the CLI unwraps the rest);
    - signal handlers only exist in the main thread.
  - Tests: protocol errors, the uid check, a vanishing client, stale and live sockets, the
    event stream, the CLI round trip, and a `sys` test of the production wiring (config files,
    evidence key, sandboxed server, CLI `status`/`stop`, an anchor at shutdown).

**Next**
- PR-F `feat(broker): add auto-disconnect`: idle, consecutive errors and timeouts, crash
  detection, rate and call budgets, timer and `list_changed` re-checks, a disconnect on
  tool-not-allowed.

## 2026-12-06: PR #10 merged (PR-E complete); PR-F, auto-disconnect

**Done**
- PR #10 (E2b, the broker daemon) squash-merged as `8b1c24a` at the owner's request, with both
  gates green (893 tests). PR-E (broker and event log) is complete.
- PR-F, design §6. Every trigger leads to a recorded disconnect or quarantine:

  | Trigger | Where it is found | Result |
  |---|---|---|
  | Idle | Watchdog pass | `disconnected` (`idle_timeout`) |
  | Drift | Timer re-check, `list_changed` re-check, pre-call re-check | `quarantined` (`definition_drift`) |
  | Consecutive errors or timeouts | Call path | `error` (`consecutive_errors`) |
  | Server exits (stdio) | Mid-call, before a call, or a watchdog pass | `error` (`server_crashed`) |
  | Server goes away (HTTP) | Same | `error` (`server_unreachable`) |
  | Call rate (sliding 60 s) | Call path | refused, then `disconnected` (`rate_limit`) |
  | Session call budget | Call path | refused, then `disconnected` (`call_budget_exhausted`) |
  | A tool that is not exposed | Call path | refused, then `disconnected` (`tool_not_allowed`) |

  - **Watchdog** (`cim.connections.watchdog`): one pass per second on the broker's own
    monotonic clock, which tests inject.
  - **`list_changed`:** a 2026-07-28 server sends it only on a `subscriptions/listen` stream,
    which the broker now opens when the server advertises `tools.listChanged`. Legacy servers
    send it unasked; the adapter's tee catches both.
  - **Disconnect records:** every `connection.disconnected` now carries the counters and the
    thresholds in force, and `connection.process_exited` follows once the server is gone.
  - **Found and fixed:** a server that died between calls was reported as a "broker fault". It
    is now `server_crashed` or `server_unreachable`. A definition that can no longer be read is
    quarantined, because the pin cannot be shown to hold.
  - **Recorded in design §6 ("As built"):**
    - HTTP is unreachable at the first failure, because the SDK's transport ends there;
    - skill folders are re-hashed by the timer, not inotify;
    - a call refused for invalid arguments counts as an error;
    - the token budget belongs to the worker (PR-G).
  - **Tests:**
    - one per trigger, both eras for `list_changed`, and a real SDK HTTP server killed
      mid-session;
    - a `sys` test in which a sandboxed server dies: the watchdog finds it, and its systemd
      scope is gone.

**Next**
- PR-G `feat(worker): add the worker model tool loop`: the `anthropic` SDK, `ModelClient` and
  a scripted client for tests, `claude-sonnet-5-5` at effort `low`, budgets and session
  events.

## 2026-12-06: PR #11 merged; PR-G, the worker model loop

**Done**
- PR #11 (PR-F, auto-disconnect) squash-merged as `6f40620` at the owner's request, with both
  gates green (917 tests, including the sandboxed sys test of a server that dies).
- PR-G, design §8 (`cim.worker`):
  - **Model client.** `AnthropicModelClient` sends exactly the request decided for the worker:
    - `claude-sonnet-5-5` at effort `low`, with adaptive thinking (no `thinking` field);
    - `tool_choice` `auto`, with only the broker's tools;
    - 16,000 `max_tokens`, not streamed;
    - prompt caching on;
    - server-side refusal fallbacks (`fallbacks: "default"`) on by default.

    Credentials come only from the SDK's own resolution (`ant auth login` or
    `ANTHROPIC_API_KEY`). API errors and missing credentials become one-line errors.
    `ScriptedModelClient` plays the model in tests and CI, so nothing there calls the API.
  - **The loop** (`run_task`):
    - one task is one broker session, and the tools are listed once;
    - each tool call goes through `tools.call`, with the model's tool-use id as the call id;
    - all of a turn's results go back in one message;
    - CIM's notices (a disconnect it made) follow as a mid-conversation system message, never
      inside a tool result;
    - limits: 30 turns and 200,000 tokens;
    - outcomes: completed, refusal (with its category), max_turns, token_budget_exhausted,
      error, interrupted, and worker_lost (if the worker dies).
  - **Broker and daemon.** The broker records the worker's start, turns and end through the
    new `sessions.turn` and the extended `sessions.start`/`sessions.end`, so the daemon stays
    the only store writer.
  - **Broker change.** A disconnect notice is now a separate `notice` field on the call
    result, no longer appended to the tool text.
  - **Dependency:** `anthropic` 1.17.0 (pinned in `uv.lock`).
  - **Found and fixed:** `BrokerClient.request` reported a daemon that had gone away as an
    error only when reading. Writing to it raised a raw broken-pipe error, which would have
    crashed a worker whose daemon stopped mid-task. Both now give the same `BrokerClientError`,
    and the session ends as `worker_lost` in the log.
  - **Tests:**
    - the whole flow over the real socket, with the exact tool set (#77 E5) and every call
      recorded under the model's tool-use ids (#77 E4);
    - every session outcome;
    - the request checked byte for byte against an offline mock transport, plus every API
      error;
    - a `sys` test in which a scripted worker completes a task through the production daemon
      and a sandboxed server.

**Next**
- PR-H, the CLI: `cim connections list|add|remove|connect|disconnect|review|approve|status|watch`
  and `cim worker run`.
- Then 3d, live tests with the real model. That needs the owner's credentials: `ant auth login`,
  or `ANTHROPIC_API_KEY` in the gitignored `.env`.

## 2026-12-06: PR #12 merged; PR-H, the command line

**Done**
- PR #12 (PR-G, the worker model loop) squash-merged as `c96f53d` at the owner's request, with
  both gates green (948 tests, including the scripted worker on the production daemon).
- PR-H, design §7:
  - **`cim connections list | status | connect | disconnect | review | approve | watch`**: the
    owner's view, through the running daemon.
    - `status` shows the state, the counters, the pin, the thresholds, the findings at the
      last read and the recent events.
    - `review` ends with the exact `approve` command for the definition it showed.
    - `watch` prints one coloured line per event.
  - **`cim connections add | remove`** edit `connections.toml`:
    - one block is appended or cut out, and the rest (comments included) is kept;
    - the result is validated, or nothing is written, and the old file is kept as a
      timestamped backup;
    - then the daemon reloads the file and logs `connection.added` or `connection.removed`. An
      open connection whose entry was removed or changed is disconnected first. A hand edit is
      logged when the daemon next starts.
  - **`cim worker run --task ... [--connections fs,time] [--effort] [--max-turns]
    [--token-budget] [--no-fallbacks]`**: prints the outcome, turns and tokens, then the
    answer. It reads `ANTHROPIC_API_KEY` from the gitignored `.env` only when the environment
    has no credential.
  - **Daemon:** new `connections.reload` and `connections.history`; `connections.status` also
    returns the thresholds.
  - **Found and fixed (in the new editor's own tests):**
    - removing a connection also removed the comment that belonged to the next one; comments
      now stay with the block they sit above;
    - two edits in the same second gave their backups the same name, so the second overwrote
      the first; a later backup now gets a `-2`, `-3`, ... suffix.
  - **Tests:**
    - every command against a real daemon with a real `connections.toml`;
    - edits that must be refused (duplicate id, bad entry, plain-text secret in a header,
      `http://` to a remote host, unparseable file, inline tables);
    - the config sync on restart and reload;
    - `worker run` with a scripted model, and its key handling.

**Next**
- PR-I, the dashboard's Connections page (`/connections`, `/api/connections`).
- Then 3d, live tests. These need the owner's credentials, and I will ask first.

## 2026-12-07: PR #13 merged; PR-I, the dashboard's Connections page

**Done**
- PR #13 (PR-H, the CLI) squash-merged as `ec5ce5a` at the owner's request, with both gates
  green (977 tests).
- PR-I, design §7: **`/connections` in `cim dashboard`.**
  - The page shows a status table, a panel for the selected connection (state, pin, counters,
    thresholds, findings, recent events) and a live event feed. It polls every 2 s.
  - All its data comes from the broker daemon over the socket; the dashboard holds no
    connection or credential.
  - **Connect** and **Disconnect** appear only with `cim dashboard --actions`. They need a
    per-run token, a local Host and Origin, and a small JSON body.
  - **Approve stays in the terminal (D5).** A quarantined connection's panel shows the
    `cim connections review` command.
  - **Untrusted text is never markup:** elements are built with `textContent`, and a strict
    nonce-based CSP, `X-Frame-Options: DENY` and `nosniff` apply.
  - **Checked in a real browser** (headless Firefox): the page renders from real daemon data
    under its real CSP. A poisoned server's `<IMPORTANT>` description shows as plain text in
    the findings.
  - **Found and fixed while building it:** a change I made earlier in this PR moved the
    daemon's log read for `connections.history` into a worker thread. It broke, because the
    store's SQLite connection belongs to the event-loop thread. The read is back on the loop
    thread, and the dashboard tests cover it.
  - **Tests:**
    - the page's headers, CSP and nonce, and that no markup is built from data;
    - the API against a real daemon, including a poisoned definition's findings;
    - actions off by default; with actions, refused without the token, with a foreign Origin,
      `null` Origin or foreign Host;
    - connect, disconnect with a logged reason, an unknown connection, a bad body, an
      oversized body;
    - no daemon and no socket.

**Next**
- 3d, live tests: real MCP servers, real skills and the real worker model (Claude Sonnet 5.5).
  Before any connection that needs an API key or the owner's accounts, ask the owner, and ask
  for the worker credentials (`ant auth login`, or `ANTHROPIC_API_KEY` in the gitignored
  `.env`).
- 3e, `docs/phase2/LIVE_TEST_REPORT.md`.

## 2026-12-07: PR #14 merged (3c complete); PR-J, `cim broker mcp`

**Done**
- PR #14 (PR-I, the Connections page) squash-merged as `cbe4ce3` at the owner's request, with
  both gates green (986 tests). **3c is complete: PRs A to I are all on `main`.**
- **Why PR-J:**
  - The owner has no API credits right now, so `cim worker run` (Claude Sonnet 5.5 through the
    Claude API) cannot run live yet. Claude Code's subscription cannot be used as API
    credentials.
  - Instead, the owner approved building the design's planned follow-up, the #77 facade: CIM
    as an MCP server, so Claude Code itself becomes the worker CIM monitors.
  - This lets 3d run live at no API cost.
- **PR-J, `cim broker mcp`** (`cim.connections.facade`):
  - one broker session per MCP client, refused if a named connection is not approved;
  - `tools/list` is exactly the broker's tools;
  - each `tools/call` is a broker call, with every check, log entry and auto-disconnect;
  - CIM's notices come back as a separate text block;
  - the session ends when the client disconnects.
  - stdout carries MCP frames only.
- **Tests:**
  - the SDK's own `Client` in process: the exact tool set, a call logged under the session, a
    refused tool disconnecting with its notice, the session's start and end;
  - real stdio, with CIM's own MCP client launching `cim broker mcp` as Claude Code would;
  - a connection that is not approved;
  - a daemon that is gone;
  - no daemon at start (exit 1, a message on stderr, nothing on stdout).

**Next**
- 3d, live: real Python reference MCP servers (`mcp-server-time`, `mcp-server-git`,
  `mcp-server-fetch`) and the Phase 1 skills, with Claude Code as the worker through
  `cim broker mcp`.
  - Registering it with Claude Code changes the owner's Claude Code settings, so the owner
    runs that step or approves it.
  - The `cim worker run` live run is marked pending API credits.

## 2026-12-07: PR #15 merged; 3d live tests started; a fix the live tests found

**Done**
- PR #15 (PR-J, `cim broker mcp`) squash-merged as `a0bd5f6` at the owner's request, with
  both gates green (991 tests).
- **3d setup** (`~/cim-live`, outside the repo):
  - **Servers:** the official Python reference MCP servers `mcp-server-time`,
    `mcp-server-git` and `mcp-server-fetch`, all 2026.12.5 on MCP SDK 2.3.0, installed into
    their own venv.
  - **Skills:** two Phase 1 skills.
  - **Attackers:** a frozen copy of the malicious test server, for the attack scenarios.
  - **Broker:** a production `cim broker serve`.
- **Approval, live:** all five honest connections went first connect → quarantine → review
  (0 findings) → approve.
- **Allow-list, live:** the git server's write tools were removed with
  `cim connections remove/add --tool ...`. It reconnected on its existing pin, exposing only
  its 7 read-only tools.
- **Scenario 1, live:** Claude Code (headless) used only CIM.
  - Setup: `claude -p` with `--mcp-config ... --strict-mcp-config --tools "" --allowedTools
    mcp__cim`, model `claude-sonnet-5-5`, and **no change to the owner's Claude Code
    settings**.
  - It was offered exactly CIM's 15 tools and nothing else, and made 6 calls (time ×2, git
    log, skill load and run, fetch). Every call was logged with matching ids, and all four
    answers were correct.
- **Found by the live test, and fixed:**
  - **The bug:** Claude Code's session was logged as `worker_lost`, not `completed`.
  - **The cause:** Claude Code stops its stdio MCP servers with **SIGINT** as it exits. The
    facade had no handler, so it died before ending its session. Ctrl-C (also SIGINT) even
    hung, because the SDK reads stdin in a thread that cannot be cancelled.
  - **The fix:** on SIGINT or SIGTERM, the facade ends its session (`completed`, the signal
    named in the detail), then exits at once.
  - **Tests:** a regression test for both signals; confirmed live with Claude Code.

**Next**
- The attack scenarios live: a poisoned definition, a rug pull, injected and credential-bearing
  results, a crash, a skill edited mid-session, log tampering, and the sandbox's read access.
- Then `docs/phase2/LIVE_TEST_REPORT.md`.

## 2026-12-07: PRs #16 and #17 merged; 3d complete; 3e, the live test report

**Done**
- **#16** (`fix(broker): end the facade's session when its client stops it`) squash-merged
  as `a1b4d1d`, at the owner's request with both gates green. Claude Code stops its MCP
  servers with SIGINT; the facade now ends its session as `completed`.
- **#17** (`fix(sandbox): hide user files and the broker socket from servers`) squash-merged
  as `f43f4da`, at the owner's request with both gates green (1005 tests).
  - **The finding, from 3d scenario 8:**
    - a sandboxed server could read `~/.ssh`, the `.env` secrets, Claude Code's credentials
      and CIM's evidence key;
    - it could reach the broker socket, so it could have approved itself.
  - **The fix:**
    - bwrap now hides the user's home and runtime folder, and shows back only what each
      server needs (its command's paths, its venv and interpreter, `cwd`, and the new
      `readable` paths);
    - the daemon refuses any client inside a CIM scope.
- **3d is complete.** Eight live scenarios, with real MCP servers (`mcp-server-time`, `-git`,
  `-fetch` 2026.12.5), two Phase 1 skills and four deliberate attackers. The worker was
  Claude Code (`claude-sonnet-5-5`) through `cim broker mcp`, with no built-in tools.
  - **Passed as designed (7):**
    - a real multi-server task;
    - tool poisoning;
    - a rug pull caught between two calls;
    - hostile results: secrets redacted, an injection withheld;
    - a crash;
    - a skill edited after approval;
    - log tampering (edit, delete and truncation, the last caught only by the anchors).
  - **Found the F1 gap (1):** the sandbox scenario, now fixed and re-tested live.
  - **Final run on `main` `f43f4da`:** 6 calls, all answers correct, the session
    `completed`. `cim log verify`: ok, 469 records, 17 anchors.
- **3e:** `docs/phase2/LIVE_TEST_REPORT.md`. It gives the set-up, each scenario with its
  evidence, the two defects and their fixes, five observations, and what was not tested
  live.
  - In particular, `cim worker run` is pending API credits: it is built and tested in CI.
  - The raw evidence stays in `~/cim-live/evidence/`.

**Next (for the owner to decide)**
- When API credits are available, run `cim worker run` live and add it to the report.
- Possible follow-ups from the report:
  - put skills under bwrap too;
  - start the facade with the usable connections only (O1);
  - a `cim connections reload` command (O3);
  - less frequent timed re-checks on a long-running daemon (O4).

## 2026-12-11: worker sandbox, stage 1: the worker in a scope and a sandbox

**Done** (branch `feat/worker-sandbox`, PR open for the owner's review)
- **`cim worker run` is sandboxed by default.** The command plans the sandbox
  (`cim.worker.sandbox`) and runs `cim worker run --in-sandbox` inside it.
  - **Scope:** `cim-worker-<launch id>`, with `[worker.limits]` from `cim.toml` (defaults
    1G, 128 tasks, 100% CPU).
  - **bwrap:**
    - read-only filesystem, private `/tmp`, fresh `HOME`, and its own process list;
    - the user's home and runtime folder are hidden;
    - shown back read-only: only the venv, its interpreter, the `cim` import root,
      `cim.toml` and the socket file.
  - **Network:** still on (stage 2 narrows it).
  - **Credential:** the API key or auth token goes through the process environment only.
  - **No silent fallback:** with no bwrap or no systemd user session, the command refuses
    to start (exit 2).
  - **`--no-sandbox`:** warns on stderr and is logged as `worker.warning`
    (`sandbox_disabled`).
- **Daemon:** a client in a `cim-worker-…` scope may call only `sessions.start`,
  `sessions.turn`, `sessions.end`, `tools.list` and `tools.call`, and only on its own
  sessions.
  - Everything else is -32001.
  - Each refusal is logged as `broker.client_refused`, and so are the existing
    `cim-mcp-…`/`cim-skill-…` refusals.
  - `worker.session_started` now records the client's scope.
- **Shared helpers:** `sandbox.py` was split into shared helpers, with no change to how
  servers launch (their unit and system tests are unchanged and pass).
- **Tests:**
  - unit tests for the exact argv, the environment allow-list, the secret never in argv,
    each refusal, Ctrl-C forwarding, the daemon's per-scope allow-list and the CLI paths;
  - a system test runs a scripted worker in the real sandbox against the production
    daemon. It calls a tool, gets -32001 on `connections.approve` and the rest, can't read a
    file planted in `$HOME`, sees only the socket in `$XDG_RUNTIME_DIR`, and can't leave its
    scope;
  - a second system test runs the real `cim worker run`, outer and inner.
- **Docs:** design §4.2, §5.2, §8, §9, HANDOFF.md, `cim.example.toml`.

**Found along the way**
- The sandbox hides an `ant auth login` profile. A sandboxed worker therefore needs
  `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`, and the command says so when it has neither.
- bwrap's `--new-session` keeps the terminal's Ctrl-C from reaching the worker, and a
  Ctrl-C to bwrap itself kills the worker before it can end its session. The launcher
  therefore starts the sandbox in its own process group and passes SIGINT to the worker
  only.

**Next:** stage 2, limiting the worker's network to `api.anthropic.com:443`. Options go to
the owner first.
