# CIM — Continuous Integrity Monitor

**Monitoring the tools and skills of AI agents for silent change and behavioural drift**

FYP I report · Group ID 58 · December 2026

| | |
|---|---|
| Members | Muhammad Hamza Farooq (BSCS23057), MCP side · Muhammad Fasih Ud Din (BSCS23160), skills side |
| Group ID | 58 |
| Supervisor | Dr. Adnan Noor Mian |
| Co-supervisor | Mr. Sheryar |
| Department | Department of Computer Science, Information Technology University, Lahore |
| Degree session | 2023–2027 (FYP 2026–2027) |
| Repository | <https://github.com/ContinuousIntegrityMonitor/Final_Year_Project> |

This file holds the report's front matter. The report is built into the university's report template by `scripts/report/build_thesis.py` (`docs/report/build/CIM_FYP1_Report.docx` and `.pdf`): the template's cover, title page, declaration and certification page, then the sections below, then chapters 1 to 10, the references and appendices A and B. The SRS is a separate document (`docs/report/srs/`).

## Abstract

AI coding and security agents are extended at run time by third-party content of two kinds: **MCP servers**, which advertise tools the agent can call, and **agent skills**, which are folders of instructions and helper scripts the agent can run. Both are approved once and then trusted. Nothing on the host tells the operator when a server quietly changes a tool's description ("rug pull"), or when a tool or a skill keeps its exact content but starts behaving differently on a chosen input ("trigger").

CIM is a monitor that runs beside the agent and watches for both. On the **integrity plane** it fingerprints every tool schema and every skill file and records each change. On the **behaviour plane** it captures every MCP tool call through a transparent proxy, traces every skill-helper run in its own cgroup, learns what normal use looks like, and raises an alert that names the feature that moved when a call or run falls outside it. All evidence goes into one append-only store whose records are linked by a SHA-256 hash chain, so an edit to the history is detected.

FYP I (Phase 1, "the system can see") is complete. The pipeline runs end to end from one `cim` command line, and the six December criteria C1–C6 are met, C1–C5 live in an isolated three-VM lab against the real HexStrike AI server: 30 real scans of a target VM captured through the proxy, a backdoored tool definition caught with a diff, and an unchanged tool caught being used outside the scope of all its earlier calls. Four scripted attacks give the expected result: an MCP rug pull, an MCP trigger tool and a skill that leaks data on a trigger word are each caught, and a legitimate update raises no behaviour alert. The skill attack is caught in 30 of 30 runs on the laptop and also in the lab, to the real listener; the honest update raises no alarm in 30 of 30 runs. Every attack was caught by the rule that flags a value never seen before. On 680 benign observations of four deterministic seed skills and two small test tools, the scorer gives zero false alarms at the chosen threshold (z ≥ 4); this shows that the gate works. On a varied benign session against the real HexStrike server (480 calls to six tools in the lab), it gives 3 false alarms in 300 scored calls (1 %), all three a rare large scan result; calibrating the threshold on realistic benign use is FYP II work. Phase 1 detects and records; it does not block, and it gives no guarantee against an attacker who knows CIM is there. Chapter 10 lists what it misses by design. Phase 2 (FYP II) adds correlation, response, attestation and a full adversarial evaluation.

## Acknowledgement

We thank our supervisor, Dr. Adnan Noor Mian, and our co-supervisor, Mr. Sheryar, for their guidance throughout this project: for agreeing the scope of FYP I with us, and for their comments on the draft of this report and on the presentation, which shaped their final form.

We also thank the Final Year Project Committee and the Department of Computer Science at Information Technology University, Lahore, for the structure and the milestones that kept the work on track, and the authors of the open-source projects that CIM builds on and is compared with in Chapter 2.

## Dedication

To our families, for their patience and support.

## Abbreviations

| Abbreviation | Meaning |
|---|---|
| ADR | Architecture decision record |
| AI | Artificial intelligence |
| AIDE | Advanced Intrusion Detection Environment |
| API | Application programming interface |
| CI | Continuous integration |
| CIM | Continuous Integrity Monitor |
| CLI | Command-line interface |
| CNCF | Cloud Native Computing Foundation |
| CVE | Common Vulnerabilities and Exposures |
| DNS | Domain Name System |
| eBPF | Extended Berkeley Packet Filter |
| FYP | Final Year Project |
| HTTP | Hypertext Transfer Protocol |
| IEEE | Institute of Electrical and Electronics Engineers |
| IMA | Integrity Measurement Architecture |
| IP | Internet Protocol |
| JSON | JavaScript Object Notation |
| JSON-RPC | JSON remote procedure call |
| KVM | Kernel-based Virtual Machine |
| LLM | Large language model |
| MCP | Model Context Protocol |
| NSE | Nmap Scripting Engine |
| PII | Personally identifiable information |
| PR | Pull request |
| SDK | Software development kit |
| SHA-256 | Secure Hash Algorithm, 256-bit |
| SRS | Software Requirements Specification |
| SSH | Secure Shell |
| TLS | Transport Layer Security |
| UDP | User Datagram Protocol |
| URL | Uniform Resource Locator |
| UTF-8 | Unicode Transformation Format, 8-bit |
| VM | Virtual machine |
| vTPM | Virtual Trusted Platform Module |
| WAL | Write-ahead logging (SQLite) |
| YARA | A pattern-matching language for malware rules |
