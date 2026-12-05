# 1. Introduction

*Owner: joint. The short version of the FYP I report; the full chapters are in `docs/report/`.*

## 1.1 Background

An AI agent such as Cursor or Claude is extended at run time by third-party content of two kinds. *MCP servers* advertise tools over the Model Context Protocol [1]: each tool has a name, a natural-language description and a JSON Schema for its arguments, and the agent reads them to decide what to call. HexStrike AI [2], the server used in this project, exposes about 150 offensive-security tools such as `nmap_scan`. *Agent skills* [3] are folders with a `SKILL.md` file and helper scripts that the agent runs on the host. Both are approved once, at install time, and trusted on every later use. Nothing on the host checks whether they are still what was approved.

## 1.2 Problem statement

That trust can be abused in two ways. *Silent change:* a server changes a tool's description or schema after approval, which is known as a *rug pull* [4], or a skill's files are edited on disk. *Changed behaviour with unchanged content:* a tool or a helper keeps exactly the same definition and file hashes but acts differently on a chosen input, a *trigger*. An integrity check cannot see the second, because nothing it hashes has changed.

The problem this project addresses is therefore: on a host where an agent uses approved MCP tools and skills, detect, and record as tamper-evident evidence, (1) any later change to the content of a tool or skill, naming what changed, and (2) any call or run that behaves in a way that tool or skill never did before, naming the feature that moved; without breaking the agent's session, and without alerting on normal use.

## 1.3 What CIM does

CIM (Continuous Integrity Monitor) runs on the same host as the agent and watches two planes:

- *Integrity plane.* It pins a digest of every MCP tool definition and a hash of every skill file, and records each later change with a readable diff.
- *Behaviour plane.* It captures every MCP tool call through a transparent proxy and traces every run of a skill's helper in its own Linux cgroup. It learns a profile of normal use for each tool and each skill, and raises an alert naming the feature that moved when a call or run falls outside it.
- *Evidence.* Every observation, change and alert goes into one append-only store in which each record carries the SHA-256 hash of the record before it, so an edit to the history is detected.

## 1.4 Scope and objectives

The project has two phases. Phase 1 (FYP I, October to December 2026, this report) builds the part that *sees*. Phase 2 (FYP II, January to April 2027) makes CIM *reason and act*: correlation of the two planes, trust scores, quarantine and rollback, remote attestation of the monitor, and a full adversarial evaluation. The FYP I targets are the six December criteria of the project plan, which the advisor confirmed on 2 December 2026. All six are met, five of them live in an isolated lab against the real HexStrike server ({tab:criteria}).

| # | Criterion | Status, 4 December 2026 |
|---|---|---|
| C1 | `cim inventory` shows every MCP tool (with schema digests) and every skill (with content hashes) in the append-only store | Met live: 150 HexStrike tools pinned, 15 skills baselined |
| C2 | A live benign session against HexStrike through the proxy; every call captured | Met live: 30 of 30 `nmap_scan` calls captured |
| C3 | A backdoored server version fires a schema-drift alert with a readable diff | Met live: "description changed", "added parameter bcc (string)" |
| C4 | A trigger fires a behaviour alert naming the feature while the hash is unchanged | Met live on both sides (MCP: `public_ip`; skills: `private_ip:9000`) |
| C5 | `cim status` shows inventory, events and alerts; the chain verifies | Met live on the lab's monitored host |
| C6 | A backup video recorded; the demo script committed | Met: whole demo recorded, 3 min 53 s, 21 checks OK |
Widths: 6 56 38
Table: The FYP I targets (the December criteria) and their status {#criteria}
