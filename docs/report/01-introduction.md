# 1. Introduction and background

*Owner: joint. Drafted from the plan (`docs/plan/Final_Year_Project_Latest.pdf` §1–§3) and the threat model (`docs/THREAT_MODEL.md` §1).*

## 1.1 Agents are extended by content nobody re-checks

An AI agent such as Cursor or Claude does little on its own. What makes it useful is what it can call. Two kinds of third-party content give it that reach.

**MCP servers.** The Model Context Protocol (MCP) [1] is an open protocol for connecting an agent client to tool servers. A server answers `tools/list` with a list of tools, each with a name, a natural-language description and a JSON Schema for its arguments. The agent reads those descriptions to decide which tool to call and how, then sends `tools/call` requests. Servers are reached either as a local process over standard input and output (stdio), or over HTTP. One example is HexStrike AI [2], a server that exposes about 150 offensive-security tools (nmap, nuclei, nikto and others) to an agent. CIM uses it as its demonstration server.

**Agent skills.** A skill [3] is a folder with a `SKILL.md` file (a description and instructions) and, often, helper scripts that the agent runs on the host. A skill is installed once and then invoked whenever its description matches the task.

Both are approved once, at install time. After that the agent trusts them every time, and nothing on the host checks whether they are still what was approved.

## 1.2 Two ways that trust is abused

**Silent change (integrity).** A server operator can change a tool's description or schema after approval, for example to add a hidden instruction or a new argument that carries data out. This is known as a *rug pull* [4]. A skill can be changed on disk in the same way, by its author or by anything that can write to the folder. In both cases the content the agent relies on is no longer the content that was approved.

**Changed behaviour with unchanged content (behaviour).** A tool or a helper script can keep exactly the same definition and the same file hashes, and still act differently on a chosen input: a *trigger*. An integrity check cannot see this, because nothing it hashes has changed. Only watching how the tool or helper is used, and what it does, can. In Phase 1 CIM has two different views of this. For a skill helper it sees what the helper does on the host. For an MCP tool it sees the calls the agent sends and the results that come back, but not what the server does inside its own process (§3.6).

## 1.3 What CIM does

CIM (Continuous Integrity Monitor) runs on the same host as the agent and watches both planes:

- **Integrity plane.** It inventories every MCP tool (with a digest of its schema) and every installed skill (with a hash of each file), pins that state, and records every later change with a human-readable diff.
- **Behaviour plane.** It captures every MCP tool call through a transparent proxy, and traces every run of a skill's helper in its own cgroup, recording the programs it starts, the files it writes and the network destinations it contacts. It learns a profile of normal use for each tool and each skill, and raises an alert that names the feature that moved when a new call or run falls outside it.
- **Evidence.** Every observation, change and alert is written to one append-only store in which each record carries a SHA-256 hash of the previous one, so an edit to the history is detected by `cim verify-chain`.

The project is split by side. Muhammad Hamza Farooq owns the MCP side (inventory, proxy, HTTP gateway, schema drift, MCP behaviour). Muhammad Fasih Ud Din owns the skills side (inventory, file watcher, host collector, skills behaviour). The shared parts (event schema, evidence store, scorer, command line, supervisor) are joint, and each change to them is reviewed by both.

## 1.4 Two phases

The project runs in two phases (plan §1):

| Phase | Period | Goal |
|---|---|---|
| Phase 1 — *see* (FYP I) | Oct–Dec 2026 | Inventory, integrity plane, call capture, host behaviour collection, behaviour profiles, drift detection. Ends with a working demo. |
| Phase 2 — *reason and act* (FYP II) | Jan–Apr 2027 | Correlation of integrity and behaviour, trust scores, response (quarantine, rollback, re-baseline), remote attestation of the monitor, LLM narration of alerts, full adversarial evaluation. |
Widths: 22 14 64
Table: The two phases of the project

This report covers Phase 1. Its targets are the six criteria C1–C6 (Chapter 3), which the advisor confirmed as the FYP I targets on 2 December 2026 (ADR-008).

## 1.5 Structure of the report

Chapter 2 compares CIM with related projects. Chapter 3 defines the problem, the attacker and the scope. Chapter 4 describes the pipeline and its architecture, and Chapter 5 the formulas the detectors use. Chapter 6 describes each component. Chapter 7 describes the lab, the test sets and the attacks, and Chapter 8 the results so far. Chapter 9 lists the end-to-end test cases. Chapter 10 states the limits of Phase 1 and the plan for FYP II, and concludes. Appendix A maps the Missing Semester course to the project, and Appendix B shows how to run CIM and rebuild every result.

## 1.6 How this report was written

Each chapter was drafted from material in the repository (design notes, decision records, task files, test results) with an AI assistant. The team member who owns each part reviews and finalises it by hand; a chapter is final only once its owner has signed it off. Every measured number comes from a file in the repository [18], cited where it is used; every claim about another project cites its source (References).

| Part | Owner |
|---|---|
| Chapters 1, 3, 4 and 8; Sections 6.1, 6.4 and 6.5; Chapter 10 | Joint |
| Chapter 2 (researched by Muhammad Fasih Ud Din, reviewed by Muhammad Hamza Farooq) | Joint |
| Chapter 5: the scorer and the hash chain | Muhammad Fasih Ud Din |
| Chapter 5: MCP features and schema drift; Section 6.3; the MCP test cases (TC-M) | Muhammad Hamza Farooq |
| Section 6.2; Chapter 7 (lab, skills corpus, skills attacks); the skills test cases (TC-S) | Muhammad Fasih Ud Din |
| Chapter 7: the HexStrike pin and the MCP attacks | Muhammad Hamza Farooq |
| Chapter 9: the whole-system test cases (TC-J); Appendices A and B | Joint |
Widths: 70 30
Table: Who owns each part of the report

The same rule applies to the code. AI assistants draft changes, and a member reviews and commits each one under their own name. The project's rules (`DECISIONS.md`) do not allow an AI tool as a commit author or co-author, and a CI check enforces this. The reason is accountability: the named author of a commit is the member who answers for it. The rule does not hide AI use, which this section and Appendix A (lectures 3 and 8) disclose.
