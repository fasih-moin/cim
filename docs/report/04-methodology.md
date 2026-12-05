# 4. Methodology and pipeline architecture

*Owner: joint. Drafted from the plan §3–§4.10, `docs/T13_PIPELINE_DESIGN.md`, `docs/CONTRACT_V1_1.md`, ADR-004 and ADR-005.*

## 4.1 Approach

CIM follows one method on both sides:

1. **Fingerprint** what was approved (tool schemas, skill files) and pin it.
2. **Observe** every use (each tool call, each helper run) without changing it.
3. **Learn** a profile of normal use per tool and per skill, over a rolling window.
4. **Compare** each new observation with the profile and with the pin, and alert on what is new or far from normal, naming the feature.
5. **Record** every fingerprint, observation, change and alert in one hash-chained store.

The two planes answer different attacks. Integrity catches a change in content (A1, A3′, A4). Behaviour catches a change in use when content is the same (A2, A3). Neither is enough alone: a trigger leaves every hash unchanged, and an honest update changes hashes without changing behaviour.

## 4.2 Architecture

Everything in Phase 1 runs on the monitored host ({fig:architecture}). In the lab that host is VM-MON (Chapter 7). Behaviour observations pass through the shared scorer before they are stored; integrity records (inventory, pins, changes) go straight to the store.

@figure architecture | CIM's architecture in Phase 1: everything on the monitored host. Blue: the MCP side; green: the skills side; yellow: the shared parts; dashed: the monitored third-party content

## 4.3 The pipeline, step by step

| Step | MCP side | Skills side | Shared |
|---|---|---|---|
| Fingerprint | `cim inventory` reads each server's `tools/list`, computes a digest per tool (over its name, description and input-schema digest) and a manifest digest, and writes a pin | `cim inventory` hashes every file of every skill under the configured roots and writes one baseline per skill | One `cim.toml` names the store, the skill roots and the servers |
| Watch content | `cim sweep` (and the proxy on every live `tools/list`) diffs the tools against the pin and records each changed field | `cim skills watch` (inotify plus a periodic sweep) records each added, modified or deleted file | `cim watch` supervises the watchers and restarts them |
| Observe use | `cim proxy` sits between the client and a stdio server; `cim http-gateway` does the same for HTTP servers. Both forward every frame unchanged and capture each `tools/call` with its result | `cim skills exec` runs a helper in its own cgroup under `strace -f`, and records programs, write targets and network destinations | Each observation is one `behaviour` record |
| Learn and score | Features per tool: argument shape, value classes, outcome, result size | Features per skill: programs, write targets, destinations, and their counts | `cim.common.scorer` (Chapter 5) |
| Report | Drift records name the tool and the changed field | Alerts name the skill and the new destination or program | `cim status`, `cim events`, `cim dashboard`, `cim verify-chain` |
Widths: 14 31 31 24
Table: The pipeline, step by step {#pipeline}

{fig:integrity} shows both halves of the integrity plane. On both sides only a hash decides what changed: a file-system notification, or a live `tools/list` seen by the proxy, only decides *when* to look, so the notification path and the periodic sweep can never disagree.

@figure integrity | The integrity plane. Top: a skill's files are hashed, baselined and watched; a change becomes one record. Bottom: an MCP server's tool list is pinned and every later list is compared field by field

## 4.4 Design choices

- **Fail open on the proxy** (ADR-004). Every stdio line is forwarded byte for byte in both directions, parsed or not. A frame CIM cannot parse still reaches the client, and leaves a `proxy_malformed_frame` alert. A monitor that breaks the agent's session would not be used. The price is that a changed `tools/list` also reaches the client unchanged: a rug-pulled description is already in the agent's context when the drift record is written. In Phase 1 CIM detects a rug pull; it does not prevent it (§3.6).
- **Both transports** (ADR-005). Cursor reaches some servers over stdio and others over HTTP, so CIM has a stdio proxy and an HTTP gateway that write the same records and use the same scorer.
- **One trace per run, not polling.** The plan proposed polling `/proc` per cgroup. Polling misses a process that lives for a few milliseconds. Tracing each run with `strace -f` inside its own cgroup scope sees every process, including one that exits at once (T-11).
- **One store for both sides.** Several writers share one SQLite store in WAL mode. Each append runs in a transaction that reads the previous hash, so the chain stays linear (fixed after the review finding S1).
- **Integers only in evidence.** Stored payloads are canonical JSON with no floats, so every machine computes the same hashes and the same scores (Chapter 5).
- **A supervisor, not only systemd.** `cim watch` starts the collectors, notices an exit or a stale heartbeat, restarts with back-off, and records each restart in the chain. On VM-MON it runs as a systemd user unit, so the supervisor itself is restarted too.

## 4.5 The event contract

Both sides write through one versioned contract (`src/cim/common/schema/`, contract 1.1.0, `docs/CONTRACT_V1_1.md`). Every record is about one **artefact** and has one **kind**:

| Item | Values |
|---|---|
| Artefact types | `mcp_server`, `mcp_tool`, `skill`, `monitor` |
| Record kinds | `artefact` (a baseline or pin), `integrity` (a change), `behaviour` (one call or run), `alert` |
Widths: 22 78
Table: Artefact types and record kinds of the event contract

Each payload is validated before it is written. An alert has a `code` and a `reason`. Behaviour alerts on both sides share one shape (`BehaviourAlertPayload`): the run they judged, the composite score, and one to three drifted features.

## 4.6 Functional specification

| Command | Input | Output |
|---|---|---|
| `cim init` | Skill roots, store path, origin | A starter `cim.toml` (optionally a systemd unit for `cim watch`) |
| `cim inventory` | `cim.toml` | One baseline per skill; one pin per MCP server. Prints a line per side |
| `cim sweep` | `cim.toml` | `integrity` records for every changed skill file and tool field |
| `cim watch` | `cim.toml` | Runs the skills watcher (and the gateway if configured) until stopped; records restarts |
| `cim proxy --server <id> -- <command>` | An MCP server command | The server's stdio, unchanged; a `behaviour` record per call; drift records on a changed `tools/list` |
| `cim http-gateway` | Routes in `cim.toml` | An HTTP endpoint per upstream server, with the same capture |
| `cim skills exec <skill> -- <script> [args]` | A skill and a helper | The helper's own output and exit code; a `behaviour` record; an alert if it drifts |
| `cim status [--json]` | The store | Chain state, collectors, inventory, findings, alerts, learning state. Exit 0 clean, 1 findings or broken chain, 2 monitor not running |
| `cim events [--since] [--kind] [--follow] [--json]` | The store | One line per record, newest last |
| `cim envelope` | The store | Each tool's and skill's profile, and whether its warm-up is done |
| `cim verify-chain [--expect-tip] [--min-count]` | The store | `ok` with the record count and tip hash, or the first broken record (exit 1) |
| `cim dashboard` | The store | A local web page: chain, tools, skills, changes, calls, alerts. Read-only unless `--demo` |
| `cim mcp-attack A1` or `A2`; `cim skills attack A3` or `A4` | A working folder | The scripted attacks of Chapter 7, with a PASS or FAIL report |
Widths: 34 26 40
Table: The command-line interface (functional specification) {#cli}

Settings come from `cim.toml`, found by `--config`, then `CIM_CONFIG`, then `./cim.toml`, then `~/.config/cim/cim.toml`. A flag beats an environment variable, which beats the file. The loader refuses a key named like a token, secret or password: secrets stay in the environment.
