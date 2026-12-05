# CIM — Continuous Integrity Monitor (short version)

The front matter of the short FYP I report, built by `scripts/report/build_thesis.py --short` from the chapters in this folder (`docs/report/build/CIM_FYP1_Report_Short.docx` and `.pdf`). The short version has no cover page, declaration, acknowledgement or dedication; the abbreviations are the ones this version uses.

## Abstract

AI agents are extended at run time by MCP servers, whose tools they call, and by agent skills, whose helper scripts they run. Both are approved once and then trusted, and nothing on the host notices when a tool's definition changes after approval, an attack known as a rug pull, or when unchanged content starts behaving differently on a chosen input, known as a trigger. CIM, the Continuous Integrity Monitor, watches for both on the agent's host. It pins every tool definition and hashes every skill file, and records each later change with a readable diff. It captures every MCP call through a transparent proxy, traces every skill run in its own cgroup, and raises an alert naming the feature that moved when a call or run does something that tool or skill never did before. All evidence goes into one store whose records are linked by a SHA-256 hash chain.

## Abbreviations

| Abbreviation | Meaning |
|---|---|
| ADR | Architecture decision record |
| AI | Artificial intelligence |
| AIDE | Advanced Intrusion Detection Environment |
| API | Application programming interface |
| CI | Continuous integration |
| CIM | Continuous Integrity Monitor |
| eBPF | Extended Berkeley Packet Filter |
| FYP | Final Year Project |
| HTTP | Hypertext Transfer Protocol |
| IEEE | Institute of Electrical and Electronics Engineers |
| JSON | JavaScript Object Notation |
| LLM | Large language model |
| MCP | Model Context Protocol |
| PII | Personally identifiable information |
| SHA-256 | Secure Hash Algorithm, 256-bit |
| SSH | Secure Shell |
| YARA | A pattern-matching language for malware rules |
