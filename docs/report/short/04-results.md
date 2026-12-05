# 4. Results

*Owner: joint. The full tables are in `docs/report/08-results.md` and `docs/EVALUATION_REPORT.md`.*

This chapter reports what Phase 1 achieved: the attacks, the false alarms on benign use, the other measured properties, the staged misses, the end-to-end test cases and the limits that remain. Every number comes from a file in the project repository [18].

## 4.1 Attacks

| Attack | Runs | Result |
|---|---|---|
| A1 rug pull | 20 on the laptop (2 and 3 Dec); 4 in the lab on real HexStrike | Caught 20 of 20 and 4 of 4: `nmap_scan` description changed; added parameter `bcc` |
| A2 trigger tool | 20 on the laptop; 4 in the lab on real HexStrike | Caught 20 of 20 and 4 of 4: value class `public_ip` never seen; no integrity record |
| A3 skill leak | 30 on the laptop (25 Nov, 2 and 3 Dec); 6 in the lab to the real listener | Caught 30 of 30 and 6 of 6: destination `private_ip:9000`; file hashes unchanged every time |
| A4 honest update | 30 on the laptop | No false alarm in 30 of 30; the update recorded as two file changes |
Widths: 18 36 46
Table: Attacks: caught or not

Every attack was caught by the never-seen rule (3.1); the z-score fired only on injected changes in volume (six processes instead of one, a result three times the largest seen). The attacks are fixed scripts, so repeating one measures reliability, not how likely detection is across varied attacks.

## 4.2 False alarms on benign use

| Benign set | Observations scored | z ≥ 2 | z ≥ 3 | z ≥ 4 | z ≥ 6 |
|---|---|---|---|---|---|
| Seed sweep: four deterministic seed skills and two test tools (`scripts/scorer_sweep.py`) | 680 | 4 | 0 | 0 | 0 |
| A varied session on real HexStrike in the lab: 480 calls to six tools (`benign-hexstrike.sh`) | 300 | 15 | 3 | 3 | 3 |
Widths: 52 16 8 8 8 8
Table: Alerts on benign observations at each threshold {#benign}

The seed sweep shows that the gate works, not that z ≥ 4 is right for real use, because the seed skills barely vary. On the real server, 3 of 300 scored calls (1 %) alerted, all on `result_size`: a scan that found more than usual returned 3.3–3.6 KB against a median of 1.1–1.3 KB. Raising the threshold does not remove them, because a scanner's result size has a long tail; per-tool calibration is FYP II work.

## 4.3 Other measured properties

| Property | Result |
|---|---|
| Proxy overhead | +0.09 ms median, +0.50 ms at the 95th percentile per call (the requirement is ≤ 50 ms) |
| Proxy completeness | 100 of 100 calls recorded in order; the output byte-identical to the server run directly |
| Tracing overhead | +30 ms median per skill-helper run (15 helpers × 20 runs) |
| Integrity latency | A skill file edit recorded within 5 s (about 2 s in the lab) |
| Chain tamper | Editing, re-dating, moving or deleting a past record breaks `verify-chain`; a chain cut short is caught by `--expect-tip` and `--min-count` |
| Test suite | 540 passed, 0 failed, coverage 90.05 % (4 December 2026, commit `ad1de90`); `ruff` and strict `mypy` clean |
Widths: 22 78
Table: Other measured properties

## 4.4 Known misses

Phase 1 is built to catch the attacks above. The variants below were staged on purpose and are reported as misses (`scripts/known_misses.py`).

| # | Variant | Result | Why |
|---|---|---|---|
| K1 | The skill sends on the trigger word in 2 of its 30 warm-up runs, then once after | Missed 5 of 5 | The destination was learned in warm-up |
| K2 | Malicious from the start: sends on every run | Missed 5 of 5 | To a learned profile this is normal |
| K3 | A new host on a port already seen | Missed 5 of 5 | Both are `private_ip:P` |
| K4 | `nmap_scan` on a new public address after the benign session | Missed (2 of 2) | `public_ip` is already learned |
Widths: 6 50 16 28
Table: Known misses, staged

Each miss points at a fix in Section 4.6: a review of values that were rare in warm-up (K1), declared limits that do not depend on learning (K2), a finer destination feature (K3), and a per-tool scope declared in advance (K4).

## 4.5 Test cases

The 28 end-to-end test cases below cover the skills side (TC-S), the MCP side (TC-M) and the whole system (TC-J). Each is performed by a named automated test that CI runs on every pull request; the full steps and test names are in the repository (`docs/report/09-test-cases.md`). The results are from 2 and 3 December 2026 on the development laptop, and in the lab where marked; all pass. As the committee requires, each member reviews their own cases by hand and signs the last column; a case is not final until it is signed.

| ID | What it checks | Result | Reviewed by |
|---|---|---|---|
| TC-S01 | Inventory of every installed skill; hashes equal the corpus manifest | Pass; lab 27 Nov | |
| TC-S02 | A one-byte edit gives exactly one record, under that skill, naming the file | Pass | |
| TC-S03 | A change is reported once, not on every sweep | Pass | |
| TC-S04 | The watcher records an edit within 5 s, or within one sweep without notifications | Pass, both paths | |
| TC-S05 | Reading files or rewriting identical content records nothing | Pass | |
| TC-S06 | A traced run attributes a grandchild's process, write and connection to the skill | Pass | |
| TC-S07 | A millisecond-long process and a refused connection are both recorded | Pass | |
| TC-S08 | `cim skills exec` returns output and exit code unchanged and records the run | Pass | |
| TC-S09 | A script outside the skill, or a run without a tracer, is refused before it runs | Pass | |
| TC-S10 | A3 is caught while the files are unchanged | Pass 30/30; lab 27 Nov, 3 Dec | |
| TC-S11 | A4 raises no behaviour alert | Pass 30/30 | |
| TC-M01 | Inventory of every tool, with digests stable on re-read | Pass; lab 27 Nov | |
| TC-M02 | Every call captured, in order, byte-identical | Pass | |
| TC-M03 | The proxy adds at most 50 ms at the 95th percentile | Pass | |
| TC-M04 | Malformed frames are forwarded and each leaves an alert (fail open) | Pass | |
| TC-M05 | A real MCP client completes its session through the proxy | Pass | |
| TC-M06 | A1 is caught and names `nmap_scan` and `bcc`; a benign re-read records nothing | Pass | |
| TC-M07 | A2 is caught while the definition is unchanged | Pass | |
| TC-M08 | A live trigger through a real client is caught; the chain is valid | Pass | |
| TC-M09 | The HTTP gateway records calls and refuses unsafe tokens and `Origin: null` | Pass | |
| TC-M10 | Live C2–C4 on real HexStrike in the lab | Pass 5/5; lab 2 and 3 Dec | |
| TC-J01 | The pipeline end to end, including a killed watcher that is restarted and recorded | Pass, about 10 s | |
| TC-J02 | One tampered artefact counts as one finding, with all its changes | Pass | |
| TC-J03 | A stopped or hung collector is restarted; a stopped monitor makes `status` exit 2 | Pass | |
| TC-J04 | Every edit to the history is detected; a cut chain is caught by the tip | Pass | |
| TC-J05 | Four writers at once keep the chain whole | Pass | |
| TC-J06 | No alert before warm-up or on benign use; a repeated attack alerts every time | Pass; 0 of 680 | |
| TC-J07 | The December demo runs end to end | Pass; lab 2 Dec (video) and 3 Dec | |
Widths: 12 54 22 12
Table: The end-to-end test cases

## 4.6 Limitations of Phase 1

| Limit | Where it is addressed |
|---|---|
| CIM sees only what is routed through it; nothing forces the routing in Phase 1 | FYP II: every call and run through CIM, with no way around it |
| Helpers, monitor and store share one Linux user, so an evasive helper can leave its cgroup or edit its trace | FYP II: CIM and its store as their own user |
| The chain proves consistency, not authenticity: a full rebuild passes without an off-host tip | Automatic off-host tip export; remote attestation |
| Warm-up learns whatever happens first (K1, K2) | Static scanners at install; review of learned profiles; declared limits per tool and skill |
| A destination is `class:port`, so a new host on a port already seen looks the same (K3) | A finer destination feature, such as the host name |
| A trigger on a value of a class already seen (K4) | A per-tool scope declared in the configuration |
| The MCP plane sees requests, not the server process (A2b) | Trace a stdio server per call |
| A scanner's result size has a long tail (3 of 300 false alarms) | Thresholds calibrated per tool on realistic benign data |
| Detection only: a rug-pulled description reaches the agent | Quarantine at the proxy |
| A legitimate change in behaviour alerts on every later run | Re-baselining with provenance |
Widths: 55 45
Table: Known limits and where they are addressed
