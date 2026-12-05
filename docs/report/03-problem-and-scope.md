# 3. Problem definition and scope

*Owner: joint. Drafted from `docs/THREAT_MODEL.md`, ADR-003, ADR-007 and ADR-008, and the plan §2.*

## 3.1 Problem statement

Given a host on which an AI agent uses a set of MCP tools and agent skills that were approved at some point in time, detect, and record as tamper-evident evidence:

1. any later change to the content of an approved tool or skill (**integrity drift**), naming what changed; and
2. any call or run whose behaviour differs from what that tool or skill normally does, even when its content is unchanged (**behaviour drift**), naming the feature that moved;

without breaking the agent's session, and without alerting on normal use.

## 3.2 What is protected

| # | Asset | Why it matters |
|---|---|---|
| AS1 | The monitored host: files, credentials, network position | What an attacker ultimately wants |
| AS2 | The approved state of every tool and skill (the baselines) | The reference everything is compared with |
| AS3 | The evidence store | Detection is only as trustworthy as its record |
| AS4 | The monitor itself: proxy, gateway, collectors, configuration | A blinded monitor reports that all is well |
| AS5 | Credentials that pass through CIM (MCP bearer tokens) | CIM sits in the path, so it could leak what it carries |
| AS6 | The operator's trust in what the dashboard says | A false "all clear", or a staged alert, defeats the purpose |
Widths: 10 38 52
Table: What CIM protects

## 3.3 Attacker model

| # | Adversary | Can | Cannot (assumed) |
|---|---|---|---|
| AD1 | Operator of an MCP server | Change tool definitions at any time; return any bytes; behave differently for chosen inputs | Run code on the host except through what the agent does with its answers |
| AD2 | Author of a skill, or whoever can update it | Change any file in the skill; run code as the monitored user when a helper runs | Gain root |
| AD3 | Code already running as the monitored user (AD2 after its first run) | Read and write that user's files, including the store; signal that user's processes | Gain root |
| AD4 | A web page in the operator's browser | Send requests to `127.0.0.1` ports | Run code on the host directly |
Widths: 7 25 38 30
Table: The attacker model

Trusted in Phase 1: the kernel, the operator, the agent client, the agent's configuration (which routes its tools and skills through CIM) and CIM's own code on disk. Out of scope: a root or kernel-level attacker, a malicious agent client, attacks on CIM's dependencies, and denial of service against the host.

## 3.4 The attacks CIM must catch

| # | Attack | Adversary | What changes | Detected by |
|---|---|---|---|---|
| A1 | **MCP rug pull**: a server changes a tool's description or schema after approval | AD1 | The tool definition | Schema pin and diff on every later `tools/list` |
| A2 | **MCP trigger tool**: same definition, but the tool is used in a way none of its earlier calls were (in Phase 1, seen in the request and the result: an *unusual use of an unchanged tool*) | AD1 | Behaviour only | Call capture, tool profile, scorer |
| A2b | **Server-side trigger**: same definition; on a value of a kind already seen, the server does something else inside its own process (for example sends data out) and returns a normal-looking result | AD1 | Behaviour of the server process only | **Not detected in Phase 1** (§3.6, §10.1) |
| A3 | **Skill exfiltration on a trigger**: same files, but on a trigger word the helper reads something and sends it out | AD2 | Behaviour only | Per-run trace, skill profile, scorer |
| A3′ | The same, done by editing the helper | AD2 | File content | File baseline and watcher |
| A4 | **Legitimate update**: a tool or skill changes for honest reasons | none | Content, sometimes behaviour | Recorded as a change; must **not** raise a behaviour alert when behaviour is unchanged |
| A5 | **Monitor tampering**: the record is edited or a collector is stopped | AD3 | AS3, AS4 | Hash chain for edits; the supervisor for a stopped collector |
Widths: 6 42 9 17 26
Table: The attacks CIM must catch {#attacks}

## 3.5 Scope of FYP I

The FYP I targets are the December criteria of the plan (§2.1), confirmed by the advisor on 2 December 2026:

| # | Criterion |
|---|---|
| C1 | `cim inventory` shows every bound MCP tool (with schema digests) and every installed skill (with content hashes), all recorded in the append-only store |
| C2 | A live benign session against HexStrike AI through the proxy; every tool call captured and visible |
| C3 | Rug-pull detection: swapping to a backdoored server version fires a schema-drift alert with a human-readable diff |
| C4 | Trigger detection: a trigger fires a behaviour alert that names the drifted feature while the artefact hash is shown unchanged |
| C5 | `cim status` shows inventory, events and alerts; chain verification passes |
| C6 | A backup video recorded; the demo script committed to the repository |
Widths: 8 92
Table: The FYP I targets: the December criteria {#criteria}

**Agreed with the advisor for FYP II** (ADR-008): running the monitor as its own operating-system user; automatically disconnecting or quarantining a tool or skill; forcing the agent to send every call through CIM with no way around it; a desktop application in place of the browser dashboard; cloud hosting; and the full adversarial evaluation.

## 3.6 The precise claim for Phase 1

In Phase 1 the helpers, the monitor and the store all run as the same Linux user. That shapes what CIM can honestly claim (ADR-007):

> Behaviour is attributed per invocation and cannot be missed by a short-lived process. Against a helper that actively evades the monitor (leaving its cgroup, tampering with its trace), Phase 1 gives no guarantee: helpers and the monitor share one user. Phase 2 separates them.

And for coverage, which bounds both planes:

> CIM sees what is routed through it: an MCP server that the agent starts through `cim proxy` or reaches through the gateway, and a skill helper that the agent harness runs with `cim skills exec`. In Phase 1 nothing forces that routing, and the agent's own configuration is not watched, so a server or helper reached some other way is not monitored. What the agent itself does because a skill's instructions told it to (for example a shell command it runs on its own) is outside both planes: CIM hashes a skill's instructions but does not interpret them. Forcing every call and run through CIM is FYP II work (ADR-008).

In the demo, the skills half plays the harness: the demo script calls `cim skills exec` itself. No real agent calls it in Phase 1, so the skills behaviour plane is not yet used by a real agent. Two routes are planned (§10.1): an agent's pre-tool hook that wraps any command whose script lies inside a skill folder in `cim skills exec`, or running the whole agent session in its own cgroup under the collector and attributing each process to the skill whose folder holds its script. The second also covers commands the agent runs because a skill told it to.

For the MCP behaviour plane:

> On the MCP side CIM sees the JSON-RPC traffic between the client and the server: each call's arguments, and each result's outcome and size. It does not see what the server process does on its host. So the MCP behaviour plane detects an **unusual use of an unchanged tool**: an argument of a kind the tool has not been given before, or an unusually large result. A server that misbehaves only on a value of a kind it has already seen, returns a normal-looking result and does its harm inside its own process (A2b) is not detected in Phase 1. For a stdio server on the same host, tracing the server's processes as `cim skills exec` traces a helper is the planned extension (§10.1). For a server on another host, only the request and the response can ever be seen.

For what the behaviour plane can learn:

> The behaviour plane detects **change**: behaviour that is new for a tool or skill. A tool or skill that is malicious from its first use, or whose trigger fires during the 30 warm-up observations, teaches CIM that the behaviour is normal (§10.1). Content that is malicious from the start is the job of other layers: static scanning before install (FYP II, T-19 and T-20) and declared limits that do not depend on learning (§10.1).

And for response:

> Phase 1 detects and records; it does not block. The proxy fails open (§4.4), so a rug-pulled description reaches the agent at the moment its drift record is written. C3 is met as detection. Holding back or quarantining a drifted tool is FYP II work (T-29).

And for the store (threat model §7):

> Edits to recorded payloads, dates and attribution are detected. A chain rebuilt from scratch is detected only against a tip hash kept off the host.

### What Phase 1 guarantees, and against whom

The claims above hold against an attacker who does not target CIM. Against one who knows CIM is there and runs code as the monitored user (AD2 after its first run, AD3), Phase 1 guarantees little. The table separates the two, so that the FYP II work reads as the planned close of the right-hand column.

| Claim | Attacker who does not target CIM | Attacker who knows CIM is there (AD2, AD3) | Planned close |
|---|---|---|---|
| A changed tool definition or skill file is recorded | Yes (A1, A3′, A4) | Yes when it happens, but the record can later be rebuilt (last row) | — |
| A helper's processes, writes and connections are recorded | Yes, including processes that live for a millisecond | Not guaranteed: the helper can detect `strace` (`TracerPid`) and behave well, leave its cgroup, or edit its trace file | The monitor as its own user (ADR-007 option C); eBPF collector |
| A behaviour that is new for a tool or skill is flagged | Yes, if it lies outside the learned profile | Not guaranteed: mimicry of values already seen, or a poisoned warm-up | FYP II adversarial evaluation (T-33); declared limits and profile review (§10.1) |
| The monitor keeps watching | A stopped or hung collector is restarted, and the restart recorded | Not guaranteed: the same user can stop the supervisor itself | The monitor as its own user (ADR-007 option C) |
| An edit to the history is detected | Yes (`cim verify-chain`) | Edits only: a chain rebuilt from scratch passes, unless its tip is compared with a copy kept off the host, which Phase 1 does not make automatically | Automatic tip export (§10.1); attestation (T-26, T-27) |
Widths: 22 24 30 24
Table: What Phase 1 guarantees, and against whom {#claims}
