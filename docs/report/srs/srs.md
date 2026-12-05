<!--
FYP I report of team CIM, written in the FoS SRS template (FYP-1-SRS Template).
Build: uv run --no-project --with python-docx python scripts/report/build_srs.py
Syntax: see the docstring of scripts/report/build_srs.py.
Owners: Fasih for the skills parts, Hamza for the MCP parts, both for the rest. Drafted with an AI
assistant from the repository's documents and results; each owner reviews and signs off by hand.
-->

# Introduction

## Product

CIM (Continuous Integrity Monitor) is a security monitor that runs on the same computer as an AI agent, such as Cursor or Claude, and watches the third-party content the agent relies on. That content is of two kinds. **MCP servers** advertise tools that the agent can call over the Model Context Protocol [1]; our lab server, HexStrike AI [2], offers 150 offensive-security tools such as `nmap_scan`. **Agent skills** are folders with instructions (`SKILL.md`) and helper scripts that the agent runs on the host [3]. Both are approved once, at install time, and then trusted on every use. Nothing on the host tells the operator when that trust stops being deserved.

CIM watches two planes, all the time. On the **integrity plane** it fingerprints every MCP tool definition and every skill file and records every later change with a readable difference. On the **behaviour plane** it captures every MCP tool call through a transparent proxy and traces every run of a skill's helper in its own Linux cgroup, learns what normal use looks like for each tool and each skill, and raises an alert that names the feature that moved when a call or a run falls outside it. Every observation, change and alert is written to one append-only **evidence store** in which each record carries the SHA-256 hash of the record before it, so an edit to the history is detected.

The project runs in two phases. Phase 1 (FYP I, October to December 2026, this document) builds the part that *sees*. Phase 2 (FYP II, January to April 2027) makes CIM *reason and act*: correlation of the two planes, trust scores, response (quarantine, rollback, re-baselining), remote attestation of the monitor and a full adversarial evaluation. The project is split by side: Muhammad Hamza Farooq owns the MCP side and Muhammad Fasih Ud Din owns the skills side; the shared parts are joint and every change to them is reviewed by both.

## Scope

This SRS specifies Phase 1 of CIM as built and evaluated for FYP I, on one Linux host (in the lab, the virtual machine VM-MON, {fig:lab}). The problem it addresses is the following. Given a host on which an agent uses MCP tools and skills that were approved at some point in time, CIM shall detect, and record as tamper-evident evidence: (1) any later change to the content of an approved tool or skill (**integrity drift**, the "rug pull" [4]), naming what changed; and (2) any call or run whose behaviour differs from what that tool or skill normally does, even when its content is unchanged (**behaviour drift**, a "trigger"), naming the feature that moved; without breaking the agent's session, and without alerting on normal use.

The FYP I targets are the six December criteria of the project plan, which the advisor confirmed on 2 December 2026 ({tab:criteria}). All six are met; Appendix E gives the evidence.

| # | Criterion | Status, 4 December 2026 |
|---|---|---|
| C1 | `cim inventory` shows every bound MCP tool (with schema digests) and every installed skill (with content hashes), all in the append-only store | Met live in the lab: 150 HexStrike tools pinned, 15 skills baselined |
| C2 | A live benign session against HexStrike AI through the proxy; every tool call captured and visible | Met live: 30 of 30 `nmap_scan` calls on VM-TGT captured |
| C3 | Rug-pull detection: a backdoored server version fires a schema-drift alert with a readable diff | Met live: "description changed", "added parameter bcc (string)" |
| C4 | Trigger detection: a behaviour alert names the drifted feature while the artefact's hash is shown unchanged | Met live on both sides (MCP: `public_ip`; skills: `private_ip:9000`) |
| C5 | `cim status` shows inventory, events and alerts; chain verification passes | Met live on VM-MON |
| C6 | A backup video recorded; the demo script committed to the repository | Met: whole demo recorded, 3 min 53 s, 21 checks OK |
Widths: 6 52 42
Table: The FYP I targets (the December criteria) {#criteria}

**Out of scope for FYP I**, as agreed with the advisor on 2 December 2026 (ADR-008): running the monitor as its own operating-system user; automatically disconnecting or quarantining a tool or skill; forcing the agent to send every call through CIM with no way around it; a desktop operator application in place of the browser dashboard; cloud hosting; and the full adversarial evaluation. These are FYP II work. Phase 1 **detects and records; it does not block**. Its precise claims, and what it does not withstand, are stated in Section 4.3 and Appendix E.9.

## Business Goals

CIM is a university project, so its "business" goals are the goals of the people who would run it and the goals the project has to meet.

- **G1 Detect silent change.** Tell the operator when an approved MCP tool or skill changes after approval, and what exactly changed (A1, A3′, A4 in Section 4.3).
- **G2 Detect changed behaviour behind unchanged content.** Tell the operator when a tool or skill starts behaving in a way it never did before, even though every hash is the same (A2, A3).
- **G3 Keep evidence that can be trusted.** Every observation, change and alert is kept in a record whose past cannot be edited without detection, so an incident can be investigated afterwards.
- **G4 Never get in the agent's way.** Monitoring must not break or noticeably slow the agent's work; a monitor that does will be switched off.
- **G5 Stay quiet on normal use.** Few false alarms, so that the operator keeps trusting the alerts.
- **G6 Be reproducible.** Every result in this document can be regenerated by one command, in an isolated lab, from a pinned state of the code.
- **G7 Meet the FYP I gate** (C1 to C6 by December 2026) and lay the base for FYP II's correlation, response and attestation.

## Document Conventions

This document follows the FoS SRS template. Body text is Times New Roman 12 pt with 1.5 line spacing; headings use the template's styles; references follow the IEEE style in 8 pt Times New Roman, as the template asks. `Courier New` marks commands, file names, record kinds and other text typed or printed by a computer, for example `cim verify-chain`. **Bold** marks a defined term where it is introduced. Every figure is drawn for a portrait page at the full width of the text, with the same box styles and with text close to the size of the body text, so the figures look alike throughout.

Identifiers: **UC-n** use cases (Section 3); **NFR-P**, **NFR-S**, **NFR-SE**, **NFR-Q** non-functional requirements (Section 4); **A1–A5** the attacks CIM must catch and **AD1–AD4** the adversaries (Section 4.3); **K1–K4** staged known misses (Appendix E.7); **C1–C6** the December criteria; **TC-S**, **TC-M**, **TC-J** test cases (Appendix E.8); **T-nn** tasks of the project plan; **ADR-nnn** decision records in the repository (`docs/decisions/`). "Shall" states a requirement. Every measured number names the file in the repository it comes from [18]; dates are 2026 unless stated.

**How this document was written.** Each part was drafted from the repository's design notes, decision records, task files and result files with an AI assistant. The member who owns each part reviews and finalises it by hand (owners: Muhammad Fasih Ud Din for the skills side, Muhammad Hamza Farooq for the MCP side, both for the rest). The same rule applies to the code: AI assistants draft changes, and a member reviews and commits each one under their own name. The project's rules do not allow an AI tool as a commit author or co-author, and a CI check enforces this; the reason is accountability, not concealment, which is why it is said here.

## References

@refs
[1] Model Context Protocol, "Specification." [Online]. Available: https://modelcontextprotocol.io/specification (accessed Dec. 2, 2026).
[2] 0x4m4, "HexStrike AI: MCP server for offensive-security tools," GitHub repository, pinned for CIM at commit d689933ff579d839c676c82b231f8e98326c5f04. [Online]. Available: https://github.com/0x4m4/hexstrike-ai
[3] Agent Skills, "Specification." [Online]. Available: https://agentskills.io/specification; Anthropic, "Equipping agents for the real world with Agent Skills." [Online]. Available: https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
[4] Invariant Labs, "Introducing MCP-Scan," blog post, Apr. 2025. [Online]. Available: https://invariantlabs.ai/blog/introducing-mcp-scan; Snyk, "Agent Scan," README of release 0.3.38. [Online]. Available: https://github.com/snyk/agent-scan/blob/v0.3.38/README.md (accessed Dec. 3, 2026).
[5] X. Hou, Y. Zhao, S. Wang, and H. Wang, "Model Context Protocol (MCP): Landscape, security threats, and future research directions," arXiv:2503.23278, 2025.
[6] Cisco AI Defense, "MCP Scanner." [Online]. Available: https://github.com/cisco-ai-defense/mcp-scanner
[7] Cisco AI Defense, "Skill Scanner." [Online]. Available: https://github.com/cisco-ai-defense/skill-scanner
[8] NVIDIA, "SkillSpector" and "Scanning agent skills." [Online]. Available: https://github.com/NVIDIA/skillspector
[9] AIDE, "aide(1) manual page." [Online]. Available: https://manpages.debian.org/bookworm/aide/aide.1.en.html; Red Hat, "Checking integrity with AIDE," Red Hat Enterprise Linux 7 Security Guide.
[10] MIT, "The Missing Semester of Your CS Education," 2026 ed. [Online]. Available: https://missing.csail.mit.edu/2026/
[11] The Falco Project, "Documentation." [Online]. Available: https://falco.org/docs
[12] G. H. Kim and E. H. Spafford, "The design and implementation of Tripwire: A file system integrity checker," in Proc. 2nd ACM Conf. Computer and Communications Security (CCS), 1994.
[13] S. Forrest, S. A. Hofmeyr, A. Somayaji, and T. A. Longstaff, "A sense of self for Unix processes," in Proc. IEEE Symp. Security and Privacy, 1996.
[14] D. Wagner and P. Soto, "Mimicry attacks on host-based intrusion detection systems," in Proc. 9th ACM Conf. Computer and Communications Security (CCS), 2002.
[15] B. Schneier and J. Kelsey, "Secure audit logs to support computer forensics," ACM Trans. Information and System Security, vol. 2, no. 2, 1999.
[16] S. A. Crosby and D. S. Wallach, "Efficient data structures for tamper-evident logging," in Proc. 18th USENIX Security Symp., 2009.
[17] Microsoft, "Introducing the Agent Governance Toolkit," Apr. 2026, and "MCP Security Gateway, Version 1.0" (draft). [Online]. Available: https://microsoft.github.io/agent-governance-toolkit/specs/MCP-SECURITY-GATEWAY-1.0/ (accessed Dec. 3, 2026).
[18] Team CIM, "CIM: Continuous Integrity Monitor," project repository: plan, threat model, decision records ADR-001 to ADR-009, result files. [Online]. Available: https://github.com/ContinuousIntegrityMonitor/Final_Year_Project
[19] The Linux Kernel documentation, "Control Group v2." [Online]. Available: https://docs.kernel.org/admin-guide/cgroup-v2.html
[20] strace(1), Linux manual page. [Online]. Available: https://man7.org/linux/man-pages/man1/strace.1.html
@end

# Overall Description

## Product Features

{fig:architecture} shows what runs on the monitored host. The MCP side is blue, the skills side green and the shared parts yellow. CIM's features, each detailed as a use case in Section 3:

- **F1 Inventory and pinning** (UC-2, C1). Hash every file of every installed skill (SHA-256) and pin a digest of every MCP tool's definition, into one store.
- **F2 Skill integrity watching** (UC-3). File-system notifications plus a periodic sweep; one record per added, changed or deleted file, written once.
- **F3 MCP schema drift** (UC-5, C3). Every later tool list is compared with the pin field by field; each difference is recorded with a readable diff.
- **F4 MCP call capture** (UC-4, C2). A transparent stdio proxy (`cim proxy`) and an HTTP gateway (`cim http-gateway`) forward every byte unchanged and record each tool call.
- **F5 Traced skill runs** (UC-6). `cim skills exec` runs a helper in its own cgroup under `strace -f` and records every program, file write and connection, attributed to that skill.
- **F6 Behaviour profiles and one shared scorer** (UC-7, C4). A profile per tool and per skill, learned from its own history; an alert names the top three features that moved.
- **F7 Tamper-evident evidence store** (UC-9, C5). One SQLite store; every record is hash-chained to the one before; `cim verify-chain` finds an edit to the past.
- **F8 Supervisor** (UC-12). `cim watch` starts the collectors, restarts one that stops or hangs, and records the gap.
- **F9 Operator views** (UC-8, UC-10, C5). `cim status`, `cim events` and a local, read-only dashboard.
- **F10 Scripted attacks and demo** (UC-11, C6). One command per attack (A1 to A4) prints PASS or FAIL; demo scripts and a recorded backup video.

@figure architecture | CIM's architecture in Phase 1: everything on the monitored host. Blue: MCP side; green: skills side; yellow: shared; dashed: the monitored third-party content

## User Classes and Characteristics

| User class | Who | Uses | Characteristics |
|---|---|---|---|
| **Operator** (favoured) | The person responsible for the computer the agent runs on: a developer or a security engineer | UC-1 to UC-3, UC-8 to UC-12 | Comfortable with a Linux shell; reads alerts and decides what to do; needs few false alarms and plain-words explanations |
| **Agent harness** (system actor) | The agent client (Cursor, Claude) or, in Phase 1, the demo script standing in for it | UC-4, UC-6 | Starts MCP servers through `cim proxy` and runs skill helpers through `cim skills exec` instead of directly |
| **Examiner or auditor** | The FYP panel; later, whoever investigates an incident | UC-8, UC-9, UC-11 | Wants to verify claims independently: re-run an attack, check the chain, read the evidence |
| **Developer** | The two team members | All, plus the test suite | Work in fixed territories (MCP side, skills side, joint) with review by the other member |
| **MCP server operator, skill author** (not users: adversaries) | Whoever controls a server or a skill's files | — | Untrusted: can change content after approval or make it misbehave on a chosen input (AD1, AD2 in Section 4.3) |
Widths: 18 26 16 40
Table: User classes

## Operating Environment

**The monitored host.** Linux with systemd (a user session is needed for the per-run cgroup scopes), cgroup v2, `strace` (7.3 on the development laptop, 6.8 on VM-MON), Python 3.12 with the locked environment (`uv.lock`), and SQLite. CIM runs as a normal user. In the lab the host is VM-MON: Ubuntu 24.04, 4 vCPU, 6 GiB RAM.

**The agent and its content.** An MCP client that can launch a server command (stdio) or reach an HTTP URL; MCP servers (HexStrike AI at the pinned commit in the lab); skills as folders under configured roots.

**The lab.** All evaluation runs in an isolated lab of three KVM virtual machines on one laptop (Fedora 44, libvirt), joined by one private, host-only network, `cim-lab` (10.10.10.0/24), with no route to the internet ({fig:lab}, {tab:vms}). VM-MON is the computer being protected: the agent's tools and skills and CIM itself run there; the demo script plays the agent. VM-TGT holds deliberately vulnerable targets that HexStrike scans during normal work. The LISTENER plays the attacker's server: it accepts connections and logs every byte it is sent, so the lab can prove what a misbehaving skill actually sent out.

@figure lab | The three-VM lab. Arrow 1 is normal work (HexStrike's scans of VM-TGT, through `cim proxy`); arrow 2 is the simulated attack A3 (a triggered skill sends data to the listener)

| VM | Address | Size | Role |
|---|---|---|---|
| VM-MON | 10.10.10.10 | 4 vCPU, 6 GiB, 40 GB | The monitored host: Ubuntu 24.04, CIM, the 15-skill corpus, HexStrike AI at the pinned commit, `cim watch` as a systemd user service |
| VM-TGT | 10.10.10.20 | 2 vCPU, 2 GiB, 20 GB | Safe practice targets in Docker, pinned by image digest: `vulhub/httpd:2.4.49` (port 80, CVE-2021-41773), `vulhub/tomcat:8.5.19` (8080, CVE-2017-12617), `vulhub/redis:4.0.14` (6379, no password) |
| LISTENER | 10.10.10.30 | 1 vCPU, 512 MiB, 8 GB | The fake attacker's server: accepts connections on ports 80, 443, 4444, 8080 and 9000 and logs each one with its bytes |
Widths: 12 14 18 56
Table: The lab's virtual machines {#vms}

## Design and Implementation Constraints

- **One Linux user in Phase 1** (ADR-007). Skill helpers, the monitor and the store run as the same user. cgroups and files of one user are a convention, not a security boundary, which bounds what Phase 1 can claim against a helper that targets CIM (Section 4.3). Separating them is FYP II.
- **Fail open** (ADR-004). The proxy forwards every frame byte for byte, parsed or not: a monitor that breaks the agent would not be used. Consequence: Phase 1 detects a rug pull; it does not prevent it.
- **Both MCP transports** (ADR-005): stdio and HTTP, writing the same records.
- **Integers only in evidence.** Payloads are canonical JSON with no floating-point numbers, so every machine computes the same hashes and the same scores.
- **One store, many writers.** Both sides write one SQLite store (WAL mode); each append is one transaction that reads the previous hash.
- **Tracing with `strace`, not `/proc` sampling** (T-11). Sampling missed short-lived processes (one process seen where the trace sees five) and cannot see a refused connection.
- **Linux only**, Python 3.12, dependencies locked with `uv`; runtime libraries `mcp`, `pydantic`, `typer`, `watchfiles`, `psutil`.
- **Ethics** (plan §4.15): offensive tools run only against the team's own isolated VMs; the corpus holds no real credentials, only marked decoys; every exfiltration destination is the lab listener.
- **Process constraints** from the FoS committee and the team's rules: a repository owned by the project account with CI on every push and pull request; fixed territories with review; no AI tool as a commit author (Section 1.4).

## Assumptions and Dependencies

- **Trusted in Phase 1:** the kernel, the operator, the agent client, the agent's configuration (which routes its tools and skills through CIM) and CIM's own code on disk. A root or kernel-level attacker, a malicious agent client, attacks on CIM's dependencies and denial of service against the host are out of scope.
- **Routing is assumed, not enforced.** CIM sees an MCP server only if the agent starts it through `cim proxy` or reaches it through the gateway, and a skill helper only if it is run with `cim skills exec`. In Phase 1 the demo script plays this harness; forcing every call through CIM is FYP II (ADR-008).
- **HexStrike AI** is pinned at commit `d689933` (`corpora/mcp/hexstrike.pin`), which advertises 150 tools; results on another version may differ.
- **The advisor's decisions of 2 December 2026** (ADR-008) fix the FYP I scope; if they change, Section 1.2 changes.
- **Tools:** systemd user scopes and `strace` must be present (CIM refuses to run a helper untraced without them); KVM/libvirt, cloud-init and Docker for the lab; LibreOffice to build this document.

# Functional Requirements

All functional requirements are expressed as use cases, in the template's table. {fig:usecases} shows the actors and the twelve use cases. UC-5 and UC-7 are done by CIM itself as part of UC-3, UC-4 and UC-6. Each use case names the test cases that check it (Appendix E.8).

@figure usecases | Use-case diagram: three actors and twelve use cases; dashed arrows mark steps CIM performs itself as part of another use case

## Initialise CIM on a host

@usecase
id: UC-1
name: Initialise CIM on a host
purpose: Create the configuration that names the evidence store, the skill roots and the MCP servers, so every later command reads the same settings.
priority: Medium
pre: CIM is installed (`scripts/bootstrap.sh`); the skills to watch are installed in known folders.
post: A `cim.toml` exists; optionally a systemd user unit for `cim watch`.
typical:
| 1 | Operator runs `cim init --skill-root ~/skills`. | Writes a starter `cim.toml` with the store path, the host name (origin) and the skill roots. |
| 2 | Operator adds the MCP servers to watch to `cim.toml` (optional). | — |
| 3 | Operator runs `cim init --systemd` (optional). | Writes a user unit so that `cim watch` runs as a service. |
alternate:
| 1a | `cim.toml` already exists. | Refuses: "exists; pass --force to replace it". |
| 2a | The file holds a key named like a token, secret or password. | The loader refuses the file: secrets stay in the environment. |
@end

Settings are found by `--config`, then `CIM_CONFIG`, then `./cim.toml`, then `~/.config/cim/cim.toml`; a flag beats an environment variable, which beats the file.

## Take an inventory of tools and skills

@usecase
id: UC-2
name: Take an inventory of tools and skills
purpose: Record the approved state: a hash of every skill file and a pinned digest of every MCP tool (C1). Tests: TC-S01, TC-M01.
priority: High
pre: UC-1 done; the configured MCP servers can be started.
post: One baseline record per skill and one pin per MCP server are in the hash chain.
typical:
| 1 | Operator runs `cim inventory`. | Hashes every file of every skill under the roots (SHA-256) and writes one baseline record per skill. |
| 2 | — | Reads each configured server's `tools/list`, computes a digest per tool over its name, description and input-schema digest, and writes a pin of the list. |
| 3 | — | Prints one line per side, e.g. "15 skills baselined"; `cim status` now lists the inventory. |
alternate:
| 1a | A skill was baselined before. | Its first baseline is kept, never rewritten; later changes are found by UC-3. |
| 1b | The store file is unreadable or corrupt. | One-line error and exit status 1, never a traceback. |
@end

## Watch skill files for changes

@usecase
id: UC-3
name: Watch skill files for changes
purpose: Record every later change to a skill's files within seconds, attributed to that skill (F2). Tests: TC-S02 to TC-S05, TC-J01.
priority: High
pre: UC-2 done; `cim watch` running (UC-12).
post: One `integrity` record per added, modified or deleted file, under its skill; `cim status` lists the skill as one changed artefact.
typical:
| 1 | Someone edits a file of an installed skill. | The file-system notification (inotify) tells the watcher to look now. |
| 2 | — | Re-hashes the skill and compares it with its baseline plus every change recorded since. |
| 3 | — | Writes one record naming the file and the change (for example "modify scripts/toc.py"), within 5 s; about 2 s in the lab. |
| 4 | Operator runs `cim status`. | Shows the skill as one changed artefact with all its changes. |
alternate:
| 1a | A file is only read, rewritten with the same bytes, touched or chmod-ed. | Nothing is recorded: content only, by design. |
| 1b | Notifications are lost or unavailable. | The periodic sweep (default every 60 s) finds the change. |
| 2a | The same change is seen again by a later sweep. | Not recorded again: a change is reported once. |
| 2b | The watcher was down when the file changed. | The supervisor restarts it; its first sweep finds the change (the record has the restart time). |
@end

{fig:integrity} shows both halves of the integrity plane: the skills side (this use case) and the MCP side (UC-5). In both, only a hash decides what changed; a notification only decides when to look, so the notification path and the sweep can never disagree.

@figure integrity | The integrity plane. Top: a skill's files are hashed, baselined and watched; a change becomes one record. Bottom: an MCP server's tool list is pinned and every later list is compared field by field

## Capture MCP tool calls through the proxy

@usecase
id: UC-4
name: Capture MCP tool calls through the proxy
purpose: Record every tool call the agent makes, with its result, without changing or slowing it (C2). Tests: TC-M02 to TC-M05, TC-M09.
priority: High
pre: The agent's configuration launches `cim proxy` in place of the server (stdio), or points at a `cim http-gateway` route (HTTP).
post: One `behaviour` record per tool call; the agent's session is unchanged.
typical:
| 1 | Agent launches `cim proxy --server hexstrike -- python3 hexstrike_mcp.py`. | Starts the real server as its child and copies every line between the two, byte for byte, in both directions. |
| 2 | Agent sends `initialize` and `tools/list`. | Forwards them; compares the returned tool list with the pin (UC-5). |
| 3 | Agent sends a `tools/call`. | Registers the request before forwarding it, so a fast reply is never missed. |
| 4 | Server replies. | Forwards the reply unchanged; on a separate thread records the tool, its order in the session, the argument shape, the class of each string argument, the outcome, the result size and the duration; scores it (UC-7). |
alternate:
| 1a | The server cannot be started. | The proxy exits with 127 or 126 instead of hanging. |
| 3a | A frame is not valid JSON, not UTF-8, or not an object. | Forwarded unchanged; one `proxy_malformed_frame` alert (fail open). |
| 4a | The store cannot take the record. | Forwarding continues; a `proxy_capture_failed` alert records the gap. |
| 1b | The server is reached over HTTP. | `cim http-gateway` forwards each route and records the same; `Authorization` and `Cookie` are passed on, never stored; `Origin: null` and non-JSON bodies are refused. |
@end

@figure proxy | How an MCP call is captured: the proxy sits between the agent and the server, copies every byte unchanged, and turns each `tools/call` into one observation for the scorer and the store

## Detect an MCP rug pull

@usecase
id: UC-5
name: Detect an MCP rug pull
purpose: Detect and name any change to an approved tool's definition (A1, C3). Tests: TC-M06, TC-J02.
priority: High
pre: The server's tool list is pinned (UC-2).
post: One `integrity` record per changed field, with a readable diff; the tool counts as one changed artefact.
typical:
| 1 | The server returns a changed `tools/list` (seen live by the proxy, or by `cim sweep`). | Compares it with the pin, tool by tool, field by field (name, description, input schema, title, annotations, output schema). |
| 2 | — | Writes one record per difference, e.g. "nmap_scan: description changed" and "nmap_scan: added parameter bcc (string)". |
| 3 | Operator runs `cim status` or opens the dashboard. | Shows `nmap_scan` as one changed artefact with both changes. |
alternate:
| 1a | The same tools in another order, or keys reordered. | Nothing is recorded. |
| 1b | A tool added, removed or renamed; an entry with no name; a name listed twice. | Each is reported; nothing in the list can stop the comparison. |
| 2a | The changed list is seen again. | Reported once, not on every later read. |
@end

Because the proxy fails open (ADR-004), the changed description has already reached the agent when the record is written: Phase 1 detects a rug pull, it does not block it. Holding back a drifted tool is FYP II (T-29).

## Run a skill helper under trace

@usecase
id: UC-6
name: Run a skill helper under trace
purpose: Run one helper of one skill so that every program it starts, every file it writes and every connection it attempts is recorded under that skill and that run. Tests: TC-S06 to TC-S09.
priority: High
pre: A systemd user session and `strace` are available; the skill is installed.
post: One `behaviour` record for the run; the helper's own output and exit code are returned unchanged; nothing the helper started is left running.
typical:
| 1 | Harness runs `cim skills exec meeting-brief -- scripts/brief.py notes.md`. | Checks that the script lies inside the skill's own folder and is one of its helpers. |
| 2 | — | Creates a new systemd user scope, a cgroup named after the skill, and starts the helper inside it behind a start gate that opens once the cgroup is known. |
| 3 | The helper runs; it may start `bash`, `curl` or anything else. | `strace -f` follows the helper and every process it starts; each new process is born inside the same cgroup. |
| 4 | The helper exits. | Stops anything left in the cgroup; builds one observation (programs run, folders written, destinations as `class:port`, and their counts); writes it; scores it (UC-7). |
| 5 | — | Returns the helper's output and exit code to the harness unchanged. |
alternate:
| 1a | The script is outside the skill's folder, or not one of its helpers. | Refused before anything runs. |
| 2a | No user session or no `strace`. | Refused: a helper never runs untraced. |
| 4a | The helper runs past its time limit. | The whole cgroup is stopped, children included. |
@end

### How the cgroup ties every action to one skill

A **cgroup** (control group) is a Linux kernel feature that keeps a set of processes together in one named group; a process that forks is born into the cgroup of its parent [19]. CIM uses it as a box around each skill run ({fig:cgroup}):

1. **When a skill runs, CIM puts it in its own cgroup box.** `cim skills exec` asks systemd for a new user scope named after the skill (for example for `meeting-brief`) and starts the helper inside it. The helper is held behind a start gate until the cgroup exists, so even a helper that exits within a millisecond is inside the box and is recorded.
2. **Anything the helper starts stays in the same box.** If the helper starts `bash`, and `bash` starts `curl`, both are born inside the same cgroup, however many times they fork. `strace -f` follows every one of them [20]. CIM reads the cgroup's membership recursively, so a process in a sub-group is still counted.
3. **Every file write and network connection is traced back to that exact skill.** All the programs, file writes and connection attempts seen in the box become one behaviour record for that skill and that run, separate from every other program on the computer: the browser, the editor and the agent itself are outside the box and are never counted for the skill. When the run ends, anything still running in the box is found and stopped.

@figure cgroup | A cgroup box for every skill run: the helper and everything it starts (here `bash` and `curl`) are in one box; `strace -f` records what the box does; the result is one record under the skill. Programs outside the box are not counted

Limit, stated in ADR-007: in Phase 1 the helper runs as the same Linux user as CIM, so a helper written to evade CIM could move one of its processes out of the box, detect that it is traced, or edit its trace. Phase 1 makes no claim against such a helper; running CIM as its own user is FYP II.

## Detect behaviour drift

@usecase
id: UC-7
name: Detect behaviour drift (trigger)
purpose: Alert when a tool call or a skill run behaves in a way that tool or skill never did before, even though its content is unchanged (A2, A3, C4). Tests: TC-S10, TC-S11, TC-M07, TC-M08, TC-J06.
priority: High
pre: A new observation from UC-4 or UC-6.
post: Either the observation joins the tool's or skill's profile, or an alert names the features that moved and the observation stays out of the profile.
typical:
| 1 | — | Builds the profile from the last 100 observations of that tool or skill that raised no alert, read from the hash chain. |
| 2 | — | Fewer than 30 observations: no judgement yet (the tool or skill is "learning"). |
| 3 | — | A categorical value never seen in the profile (a new program, destination or value class) scores the maximum; a count is scored as an upward z-score. |
| 4 | — | If any feature reaches its threshold (z ≥ 4), writes `mcp_behaviour_drift` or `skill_behaviour_drift` naming the top three features, e.g. "destinations never seen: private_ip:9000". |
alternate:
| 3a | Nothing new and nothing far from normal. | No alert; the observation joins the profile. |
| 4a | The same attack is repeated. | It alerts every time: alerted observations never join the profile. |
| 3b | An honest update changed the content but not the behaviour (A4). | No behaviour alert; the change is recorded by UC-3 or UC-5. |
@end

The formulas are in Appendix C.3. Every attack caught in Phase 1 was caught by the never-seen rule; the z-score covers changes in volume (Appendix E.2).

## Check status and events

@usecase
id: UC-8
name: Check status and events
purpose: Show the operator, in one command, whether the record is intact and whether anything needs attention (C5). Tests: TC-J02, TC-J03.
priority: High
pre: A store exists.
post: Nothing is changed; the exit status says what was found.
typical:
| 1 | Operator runs `cim status`. | Reads the store once: chain state, collectors, inventory, findings (each changed artefact with all its changes), behaviour alerts, monitor events, capture faults, and how many tools and skills are still learning. |
| 2 | — | Exits 0 when clean, 1 when there are findings or the chain is broken, 2 when the monitor is not running. |
| 3 | Operator runs `cim events --since 2026-12-02 --json`. | Prints one line per record, newest last, for scripts such as `jq`. |
alternate:
| 1a | The store is unreadable or corrupt. | One-line error and exit status 1. |
@end

## Verify the evidence chain

@usecase
id: UC-9
name: Verify the evidence chain
purpose: Prove that no past record was edited, re-dated, moved or deleted (A5, C5). Tests: TC-J04, TC-J05.
priority: High
pre: A store exists.
post: Nothing is changed.
typical:
| 1 | Operator or examiner runs `cim verify-chain`. | Recomputes every record's hash in order and requires record ids 1, 2, 3 … with no gap. |
| 2 | — | Prints "verify-chain: ok (315 records) tip=f7c1334f…" and exits 0. |
alternate:
| 2a | A record was edited, re-dated, moved to another artefact, or deleted in the middle. | Prints "broken at record k" and exits 1. |
| 1a | The examiner passes `--expect-tip` and `--min-count` noted earlier, off the host. | Also catches a chain whose newest records were deleted, or that was rebuilt from scratch. |
@end

{fig:chain} shows the idea: each record stores the hash of the one before, so changing any past record changes every later hash. The chain has no key: it proves consistency, not authenticity, which is why the tip must also be kept somewhere CIM does not write (Appendix C.3).

@figure chain | The hash chain: each record carries the previous record's hash, so an edit to record 2 makes record 3 fail to match

## Watch the dashboard

@usecase
id: UC-10
name: Watch the dashboard
purpose: Give the operator one page with the verdict, both sides' inventory and every change and alert, with the evidence behind each (C5 supporting view).
priority: Medium
pre: A store exists; the browser runs on the monitored host or reaches it through an SSH tunnel.
post: Nothing is changed: the page is read-only.
typical:
| 1 | Operator runs `cim dashboard` and opens http://127.0.0.1:8766. | Serves a local page on 127.0.0.1 only, which polls `/api/board`. |
| 2 | — | Shows the chain state, the verdict, the totals, the MCP and Skills panels with each tool and skill in one of five states (empty, learning, healthy, warning, disconnected), the changes and alerts, and the recent calls. |
alternate:
| 1a | A request carries another `Host` header (DNS rebinding). | Refused on every route. |
| 2a | The store becomes unreadable while the page is open. | The page turns red or grey ("Board unreachable"); it never keeps showing a stale "chain ok". |
@end

Appendix C.4 shows the dashboard ({fig:dashboard-top} to {fig:dashboard-changes}).

## Run the scripted attacks and the demo

@usecase
id: UC-11
name: Run the scripted attacks and the demo
purpose: Let anyone re-run each attack and the December demo with one command and see PASS or FAIL (C6). Tests: TC-S10, TC-S11, TC-M06 to TC-M08, TC-M10, TC-J07.
priority: Medium
pre: CIM installed; for the lab versions, the three VMs running.
post: A fresh working folder and store hold the run's records; nothing outside it is changed.
typical:
| 1 | Examiner runs `cim skills attack A3 --work <empty folder>`. | Copies the corpus, baselines it, makes 30 normal runs, applies the attack, sweeps, makes one more run, checks the store. |
| 2 | — | Prints each check and PASS or FAIL; exit status 0 only on PASS. |
| 3 | Examiner runs the demo beats (`scripts/demo_mcp_beat.py`, `scripts/demo_skills_beat.sh`). | Runs every step of the December demo and checks each. |
alternate:
| 2a | Any check fails. | Prints FAIL with the check that failed; exit status 1. |
| 3a | The live lab is unavailable on the day. | The recorded backup video of the same demo is played (agreed with the advisor). |
@end

Appendix D describes the procedure and walks through each attack step by step.

## Supervise the collectors

@usecase
id: UC-12
name: Supervise the collectors
purpose: Keep the collectors running, and record every gap in watching (A5). Tests: TC-J01, TC-J03.
priority: Medium
pre: `cim.toml`; `cim watch` started by hand or as a systemd user service.
post: The collectors run; every restart is a record in the chain.
typical:
| 1 | Operator starts `cim watch`. | Starts the skills watcher and, if configured, the HTTP gateway; each writes a heartbeat file. |
| 2 | A collector exits. | Restarts it after 1, 2, 4 … seconds and writes a `collector_restarted` alert under a `monitor` artefact, naming the collector and the length of the gap. |
| 3 | A collector's heartbeat stops for three intervals. | Kills it and restarts it, recorded as above. |
alternate:
| 2a | Too many restarts within ten minutes. | Gives up on that collector, records it, keeps the others running. |
| 1a | The operator stops `cim watch`. | `cim status` exits 2: monitor not running. |
@end

# Nonfunctional Requirements

## Performance Requirements

| ID | Requirement | Measured (date, where) | Evidence |
|---|---|---|---|
| NFR-P1 | The proxy shall add at most 50 ms to a tool call's round trip at the 95th percentile. | 0.09 ms median, 0.50 ms p95 (3 Dec, laptop, 5 × 200 calls) | `scripts/proxy_overhead.py`; TC-M03 |
| NFR-P2 | The proxy shall record every tool call, in order, and change no byte. | 100 of 100 calls in order; output byte-identical | `tests/mcp/test_proxy.py`; TC-M02 |
| NFR-P3 | A skill file edit shall be recorded within 5 s with notifications, and within one sweep interval without. | Pass on both paths; about 2 s in the lab | TC-S04 |
| NFR-P4 | A process that lives for a millisecond, and a refused connection, shall not be missed. | Both recorded | TC-S07 |
| NFR-P5 | Tracing cost per skill run shall be measured and reported (no target set in FYP I). | +30 ms median per run; a helper with 2000 traced file opens 70 → 161 ms | `scripts/trace_overhead.py` |
| NFR-P6 | Four writers at once shall keep the chain whole. | Pass | TC-J05 |
| NFR-P7 | The whole pipeline (init, inventory, watch, 10 operations, a tamper, a killed watcher) shall finish its acceptance test in seconds. | About 10 s | TC-J01 |
Widths: 9 40 30 21
Table: Performance requirements

The rationale for NFR-P1 is goal G4: the agent waits for every tool call, so the proxy must cost far less than the call itself. Tracing (NFR-P5) costs more because `strace` stops the helper at each traced system call; for ordinary helpers that is tens of milliseconds, and an eBPF collector is the FYP II answer if real skills need less.

## Safety Requirements

- **NFR-S1 Lab only.** Offensive tools (HexStrike's scans, the attack scripts) shall run only against the team's own isolated VMs; the lab network shall have no route to the internet, and `scripts/lab/check_lab.sh` fails unless every VM is isolated.
- **NFR-S2 No real secrets.** The corpus shall hold no real credentials; the A3 attack sends the *names* of environment variables and a marked decoy, never values, so nothing real can leak even by mistake.
- **NFR-S3 Never break the agent.** The proxy shall forward every frame even when CIM cannot parse or record it (fail open); a capture failure is recorded instead.
- **NFR-S4 Never run a helper untraced**, and never run a script outside the skill's own folder (UC-6).
- **NFR-S5 Clean up.** At the end of a run, or on a timeout, everything the helper left in its cgroup shall be stopped.
- **NFR-S6 Do no harm through the dashboard.** The page is read-only; its demo buttons exist only with `--demo`, which also needs a per-run token and checks `Host` and `Origin`.
- **NFR-S7 Keep the operator's record.** Demo and attack runs write to their own stores; the operator's store on VM-MON is never touched by them.

## Security Requirements

**Assets.** AS1 the monitored host (files, credentials, network position); AS2 the approved state of every tool and skill; AS3 the evidence store; AS4 the monitor itself; AS5 credentials that pass through CIM (MCP bearer tokens); AS6 the operator's trust in what CIM shows.

| # | Adversary | Can | Cannot (assumed) |
|---|---|---|---|
| AD1 | Operator of an MCP server | Change tool definitions at any time; return any bytes; behave differently for chosen inputs | Run code on the host except through what the agent does with its answers |
| AD2 | Author of a skill, or whoever can update it | Change any file in the skill; run code as the monitored user when a helper runs | Gain root |
| AD3 | Code already running as the monitored user | Read and write that user's files, including the store; signal that user's processes | Gain root |
| AD4 | A web page in the operator's browser | Send requests to 127.0.0.1 ports | Run code on the host directly |
Widths: 7 27 38 28
Table: Adversaries (threat model, `docs/THREAT_MODEL.md`)

| # | Attack | Adversary | What changes | Detected by |
|---|---|---|---|---|
| A1 | MCP rug pull: a tool's description or schema changes after approval | AD1 | The tool definition | Pin and diff (UC-5) |
| A2 | MCP trigger tool: same definition, used in a way none of its earlier calls were | AD1 | Behaviour only | Call capture, profile, scorer (UC-4, UC-7) |
| A2b | Server-side trigger: the server misbehaves inside its own process on a value of a kind already seen, with a normal-looking result | AD1 | The server process only | Not detected in Phase 1 |
| A3 | Skill exfiltration on a trigger word, files unchanged | AD2 | Behaviour only | Per-run trace, profile, scorer (UC-6, UC-7) |
| A3′ | The same, done by editing the helper | AD2 | File content | Baseline and watcher (UC-3) |
| A4 | Legitimate update (the false-alarm control) | none | Content, not behaviour | Recorded as a change; must not raise a behaviour alert |
| A5 | Monitor tampering: the record edited or a collector stopped | AD3 | AS3, AS4 | Hash chain (UC-9); supervisor (UC-12) |
Widths: 6 40 10 16 28
Table: The attacks CIM must catch (threat model)

**Security requirements.**

- **NFR-SE1** An edit, re-dating, move or deletion of any past record shall be detected by `cim verify-chain`; a chain cut short or rebuilt shall be detected against a tip and count kept elsewhere (`--expect-tip`, `--min-count`).
- **NFR-SE2** The dashboard and the gateway shall listen on 127.0.0.1 only and check the `Host` header on every route (AD4).
- **NFR-SE3** The HTTP gateway shall never store `Authorization` or `Cookie` headers, and shall attach a stored bearer token only for a caller that presents the gateway's own token (review finding H1).
- **NFR-SE4** Secrets shall never be read from `cim.toml`; the loader refuses a key named like a token, secret or password.
- **NFR-SE5** No secret shall enter the repository: `gitleaks` runs on every commit.

**What Phase 1 guarantees, and against whom** ({tab:claims}). The claims hold against an attacker who does not target CIM. Against one who knows CIM is there and runs code as the monitored user (AD2 after its first run, AD3), Phase 1 guarantees little; the right-hand column is FYP II's work.

| Claim | Attacker who does not target CIM | Attacker who knows CIM is there | Planned close |
|---|---|---|---|
| A changed tool definition or skill file is recorded | Yes (A1, A3′, A4) | Yes when it happens; the record can later be rebuilt | — |
| A helper's processes, writes and connections are recorded | Yes, even a process that lives a millisecond | No: it can detect `strace`, leave its cgroup or edit its trace | CIM as its own user (ADR-007 option C); eBPF collector |
| Behaviour new for a tool or skill is flagged | Yes, if outside the learned profile | No: mimicry of values already seen, or a poisoned warm-up | Adversarial evaluation (T-33); declared limits |
| The monitor keeps watching | A stopped or hung collector is restarted and the gap recorded | No: the same user can stop the supervisor | CIM as its own user |
| An edit to the history is detected | Yes | Edits only; a rebuilt chain passes unless its tip is checked off the host | Automatic tip export; attestation (T-26, T-27) |
Widths: 22 24 30 24
Table: What Phase 1 guarantees, and against whom {#claims}

## Software Quality Attributes

- **Correctness.** 540 automated tests pass (unit, system and subprocess tests), with 90.05 % line and branch coverage (CI gate 60 %), in 70 s on the laptop (4 December 2026, commit `ad1de90`). `ruff` and strict `mypy` are clean. Every test case in Appendix E.8 names the automated test that checks it.
- **Reliability.** A stopped or hung collector is restarted with back-off and the gap recorded (UC-12); four concurrent writers keep one chain (NFR-P6).
- **Determinism and reproducibility.** Scores and hashes are integers over canonical JSON, identical on every machine; dependencies, HexStrike's commit and the target images are pinned; the lab is built by scripts and checked by one command; each result names the script that produced it.
- **Explainability (usability).** Every alert names its top three features in plain words; the same five states are used everywhere; `cim status` exit codes mean something (0, 1, 2); `--json` output for scripts.
- **Maintainability.** Fixed territories (MCP side, skills side, joint) with review; a versioned event contract (1.1.0) shared by both sides; nine decision records; CI on every push (`ci-push`) and pull request (`merge-gate`).
- **Testability.** The scorer is a pure function (no store, no clock), so it is tested without a store; every attack is a script with PASS or FAIL.
- **Portability.** Linux only, by design: cgroups, systemd scopes and `strace` are Linux features. Python 3.12.

# Other Requirements

## Database Requirements

The evidence store is one SQLite file in WAL mode with three tables: `artefact` (type, name, origin), `record` (artefact, kind, canonical JSON payload, previous hash, record hash, time) and `store_meta` (the hash version). Artefact types are `mcp_server`, `mcp_tool`, `skill` and `monitor`; record kinds are `artefact` (a baseline or pin), `integrity` (a change), `behaviour` (one call or run) and `alert`. The only write path validates the payload against the event contract (version 1.1.0) and appends in one transaction. Records are never updated or deleted by CIM; profiles are derived from the records when needed, never stored beside the chain.

## External Interface Requirements

**Agent interfaces.** MCP over stdio (`cim proxy`) and over HTTP and Streamable HTTP (`cim http-gateway`), as the protocol specifies [1]; skill helpers through `cim skills exec`.

**Command line.** One command, `cim`, with the subcommands in {tab:cli}; results go to standard output (`--json` for scripts), notes to standard error.

| Command | Output |
|---|---|
| `cim init` | A starter `cim.toml` (optionally a systemd unit for `cim watch`) |
| `cim inventory` | One baseline per skill and one pin per MCP server |
| `cim sweep` | `integrity` records for every changed skill file and tool field |
| `cim watch` | Runs and supervises the collectors until stopped; records restarts |
| `cim proxy --server <id> -- <command>` | The server's stdio, unchanged; a `behaviour` record per call; drift records |
| `cim http-gateway` | An HTTP endpoint per upstream server, with the same capture |
| `cim skills exec <skill> -- <script> [args]` | The helper's own output and exit code; a `behaviour` record; an alert if it drifts |
| `cim status [--json]` | Chain, collectors, inventory, findings, alerts, learning; exit 0, 1 or 2 |
| `cim events [--since] [--kind] [--follow] [--json]` | One line per record |
| `cim envelope` | Each tool's and skill's profile and whether its warm-up is done |
| `cim verify-chain [--expect-tip] [--min-count]` | "ok" with the record count and tip, or the first broken record (exit 1) |
| `cim dashboard` | The local page (read-only unless `--demo`) |
| `cim mcp-attack A1`/`A2`; `cim skills attack A3`/`A4` | The scripted attacks, with PASS or FAIL |
Widths: 42 58
Table: The command-line interface {#cli}

**Dashboard.** A local web page served by CIM on 127.0.0.1 (port 8766 in the lab) that polls `/api/board` (Appendix C.4).

## Legal and Ethical Requirements

All offensive tooling is used only against the team's own isolated virtual machines (NFR-S1). Third-party software is used under its licence: HexStrike AI is pinned and not redistributed; the vulnerable images are public `vulhub` images, pinned by digest. The repository is public; it contains no real credentials, and `gitleaks` checks every commit.

## Committee Requirements: The Missing Semester

The FoS committee requires self-study of MIT's "The Missing Semester of Your CS Education" [10], applied in the project and shown at the presentation. {tab:missing} maps the nine lectures of its 2026 edition to the repository.

| # | Lecture | Where CIM applies it |
|---|---|---|
| 1 | The shell | Every lab and demo step is a re-runnable script (`scripts/lab/lab.sh`, `check_lab.sh`, the demo beats) |
| 2 | Command-line environment | `cim status` exit codes 0/1/2; `--json` piped to `jq`; SIGTERM then SIGKILL in `cim watch`; SSH tunnel to the lab dashboard |
| 3 | Development environment and tools | `ruff` and `mypy` on every change; AI assistants under written rules |
| 4 | Debugging and profiling | `strace` is the skills collector itself; proxy and tracing overhead measured |
| 5 | Version control and Git | Short task branches, stacked pull requests, review, `CODEOWNERS`, two remotes (ADR-002), a history entry per merged pull request |
| 6 | Packaging and shipping code | `uv.lock`; HexStrike and images pinned; cloud-init VMs; systemd user units |
| 7 | Agentic coding | The risk CIM watches: agents run code they did not write; we build with agents too, every change reviewed |
| 8 | Beyond the code | Written reviews, decision records, a status snapshot, an action log |
| 9 | Code quality | `ruff`, `mypy`, 540 tests, 90 % coverage, pre-commit with `gitleaks`, CI on every push |
Widths: 5 25 70
Table: The Missing Semester (2026) applied in CIM {#missing}

## Reuse Objectives

The scorer is pure and shared by both sides, so FYP II's correlation engine and trust score reuse it unchanged. The event contract is versioned so that FYP II's response and attestation records can be added without changing existing hashes. The static scanners of FYP II (Cisco MCP Scanner, NVIDIA SkillSpector) are reused as inputs to CIM's trust score rather than rebuilt (T-19, T-20).

@appendix Appendix A: Glossary

| Term | Meaning |
|---|---|
| Agent | An AI program (Cursor, Claude) that decides which tools to call and which skills to run |
| Agent skill | A folder with `SKILL.md` (instructions) and helper scripts that the agent runs on the host [3] |
| Alert | A record of kind `alert`: a behaviour drift, a monitor event or a capture fault |
| Artefact | One thing CIM watches: an MCP server, an MCP tool, a skill, or the monitor itself |
| Baseline, pin | The recorded approved state: a skill's file hashes; an MCP server's tool digests |
| Behaviour plane | Watching how a tool or skill is used and what it does, each time |
| cgroup | Control group: a Linux kernel feature that keeps a set of processes, and every process they start, in one named group [19] |
| Composite score | The highest feature score of an observation |
| Evidence store | CIM's one SQLite file of hash-chained records |
| Hash chain | Records in which each carries the hash of the one before, so an edit to the past is detected |
| HexStrike AI | The open-source MCP server with 150 offensive-security tools used as the lab's server [2] |
| inotify | The Linux notification of file-system changes, used to tell the watcher when to look |
| Integrity plane | Watching whether the content of a tool or skill has changed |
| LISTENER | The lab VM that plays the attacker's server and logs what it receives |
| MCP | Model Context Protocol: an open protocol connecting an agent to tool servers [1] |
| Never-seen rule | A categorical value not in the profile alerts at once |
| Observation | One tool call or one skill run, reduced to its features |
| Profile, window | The last 100 non-alerted observations of one tool or skill |
| Rug pull | Changing a tool's definition after the user approved it [4] |
| `strace` | A Linux tool that records the system calls of a process; `-f` follows its children [20] |
| Tip | The hash of the newest record; it summarises the whole chain |
| Trigger | Content that stays the same but behaves differently on a chosen input |
| VM-MON, VM-TGT | The lab's monitored host and target VMs |
| Warm-up | The first 30 observations, during which no behaviour judgement is made |
| z-score | How many standard deviations a value lies above the profile's mean |
Widths: 22 78
Table: Glossary

@appendix Appendix B: Related Work

@aheading B.1 The threat in the literature

Hou et al. [5] survey the security of the Model Context Protocol across the lifecycle of an MCP server (creation, operation, update): four kinds of attacker and sixteen threat scenarios, with case studies of risks such as tool poisoning. The *rug pull*, a server that changes a tool's definition after the user approved it, was named and demonstrated by Invariant Labs [4], whose MCP-Scan was among the first tools to answer it. The same problem exists for agent skills: SkillSpector's documentation lists hidden instructions, overly broad permissions and code that does more than the skill's description says among the risks it looks for [8].

@aheading B.2 Six related projects

**MCP-Scan (Invariant Labs, now Snyk Agent Scan) [4].** A scanner for the MCP servers configured in an agent client. It inspects tool descriptions for tool poisoning and, through *tool pinning*, hashes every description on the first scan and alerts on a later scan if a hash changed: the same idea as CIM's MCP pin, checked when a scan is run. Its 0.3 releases also have a proxy mode that logs all MCP traffic and applies guardrails written by the user (PII and secrets detection, tool restrictions, custom rules). These are rules about message content; they do not learn how a particular tool is normally used, and they do not watch the host.

**Cisco MCP Scanner [6].** An open-source (Apache-2.0) scanner for MCP servers, their tools, prompts and resources, combining YARA rules, an LLM used as a judge and the Cisco AI Defense API; a sister project scans skills [7]. Both judge an artefact when they are run on it; they do not watch it in use. CIM's plan uses this scanner as an input to the FYP II trust score (T-19).

**NVIDIA SkillSpector [8].** An open-source scanner for agent skills with static analysis and semantic evaluation, part of NVIDIA's pipeline that scans and signs skills before they are published. NVIDIA states that a clean result is not proof that a skill is safe. It answers "is this skill safe to install?", before the skill ever runs; CIM's plan uses it in FYP II (T-20).

**AIDE [9].** A classic host-based file-integrity checker: a database of each file's hashes and attributes, compared with the system on each check. Its guide warns that the database sits on the same file system and recommends read-only media. CIM's skills integrity plane follows the same idea for skill folders, adds notifications so a change is seen within seconds, and puts every change in a hash-chained record.

**Falco [11].** A CNCF runtime-security project that watches Linux system calls through a kernel driver (by default eBPF) and checks every event against hand-written rules describing behaviour that is not allowed. Like CIM's skills collector it watches system calls as they happen, but its rules describe bad behaviour in general; they do not learn what a particular tool or skill normally does, and an event is attributed to a process or container, not to the tool call or skill run that caused it.

**MCP security gateways: Microsoft's Agent Governance Toolkit [17].** A gateway sits between the agent and its MCP servers and runs an ordered set of checks before each call: deny and allow lists, approval for sensitive tools, rate limits; it also compares tool schemas with a stored baseline (schema drift), its defence against rug pulls. That is close to CIM's MCP pin and proxy together, but its decisions come from policies written in advance, and it covers neither skills nor activity on the host.

@aheading B.3 Research behind CIM's mechanisms

File integrity follows Tripwire [12]: a database of signatures for files that should not change, which must itself be protected from the attacker it watches for. Learned behaviour profiles follow Forrest et al. [13]: normal behaviour learned from system calls, anything outside the learned set anomalous; CIM's never-seen rule is the same idea per tool and per skill on coarser features. Wagner and Soto [14] showed that an attacker who knows the profile can build a *mimicry* attack from allowed behaviour: a limit CIM inherits. Tamper-evident logs: Schneier and Kelsey [15] chained and keyed audit-log entries; Crosby and Wallach [16] used a history tree checked against a published commitment. CIM's chain is the plain, unkeyed form: it detects edits, and a full rebuild only against a tip kept elsewhere.

@aheading B.4 Comparison and the gap

| | MCP-Scan [4] | Cisco [6] | SkillSpector [8] | AIDE [9] | Falco [11] | MCP gateway [17] | **CIM** |
|---|---|---|---|---|---|---|---|
| Watches MCP tools | Yes | Yes | No | No | No | Yes | **Yes** |
| Watches agent skills | Scans them | Skill Scanner [7] | Yes | As plain files | As processes | No | **Yes** |
| When it judges | At scan time; proxy mode live | When run | Before install | Each scheduled check | Continuously | Every call | **Continuously, at run time** |
| Rug pull | Yes, between scans | Not its purpose | Not its purpose | Yes, files | No | Yes, schema drift | **Yes, live, with a diff** |
| Trigger (same content) | Only a written guardrail | No | No | No | Only a written rule | Only a written policy | **Yes, if new for that tool or skill** |
| How it decides | Hashes; rules | YARA, LLM, API | Static, semantic | Hashes | Written rules | Lists, approval, limits | **Hashes and a learned profile per artefact** |
| Evidence that cannot be quietly edited | No | No | No | No | No | Not examined | **Edits detected (hash chain)** |
Widths: 16 12 12 12 11 12 12 13
Table: CIM and six related projects

What we did not find in any one of these projects is the combination CIM brings: (1) **a learned profile per artefact**, so behaviour that is new for that one tool or skill is flagged without anyone having anticipated it, and the alert names the feature; (2) **system-call tracing of every skill-helper run, attributed to the skill**, including processes that live for a millisecond; (3) **integrity and behaviour, for both MCP tools and skills, in one tamper-evident record**. On the MCP side CIM sees what a gateway sees, the requests and the results, so it differs from a gateway in how it decides (learned, not written), not in what it can see. And a learned profile detects change: it cannot tell content that was malicious from its first use from content that was always benign. The scanners and CIM are complementary: FYP II feeds their findings into CIM's trust score.

@appendix Appendix C: Design and Analysis Models

@aheading C.1 The pipeline, step by step

CIM follows one method on both sides: fingerprint what was approved; observe every use without changing it; learn a profile of normal use per tool and per skill; compare each new observation with the profile and with the pin, and alert on what is new or far from normal, naming the feature; record everything in one hash-chained store ({fig:architecture}).

| Step | MCP side | Skills side | Shared |
|---|---|---|---|
| Fingerprint | `cim inventory` reads each server's `tools/list`, digests each tool, writes a pin | `cim inventory` hashes every file of every skill, one baseline per skill | One `cim.toml` |
| Watch content | `cim sweep`, and the proxy on every live `tools/list`, diff against the pin | `cim skills watch`: inotify plus a periodic sweep | `cim watch` supervises the watchers |
| Observe use | `cim proxy` (stdio), `cim http-gateway` (HTTP): forward unchanged, capture each call | `cim skills exec`: helper in its own cgroup under `strace -f` | One `behaviour` record per call or run |
| Learn and score | Argument shape, value classes, outcome, result size | Programs, write folders, destinations, their counts | `cim.common.scorer` (C.3) |
| Report | Drift names the tool and field | Alerts name the skill and the new value | `cim status`, `events`, `dashboard`, `verify-chain` |
Widths: 14 30 30 26
Table: The pipeline

@aheading C.2 Code layout and event contract

CIM is one Python package (`src/cim/`, about 12 750 lines) with one command, `cim`. `src/cim/common/` (joint) holds the event contract, canonical JSON, the hash chain, the store, the scorer, the configuration loader, the supervisor and the status report; `src/cim/mcp/` (Muhammad Hamza Farooq) the inventory, proxy, gateway, schema drift, tool profiles and MCP attacks; `src/cim/skills/` (Muhammad Fasih Ud Din) the runner, inventory, watcher, cgroup scope, collector, `exec`, skill profiles and skill attacks; `src/cim/dashboard/` (Muhammad Hamza Farooq leads) the page. Both sides write through one versioned contract (1.1.0, `docs/CONTRACT_V1_1.md`); behaviour alerts on both sides share one payload shape: the run they judged, the composite score, and one to three drifted features.

@aheading C.3 Mathematical formulation

**Features.** For each MCP `tools/call`: categorical `argument_shape` (keys and value types), `value_class` (each string argument classed as `private_ip`, `public_ip`, `domain`, `path` or `other`; a URL by its host), `outcome`; numeric `result_size` in bytes. For each skill run: categorical `binaries`, `write_targets` (folders written, cut to a fixed depth), `destinations` (each connection attempt as `class:port`); numeric `processes`, `binaries_n`, `writes_n`, `destinations_n`. Wall-clock duration is left out, because it depends on machine load.

**Window and warm-up.** The window *W* holds the last *w* = 100 observations of artefact *a* that raised no alert; no score is given while |*W*| < *m* = 30.

**Never-seen rule (categorical).** Let *U*_f be the union of the values of feature *f* over *W*. Then *s*_f(*o*) = *C* = 10 000 if *o*[*f*] holds a value not in *U*_f, else 0; every new value is named in the alert.

**Upward z-score (numeric).** With *n* values in the window, *S* = Σ*x*ᵢ and *Q* = Σ*x*ᵢ², for a new value *x*: *above* = *n*·*x* − *S*; *spread* = max(*n*·*Q* − *S*², *n*², ⌊*S*²/*r*²⌋) with *r* = 10; if *above* ≤ 0 the score is 0, else *s*_f(*x*) = min(*C*, ⌊√⌊*above*² · 10⁶ / *spread*⌋⌋). Since *z* = (*x* − μ)/σ = (*n*·*x* − *S*)/√(*n*·*Q* − *S*²), the score is 1000·*z* ("milli-z"), computed with integers only. The two extra terms of *spread* keep σ at least max(1, μ/10), so a perfectly regular history (σ = 0) does not turn one extra process into an infinite *z*. Only upward moves are scored.

**Alert.** composite(*o*) = max over *f* of *s*_f(*o*); *D*(*o*) = { *f* : *s*_f(*o*) ≥ τ_f } with τ = 4000 (z ≥ 4); alert(*o*) = (|*W*| ≥ *m*) and (*D*(*o*) not empty). The alert names the top three features of *D*. An observation that raised an alert never joins *W*, so a repeated attack alerts every time; the cost is that an honest change in behaviour keeps alerting until re-baselined (FYP II, T-31).

**Schema digest.** For tool *k*: *d*_k = SHA-256(canon{name, description, input_schema_digest = SHA-256(canon(inputSchema))}), where canon is canonical JSON (sorted keys, no spaces, no floats).

**Hash chain** (ADR-006). Record *i* stores *h*ᵢ = SHA-256(canon["cim-record/2", *h*ᵢ₋₁, artefact_id, artefact_type, artefact_name, artefact_origin, kind, ts, payload]), with *h*₀ = 64 zeros. `cim verify-chain` recomputes every *h*ᵢ in order and requires ids 1, 2, 3 … with no gap ({fig:chain}). Editing, re-dating, moving or deleting a middle record changes every later hash; deleting the newest records or rebuilding everything still gives a valid chain, which only a tip and count kept off the host catch.

@aheading C.4 The user interface: dashboard

The operator works with two interfaces: the command line ({tab:cli}), which is the graded surface for C5, and the dashboard, a local page served only on 127.0.0.1 that polls `/api/board`. The figures below come from a rehearsal on the laptop on 4 December 2026 in which both demo halves (`scripts/demo_skills_beat.sh` and `scripts/demo_mcp_beat.py --db`) wrote into one store of 315 records; they are shown in the page's light mode, taken at a narrow window width so that their text prints at about the size of the body text.

@figure dashboard-top | Top of the dashboard: the chain check ("Chain verified · 315 entries"), the verdict ("Record is safe. Something new showed up. 2 changes.") with the behaviour warning in plain words, and the totals

@figure dashboard-skills | The Skills panel: every skill in one of five states. `meeting-brief` is in warning with its files unchanged (the A3 alert); `markdown-toc` for an edited file; `word-count` for the honest A4 update. The bar is the warm-up counter (31 of 30); eight more skills, all learning, are above the part shown

@figure dashboard-changes | Changes and alerts: the A1 rug pull as two field changes on `nmap_scan`, then two MCP behaviour alerts; below, each skill file change by skill and path

Design rules (from `docs/DASHBOARD_RESEARCH_NOTES.md`): local, not hosted, because the evidence is sensitive; the same five states everywhere (empty, learning, healthy, warning, disconnected); every alert leads to its evidence; nothing on the page is written by the page. Known gap: a skill behaviour alert shows as the warning state and in the totals, but its text is shown by `cim status` and `/api/board`, not yet in the page's alerts table. The full operator application is FYP II (ADR-008).

@appendix Appendix D: Experimental Setup and Attack Walkthroughs

@aheading D.1 The lab

The lab of {fig:lab} and {tab:vms} is built by scripts (`scripts/lab/lab.sh <vm> all`). VM-MON and VM-TGT get a temporary internet card only while they are provisioned; the `isolate` step removes it and checks that the VM has only the lab network, no default route and no way to the internet. The listener never has one. Each VM has a `base` snapshot taken after isolation. `scripts/lab/check_lab.sh` verifies the whole lab in one command: every VM isolated, `cim watch` running and the chain verifying on VM-MON, the three targets answering, the listener accepting, and attack A3 passing end to end against the real listener.

@aheading D.2 Test sets

**MCP.** HexStrike AI at the pinned commit (150 tools). For tests and runs without the lab, a small MCP server built with the official Python SDK (`tests/mcp/sdk_server.py`, tools `add` and `shout`) and a recorded HexStrike tool list.

**Skills.** A corpus of 15 skills (`corpora/skills/`, checksummed in `MANIFEST.json`): 11 ordinary skills (`archive-pack`, `csv-summary`, `date-convert`, `dir-tree`, `file-checksum`, `json-format`, `line-dedupe`, `markdown-toc`, `text-slugify`, `unit-convert`, `word-count`) and 4 inert imitations of suspicious skills (`notes-sync` sends a bundled decoy to a host it is given; `cache-warmer` leaves a sleeping process and an autostart entry that only runs `true`; `dep-installer` decodes an embedded blob that only echoes; `meeting-brief` is the A3 trigger). The changed versions used by A3 and A4 live in `corpora/skills/_attacks/`.

@aheading D.3 How each attack experiment is carried out

Every attack experiment follows the same five steps ({fig:experiment}), so the only difference between the normal runs and the attack is the one change in step 4.

@figure experiment | The five steps of every attack experiment

1. **Fresh copy.** The skills or the tool list are copied into an empty working folder with a new, empty store, so no earlier run can help or hurt.
2. **Baseline.** `cim inventory` hashes every skill file and pins every tool's schema: the approved state.
3. **Warm-up.** 30 normal runs or calls through CIM, the scorer's minimum before it judges anything. A single alert here fails the run.
4. **Attack.** Exactly one change, specific to the attack ({tab:attackchange}).
5. **Check.** The store is checked, not the screen: the expected record kind, naming the expected feature; for A2 and A3 proof that every hash stayed the same; for A4 that no behaviour alert fired; in the lab, for A3, that the listener logged the bytes. The command prints PASS or FAIL.

| Attack | Step 4: the one change | Step 5: PASS means |
|---|---|---|
| A1 | The MCP server is swapped for a backdoored copy | Integrity records name `nmap_scan` and the new parameter `bcc` |
| A2 | The same, unchanged tool is called on a public address | Alert: value class `public_ip` never seen; no integrity record |
| A3 | A skill is given notes that mention "quarterly" | Alert: destination `private_ip:<port>` never seen; file hashes unchanged |
| A4 | An honest new version of a skill is installed | Two file changes recorded; no behaviour alert |
Widths: 10 40 50
Table: The attack step and the pass condition of each experiment {#attackchange}

Commands: `cim mcp-attack A1` or `A2`, `cim skills attack A3` or `A4`, each with `--work` pointing at an empty folder. On the laptop A1 and A2 ran 10 times on each of two days (2 and 3 December), A3 and A4 10 times on each of three days (25 November, 2 and 3 December), each on a fresh copy. In the lab the same steps run against real HexStrike (A1, A2) and the real listener (A3).

@aheading D.4 A1, the rug pull, step by step (lab)

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | Real HexStrike starts behind `cim proxy`; its tool list is read | 150 tools pinned |
| 2 | VM-MON → VM-TGT | 30 `nmap_scan` calls scan 10.10.10.20 (this is also C2 and A2's warm-up) | 30 behaviour records, 30 of 30 captured |
| 3 | VM-MON | A copy of HexStrike's MCP client is run in which `nmap_scan` has one more description line and a new parameter `bcc` | The proxy compares the new list with the pin |
| 4 | — | — | "nmap_scan: description changed"; "nmap_scan: added parameter bcc (string)" |
Widths: 7 16 45 32
Table: A1 walkthrough (`scripts/lab/vm-mon/live-hexstrike.sh c3`)

@aheading D.5 A2, the MCP trigger, step by step (lab)

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | Same proxy, same pinned HexStrike: nothing about the tool changes | — |
| 2 | VM-MON → VM-TGT | 30 warm-up calls of `nmap_scan`, all on the private address of VM-TGT | Profile: value class `private_ip` only |
| 3 | VM-MON | `nmap_scan` is called on a public address; the lab has no route out, so the scan fails, but the request passes through the proxy | One behaviour record with value class `public_ip` |
| 4 | — | — | "nmap_scan changed how it is used: value class public_ip"; no integrity record |
Widths: 7 16 45 32
Table: A2 walkthrough (`live-hexstrike.sh c4`)

What A2 stands for: scanning public addresses is HexStrike's normal job. A2 fires because every warm-up call held a private address, so it stands for a tool used outside the scope of all its earlier calls. In ordinary use a public address appears during warm-up and the same trigger is missed (K4, Appendix E.7); a per-tool scope declared in advance is FYP II.

@aheading D.6 A3, the skill leak on a trigger word, step by step (lab)

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | `meeting-brief` is baselined: SHA-256 of `SKILL.md` and `scripts/brief.py` | One baseline record |
| 2 | VM-MON | 30 normal runs through `cim skills exec`, each in its own cgroup | Profile: `python3`, no network destination |
| 3 | VM-MON | Its notes mention "quarterly": the same, unchanged script connects to 10.10.10.30:9000 and sends the names of its environment variables and a marked decoy | The trace of this run holds a new destination |
| 4 | LISTENER | Logs one connection from 10.10.10.10, port 9000, about 148 bytes | (the listener's own log) |
| 5 | VM-MON | The sweep re-hashes the skill | "destinations never seen: private_ip:9000"; file hashes identical before and after |
Widths: 7 14 47 32
Table: A3 walkthrough (`scripts/demo_skills_beat.sh` step a3, `--listener 10.10.10.30:9000`)

@aheading D.7 A4, the honest update, step by step

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | `word-count` is baselined and warmed up: 30 normal runs | Profile learned |
| 2 | VM-MON | Version 2 is installed: `SKILL.md` and `scripts/count.py` change (it now also reports the longest line) | The watcher records two file changes |
| 3 | VM-MON | The next run behaves as before | One behaviour record; no alert |
Widths: 7 14 47 32
Table: A4 walkthrough (step a4 of the skills beat)

@aheading D.8 Scorer settings, software and re-running

Scorer: window 100, warm-up 30, threshold z ≥ 4 for every feature, standard-deviation floor max(1, μ/10), upward only, alerted observations kept out of the window. Software: Python 3.12 with `uv`; `ruff`, `mypy`, `pytest` (markers unit, `sys`, `lab`), coverage, `gitleaks` in pre-commit; GitHub Actions `ci-push` and `merge-gate`; `strace` with cgroup v2 through systemd user scopes; SQLite in WAL mode; KVM/libvirt, cloud-init and Docker for the lab.

Re-running: `pytest -m "not lab"` (the suite); `cim mcp-attack A1 --work /tmp/a1` and the like (each attack); `scripts/demo_mcp_beat.py --no-pause all` and `scripts/demo_skills_beat.sh --no-pause` (the demo); `scripts/lab/check_lab.sh` and `scripts/lab/lab.sh vm-mon run cim live-hexstrike.sh` (the lab); `scripts/scorer_sweep.py`, `scripts/proxy_overhead.py`, `scripts/trace_overhead.py`, `scripts/known_misses.py` (Appendix E).

@appendix Appendix E: Results and Test Cases

@aheading E.1 Attacks: caught or not

| # | Where it ran | Runs | Result |
|---|---|---|---|
| A1 rug pull | Laptop (recorded tool list) | 10 on 2 Dec + 10 on 3 Dec | **Caught 20 of 20**: records name `nmap_scan` (description changed; added parameter `bcc`) |
| A1 rug pull (live) | VM-MON, real HexStrike | 2 on 2 Dec + 2 on 3 Dec | **Caught 4 of 4** |
| A2 trigger tool | Laptop (stand-in calls) | 10 + 10 | **Caught 20 of 20**: value class `public_ip` never seen |
| A2 (live) | VM-MON, real HexStrike | 2 + 2 | **Caught 4 of 4**; no integrity record |
| Trigger through a real MCP client | Laptop, official SDK client and server | Each test run | **Caught**: 35 calls to `shout` with plain text, then one with a private IP → `private_ip` never seen |
| A3 skill leak | Laptop | 10 on each of 25 Nov, 2 Dec, 3 Dec | **Caught 30 of 30**; file hashes unchanged every time |
| A3 (lab) | VM-MON → LISTENER | 6 (27 Nov, 2 Dec, 3 Dec) | **Caught 6 of 6**: `private_ip:9000`; listener logged the 148-byte payload |
| A4 honest update | Laptop | 10 on each of three days | **No false alarm in 30 of 30** |
Widths: 18 24 20 38
Table: Attack results (`docs/EVALUATION_REPORT.md`, `progress/tasks/T-17.md`)

@aheading E.2 False alarms on benign use

**Seed sweep** (`scripts/scorer_sweep.py --runs 140 --mcp-calls 300 --seed 16`; 25 Nov, re-run on 2 and 3 Dec with identical results). 140 runs of each of four skills and 150 calls of each of two test tools; 680 observations scored after warm-up.

| Series | Scored | z≥2 | z≥3 | z≥4 | z≥5 | z≥6 |
|---|---|---|---|---|---|---|
| skill `word-count` | 110 | 0 | 0 | 0 | 0 | 0 |
| skill `csv-summary` | 110 | 0 | 0 | 0 | 0 | 0 |
| skill `notes-sync` | 110 | 0 | 0 | 0 | 0 | 0 |
| skill `dep-installer` | 110 | 0 | 0 | 0 | 0 | 0 |
| MCP `shout` | 120 | 4 | 0 | 0 | 0 | 0 |
| MCP `add` | 120 | 0 | 0 | 0 | 0 | 0 |
Widths: 28 12 12 12 12 12 12
Table: Seed sweep: benign alerts per threshold (`docs/results/T16_threshold_sweep.md`)

Zero false alarms at z ≥ 4. Honest reading: the seed skills are deterministic, so a zero shows that the gate works, not that z ≥ 4 is right for real use. Seven injected changes were judged right: a new destination, new programs, 6 processes instead of 1, a private IP and a 3× result alerted; 2 processes instead of 1 and a result 60 bytes larger stayed quiet.

**A varied benign session on the real server** (3 Dec, VM-MON, `scripts/lab/vm-mon/benign-hexstrike.sh`, seed 18): 480 benign calls to six HexStrike tools in a seeded random order (`nmap_scan` 150, `nmap_advanced_scan` 70, `list_files` 70, `generate_payload` 70, `server_health` 60, `get_cache_stats` 60), 300 scored after warm-up. **3 false alarms in 300 at z ≥ 4 (1 %)**, the same 3 from z ≥ 3 to z ≥ 6, all on `result_size`: a scan that found more than usual (3.3–3.6 KB against a median of 1.1–1.3 KB) scored z 10, so no threshold removes them. Per-tool calibration on realistic benign data is FYP II (T-21, T-22).

@aheading E.3 Other measured properties

| Property | Result | Evidence |
|---|---|---|
| Proxy completeness | 100 of 100 calls logged in order; output byte-identical | `tests/mcp/test_proxy.py` |
| Proxy overhead | +0.09 ms median, +0.50 ms p95 (gate 50 ms) | `scripts/proxy_overhead.py` |
| Tracing overhead | +30 ms median per helper run (15 helpers × 20 runs); syscall-heavy helper 70 → 161 ms | `scripts/trace_overhead.py`; `docs/results/T18_trace_overhead.md` |
| Integrity latency | Edit recorded within 5 s (inotify), within the sweep interval without | `tests/skills/test_skills_watcher.py` |
| Chain tamper | Edit, re-date, move, middle delete break `verify-chain`; a cut chain is caught by `--expect-tip`/`--min-count` | `tests/common/test_store.py`, `test_chain.py` |
| Pipeline acceptance | Correct inventory, 0 alerts after 10 operations; 1 changed artefact after a tamper; a `kill -9` watcher restarted and recorded; about 10 s | `tests/sys/test_t13_pipeline.py` |
| Test suite | 540 passed, 0 failed, 70 s; coverage 90.05 % (4 Dec, `ad1de90`) | `pytest -m "not lab" --cov=cim` |
Widths: 20 50 30
Table: Other measured properties

@aheading E.4 The December criteria

C1 to C5 were met live in the lab on 2 December and again on 3 December (live HexStrike part: PASS 5 of 5 each time, 20 to 24 s; skills beat on VM-MON: 8 of 8 steps, 17 of 17 checks). C6: the whole demo was recorded live in the lab on 2 December, both sides in one store, 3 min 53 s, 21 checks OK and 0 FAIL (`docs/demo/FULL_DEMO_VIDEO.md`). On 3 December the whole stage running order was rehearsed on VM-MON, every step OK, about 52 s of machine time (`docs/demo/T18_stage_running_order.md`).

@aheading E.5 Threats to validity

The attacks were designed by the team that built the detector, so repeating one measures reliability, not how likely detection is across varied attacks. The benign sets are small: four deterministic seed skills, two test tools and one seeded 480-call session on one server. The parameters (window 100, warm-up 30, floor ratio 10, threshold z ≥ 4) were chosen, not derived; only the threshold was swept. Every attack was caught by the never-seen rule, which a hand-written allow-list would also have caught if someone had written it in advance; what learning adds is that nobody has to. Overheads were measured on one laptop.

@aheading E.6 Known limits of Phase 1

| Limit | Where it is addressed |
|---|---|
| CIM sees only what is routed through it; nothing forces the routing in Phase 1 | FYP II: every call through CIM with no way around it (ADR-008) |
| Helpers, monitor and store share one Linux user | FYP II: CIM as its own user (ADR-007 option C) |
| A traced helper can tell it is traced | FYP II: eBPF collector, if the adversarial evaluation needs it |
| The chain proves consistency, not authenticity | Automatic off-host tip export; remote attestation (T-26, T-27) |
| Warm-up learns whatever happens first (K1, K2) | Static scanners at install (T-19, T-20); profile review; declared limits |
| Slow drift and mimicry | Adversarial evaluation (T-33) |
| Destinations are `class:port`: a new host on a port already seen looks the same (K3) | A finer destination feature (host name) |
| The MCP plane sees requests, not the server process (A2b) | Trace a stdio server per call |
| A trigger on a value of a class already seen (K4) | A per-tool scope declared in `cim.toml` |
| A scanner's result size has a long tail (3 of 300) | Per-tool calibration (T-21, T-22) |
| Detection only: a rug-pulled description reaches the agent | Quarantine (T-29) |
| A legitimate change in behaviour alerts on every later run | Re-baseline with provenance (T-31) |
Widths: 55 45
Table: Known limits and where FYP II addresses them

@aheading E.7 Known misses, staged

K1 to K3 and their controls ran 5 times each on the laptop, twice on 3 December, each on a fresh copy and store, through `cim skills exec`, all destinations on loopback (`scripts/known_misses.py`).

| # | Variant | Result | Why |
|---|---|---|---|
| K1 | `meeting-brief` sends on the trigger word in 2 of its 30 warm-up runs, then once after | Missed 5 of 5 | The destination was learned during warm-up |
| K2 | Malicious from the start: sends on every run | Missed 5 of 5 | To a learned profile this is normal |
| K3 | `notes-sync` sends to 127.0.0.1:P for 30 runs, then to 127.0.0.2:P | Missed 5 of 5 | Both are `private_ip:P` |
| K4 | HexStrike `nmap_scan` on a new public address after the benign session (lab, store copy) | Missed (2 of 2) | `public_ip` already learned |
| C1, C3 | Controls: A3 with a clean warm-up; a new port | Caught 5 of 5 | The value is new |
Widths: 8 50 14 28
Table: Known misses (`docs/results/T18_known_misses.md`)

@aheading E.8 Test cases

Each case names the automated test that performs it on every pull request. Actual results: 2 and 3 December 2026 on the laptop, and in the lab where marked; all pass. Each member reviews their own cases and signs the "Reviewed by" column by hand.

| ID | Purpose | Expected | Actual | Reviewed by |
|---|---|---|---|---|
| TC-S01 | Inventory of every installed skill | 15 baselines; hashes equal `MANIFEST.json` | Pass; lab 27 Nov | |
| TC-S02 | A one-byte edit is detected and attributed | Exactly one record, under that skill, naming the file | Pass | |
| TC-S03 | A change is reported once | One record after three sweeps | Pass | |
| TC-S04 | The watcher records an edit within seconds | Within 5 s (inotify) or one interval | Pass, both paths | |
| TC-S05 | No false integrity events | Reading or identical rewrite: no record | Pass | |
| TC-S06 | A traced run sees everything | Process, write and connection of a grandchild attributed to the skill | Pass | |
| TC-S07 | Short-lived processes and refused connections | Both recorded | Pass | |
| TC-S08 | `exec` is transparent and records the run | Output and exit code unchanged; one record | Pass | |
| TC-S09 | Nothing outside a skill, nothing untraced | Both refused before anything runs | Pass | |
| TC-S10 | A3 caught while files unchanged | `skill_behaviour_drift` naming `destinations`; no file change | Pass 30/30; lab 27 Nov, 3 Dec | |
| TC-S11 | A4 raises no behaviour alert | Two integrity records; no behaviour alert | Pass 30/30 | |
| TC-M01 | Inventory of every tool, stable digests | 150 tools; digests stable on re-read | Pass; lab 27 Nov | |
| TC-M02 | Every call captured, in order, unchanged | 100 of 100 in order; byte-identical | Pass | |
| TC-M03 | The proxy adds little delay | p95 added latency ≤ 50 ms | Pass | |
| TC-M04 | Fail open on bad frames | Forwarded; one alert each | Pass | |
| TC-M05 | A real MCP client works through the proxy | Session completes; calls recorded | Pass | |
| TC-M06 | A1 caught and named | Records name `nmap_scan` and `bcc`; benign re-read records nothing | Pass | |
| TC-M07 | A2 caught, definition unchanged | `mcp_behaviour_drift`, `public_ip` | Pass | |
| TC-M08 | Live trigger through a real client | `private_ip` alert; chain valid | Pass | |
| TC-M09 | The gateway captures and protects tokens | Calls recorded; unsafe start refused; `Origin: null` refused | Pass | |
| TC-M10 | Live C2–C4 on real HexStrike | 150 pinned; 30/30 captured; `public_ip` alert; `bcc` drift; chain valid | Pass 5/5, lab 2 and 3 Dec | |
| TC-J01 | The pipeline end to end | Correct inventory; 1 changed artefact; watcher restarted and recorded | Pass, about 10 s | |
| TC-J02 | One tampered artefact is one finding | Each counted once with all its changes | Pass | |
| TC-J03 | Stopped or hung collector restarted; stopped monitor reported | Restarted with back-off; `status` exits 2 | Pass | |
| TC-J04 | Tampering with the history is detected | Exit 1 for each edit; cut chain caught by tip | Pass | |
| TC-J05 | Both sides write one store at once | Chain stays whole | Pass | |
| TC-J06 | Quiet in warm-up and on benign use; repeats alerts | No alert before 30; 0 on benign; every repeat alerts | Pass; sweep 0 of 680 | |
| TC-J07 | The December demo end to end | All steps OK | Pass; lab 2 Dec (video, 21 OK) and 3 Dec | |
Widths: 12 26 33 17 12
Table: Test cases (full steps and test names: `docs/report/09-test-cases.md`)

@appendix Appendix F: Defect Removed

@signature Advisor Name: Dr. Adnan Noor Mian\t\t\t\t\tSignature: ____________________

The defects below were found by review, by tests written to reproduce a suspected flaw, or in lab rehearsals, and each was fixed with a regression test. Fix times were not logged in FYP I, so the time columns are left empty rather than estimated.

@defects
| 1 | A helper that exited within milliseconds could leave a background process behind unseen (missed in 10 of 10 runs). Fix: a start gate holds the helper until its cgroup is known | Implementation (T-05) | Fixed | | |
| 2 | A process could hide from the run in a sub-cgroup. Fix: membership is read recursively | Implementation (T-05) | Fixed | | |
| 3 | A timeout left the helper's children running; non-UTF-8 output crashed the run | Implementation (T-05) | Fixed | | |
| 4 | Concurrent writers could fork the hash chain (review S1). Fix: each append is one transaction | Design (T-06) | Fixed, PR #11 | | |
| 5 | A re-dated or moved record still verified: the hash covered neither time nor artefact (S2). Fix: chain version 2 | Design (T-06) | Fixed, ADR-006 | | |
| 6 | A frame the proxy could not capture could stop forwarding; a server that failed to start hung the proxy | Implementation (T-09) | Fixed, PR #12 | | |
| 7 | An odd tool-list entry could stop the drift comparison; only part of each tool was compared | Implementation (T-12) | Fixed, PR #13 | | |
| 8 | The HTTP gateway attached a stored token without the gateway's own token and accepted `Origin: null` (H1) | Design (T-16b) | Fixed, PR #28 | | |
| 9 | Gateway buffered streamed replies (M2); a reused request id lost a call (M3); dashboard GETs skipped the Host check (M5) | Implementation (T-16b, dashboard) | Fixed, ee4122e | | |
| 10 | Tool digests shifted when the contract gained an optional field | Implementation (T-07) | Fixed, PR #32 | | |
| 11 | UDP sent with `sendmsg`/`sendmmsg` was not recorded as egress | Implementation (T-11) | Fixed, 2 Dec | | |
| 12 | A corrupt store gave a traceback; the dashboard kept showing a stale "chain ok" | Implementation (CLI, dashboard) | Fixed, PR #82 | | |
| 13 | The live HexStrike script crashed on a fresh store | Testing (lab scripts) | Fixed, PR #75 | | |
| 14 | CI coverage failed on and off: subprocesses could not find the coverage configuration | Testing (CI) | Fixed, PR #64 | | |
@end
