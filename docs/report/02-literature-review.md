# 2. Literature review: related projects

*Owner: joint (Fasih researched, Hamza reviews). Sources were read on 2 December 2026 (MCP-Scan's proxy mode and the MCP gateway on 3 December); each claim cites its source in the References. Agreed form with the advisor: about five related projects in a comparison table (a sixth, an MCP gateway, was added on review), plus the gap CIM fills; tools and their official documentation count as sources alongside papers.*

## 2.1 The threat, as the literature describes it

Hou et al. [5] survey the security of the Model Context Protocol across the lifecycle of an MCP server (creation, operation, update). They describe four kinds of attacker and sixteen threat scenarios, and confirm risks such as tool poisoning through real-world case studies. The *rug pull*, a server that changes a tool's definition after the user approved it, was named and demonstrated by Invariant Labs [4], whose MCP-Scan was among the first tools to answer it. The same problem exists for agent skills: SkillSpector's documentation lists hidden instructions, overly broad permissions, and code that does more than the skill's description says as the risks it looks for [8].

The projects below fall into two groups: **agent-specific tools**, scanners and a gateway built for MCP servers or skills, and **host monitors** from classic system security, which CIM's two planes descend from.

## 2.2 Six related projects

**1. MCP-Scan (Invariant Labs) [4].** A command-line scanner for the MCP servers configured in an agent client, released in April 2025. It inspects tool descriptions for tool poisoning and, through *tool pinning*, hashes every tool description on the first scan and alerts on a later scan if a hash has changed. This is the same idea as CIM's MCP pin (§5.6). The pin is checked when a scan is run, so a change made and used between two scans, or a tool that was poisoned from its very first `tools/list`, is not caught by the pin alone [4]. MCP-Scan also judges live use. Its 0.3 releases have a **proxy mode** (`mcp-scan proxy`) that inserts a local gateway between the client and each configured server. It monitors and logs all MCP traffic, and applies guardrails to tool calls and results: PII and secrets detection, tool restrictions, and custom rules written by the user, each set to log or to block [4]. These run-time checks are rules about the content of the messages. They do not learn how a particular tool is normally used, and they do not watch the host. The current release, renamed Snyk Agent Scan, also scans installed agent skills. Its README describes scanning and a background mode that re-scans at intervals, and no longer lists the proxy [4].

**2. Cisco MCP Scanner [6].** An open-source (Apache-2.0) scanner from Cisco AI Defense for MCP servers, their tools, prompts and resources. It combines three engines that can run together or alone: YARA signature rules, an LLM used as a judge, and the Cisco AI Defense API. Later versions add analysis of a server's code for behavioural threats [6]. It runs as a CLI, a REST API or an SDK. Cisco publishes a sister project for agent skills, Skill Scanner [7]. Both judge an artefact when they are run on it; they do not watch it in use. The CIM plan already uses this scanner as one input to the FYP II trust score (T-19).

**3. NVIDIA SkillSpector [8].** An open-source (Apache-2.0) scanner for agent skills used by Claude Code, Codex CLI, Gemini CLI and similar agents. It runs a two-stage pipeline, static analysis then semantic evaluation, and is part of NVIDIA's pipeline that scans, evaluates and signs skills before they are published. NVIDIA states that it is defence in depth, not a sandbox, and that a clean result is not proof that a skill is safe [8]. It answers "is this skill safe to install?", before the skill ever runs. The CIM plan uses it as the skills-side scanner in FYP II (T-20).

**4. AIDE, Advanced Intrusion Detection Environment [9].** A classic host-based file-integrity checker. It builds a database of each file's cryptographic hashes (SHA-256, SHA-512 and others) and attributes (permissions, owner, size, times), then compares the system against it on each check (`aide --check`) and updates the baseline on request. Red Hat's guide warns that the database sits on the same file system, so an attacker who controls the host can edit it, and recommends keeping it on read-only media [9]. CIM's skills integrity plane follows the same idea for skill folders, adds file-system notifications so a change is seen within seconds instead of at the next scheduled run, and puts every change in a hash-chained record. That chain makes an edit to past records detectable, though not a full rebuild (§5.7).

**5. Falco [11].** A CNCF runtime-security project that watches Linux system calls through a kernel driver, by default an eBPF probe, and checks every event against rules. A rule describes a behaviour that is not allowed, for example a shell started inside a container. The official rules live in their own repository, and plugins extend Falco to other event sources [11]. Like CIM's skills collector, it watches system calls as they happen. But its rules are written by hand and describe bad behaviour in general. They do not learn what a particular MCP tool or skill normally does, and an event is attributed to a process or container, not to the tool call or skill run that caused it.

**6. MCP security gateways: Microsoft's Agent Governance Toolkit [17].** Gateways sit between the agent and its MCP servers and judge every call at run time. Microsoft's toolkit (open source, MIT, April 2026) specifies an MCP Security Gateway (specification version 1.0, a draft). The gateway runs an ordered set of checks before each tool call is forwarded: a deny list, an allow list, approval for sensitive tools, and rate limits. It also detects schema drift: it compares the tool schemas with a stored baseline and reports additions, removals and modifications, which is its defence against rug pulls [17]. That is close to CIM's MCP pin and proxy together. But its decisions come from policies written in advance. It does not learn what a tool normally does, and it covers neither agent skills nor activity on the host.

## 2.3 The research CIM's planes build on

The six projects above are tools. Each of CIM's three mechanisms also has a research line behind it, and each line names a weakness CIM inherits.

- **File integrity.** Tripwire [12] introduced the model AIDE follows: a database of signatures for the files that should not change, checked later against the disk. Its authors already stressed that the database and the checker must be protected from the attacker they watch for, the same point §5.7 makes about CIM's store.
- **Learned behaviour profiles.** Forrest et al. [13] showed that a process's normal behaviour can be learned from its system calls, and that departures from it reveal intrusions; their profile is a set of short call sequences seen in training, and anything outside the set is anomalous. CIM's never-seen rule (§5.3) is the same idea, applied per tool and per skill to coarser features (programs, write roots, destinations, argument classes).
- **Evading a learned profile.** Wagner and Soto [14] showed that an attacker who knows the profile can build a *mimicry* attack out of behaviour the profile already allows. This is the limit §10.1 lists for CIM: an attack that only uses programs, paths and destinations already seen is invisible to its categorical features.
- **Tamper-evident logs.** Schneier and Kelsey [15] chained audit-log entries by hash and keyed each entry with a key that evolves and is then destroyed, so an attacker who takes the machine cannot rewrite what was logged before. Crosby and Wallach [16] replaced the linear chain with a history tree so that an auditor can check any past entry against a published commitment in logarithmic time. CIM's chain is the plain, unkeyed form: it detects edits, but a full rebuild only against a tip kept elsewhere (§5.7). Both papers show the way to close that gap without waiting for remote attestation.

## 2.4 Comparison

| | MCP-Scan [4] | Cisco MCP Scanner [6] | SkillSpector [8] | AIDE [9] | Falco [11] | MCP gateway (Microsoft) [17] | **CIM** |
|---|---|---|---|---|---|---|---|
| Watches MCP tools | Yes | Yes | No | No | No | Yes | **Yes** |
| Watches agent skills | Scans them (Snyk Agent Scan) | Separate Skill Scanner [7] | Yes | As plain files | As processes | No | **Yes** |
| When it judges | At scan time; in proxy mode (0.3) also on live traffic | When a scan is run | Before install | On each scheduled check | Continuously, at run time | On every call, at run time | **Continuously, at run time** |
| Change after approval (rug pull, edited skill) | Yes, between scans (tool pinning) | Not its purpose | Not its purpose | Yes, for files | No | Yes, schema drift against a baseline | **Yes**, live and recorded with a diff |
| Same content, different behaviour (trigger) | Only if a user-written guardrail matches (proxy mode) | No | No | No | Only if a hand-written rule matches | Only if a policy matches | **Yes, if the behaviour is new** for that tool or skill (§3.6 says what each plane sees) |
| How it decides | Hash comparison; rules and guardrails | YARA, LLM judge, API | Static and semantic analysis | Hash comparison | Hand-written rules | Hash comparison; allow and deny lists, approval, rate limits | Hash comparison and a learned profile per tool and skill (never-seen values, z-score) |
| Evidence an attacker cannot quietly edit | No | No | No | No: keep the database read-only | No | Not examined here | **Edits detected** (hash chain); full rebuild needs an off-host tip |
| Open source | Yes (Apache-2.0); now Snyk Agent Scan, closed to outside contributions [4] | Yes (Apache-2.0) | Yes (Apache-2.0) | Yes | Yes | Yes (MIT) | Yes (public repository) |
Widths: 15 13 12 12 11 12 12 13
Table: CIM compared with six related projects {#compare}

## 2.5 The gap CIM fills

Watching each use is not new in itself. MCP-Scan's proxy mode and MCP gateways judge every tool call at run time, and a gateway also pins tool schemas and reports drift, much as CIM's proxy does. What they apply at run time are rules: guardrails or policies written in advance, which catch a trigger only if someone anticipated it. The scanners judge a tool or skill before or between uses, and none of the agent-specific tools watches what a skill's helper does on the host.

The host monitors look at what happens on the machine, but they do not know about agents. AIDE sees a skill as files on a schedule. Falco sees system calls and judges them by general rules. Neither knows which MCP tool call or skill run an event belongs to, and neither learns what normal looks like for that one tool or skill.

What we did not find in any one of these projects is the combination CIM brings:

1. **A learned profile per artefact.** Each MCP tool and each skill gets its own profile of normal use, learned from its own history, not written by hand. A behaviour that is new for that artefact is flagged without anyone having anticipated it, and the alert names the feature that moved.
2. **System-call tracing of every skill-helper run, attributed to the skill.** Every process, file write and connection of a helper run, including processes that live for a millisecond, is recorded under the skill that caused it.
3. **Integrity and behaviour, for both MCP tools and skills, in one tamper-evident record.** Pins, changes, calls, runs and alerts of both kinds of artefact go into one hash-chained store.

The limits of this combination are set out in §3.6 and Chapter 10. On the MCP side CIM sees the same thing a gateway sees, the requests and the results, so its MCP profile differs from a gateway in how it decides (learned, not written), not in what it can see. And a learned profile detects change: it cannot tell content that was malicious from its first use from content that was always benign.

The scanners and CIM are complementary, not competitors: FYP II (T-19, T-20, T-23) feeds the Cisco scanner's and SkillSpector's findings into CIM's trust score, so static risk and run-time behaviour are judged together.
