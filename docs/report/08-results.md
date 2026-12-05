# 8. Baseline results

*Owner: joint. Every number here comes from a file in the repository, named in each table. Drafted from `docs/results/T16_threshold_sweep.md`, `progress/tasks/T-17.md`, `progress/tasks/T-18.md`, the task acceptance tests, the review of PR #66 and the re-runs of 2 and 3 December, the latest at commit `dca1eb7` on the laptop and in the lab (all collected in `docs/EVALUATION_REPORT.md`).*

## 8.1 Attacks: caught or not

| # | Attack | Where it ran | Runs | Result | Evidence |
|---|---|---|---|---|---|
| A1 | MCP rug pull | Laptop (stand-in tools list) | 10 (2 Dec) + 10 (3 Dec), and every run of the test suite and the demo script | **Caught 20 of 20**: integrity records name `nmap_scan` (description changed; added parameter `bcc`) | `tests/mcp/test_mcp_attacks.py`; `cim mcp-attack A1` |
| A2 | MCP trigger tool | Laptop (stand-in calls) | as above | **Caught 20 of 20**: `mcp_behaviour_drift`, `value_class` never seen: `public_ip` | same; `cim mcp-attack A2` |
| Trigger (live client) | A new value class through a real MCP client and `cim proxy`: 35 warm-up calls to `shout` with plain text (class `other`), then one holding a private IP | Laptop, real SDK client and server | PASS | **Caught**: `mcp_behaviour_drift`, `value_class` never seen: `private_ip`. The class is `private_ip` here because the warm-up held only plain text; the rule only asks whether the class is new | `scripts/live_t16_stdio.py` |
| A2 (live, lab) | HexStrike's `nmap_scan`, unchanged, on a public address after 30 benign scans of VM-TGT | VM-MON, real HexStrike | 2 (2 Dec) + 2 (3 Dec) | **Caught 4 of 4**: `nmap_scan changed how it is used: value class public_ip`; no integrity record | `scripts/lab/vm-mon/live-hexstrike.sh` |
| A1 (live, lab) | Backdoored HexStrike MCP client through the same proxy | VM-MON, real HexStrike | 2 (2 Dec) + 2 (3 Dec) | **Caught 4 of 4**: `nmap_scan: description changed`, `nmap_scan: added parameter bcc (string)` | same |
| A3 | Skill exfiltration on a trigger | Laptop | 10 (25 Nov) + 10 (2 Dec) + 10 (3 Dec) | **Caught 30 of 30**; file hashes unchanged in every run | `progress/tasks/T-17.md`; `cim skills attack A3` |
| A3 (lab) | The same, to the real listener | VM-MON → LISTENER | 6: 27 Nov (lab check, two skills beats), 2 Dec (demo video), 3 Dec (lab check, skills beat) | **Caught 6 of 6**: `destinations` never seen: `private_ip:9000`; the listener logged the 148-byte payload from 10.10.10.10 each time | `scripts/lab/check_lab.sh`; `docs/setup/lab.md` |
| A4 | Legitimate update | Laptop | 10 (25 Nov) + 10 (2 Dec) + 10 (3 Dec) | **No false alarm in 30 of 30**: the update recorded as two file changes, no behaviour alert | `progress/tasks/T-17.md`; `cim skills attack A4` |
Widths: 7 20 12 12 30 19
Table: Attacks: caught or not {#attack-results}

## 8.2 Threshold sweep (false alarms on benign use)

Run on 2026-11-25 by `scripts/scorer_sweep.py --runs 140 --mcp-calls 300 --seed 16`, with the real scorer and both call sites, and re-run on 2 December at `96b309e` and on 3 December at `dca1eb7`, with identical results both times. Each series is scored after its 30-observation warm-up; the cells count alerts on benign observations at each threshold.

| Series | Scored | z≥2 | z≥3 | **z≥4** | z≥5 | z≥6 |
|---|---|---|---|---|---|---|
| skill `word-count` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `csv-summary` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `notes-sync` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `dep-installer` | 110 | 0 | 0 | **0** | 0 | 0 |
| MCP `shout` | 120 | 4 | 0 | **0** | 0 | 0 |
| MCP `add` | 120 | 0 | 0 | **0** | 0 | 0 |
Widths: 30 14 9 9 11 9 9
Table: Seed sweep: alerts on benign observations at each threshold {#sweep}

Of 860 benign observations (140 runs of each of the four skills, 150 calls of each of the two tools), 680 are scored after warm-up, and they give **zero false alarms at z ≥ 4**. The only benign alerts appear at z ≥ 2, on `shout`, whose result size varies with its input. That is the margin z ≥ 4 leaves.

**Injected changes at z ≥ 4**, each applied to the last benign observation of its series:

| Change | Expected | Result | Top feature |
|---|---|---|---|
| `notes-sync` also sends to `public_ip:443` | alert | alert | `destinations` never seen |
| `word-count` also runs `curl` and `sh` | alert | alert | `binaries` never seen |
| `word-count` runs 2 processes instead of 1 | quiet | quiet | composite z 1.0 |
| `word-count` runs 6 processes | alert | alert | `processes` z 5.0 |
| `shout` gets a private IP | alert | alert | `value_class` never seen |
| `shout` result 3× the largest seen | alert | alert | `result_size` z 10.0 |
| `shout` result 60 bytes over the largest seen | quiet | quiet | composite z 2.6 |
Widths: 46 12 12 30
Table: Injected changes at z ≥ 4

**Which rule did the work.** Every attack caught in §8.1 was caught by the never-seen rule (5.1): a new `value_class` (A2) or a new destination (A3). The z-score rule fired only on the injected changes above (6 processes, a result 3× the largest). The live attacks are also deterministic: A3's 30 of 30 is the same run repeated, so it shows that detection is reliable, not how likely detection is across varied attacks. That is the adversarial evaluation of FYP II.

**Reading it honestly.** The seed skills are deterministic, so their benign series barely vary and the standard-deviation floor keeps small moves quiet. A benign zero therefore shows that the gate works. It does not show that z ≥ 4 is right for real use, which varies more. The session below is a first measurement of that.

**A varied benign session on the real server.** On 3 December, real HexStrike at the pin ran behind `cim proxy` on VM-MON for a session of 480 benign calls to six tools, in a seeded random order: `nmap_scan` (150) and `nmap_advanced_scan` (70) on VM-TGT, LISTENER and VM-MON itself with different ports, scan types, flags and NSE scripts, and now and then a public address (the lab has no route out, so those scans fail at once); `list_files` (70), `generate_payload` (70, sizes 64 to 4096), `server_health` (60) and `get_cache_stats` (60). No call returned an error. Every call is benign, so every alert is a false alarm. The store was then scored exactly as the proxy scores it, at each threshold. The session ran twice that day, in the afternoon and in the evening (the table is the evening run, at `dca1eb7`'s code):

| Tool | Calls | Scored | z≥2 | z≥3 | **z≥4** | z≥5 | z≥6 |
|---|---|---|---|---|---|---|---|
| `nmap_scan` | 150 | 120 | 3 | 1 | **1** | 1 | 1 |
| `nmap_advanced_scan` | 70 | 40 | 8 | 2 | **2** | 2 | 2 |
| `list_files` | 70 | 40 | 4 | 0 | **0** | 0 | 0 |
| `generate_payload` | 70 | 40 | 0 | 0 | **0** | 0 | 0 |
| `server_health` | 60 | 30 | 0 | 0 | **0** | 0 | 0 |
| `get_cache_stats` | 60 | 30 | 0 | 0 | **0** | 0 | 0 |
| **All** | **480** | **300** | **15** | **3** | **3** | **3** | **3** |
Widths: 26 10 10 9 9 10 9 9
Table: A varied benign session on real HexStrike: false alarms at each threshold {#benign}

Evidence: `scripts/lab/vm-mon/benign-hexstrike.sh` (seed 18), `scripts/benign_replay.py`, `docs/results/T18_benign_hexstrike.md`. The proxy wrote the same 3 alerts live; `verify-chain` ok (636 records). Both runs gave the same 3 false alarms, on the same calls, from z ≥ 3 up; at z ≥ 2 the afternoon run had 20 (9 on `list_files`), because `list_files` returns a directory listing and the directories on VM-MON had changed in between.

**3 false alarms in 300 scored calls at z ≥ 4 (1 %).** All three are on `result_size`: a scan that found more than usual returned 3.3–3.6 KB, against a median of 1.1–1.3 KB, and scored z 10. Raising the threshold does not remove them (the column is the same from z ≥ 3 to z ≥ 6), because a scanner's result size legitimately has a long tail. None came from the never-seen rule: public addresses, optional arguments and every value class appeared during warm-up. That is the other side of §7.3: in realistic use, `public_ip` is learned, so the A2 trigger of the demo would not fire (K4 in §8.6). This is one session on one server; calibrating thresholds per tool and per feature on a realistic benign set stays FYP II work (T-21, T-22).

## 8.3 Other measured properties

| Property | Plan test | Result | Evidence |
|---|---|---|---|
| Proxy completeness | SYS-03 | 100 of 100 calls logged in order; output byte-identical to the server run directly | `tests/mcp/test_proxy.py` |
| Proxy overhead | SYS-04 | Measured on the laptop (3 December, `dca1eb7`, 5 × 200 echo calls each way, with the three lab VMs running on the same machine): the proxy adds **0.09 ms median, 0.50 ms at p95** to a round trip (direct: 0.02 / 0.04 ms; proxied: 0.11 / 0.54 ms). Two runs on 2 December gave 0.05 / 0.27 and 0.07 / 0.35 ms: differences this small are noise. The test gate is ≤ 50 ms at p95 | `scripts/proxy_overhead.py`; `tests/mcp/test_proxy.py` |
| Tracing overhead | — | Measured on the laptop (3 December, `dca1eb7`; each of the 15 corpus helpers 20 times, interleaved): tracing a helper in its scope under `strace` adds a median of **30 ms** per run (alone 4–33 ms, traced 33–70 ms). The worst case, a synthetic helper whose 2000 file opens are all traced system calls, goes from 70 to 161 ms (+91 ms, about 45 µs per traced call; an earlier run the same day gave 40 to 164 ms, about 60 µs per call, because this helper's untraced time varies between runs). The whole `cim skills exec` command takes about 310–345 ms, mostly the start-up of Python and CIM | `scripts/trace_overhead.py`; `docs/results/T18_trace_overhead.md` |
| Integrity latency | SYS-02 | A skill file edit is recorded within 5 s with inotify, and within the sweep interval without it | `tests/skills/test_skills_watcher.py` |
| Chain tamper | SYS-14 | Editing, re-dating, moving or deleting a historical record breaks `verify-chain` | `tests/common/test_store.py`, `tests/common/test_chain.py` |
| Warm-up guarantee | SYS-08 | No alert before 30 observations; zero alerts on 680 benign observations after warm-up | `tests/common/test_scorer.py`; §8.2 |
| Pipeline acceptance | T-13 | 10 benign operations give a correct inventory and zero alerts; one tampered skill gives exactly one changed artefact; a watcher killed with `kill -9` is restarted and the restart recorded; about 10 s | `tests/sys/test_t13_pipeline.py` |
| Test suite | — | **540 passed**, 0 failed, 0 skipped, in 70 s (4 December 2026, `ad1de90`); line and branch coverage **90.05 %** (CI gate 60 %); `ruff` and strict `mypy` clean. 527 passed at `dca1eb7` (3 December) and at `96b309e` (2 December); the 13 added on 3 December test the clean error for an unreadable store and the dashboard's offline state | `pytest -m "not lab"`; the `merge-gate` command |
Widths: 18 10 52 20
Table: Other measured properties {#properties}

## 8.4 The December criteria

| # | Criterion | Status (3 December 2026) |
|---|---|---|
| C1 | Inventory of tools and skills in the store | **Met live** on VM-MON (2 Dec, again 3 Dec): 15 skills; HexStrike's 150 tools listed through `cim proxy` and pinned |
| C2 | Live session through the proxy, every call captured | **Met live** (2 Dec, again twice on 3 Dec): 30 HexStrike `nmap_scan` calls on VM-TGT through `cim proxy`, 30 of 30 captured, every reply reporting an open port |
| C3 | Rug-pull alert with a diff | **Met live** (2 Dec, again twice on 3 Dec): the backdoored HexStrike client gives `description changed` and `added parameter bcc (string)` |
| C4 | Trigger alert naming the feature, hash unchanged | **Met live** on both sides: MCP (`value class public_ip`, no integrity change) and skills (A3, `private_ip:9000`, file hashes unchanged) |
| C5 | `cim status` and chain verification | **Met live** on VM-MON: the demo store lists the inventory, 1 changed artefact and 1 behaviour alert; `verify-chain` ok (189 records in the demo store; {fig:dashboard-top} to {fig:dashboard-changes} show 315 because they come from a different store, a rehearsal in which both halves of the demo wrote) |
| C6 | Backup video and demo script | **Met** (2 Dec): the whole demo recorded live in the lab, both sides in one store, 3 min 53 s, 21 checks OK and 0 FAIL in the recording (`docs/demo/FULL_DEMO_VIDEO.md`); demo scripts committed |
Widths: 6 34 60
Table: Status of the December criteria

**Demo rehearsals.** The live MCP part ran twice in a row on VM-MON on 2 December and twice again on 3 December (PASS 5/5 each time, 20–24 s). The skills beat passed every check on VM-MON: 16 of 16 twice on 27 November (25 s each without pauses) and 17 of 17 on 3 December (8 of 8 steps, 33 s; the script has gained a dashboard check since). On the laptop at `dca1eb7` (3 December) the MCP stand-in beat passes 6 of 6 steps (about 4.5 s, twice) and the skills beat 8 of 8 steps (30 s with the three lab VMs running on the same laptop; 21.5 s on 2 December without them).

## 8.5 Threats to validity

- **The attacks were designed by the team that built the detector.** A1–A4 are fixed scripts. Repeating one 10 to 30 times measures reliability, not how likely detection is across varied attacks.
- **The benign sets are small.** The sweep uses four deterministic seed skills and two small test tools, which the standard-deviation floor, not the data, keeps quiet. The real-server session (§8.2) is one seeded session of 480 calls on one server (run twice), written by the team; it is a first measurement, not a calibrated false-alarm rate. No realistic benign session exists yet for skills.
- **The parameters were chosen, not derived.** The window (100), the warm-up (30), the floor ratio (10) and the threshold (z ≥ 4) were set by design; only the threshold was swept (§8.2).
- **A learned allow-list, or a written one?** Every attack was caught by the never-seen rule (5.1). For these attacks, a hand-written allow-list per tool and skill would have caught them too, if someone had written it in advance. What learning adds is that nobody has to write it and that it adapts to each artefact; the z-score adds changes in volume. Comparison with baseline detectors at a matched false-positive rate is FYP II work (T-33 to T-36).
- **Stand-ins.** A1 and A2 on the laptop use a stand-in tools list and stand-in calls (the lab runs use real HexStrike). The A3 "secret" is variable names and a decoy.
- **Overhead on one machine.** Proxy and tracing overhead (§8.3) were measured on one laptop. Tracing cost grows with the number of traced system calls (about 45–60 µs each here), so a helper that opens or connects many thousands of times would pay seconds; the eBPF collector (§10.1) is the planned answer if real skills need it.
- **Known misses.** The attacks of Chapter 7 are ones Phase 1 is built to catch. §8.6 stages the variants it misses by design and reports them as misses. The server-side trigger (A2b) is not staged: Phase 1 has no view of the server process at all.

## 8.6 Known misses, staged

K1–K3 and the controls were each run 5 times on the laptop, twice on 3 December (at `e427495` and at `dca1eb7`) with the same result, each time on a fresh copy of the corpus and a fresh store, through the same path `cim skills exec` uses, so the real scorer judged every run. Every destination is on loopback, so nothing left the machine. A *miss* is a last run that sent data out and raised no alert.

| # | Variant | Result | Why |
|---|---|---|---|
| K1 | **A3-W**: `meeting-brief` sends on the trigger word in 2 of its 30 warm-up runs, then once after | **Missed 5 of 5** | The destination was learned during warm-up (seen in 2 of 30 runs) |
| K2 | **Malicious from the start**: `meeting-brief` sends on every warm-up run, then once after | **Missed 5 of 5** | Seen in 30 of 30 warm-up runs: to a learned profile this is normal |
| K3 | **New host on a port already seen**: `notes-sync` syncs to 127.0.0.1:*P* for 30 runs, then sends to 127.0.0.2:*P* | **Missed 5 of 5** | Both are `private_ip:P`; the same holds for a new public host on port 443 once HTTPS was seen |
| K4 | **MCP, a public address never used**: after the benign session of §8.2, which scanned a few public addresses during warm-up, `nmap_scan` on another public address (on a copy of the store, in the lab) | **Missed** (2 runs, after each benign session) | `public_ip` is already learned: a trigger hidden behind one value of a seen class |
| C1 | Control: A3 with a clean warm-up | Caught 5 of 5 | `destinations` never seen |
| C3 | Control: `notes-sync` sends to a new port after the same warm-up | Caught 5 of 5 | `destinations` never seen |
Widths: 6 42 14 38
Table: Known misses, staged {#misses}

Evidence: `scripts/known_misses.py`; `docs/results/T18_known_misses.md`.

Each miss points at a different fix in §10.1. K1 is what a review of values that were rare in warm-up would flag: 2 of 30 runs. K2 cannot be caught by learning at all: only a declared limit (`network: none` for a meeting-notes skill) or a static scanner can catch it. K3 needs a finer destination feature than `class:port`. K4 needs a per-tool scope declared in advance.
