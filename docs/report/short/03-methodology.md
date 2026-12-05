# 3. Methodology and System Design

*Owner: joint; Section 3.5 Muhammad Hamza Farooq, Section 3.6 Muhammad Fasih Ud Din. Threat model, design, formulation and experiment procedure of the short version, from `docs/THREAT_MODEL.md`, ADR-007 and ADR-008.*

## 3.1 Adversaries and attacks

| # | Adversary | Can | Cannot (assumed) |
|---|---|---|---|
| AD1 | Operator of an MCP server | Change tool definitions at any time; return any bytes; behave differently for chosen inputs | Run code on the host except through what the agent does with its answers |
| AD2 | Author of a skill, or whoever can update it | Change any file in the skill; run code as the monitored user when a helper runs | Gain root |
| AD3 | Code already running as the monitored user | Read and write that user's files, including the store; signal that user's processes | Gain root |
| AD4 | A web page in the operator's browser | Send requests to 127.0.0.1 ports | Run code on the host directly |
Widths: 7 27 38 28
Table: The adversaries

Trusted in Phase 1: the kernel, the operator, the agent client, the agent's configuration and CIM's own code on disk. Out of scope: a root or kernel-level attacker, a malicious agent client, attacks on CIM's dependencies, and denial of service.

| # | Attack | Adversary | What changes | Detected by |
|---|---|---|---|---|
| A1 | MCP rug pull: a tool's description or schema changes after approval | AD1 | The tool definition | Pin and diff |
| A2 | MCP trigger tool: same definition, used in a way none of its earlier calls were | AD1 | Behaviour only | Call capture, profile, scorer |
| A2b | Server-side trigger: the server misbehaves inside its own process, with a normal-looking result | AD1 | The server process only | Not detected in Phase 1 |
| A3 | Skill exfiltration on a trigger word, files unchanged | AD2 | Behaviour only | Per-run trace, profile, scorer |
| A3′ | The same, done by editing the helper | AD2 | File content | Baseline and watcher |
| A4 | Legitimate update (the false-alarm control) | none | Content, not behaviour | Recorded as a change; no behaviour alert |
| A5 | Monitor tampering: the record edited or a collector stopped | AD3 | Store, monitor | Hash chain; supervisor |
Widths: 6 42 10 16 26
Table: The attacks CIM must catch {#attacks}

## 3.2 Assumptions and Scope Boundaries of Phase 1

The claims of Phase 1 hold under the following assumptions and within the following boundaries.

- CIM observes an MCP server only when the agent starts it through `cim proxy` or the HTTP gateway, and a skill helper only when it runs through `cim skills exec`. Phase 1 does not enforce this routing; in the demonstration, the demo script plays the agent.
- Helpers, the monitor and the store run as the same Linux user (ADR-007). A helper written to evade CIM, for example by leaving its cgroup, detecting `strace` or editing its trace or the store, is therefore not guaranteed to be caught.
- The MCP plane observes requests and results, not the server process. It detects an unusual use of an unchanged tool, but not harm done inside the server (A2b).
- Detection is based on change from a learned profile. Content that is malicious from its first use, or whose trigger fires during the 30 warm-up observations, is learned as normal.
- Phase 1 detects and records; it does not block. The proxy fails open, so a rug-pulled description still reaches the agent while its alert is written.
- The hash chain proves consistency, not authenticity. An edit to a past record is detected, but a chain rebuilt from scratch is detected only against a tip hash kept off the host.

## 3.3 Approach

CIM follows one method on both sides:

1. *Fingerprint* what was approved (tool schemas, skill files) and pin it.
2. *Observe* every use (each tool call, each helper run) without changing it.
3. *Learn* a profile of normal use per tool and per skill.
4. *Compare* each new observation with the profile and with the pin, and alert on what is new or far from normal, naming the feature.
5. *Record* every fingerprint, observation, change and alert in one hash-chained store.

Integrity catches a change in content (A1, A3′, A4); behaviour catches a change in use when the content is the same (A2, A3). Neither is enough alone: a trigger leaves every hash unchanged, and an honest update changes hashes without changing behaviour.

## 3.4 Architecture

Everything in Phase 1 runs on the monitored host ({fig:architecture}). CIM is one Python 3.12 package of about 12 750 lines with one command, `cim`. Each side owns its folder, and the shared parts sit between them.

@figure architecture | CIM's architecture in Phase 1: everything on the monitored host. Blue: the MCP side; green: the skills side; yellow: the shared parts; dashed: the monitored third-party content

## 3.5 MCP side

*Inventory and schema drift.* `cim inventory` reads each server's `tools/list` and pins a SHA-256 digest of every tool's name, description and input schema. Every later list, seen live by the proxy or by `cim sweep`, is compared with the pin field by field, and each difference becomes one record with a readable diff, for example "nmap_scan: added parameter bcc (string)". Reordering tools or keys records nothing; a change is reported once.

*Stdio proxy and HTTP gateway.* The agent launches `cim proxy` in place of the server. The proxy starts the real server and copies every line between the two byte for byte. It registers each `tools/call` before forwarding it, so a fast reply is never missed, and on a separate thread records the tool, the shape of its arguments, the class of each string argument, the outcome and the size of the result, so that capture never slows the call. It fails open (ADR-004): a frame it cannot parse is still forwarded and leaves an alert. `cim http-gateway` does the same for servers reached over HTTP, and never stores `Authorization` or `Cookie` headers.

## 3.6 Skills side

*Inventory and watcher.* `cim inventory` hashes every file of every skill. `cim skills watch` combines file-system notifications (inotify) with a periodic sweep: a notification only decides when to look, and hashing decides what changed. Reading a file or rewriting it with the same bytes records nothing, and a change is reported once.

*Traced runs.* `cim skills exec` runs one helper of one skill and records the programs it starts, the folders it writes and every connection it attempts, as `class:port`. It refuses a script outside the skill's own folder, never runs a helper untraced, and returns the helper's own output and exit code unchanged.

### How the cgroup ties every action to one skill

A cgroup (control group) is a Linux kernel feature that keeps a set of processes together in one named group; a process that forks is born into the cgroup of its parent [19]. CIM uses it as a box around each skill run ({fig:cgroup}):

1. *When a skill runs, CIM puts it in its own box.* `cim skills exec` asks systemd for a new user scope named after the skill and starts the helper inside it, held behind a start gate until the cgroup exists, so even a helper that exits within a millisecond is recorded.
2. *Anything the helper starts stays in the box.* If the helper starts `bash` and `bash` starts `curl`, both are born in the same cgroup, and `strace -f` follows every one of them [20].
3. *Every write and connection is traced back to that skill.* What happens in the box becomes one behaviour record for that skill and that run; the browser, the editor and the agent itself are outside the box and never counted. When the run ends, anything left in the box is stopped.

@figure cgroup | A cgroup box for every skill run: the helper and everything it starts are in one box; `strace -f` records what the box does; the result is one record under the skill

## 3.7 Shared components and user interface

*Evidence store.* One SQLite file in write-ahead-log mode. The only write path validates each payload against the versioned event contract and appends it in one transaction that reads the previous hash, so both sides can write at once and the chain stays linear.

*Scorer.* One pure function, shared by both sides, judges every call and run (Section 3.8).

*Supervisor.* `cim watch` starts the collectors, restarts one that exits or hangs with back-off, and records every restart in the chain.

*Operator views.* `cim status` reads the store once and reports the chain, the collectors, the inventory, every changed artefact and every alert; it exits 0 when clean, 1 on findings or a broken chain and 2 when the monitor is not running. `cim events` prints one line per record and `cim verify-chain` recomputes the chain. `cim dashboard` serves a local, read-only page on 127.0.0.1 only ({fig:dashboard-top}).

@figure dashboard-top | The top of the dashboard: after a rehearsal of both demo halves into one store, the chain check ("Chain verified · 315 entries"), the verdict with the behaviour warning in plain words, and the totals

## 3.8 Mathematical formulation

### Features and profile

*MCP calls.* Categorical: `argument_shape` (keys and value types), `value_class` (each string argument as `private_ip`, `public_ip`, `domain`, `path` or `other`), `outcome`. Numeric: `result_size` in bytes.

*Skill runs.* Categorical: `binaries` (programs run), `write_targets` (folders written), `destinations` (each connection attempt as `class:port`). Numeric: `processes`, `binaries_n`, `writes_n`, `destinations_n`. Duration is left out, because it depends on machine load.

The profile of an artefact *a* (one tool or one skill) is its window *W*: the last *w* = 100 observations of *a* that raised no alert. No judgement is made while |*W*| < *m* = 30 (the warm-up).

### Scores

*Never-seen rule (categorical).* With *U*_*f* the union of the values of feature *f* over *W* and *C* = 10 000 the score cap:

```text
(3.1)   s_f(o) = C   if o[f] holds a value not in U_f,   else 0
```

*Upward z-score (numeric).* With *n* values in *W*, *S* = Σ *x*ᵢ and *Q* = Σ *x*ᵢ², for a new value *x*:

```text
(3.2)   above  = n·x − S
(3.3)   spread = max( n·Q − S²,  n²,  ⌊S² / 100⌋ )
(3.4)   s_f(x) = 0                                     if above ≤ 0
        s_f(x) = min( C, ⌊ √⌊ above² · 10⁶ / spread ⌋ ⌋ )  otherwise
```

Since z = (x − μ)/σ = (n·x − S)/√(n·Q − S²), the score is 1000·z, computed with integers only, so it is identical on every machine and can be stored in a hash-chained record. The two extra terms of *spread* keep σ at least max(1, μ/10), so a perfectly regular history does not turn one extra process into an infinite z. Only upward moves are scored.

### Alert

```text
(3.5)   composite(o) = max over f of s_f(o)
(3.6)   D(o)         = { f : s_f(o) ≥ 4000 }          (z ≥ 4)
(3.7)   alert(o)     = ( |W| ≥ m )  and  ( D(o) is not empty )
```

The alert names the top three features of *D*. An observation that raised an alert never joins *W*, so a repeated attack alerts every time; the cost is that an honest change in behaviour keeps alerting until it is re-baselined (FYP II).

### Hash chain

Record *i* stores

```text
(3.8)   h_i = SHA256( canon[ "cim-record/2", h_(i−1), artefact_id, artefact_type,
                             artefact_name, artefact_origin, kind, ts, payload ] )
```

with *h*₀ = 64 zeros and canon the canonical JSON encoding. `cim verify-chain` recomputes every *h*ᵢ in order and requires ids 1, 2, 3 … with no gap. Editing, re-dating, moving or deleting a past record changes every later hash. Deleting the newest records or rebuilding the whole chain still gives a valid chain, which only the tip hash and the record count kept off the host catch (`--expect-tip`, `--min-count`).

## 3.9 Experimental procedure

The experiments run on real HexStrike AI, pinned at commit `d689933` (150 tools), and on a corpus of 15 skills, in an isolated lab of three virtual machines with no route to the internet. Every attack experiment follows the same five steps ({fig:experiment}), so the only difference between the normal runs and the attack is the one change in step 4 ({tab:attackchange}).

@figure experiment | The five steps of every attack experiment

1. *Fresh copy.* The skills or the tool list are copied into an empty folder with a new, empty store.
2. *Baseline.* `cim inventory` hashes every skill file and pins every tool's schema.
3. *Warm-up.* 30 normal runs or calls through CIM; a single alert here fails the run.
4. *Attack.* Exactly one change, specific to the attack.
5. *Check.* The store is checked, not the screen; the command prints PASS or FAIL.

| Attack | Step 4: the one change | Step 5: PASS means |
|---|---|---|
| A1 rug pull | The MCP server is swapped for a backdoored copy | Integrity records name `nmap_scan` and the new parameter `bcc` |
| A2 trigger tool | The same, unchanged tool is called on a public address | Alert: value class `public_ip` never seen; no integrity record |
| A3 skill leak | A skill is given notes that mention "quarterly" | Alert: destination `private_ip:<port>` never seen; file hashes unchanged |
| A4 honest update | An honest new version of a skill is installed | Two file changes recorded; no behaviour alert |
Widths: 18 38 44
Table: The attack step and the pass condition of each experiment {#attackchange}

A2 stands for a tool used outside the scope of all its earlier calls: every warm-up call held a private address, so `public_ip` is new. In ordinary use a public address appears during warm-up and the same trigger is missed (K4 in Section 4.4). Scorer settings for every run: window 100, warm-up 30, threshold z ≥ 4.
