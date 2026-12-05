# 6. System design

*Owners: Fasih for 6.2 (skills components); Hamza for 6.3 (MCP components); joint for 6.1, 6.4 and 6.5. Drafted from the task files in `progress/tasks/`, the module docstrings in `src/cim/` and the ADRs. **The MCP sections need Hamza's review by hand.***

## 6.1 Code layout

CIM is one Python package (`src/cim/`, Python 3.12, about 12 750 lines) with one command, `cim`. Each side owns its folder; the shared parts sit at the border and every change to them is reviewed by both members.

| Folder | Owner | Contents |
|---|---|---|
| `src/cim/common/` | joint | Event contract (`schema/`), canonical JSON, hash chain, evidence store, scorer, config loader, supervisor, status |
| `src/cim/mcp/` | Muhammad Hamza Farooq | Inventory, stdio proxy, HTTP gateway, schema drift, tool profiles, MCP attacks |
| `src/cim/skills/` | Muhammad Fasih Ud Din | Skill runner, inventory, watcher, cgroup scope, host collector, `exec`, skill profiles, skill attacks |
| `src/cim/dashboard/` | Muhammad Hamza Farooq leads | The status page |
| `tests/` | by side | 540 tests (4 December 2026, `ad1de90`): unit tests per module, system tests (`sys`) across both sides, lab tests (`lab`) on the VMs |
Widths: 20 24 56
Table: Code layout and ownership

## 6.2 Skills side (Muhammad Fasih Ud Din)

**Runner (T-05).** Finds skills under the configured roots, parses `SKILL.md`, lists the helper scripts, and runs a helper as a subprocess with a clean environment. Each run gets its own systemd user scope, a cgroup v2 named after the skill. The helper is held behind a start gate until its cgroup is known, so even a helper that exits at once is recorded, and anything it leaves running is found and stopped at the end.

**Inventory and integrity (T-08).** `take_inventory` hashes every file of every skill (SHA-256) and a digest of the whole tree. `write_baselines` stores one `artefact` record per skill. `sweep` compares what is on disk with the baseline plus every change recorded since, and writes one `integrity` record per added, modified or deleted file. So a change is reported once, not on every later sweep, and the first baseline is never rewritten.

**Watcher (T-10).** `cim skills watch` combines file-system notifications (inotify) with a periodic sweep. Notifications only decide *when* to look; *what* changed is always decided by hashing. Reading a file, or writing the same content back, produces no record. If notifications are lost, the periodic sweep finds the change within one interval. The supervisor restarts the watcher if it stops, and the first sweep after a restart catches anything changed while it was down.

**Host behaviour collector (T-11).** The helper runs in its scope under `strace -f`, which follows every process the helper starts, including grandchildren that fork twice. From the trace the collector builds one observation per run: the programs executed, the directories written to, and every connection attempt, classed by destination (`public_ip`, `private_ip`, `unix_socket`) and port. Tracing was chosen over sampling `/proc`: on the seed corpus sampling saw one process where the trace sees five, and it never sees a connection that is refused.

**`cim skills exec` (T-13).** The skills twin of `cim proxy`. An agent harness calls it in place of running the helper. It refuses a script outside the skill's own folder, never runs a helper untraced, writes one `behaviour` record, scores it, and returns the helper's output and exit code unchanged.

**Skill profiles and alerts (T-15, T-16).** The profile of a skill is built only from its hash-chained `behaviour` records: the set of values seen per categorical feature and the count, sum and sum of squares per numeric feature (Chapter 5). After each run the shared scorer judges it, and a `skill_behaviour_drift` alert names the feature, for example `destinations never seen: private_ip:9000`.

### How the cgroup ties every action to one skill

A **cgroup** (control group) is a Linux kernel feature that keeps a set of processes together in one named group; a process that forks is born into the cgroup of its parent [19]. CIM uses it as a box around each skill run ({fig:cgroup}):

1. **When a skill runs, CIM puts it in its own cgroup box.** `cim skills exec` asks systemd for a new user scope named after the skill (for example for `meeting-brief`) and starts the helper inside it. The helper is held behind a start gate until the cgroup exists, so even a helper that exits within a millisecond is inside the box and is recorded.
2. **Anything the helper starts stays in the same box.** If the helper starts `bash`, and `bash` starts `curl`, both are born inside the same cgroup, however many times they fork. `strace -f` follows every one of them [20]. CIM reads the cgroup's membership recursively, so a process in a sub-group is still counted.
3. **Every file write and network connection is traced back to that exact skill.** All the programs, file writes and connection attempts seen in the box become one behaviour record for that skill and that run, separate from every other program on the computer: the browser, the editor and the agent itself are outside the box and are never counted for the skill. When the run ends, anything still running in the box is found and stopped.

@figure cgroup | A cgroup box for every skill run: the helper and everything it starts (here `bash` and `curl`) are in one box; `strace -f` records what the box does; the result is one record under the skill. Programs outside the box are not counted

The limit, stated in ADR-007: in Phase 1 the helper runs as the same Linux user as CIM, so a helper written to evade CIM could move one of its processes out of the box, detect that it is traced, or edit its trace. Phase 1 makes no claim against such a helper (§3.6); running CIM as its own user is FYP II.

## 6.3 MCP side (Muhammad Hamza Farooq)

**Inventory and pin (T-07).** For each configured server CIM reads `tools/list`, writes one artefact per server and per tool with a digest of each tool, and a pin of the whole list. The digests cover exactly the tool's name, description and input-schema digest, so a new optional field in the contract never shifts them. HexStrike at the pinned commit gives 150 tools.

**Stdio proxy (T-09).** The client launches `cim proxy` instead of the server. The proxy starts the real server as a child and forwards every line byte for byte in both directions. It captures `tools/list` (for the inventory and drift) and each `tools/call` request and response pair (tool, order in the session, request and response digests, duration, outcome, result size). Store writes run on a separate thread, so capture never slows forwarding. A request is registered before it is forwarded, so a fast reply is never missed (found by the 100-call replay test). Capture failures leave a `proxy_capture_failed` alert, so a gap in the record is itself recorded. {fig:proxy} shows the path of one call.

@figure proxy | How an MCP call is captured: the proxy sits between the agent and the server, copies every byte unchanged, and turns each `tools/call` into one observation for the scorer and the store

**HTTP gateway (T-16b).** For servers reached over HTTP, `cim http-gateway` listens on `127.0.0.1` and forwards each route to its upstream server, returning the response unchanged and capturing the same records. `Authorization` and `Cookie` headers are forwarded but never stored. A stored bearer token is only attached for a caller that presents the gateway's own token, and requests with `Origin: null` or a non-JSON body are refused (review finding H1).

**Schema drift (T-12).** Each later `tools/list`, from a sweep or seen live by the proxy, is compared with the pin. Each difference becomes one `integrity` record naming the tool and, where a parameter moved, the parameter. Nothing in the list may stop the comparison: an entry with no name, a name listed twice, or an unknown field are all differences to report. A list state is reported once.

**Tool profiles and alerts (T-14, T-16).** Each call becomes an observation (argument shape, value classes, outcome, result size). The same shared scorer judges it, and an `mcp_behaviour_drift` alert names the feature, for example `value_class never seen: public_ip`.

## 6.4 Shared components

**Evidence store (T-06).** One SQLite file in WAL mode with three tables: `artefact` (type, name, origin), `record` (artefact, kind, canonical JSON payload, previous hash, record hash, time) and `store_meta` (the hash version). The only write path is `append_record`, which validates the payload against the contract, reads the previous hash and writes the new record in one transaction. The chain formula is in §5.7.

**Scorer (T-16).** `src/cim/common/scorer.py` is pure: no store, no I/O, no clock. Each side turns its records into observations and decides where the alert goes. Both sides call the same function, so a z-score means the same thing on both.

**Configuration (T-13).** One `cim.toml` read with the standard library's `tomllib` into a frozen dataclass that is passed down, so no module reads the environment on its own.

**Supervisor (T-13).** `cim watch` starts the skills watcher and, when configured, the HTTP gateway. A child is *down* when its process exits and *hung* when its heartbeat file has not moved for three intervals. It is restarted after 1, 2, 4 … seconds, up to a maximum. After too many restarts in ten minutes the supervisor gives up on that child, records it, and keeps the others running. Each restart is an `alert` record (`collector_restarted`) under a `monitor` artefact, naming the child and the length of the gap.

**Status and events (T-13).** `cim status` reads the store once and prints the chain state, the collectors, the inventory, the findings (changed artefacts, each with all its changes), behaviour alerts, monitor events, capture faults and how many tools and skills are still warming up. `cim events` prints one line per record, worded by the side that wrote it.

## 6.5 User interface

The operator works with two interfaces:

- **The command line** (`cim status`, `cim events`, `cim verify-chain`), which is what the demo runs and what `--json` scripts read.
- **The dashboard** (`cim dashboard`), a local web page that polls `/api/board` and shows the chain state, the inventory of tools and skills, the recent calls with an evidence drawer, the changes and the alerts. It listens on `127.0.0.1` only, checks the `Host` header on every route (review finding M5) and is read-only by default. Its demo buttons only exist with `--demo`, which also requires a per-run token and checks `Host` and `Origin` (review finding X1).

The figures below come from a rehearsal on the laptop on 4 December 2026 in which both halves of the demo (`scripts/demo_skills_beat.sh` and `scripts/demo_mcp_beat.py --db`) wrote into one store of 315 records. They are shown in the page's light mode, taken at a narrow window width so that their text prints at about the size of the body text.

@figure dashboard-top | Top of the dashboard: the chain check ("Chain verified · 315 entries"), the verdict ("Record is safe. Something new showed up. 2 changes.") with the behaviour warning in plain words, and the totals

@figure dashboard-skills | The Skills panel: every skill in one of five states. `meeting-brief` is in warning with its files unchanged (the A3 alert); `markdown-toc` for an edited file; `word-count` for the honest A4 update. The bar is the warm-up counter (31 of 30); eight more skills, all learning, are above the part shown

@figure dashboard-changes | Changes and alerts: the A1 rug pull as two field changes on `nmap_scan`, then two MCP behaviour alerts; below, each skill file change by skill and path

The design follows the dashboard research notes (`docs/DASHBOARD_RESEARCH_NOTES.md`):

- **Local, not hosted.** CIM has one operator and one monitored host, and the evidence is sensitive, so the page is served by CIM on `127.0.0.1` and evidence never leaves the host.
- **The command line is the graded surface.** C5 asks for `cim status`; the page is supporting material and stays read-only in FYP I.
- **Five states, the same everywhere,** so the operator learns them once: *Empty* (nothing recorded), *Learning* (fewer than 30 observations, so no behaviour judgement yet), *Healthy*, *Warning* (an alert or an unreviewed change is open) and *Disconnected* (the collector is not running).
- **Every alert leads to its evidence,** and nothing on the page is written by the page itself: the demo alert is produced by the real detector (review finding X2).

One gap is known: a skill behaviour alert shows on the page as the warning state and in the totals, but its text is shown by `cim status` and `/api/board`, not yet in the page's alerts table.

The full operator application (eight sections, operator actions such as pause and quarantine, and a desktop form) is FYP II work (ADR-008).
