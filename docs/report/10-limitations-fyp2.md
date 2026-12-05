# 10. Limitations and FYP II

*Owner: joint. Drafted from `docs/THREAT_MODEL.md` §6, ADR-007, ADR-008, the scorer design §12 and the plan §7.*

## 10.1 What Phase 1 does not withstand

Each limit below was reproduced or follows from the design. Most are also in the threat model with where they are fixed or planned; the rows on the MCP plane's view, value classes, ports already seen, rare values and detection only were added after a review of this report on 3 December.

| Limit | Why | Where it is addressed |
|---|---|---|
| **CIM sees only what is routed through it.** A server not started through `cim proxy`, a helper not run with `cim skills exec`, or a command the agent runs itself on a skill's instructions is not monitored; removing the wrapper from the agent's configuration is not recorded | Phase 1 relies on the agent's configuration, which it does not watch (§3.6) | FYP II: the agent sends every call and run through CIM with no way around it (ADR-008). For skills, two routes: an agent pre-tool hook that wraps commands whose script lies under a skill folder in `cim skills exec`; or the whole agent session in its own cgroup under the collector, each process attributed to the skill whose folder holds its script |
| **One user for helpers, monitor and store.** A helper that actively evades can move a process out of its cgroup, tamper with its own trace file, or edit the store | cgroups and files of one Linux user are a convention, not a boundary | FYP II: the monitor and the store run as their own `cim` user, with a root-owned launcher (ADR-007 option C) |
| **A traced helper can tell it is traced** and behave well | `TracerPid` in `/proc/self/status` | FYP II if the adversarial evaluation needs it: eBPF in place of `strace` |
| **The chain proves consistency, not authenticity.** Whoever can write the file can rebuild a whole new chain | The chain has no key and no anchor off the host | Today: compare the tip with a copy kept off the host (`--expect-tip`), which nothing yet makes automatically. Next: `cim watch` exports (record count, tip, time) at intervals to a machine CIM does not write to (in the lab, LISTENER), and `verify-chain` checks against it; optionally a forward-secure key per record after Schneier and Kelsey [15]. FYP II: remote attestation with an off-host verifier (T-26, T-27) |
| **Warm-up learns whatever happens first.** A value seen in the first 30 observations is never flagged later. A tool or skill that is malicious from its first run, or whose trigger fires during warm-up, is learned as normal (staged: K1, K2 in §8.6) | A learned profile cannot tell "always malicious" from "always normal"; it detects change | Content malicious from the start: static scanners at install (T-19, T-20). A trigger during warm-up: the operator reviews and accepts each learned profile before it is used (each acceptance a chain record), and values seen in fewer than a few warm-up runs are shown for review instead of learned silently. A floor that does not learn: declared limits per skill or tool (for example `network: none`, an allowed set of value classes) that alert from the first run. Warm-up in the lab, not on the real host. Threshold calibration on a realistic benign set (T-22) |
| **Slow drift.** A value that rises a little each run moves the mean with it | Rolling window | FYP II adversarial evaluation (T-33); a frozen reference set (below) |
| **Mimicry.** An attack that only uses programs, paths and destinations already seen is invisible to the categorical features | Features see *what*, not *why* | FYP II adversarial evaluation |
| **Destinations are classed by address, never by name.** A lookup through the system resolver shows only as `unix_socket`, the same on every run, so data carried out in DNS names is not seen; and once a skill talks to any public address on a port, another public address on that port looks the same | The trace sees addresses, and a destination is `class:port` | FYP II: a finer second feature next to `class:port`, preferably the host name (from DNS or TLS) rather than the raw address, since the addresses of large services change between runs; adversarial evaluation |
| **Some kernel paths are not traced.** A helper that only listens (`bind`, `listen`) records nothing, and I/O through io_uring bypasses the traced calls. (UDP sent with `sendmsg`/`sendmmsg` was also missed; found and fixed on 2 December, with tests) | strace follows a fixed list of named system calls | Listening needs a contract field (joint); io_uring needs the eBPF collector (FYP II) |
| **The MCP plane sees the request, not the server** (A2b). A server that misbehaves inside its own process on a value of a kind already seen, with a normal-looking result, is not detected | The proxy sees JSON-RPC traffic: arguments, outcome, result size | FYP II: start a stdio server under the skills collector (its own scope, `strace -f`) and attribute host activity to each call by its time window (to the server when calls overlap). For HexStrike the trace must cover `hexstrike_server.py`, which runs the tools; the MCP process only forwards to it. A server on another host: request and response only |
| **A trigger on a value of a class already seen** (one public address among many) is not caught. The A2 demo works because the warm-up held only private addresses (§7.3) | `value_class` has five classes | FYP II: a per-tool scope in `cim.toml` (for example `nmap_scan` allowed `private_ip` only), checked from the first call |
| **Exfiltration to a new host on a port already seen** looks the same as normal use, once a skill has used, say, `public_ip:443` (staged: K3 in §8.6) | A destination is `class:port` (row above) | FYP II: the finer destination feature above |
| **A value that is rare but normal alerts again.** A value seen less than once per 100 observations leaves the window and alerts when it returns; an optional argument gives a new `argument_shape` | Rolling window; shape covers every key | FYP II: a frozen reference set (warm-up values never expire), and `argument_shape` over the keys the pinned schema requires, with optional keys as a separate feature |
| **Detection only.** A rug-pulled description reaches the agent when the alert fires | The proxy fails open (§4.4) | FYP II: quarantine (T-29); possibly an opt-in hold on a drifted `tools/list` until the operator confirms it |
| **A scanner's result size has a long tail.** On a real benign HexStrike session, 3 of 300 scored calls alerted at z 10 on `result_size` (§8.2); raising the threshold does not help | The z-score assumes a spread a scanner's output does not have | FYP II: thresholds per tool and feature calibrated on a realistic benign set (T-21, T-22), or scoring result size on a log scale |
| **A legitimate change in behaviour alerts on every later run** | Alerted runs stay out of the window (§5.5), so the new behaviour never becomes normal | FYP II: re-baseline with provenance (T-31) |
| **Doing less never alerts** | Numeric features are scored upward only | By design |
Widths: 30 28 42
Table: What Phase 1 does not withstand, and where it is addressed {#limits}

Three findings from the MCP test report that earlier drafts listed as open are fixed (commit `ee4122e`, with a test each): the HTTP gateway now streams a reply as it arrives (M2), keeps two sessions' calls apart when they reuse a request id (M3), and the dashboard checks the `Host` header on its read routes too (M5), so a DNS-rebinding page cannot read the board.

## 10.2 FYP II (January–April 2027)

Phase 2 makes the system *reason and act* (plan §2.2, tasks T-19 to T-36):

| Area | Tasks | What it adds |
|---|---|---|
| Static scanners and trust scores | T-19, T-20, T-23 | Scanner findings on tools and skills before they run; one trust score combining static risk, integrity and behaviour |
| Correlation | T-24 | Integrity × behaviour: unchanged + drifted = trigger-activated compromise; changed + drifted = malicious-update candidate; changed + normal + valid provenance = legitimate update |
| Response | T-29, T-30, T-31 | Quarantine (the proxy refuses the call and hides the tool; the runner refuses the skill), verified rollback, re-baseline with provenance |
| Attestation | T-26, T-27 | vTPM and IMA on VM-MON; an off-host verifier checks CIM's own binaries with a fresh nonce |
| Narration | T-32 | A local language model explains an alert in plain words |
| Evaluation | T-21, T-22, T-33–T-36 | Benign, mutation and trigger corpora; the adversarial pass (evasion, slow drift, mimicry); comparison with two baseline detectors at matched false-positive rate |
Widths: 20 14 66
Table: FYP II work by area

**Agreed with the advisor on 2 December 2026** (ADR-008), also FYP II:

- the monitor running as its own user (ADR-007 option C);
- automatically disconnecting a tool or skill whose behaviour is suspicious, with reconnection only after the operator acknowledges it, every step recorded in the chain;
- forcing the agent (Cursor or Claude) to send every tool call and skill run through CIM, with no way around it;
- a desktop operator application in place of the browser dashboard;
- cloud hosting of a part of CIM.

The final demo (April 2027) shows a rug pull and a trigger with correlation verdicts, quarantine at the proxy, verified rollback, a legitimate update re-baselined with provenance, trust scores, attestation catching a tampered monitor, and result tables against both baselines.

## 10.3 Conclusion

FYP I set out to make the tools and skills of an AI agent observable: to notice when approved content changes, and when unchanged content starts to behave differently. CIM does both from one command line, on one host. Its integrity plane pins every MCP tool and hashes every skill file, and names each later change with a readable diff. Its behaviour plane captures every MCP call through a proxy that adds a tenth of a millisecond, traces every skill run in its own cgroup so that even a process living a millisecond is attributed to its skill, and learns a profile per tool and per skill that flags behaviour never seen before. Everything it sees goes into one hash-chained store whose past cannot be edited without detection.

The six December criteria are met, five of them live against the real HexStrike server in an isolated lab. The four scripted attacks give the expected result every time, and the honest update stays quiet. The evaluation is also honest about what it does not show: the attacks were written by the team, the benign sets are small, one realistic session gives 1 % false alarms on a long-tailed feature, and four staged variants are missed by design. Each of those misses points at a specific piece of FYP II work: declared limits that do not depend on learning, finer destination features, per-tool calibration, the monitor as its own user, and a full adversarial evaluation. Phase 1 can see; Phase 2 will reason about what it sees and act on it.
