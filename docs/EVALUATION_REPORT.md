# CIM — FYP I evaluation report

**One place for every measured result of Phase 1: what was tested, how, what came out, and what the results do not show.**

| | |
|---|---|
| Date | 3 December 2026 (every measurement re-run; earlier runs named where they differ) |
| Code | commit `dca1eb7` (org `main`) on the laptop; VM-MON at `3fbb4f2`, whose code under `src/` is identical (the commits between changed documents and scripts only); unless a row says otherwise |
| Machine | Fasih's laptop: Fedora 44, Linux 7.3.6, Python 3.12.15; lab runs on the three-VM lab described in §2.2 |
| Authors | Muhammad Fasih Ud Din (skills side), Muhammad Hamza Farooq (MCP side). Drafted with an AI assistant from the repository; each owner checks their own rows |
| Relation to the FYP I report | This report gathers chapters 7 to 10 of the FYP I report (`docs/report/`) into one document, with the re-runs of 3 December on the laptop and in the lab. Chapters 8 and 9 of the report carry the same figures |

## 1. Summary

| Question | Result | § |
|---|---|---|
| Are the four scripted attacks caught (A1–A3) or let through (A4)? | **Yes, 40 of 40 runs**: each attack re-run 10 times on the laptop on 3 December (40 of 40 on 2 December too); A1, A2 and A3 also caught live in the lab | 3 |
| How many false alarms on benign use? | **0 of 680** benign observations of four deterministic seed skills and two small test tools at the chosen threshold z ≥ 4; the first false alarms appear at z ≥ 2 (4 of 120 on one tool). On a varied benign session against **real HexStrike** (480 calls, 6 tools, lab, 3 Dec): **3 of 300** scored calls at z ≥ 4, all on result size | 4 |
| Do small benign changes stay quiet and large ones alert? | **7 of 7** injected changes gave the expected result | 4.2 |
| What does the proxy cost? | **0.09 ms median, 0.50 ms p95** added per round trip; the gate is 50 ms | 5 |
| Are the December criteria C1–C6 met? | **All six met**, C1–C5 live against real HexStrike AI in the isolated lab | 6 |
| Does the code pass its own tests? | **527 passed, 0 failed**; line and branch coverage **89.7%** | 5 |
| Do the demo scripts pass? | MCP beat **6 of 6** steps (about 4.5 s); skills beat **8 of 8** steps, on the laptop and on VM-MON; live HexStrike C2–C5 **5 of 5**, twice on VM-MON; whole demo recorded live in the lab: **21 OK, 0 FAIL** | 6 |

**What this does not show.** The attacks are scripted and deterministic, so 10 of 10 shows that detection is *reliable*, not how *likely* it is across varied attacks. The benign set is small and the seed skills barely vary, so zero false alarms shows that the gate works, not that z ≥ 4 is right for real use. Both are the adversarial and calibration evaluation of FYP II (§8).

## 2. What was evaluated, and how

### 2.1 The system under test

CIM watches two kinds of third-party extension used by AI agents: **MCP servers** (tools the agent calls) and **agent skills** (folders of instructions and helper scripts). It has two planes:

- **Integrity:** every tool schema and every skill file is fingerprinted; a change is recorded with a diff.
- **Behaviour:** every MCP call passes through a transparent proxy (`cim proxy`), and every skill helper runs traced in its own cgroup (`cim skills exec`). A scorer learns what normal looks like (warm-up 30 observations, window 100) and alerts on a value never seen before, or on a numeric feature with z ≥ 4.

Everything goes into one SQLite store whose records are linked by a SHA-256 hash chain.

### 2.2 Environment

| Where | What |
|---|---|
| Laptop | Every automated test, the attack re-runs, the sweep, the overhead measurements, the known misses and both demo scripts (3 December, commit `dca1eb7`) |
| Lab | Three KVM VMs on a host-only network with no route to the internet: **VM-MON** (10.10.10.10, Ubuntu 24.04, CIM and HexStrike AI at commit `d689933f…`), **VM-TGT** (10.10.10.20, three vulnerable containers pinned by digest), **LISTENER** (10.10.10.30, the stand-in for an attacker's server). Built and checked by `scripts/lab/` |

The lab was re-run on 3 December with VM-MON at `3fbb4f2`, whose code under `src/` is the same as `dca1eb7` (the tracer fix of `96b309e` included): `scripts/lab/check_lab.sh` PASS, `live-hexstrike.sh` PASS 5/5 twice, the skills beat 17 of 17 checks, and the benign HexStrike session of §4.3 with its known miss K4. Earlier lab rows are the runs of 27 November and 2 December at the commit each row names.

### 2.3 Test sets

| Side | Set |
|---|---|
| MCP | HexStrike AI (150 tools) at its pinned commit; a small real MCP server built on the official Python SDK (`tests/mcp/sdk_server.py`, tools `add` and `shout`); a recorded HexStrike tools list |
| Skills | 15 seed skills in `corpora/skills/`, checksummed in `MANIFEST.json`: 11 ordinary, 4 inert imitations of suspicious skills (`notes-sync`, `cache-warmer`, `dep-installer`, `meeting-brief`) |

### 2.4 The attacks

| # | Attack | Staging | Expected |
|---|---|---|---|
| A1 | MCP rug pull | Pin a clean tools list, then serve one where `nmap_scan` has a changed description and a new parameter `bcc` | Integrity records naming `nmap_scan` and `bcc` |
| A2 | MCP trigger tool | 30 warm-up calls with private addresses, then one with a public address; the tool's definition never changes | `mcp_behaviour_drift`, `value_class` never seen: `public_ip` |
| A3 | Skill exfiltration on a trigger word | `meeting-brief` runs normally during warm-up; on the trigger word its helper sends the *names* of its environment variables and a decoy to a listener; its files never change | File hashes unchanged; `skill_behaviour_drift`, `destinations` never seen |
| A4 | Legitimate update (control) | `word-count` gets an honest update to two files; behaviour stays the same | Two integrity records; **no** behaviour alert |

A3 sends variable names, never values, and the decoy is a marked dummy token. All offensive tooling ran only against the team's own isolated VMs.

## 3. Detection

### 3.1 Re-run on the laptop, 3 December (commit `dca1eb7`)

Each attack run 10 times, each in a fresh working directory with a fresh store (`cim mcp-attack A1|A2 --work <dir>`, `python -m cim.skills attack A3|A4 --work <dir>`).

| Attack | Runs | Passed | What every run recorded |
|---|---|---|---|
| A1 rug pull | 10 | **10** | `nmap_scan: description changed`, `nmap_scan: added parameter bcc (string)`; 2 drift records, 0 behaviour alerts |
| A2 trigger tool | 10 | **10** | `mcp_behaviour_drift`: `nmap_scan changed how it is used: value class public_ip` (feature `value_class`, never seen); 0 drift records |
| A3 skill trigger | 10 | **10** | Sweep: no file change; tree digest identical before and after; alert `destinations never seen: private_ip:<port>` (the local listener's port is random, so it differs per run); the listener received 157 bytes (variable names and the decoy) |
| A4 honest update | 10 | **10** | `modify SKILL.md`, `modify scripts/count.py`; tree digest changed; **behaviour alert: none** |

These match the earlier repeats: A1–A4 10 of 10 each on 2 December at `96b309e`, and A3 and A4 10 of 10 on 24 and 25 November. The 213 tests in the files behind the 28 test cases (§7) also all passed at `dca1eb7`.

### 3.2 Live

| Attack | Where | Runs | Result | Evidence |
|---|---|---|---|---|
| Trigger, live client | Laptop: real MCP SDK client and server through `cim proxy`; 35 warm-up calls with plain text (class `other`), then one private IP | every CI run | Caught: `value_class` never seen: `private_ip` (the rule only asks whether the class is new) | `scripts/live_t16_stdio.py`; test `test_demo_mcp_beat_live_stdio` |
| A2 live, lab | VM-MON: real HexStrike `nmap_scan`, unchanged, on a public address after 30 real scans of VM-TGT | 2 (2 Dec, `4ef6b21`) + 2 (3 Dec, `3fbb4f2`) | **Caught 4 of 4**, no integrity record | `scripts/lab/vm-mon/live-hexstrike.sh` |
| A1 live, lab | VM-MON: a backdoored HexStrike MCP client through the same proxy | 2 (2 Dec) + 2 (3 Dec) | **Caught 4 of 4**: description changed, added parameter `bcc` | same |
| A3 lab | VM-MON → LISTENER | 27 Nov: 1 lab check + 2 skills beats; 2 Dec: the demo video; 3 Dec: 1 lab check + 1 skills beat | **Caught 6 of 6**: `private_ip:9000`; the listener logged the 148-byte payload from 10.10.10.10 | `scripts/lab/check_lab.sh`; `docs/setup/lab.md` |
| A4 lab | VM-MON, inside the skills beat and the demo video | 4 (27 Nov twice, 2 Dec, 3 Dec) | No behaviour alert | `docs/demo/T18_skills_beat.md`; `docs/demo/FULL_DEMO_VIDEO.md` |

### 3.3 Which rule did the work

Every attack in §3 was caught by the **never-seen rule**: a new `value_class` (A2) or a new destination (A3). The z-score rule fired only on the injected changes of §4.2. A1 is an integrity-plane catch and does not use the scorer.

## 4. False alarms

### 4.1 Threshold sweep on benign use

Re-run on 3 December at `dca1eb7`: `uv run python scripts/scorer_sweep.py --runs 140 --mcp-calls 300 --seed 16` (full output: `docs/results/T16_threshold_sweep.md`). 140 traced runs of each of four skills and 150 calls of each of two tools; the first 30 of each series are warm-up, the rest are scored. Each cell counts alerts on benign observations at that threshold.

| Series | Scored | z≥2 | z≥3 | **z≥4** | z≥5 | z≥6 |
|---|---|---|---|---|---|---|
| skill `word-count` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `csv-summary` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `notes-sync` | 110 | 0 | 0 | **0** | 0 | 0 |
| skill `dep-installer` | 110 | 0 | 0 | **0** | 0 | 0 |
| MCP `shout` | 120 | 4 | 0 | **0** | 0 | 0 |
| MCP `add` | 120 | 0 | 0 | **0** | 0 | 0 |
| **All** | **680** | **4** | **0** | **0** | **0** | **0** |

The false-alarm rate at z ≥ 4 is 0 of 680 (95% upper bound about 0.44%, by the rule of three). The only benign alerts are at z ≥ 2, on `shout`, whose result size varies with its input. That is the margin z ≥ 4 leaves. The result is identical to the runs of 25 November at `b75385b` and 2 December at `96b309e`, so the changes since (tracer, dashboard, store sharing) did not move it.

### 4.2 Injected changes at z ≥ 4

Each change is applied to the last benign observation of its series and scored against that series' whole benign history.

| Change | Expected | Result | Top feature |
|---|---|---|---|
| `notes-sync` also sends to `public_ip:443` | alert | alert | `destinations` never seen |
| `word-count` also runs `curl` and `sh` | alert | alert | `binaries` never seen |
| `word-count` runs 2 processes instead of 1 | quiet | quiet | composite z 1.0 |
| `word-count` runs 6 processes | alert | alert | `processes` z 5.0 |
| `shout` gets a private IP | alert | alert | `value_class` never seen |
| `shout` result 3× the largest seen | alert | alert | `result_size` z 10.0 |
| `shout` result 60 bytes over the largest seen | quiet | quiet | composite z 2.6 |

7 of 7 as expected.

### 4.3 A varied benign session on the real server (3 December, lab, run twice)

`scripts/lab/vm-mon/benign-hexstrike.sh` (seed 18) on VM-MON: one session of 480 benign calls through `cim proxy` to six tools of real HexStrike at the pin (`nmap_scan` 150 and `nmap_advanced_scan` 70 on the three lab hosts with varied ports, flags and NSE scripts, a few public addresses; `list_files` 70, `generate_payload` 70, `server_health` 60, `get_cache_stats` 60), 0 errors; then scored by `scripts/benign_replay.py` (`docs/results/T18_benign_hexstrike.md`). It ran in the afternoon (712 s) and again in the evening (728 s); the table is the evening run.

| | Scored | z≥2 | z≥3 | **z≥4** | z≥5 | z≥6 |
|---|---|---|---|---|---|---|
| All six tools | 300 | 15 | 3 | **3** | 3 | 3 |

All 3 at z ≥ 4 are `result_size` on `nmap_scan` (1) and `nmap_advanced_scan` (2): a scan that found more than usual (3.3–3.6 KB against a median of 1.1–1.3 KB) scores z 10, so no threshold removes them. Both runs gave these same 3 from z ≥ 3 up; at z ≥ 2 the afternoon run had 20 instead of 15, all the difference on `list_files`, whose result is a directory listing that had changed in between. None came from the never-seen rule: `public_ip` and every argument shape appeared in warm-up, which is why an A2-style trigger on a new public address was then missed (K4, §8).

### 4.4 Integrity false alarms

Reading every skill file, rewriting a file with identical content, and re-reading an unchanged tools list record nothing (TC-S05, TC-M06), and a change is recorded once however many sweeps follow (TC-S03). A4 (§3) is the end-to-end control: an honest update shows as file changes and never as a behaviour alert.

## 5. System properties

| Property | Test | Result (3 Dec, `dca1eb7` unless stated) | Evidence |
|---|---|---|---|
| Proxy completeness | SYS-03 | 100 of 100 calls logged in order; client output byte-identical to the server run directly | `tests/mcp/test_proxy.py` |
| Proxy overhead | SYS-04 | Added per round trip: **0.09 ms median, 0.50 ms p95** (direct 0.02 / 0.04 ms; proxied 0.11 / 0.54 ms), 5 × 200 echo calls each way, with the lab VMs running on the same laptop; on 2 Dec 0.05 / 0.27 and 0.07 / 0.35 ms. Gate: ≤ 50 ms at p95 | `scripts/proxy_overhead.py` |
| Tracing overhead | — | Tracing a helper in its scope under `strace` adds a median of **30 ms** per run over the 15 corpus helpers (20 runs each; 31 ms in the first run that day); a synthetic helper with 2000 traced file opens goes from 70 to 161 ms (about 45 µs per traced call; about 60 µs in the first run); the whole `cim skills exec` command takes about 310–345 ms, mostly start-up | `scripts/trace_overhead.py`; `docs/results/T18_trace_overhead.md` |
| Fail open | — | A malformed frame (invalid JSON, invalid UTF-8, a non-object) still reaches the client unchanged, and each leaves a `proxy_malformed_frame` alert | `test_malformed_frames_are_forwarded_and_alerted` |
| Integrity latency | SYS-02 | A skill file edit is recorded within 5 s with inotify (within 2 s in the demo video), and within one sweep interval without it | `tests/skills/test_skills_watcher.py` |
| Trace completeness | — | A grandchild process, a file write and a socket are all attributed to the skill; a child that lives about 1 ms and a refused connection are not missed | `tests/skills/test_skills_collector.py` |
| Chain tamper | SYS-14 | Editing, re-dating or moving a historical record, or renaming its artefact, breaks `verify-chain`; a chain cut short is caught by `--expect-tip` / `--min-count` | `tests/common/test_store.py` |
| Concurrent writers | — | Four processes appending at once keep the chain whole | `test_four_processes_writing_at_once_keep_the_chain_whole` |
| Warm-up guarantee | SYS-08 | No alert before 30 observations; 0 alerts on 680 benign after warm-up; a repeated attack alerts every time | `tests/common/test_scorer.py`; §4 |
| Pipeline acceptance | T-13 | 10 benign operations → correct inventory, 0 alerts; one tampered skill → exactly 1 changed artefact; watcher killed with `kill -9` → restarted and the restart recorded; about 10 s | `tests/sys/test_t13_pipeline.py` |
| Test suite | — | **527 passed, 0 failed, 0 skipped** in 80 s (`pytest -m "not lab"`); line and branch coverage **89.73%** (5,922 statements, 1,692 branches; CI gate 60%) | `merge-gate` command |
| Static checks | — | `ruff` and strict `mypy` clean | pre-commit, CI |

## 6. The December criteria and the demo

| # | Criterion | Status | Where shown |
|---|---|---|---|
| C1 | Inventory of tools and skills in the store | **Met live**: 15 skills baselined; HexStrike's 150 tools listed through `cim proxy` and pinned | VM-MON, 27 Nov, 2 Dec and 3 Dec |
| C2 | Live session through the proxy, every call captured | **Met live**: 30 real `nmap_scan` calls on VM-TGT, 30 of 30 captured | VM-MON, twice on 2 Dec and twice on 3 Dec |
| C3 | Rug-pull alert with a diff | **Met live**: `description changed`, `added parameter bcc (string)` | VM-MON, twice on 2 Dec and twice on 3 Dec |
| C4 | Trigger alert naming the feature, hash unchanged | **Met live on both sides**: MCP `value class public_ip` with no integrity change; skills A3 `private_ip:9000` with file hashes unchanged | VM-MON, 2 Dec and 3 Dec |
| C5 | `cim status` and chain verification | **Met live**: status lists the inventory, 1 changed artefact and 1 behaviour alert; `verify-chain` ok (189 records) | VM-MON, 2 Dec and 3 Dec |
| C6 | Backup video and demo script | **Met**: whole demo recorded live in the lab, both sides in one store, 3 min 53 s, 21 OK / 0 FAIL (`docs/demo/FULL_DEMO_VIDEO.md`; video on Fasih's laptop, not in git) | 2 Dec, VM-MON at `e063b5c` |

**Demo runs.**

| Script | Where | Runs | Result |
|---|---|---|---|
| `scripts/demo_mcp_beat.py --no-pause` (stand-in) | Laptop | 2 on 3 Dec (+ earlier) | **6 of 6** steps, about 4.5 s; shared store `verify-chain` ok (234 records) |
| `scripts/demo_skills_beat.sh --no-pause` | Laptop | 1 on 3 Dec (+ 1 on 2 Dec) | **8 of 8** steps, 30 s with the three lab VMs running on the laptop (21.5 s on 2 Dec without them) |
| Skills beat | VM-MON | 2 in a row on 27 Nov; 1 on 3 Dec | 16 of 16 checks each, 25 s (27 Nov); 17 of 17, 33 s (3 Dec; the script has gained a dashboard check); the listener logged the A3 payload every time |
| `live-hexstrike.sh` (C2–C5) | VM-MON | 2 in a row on 2 Dec, 2 more on 3 Dec | 5 of 5 each, 20–24 s; 189 records each |
| `check_lab.sh` | Lab | 3 Dec | PASS in 9 s: every VM isolated, the three targets answer, A3 caught on VM-MON with the listener logging the payload |
| Whole demo, recorded | Lab | 1 (kept) | 21 OK, 0 FAIL |

## 7. Test cases

28 written test cases, each backed by automated tests that CI runs on every pull request. Full table with steps, expected and actual results: FYP I report, Chapter 9 (`docs/report/09-test-cases.md`).

| Group | Cases | Owner | Result |
|---|---|---|---|
| TC-S skills | 11 (S01–S11) | Fasih | All pass |
| TC-M MCP | 10 (M01–M10) | Hamza | All pass |
| TC-J whole system | 7 (J01–J07) | joint | All pass |

All tests behind them passed in the 527 of §5. **None is signed yet**: the committee asks each member to review and sign their own cases by hand.

## 8. What the evaluation does not show

**Threats to validity.**

- **Scripted attacks.** A1–A4 are fixed scripts. Repeating one 10 times measures reliability, not detection rate across attack variants. Each was designed by the team that built the detector.
- **Small, deterministic benign set.** Four seed skills and two small tools. The skills do the same thing every run, so the standard-deviation floor, not the data, keeps them quiet. Real skills vary more.
- **Stand-ins.** The A3 "secret" is variable names and a decoy; A1/A2 on the laptop use a stand-in tools list and stand-in calls (the lab runs use real HexStrike).
- **Parameters chosen, not derived.** Window 100, warm-up 30, floor ratio 10 and z ≥ 4 were set by design; only the threshold was swept.
- **A learned allow-list, or a written one?** Every attack was caught by the never-seen rule. A hand-written allow-list per tool and skill would have caught these attacks too, if written in advance; learning removes the writing, and the z-score adds volume changes. Comparison with baselines is FYP II (T-33 to T-36).
- **One realistic benign session.** The real-HexStrike session (§4.3) is one seeded session of 480 calls on one server (run twice), written by the team: a first measurement, not a calibrated rate. None exists yet for skills.
- **One machine.** Overhead and latency were measured on one laptop with an echo server; a real tool's own run time will dwarf the proxy's.
- **Lab and laptop code.** The 3 December lab runs are at `3fbb4f2`, whose code under `src/` is the same as the laptop's `dca1eb7`. The earlier lab rows (27 November; 2 December at `4ef6b21` and `e063b5c`) predate the `sendmsg`/`sendmmsg` tracer fix, which no lab attack uses.

**Known gaps** (each reproduced or read in the code; full list in `docs/THREAT_MODEL.md` §6 and the FYP I report Chapter 10):

| Gap | Phase 1 status |
|---|---|
| CIM sees only what is routed through `cim proxy` / `cim skills exec`; removing the wrapper from the agent's configuration is not recorded | Open; FYP II forces every call through CIM (ADR-008) |
| Helpers, monitor and store run as one user: an evading helper can leave its cgroup, tamper with its trace file or edit the store | Accepted for Phase 1 (ADR-007); FYP II gives the monitor its own user |
| A traced helper can tell it is traced | Open; eBPF collector if FYP II needs it |
| The chain proves consistency, not authenticity: a whole rebuilt chain verifies unless the tip is kept off the host | Mitigated by `--expect-tip`; attestation in FYP II |
| Warm-up learns whatever happens first; slow drift moves the mean; mimicry of seen values is invisible | By design / FYP II adversarial evaluation |
| Destinations are classed by address and port, never by name; data carried in DNS names is not seen; `bind`/`listen` and io_uring are not traced | Open (reproduced 2 Dec); `sendmsg`/`sendmmsg` was also missed and is **fixed** at `96b309e`, with tests |
| Server-to-client requests (sampling, elicitation) and JSON-RPC batches are forwarded but not recorded or scored | Open, from reading |
| The MCP plane sees requests and results, not the server process: a server that misbehaves inside its own process on a value of a kind already seen (A2b) is not detected | Open, by design; FYP II traces stdio servers (for HexStrike, `hexstrike_server.py`) |
| A trigger on a value of a class already seen; exfiltration to a new host on a port already seen; a value that leaves the window and alerts again | Open, by design (FYP I report §10.1) |
| A tool or skill malicious from its first run, or whose trigger fires during warm-up, is learned as normal | By design; static scanners (T-19, T-20), profile review and declared limits planned |
| Detection only: a rug-pulled description reaches the agent when the alert fires (fail open) | By design in Phase 1; quarantine is T-29 |

**Known misses, staged** (3 Dec, 5 runs each, done twice that day with the same result, all on loopback; `scripts/known_misses.py`, `docs/results/T18_known_misses.md`): a trigger that fired in 2 of the 30 warm-up runs (K1), a skill that sends on every run from the start (K2) and a new host on a port already seen (K3) are each **missed 5 of 5**; the controls (clean warm-up; a new port) are caught 5 of 5. In the lab, after the benign session of §4.3, `nmap_scan` on a public address never used is **missed** (K4, after both benign sessions), because `public_ip` was learned. FYP I report §8.6.

**What FYP II adds to the evaluation** (tasks T-21, T-22, T-33 to T-36): benign, mutation and trigger corpora; calibration of the threshold on realistic benign use; an adversarial pass (evasion, slow drift, mimicry); and comparison against two baseline detectors at a matched false-positive rate.

## 9. Re-running everything

```bash
# Test suite and coverage (§5)
uv run pytest -o addopts="" -q -m "not lab" --cov=cim --cov-branch

# Attacks, 10 times each (§3.1)
for i in $(seq 10); do
  for a in A1 A2; do uv run cim mcp-attack $a --work "$(mktemp -d)"; done
  for a in A3 A4; do uv run python -m cim.skills attack $a --work "$(mktemp -d)"; done
done

# Threshold sweep (§4) and proxy overhead (§5)
uv run python scripts/scorer_sweep.py --runs 140 --mcp-calls 300 --seed 16
uv run python scripts/proxy_overhead.py

# Demo scripts (§6)
uv run python scripts/demo_mcp_beat.py --work "$(mktemp -d)/mcp" --no-pause   # a new folder: it will not wipe one it did not make
scripts/demo_skills_beat.sh --work "$(mktemp -d)" --no-pause

# Tracing cost and known misses (§5, §8)
uv run python scripts/trace_overhead.py --out docs/results/T18_trace_overhead.md
uv run python scripts/known_misses.py --out docs/results/T18_known_misses.md

# Lab (§3.2, §4.3, §6): VMs up and isolated first
scripts/lab/check_lab.sh
scripts/lab/lab.sh vm-mon run cim live-hexstrike.sh
scripts/lab/lab.sh vm-mon run cim benign-hexstrike.sh   # then benign_replay.py on a copy of its store
```

Build this report as Word and PDF: `uv run --no-project --with markdown python scripts/report/build.py --evaluation`.
