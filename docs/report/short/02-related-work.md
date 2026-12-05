# 2. Related Work

*Owner: joint (researched by Muhammad Fasih Ud Din, reviewed by Muhammad Hamza Farooq). Sources read on 2 and 3 December 2026.*

## 2.1 The threat in the literature

Hou et al. [5] survey the security of MCP across a server's lifecycle and confirm risks such as tool poisoning through case studies. The rug pull was named and demonstrated by Invariant Labs [4]. Skills carry the same risk: SkillSpector's documentation lists hidden instructions and code that does more than a skill's description says [8].

## 2.2 Six related projects

- *MCP-Scan (Invariant Labs, now Snyk Agent Scan) [4]* scans the MCP servers configured in a client and pins a hash of every tool description, alerting at the next scan if one has changed. Its proxy mode logs live traffic and applies guardrails the user writes (PII and secrets detection, tool restrictions). These are rules about message content: they do not learn how a tool is normally used, and they do not watch the host.
- *Cisco MCP Scanner [6]* and its sister *Skill Scanner [7]* judge a server or a skill with YARA rules, an LLM used as a judge and an API, when they are run on it, not while it is in use.
- *NVIDIA SkillSpector [8]* analyses a skill statically and semantically before it is installed; NVIDIA states that a clean result is not proof that a skill is safe.
- *AIDE [9]* compares files with a database of their hashes at each scheduled check; the database sits on the same host, so an attacker who controls the host can edit it.
- *Falco [11]* watches system calls through an eBPF probe and checks them against hand-written rules; an event is attributed to a process or container, not to the tool call or skill run that caused it.
- *Microsoft's MCP Security Gateway [17]* runs deny and allow lists, approvals and rate limits before each tool call and detects schema drift against a baseline. Its decisions come from policies written in advance, and it covers neither skills nor the host.

CIM's mechanisms also follow known research lines, each with a known weakness. File integrity follows Tripwire [12]. Learned behaviour profiles follow Forrest et al. [13], whose notion of "self" is the set of behaviours seen in training; CIM's never-seen rule is the same idea, per tool and per skill. Wagner and Soto [14] showed that an attacker who knows the profile can mimic allowed behaviour, a limit CIM inherits. Tamper-evident logging follows Schneier and Kelsey [15] and Crosby and Wallach [16], whose keyed and tree-based logs close the gap CIM's plain hash chain leaves open: a chain rebuilt from scratch.

## 2.3 Comparison and the gap

| Project | MCP tools | Agent skills | When it judges | Rug pull | Trigger (same content) | How it decides | Evidence that cannot be quietly edited |
|---|---|---|---|---|---|---|---|
| MCP-Scan [4] | Yes | Scans them | At scan time; proxy mode live | Yes, between scans | Only a written guardrail | Hashes; rules | No |
| Cisco [6] | Yes | Skill Scanner [7] | When run | Not its purpose | No | YARA, LLM, API | No |
| SkillSpector [8] | No | Yes | Before install | Not its purpose | No | Static, semantic | No |
| AIDE [9] | No | As plain files | Each scheduled check | Yes, files | No | Hashes | No |
| Falco [11] | No | As processes | Continuously | No | Only a written rule | Written rules | No |
| MCP gateway [17] | Yes | No | Every call | Yes, schema drift | Only a written policy | Lists, approval, limits | Not examined |
| CIM | Yes | Yes | Continuously | Yes, live, with a diff | Yes, if new for that tool or skill | Hashes and a learned profile | Edits detected (hash chain) |
Widths: 13 9 11 14 12 13 14 14
Table: CIM compared with six related projects

What no single project combines is: (1) a learned profile per tool and per skill, so behaviour that is new for that artefact is flagged without anyone writing a rule for it, and the alert names the feature; (2) system-call tracing of every skill-helper run, attributed to the skill, including processes that live for a millisecond; and (3) integrity and behaviour, for both tools and skills, in one tamper-evident record. On the MCP side CIM sees what a gateway sees, the requests and the results; it differs in how it decides (learned, not written), not in what it can see. The scanners are complementary: FYP II feeds their findings into CIM's trust score.
