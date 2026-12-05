# 9. Test cases

*Owners: Fasih for TC-S (skills); Hamza for TC-M (MCP); joint for TC-J (whole system). Drafted with an AI assistant from the acceptance tests in `progress/tasks/` and the test suite in `tests/`. As the committee requires, **each member reviews and finalises their own cases by hand** and signs the "Reviewed by" column. A case is not final until it is signed.*

## 9.1 How to read the table

- **Steps** say what a person does; the **automated test** named under each case does the same thing and is what CI runs on every pull request.
- **Actual** is the result of running that test, or the command named, on the development laptop (Fedora 44, Python 3.12): on **2 December 2026** at the code of PR #66 and at commit `96b309e`, and again on **3 December 2026** at commit `dca1eb7` on `main`. All 51 automated tests behind these 28 cases passed each time (`pytest` on the list in §9.5: 213 tests, all passed, on 3 December), and both demo scripts passed.
- A case marked **lab** also ran on the isolated lab VMs on the date given.
- **Reviewed by:** as the committee requires, each member reviews and finalises their own cases by hand and signs this column (Muhammad Fasih Ud Din the TC-S cases, Muhammad Hamza Farooq the TC-M cases, both the TC-J cases). A case is not final until it is signed.

## 9.2 Skills side (TC-S)

| ID | Purpose | Steps | Expected | Actual | Reviewed by |
|---|---|---|---|---|---|
| TC-S01 | Inventory of every installed skill | Run `cim inventory` on the 15-skill corpus | 15 skill baselines; every file hash equals `corpora/skills/MANIFEST.json` | Pass: 15 baselines, hashes match the manifest. *Test:* `test_corpus_inventory_matches_the_corpus_manifest`. **Lab** 27 Nov: 15 skills on VM-MON | |
| TC-S02 | A one-byte edit is detected and attributed | Baseline; change one byte in one skill file; `cim sweep` | Exactly one `integrity` record, under that skill, naming the file | Pass. *Test:* `test_one_byte_edit_flags_exactly_that_artefact` | |
| TC-S03 | A change is reported once | Edit a file; sweep three times | One record, not three | Pass. *Test:* `test_a_change_is_reported_once` | |
| TC-S04 | The watcher records an edit within seconds | Start `cim skills watch`; edit a skill file | A record within 5 s (inotify), or within one sweep interval with notifications off | Pass on both paths. *Tests:* `test_edit_is_recorded_within_five_seconds_via_notifications`, `test_edit_is_found_within_the_interval_without_notifications` | |
| TC-S05 | No false integrity events | With the watcher running, read every file; rewrite one with identical content | No record | Pass. *Tests:* `test_reading_files_produces_no_event_and_no_extra_sweep`, `test_rewriting_identical_content_produces_no_event` | |
| TC-S06 | A traced run sees everything the helper does | Run a helper that starts a grandchild, writes a file and opens a socket | Process, write and connection all attributed to the skill | Pass. *Test:* `test_spawn_write_and_socket_are_all_attributed_including_a_grandchild` | |
| TC-S07 | Short-lived processes and refused connections are not missed | Run a helper whose child lives about 1 ms and whose connection is refused | Both recorded | Pass. *Test:* `test_a_millisecond_child_and_a_refused_connection_are_not_missed` | |
| TC-S08 | `cim skills exec` is transparent and records the run | `cim skills exec <skill> -- <helper> <args>` | The helper's output and exit code unchanged; one `behaviour` record | Pass. *Test:* `test_output_and_exit_code_pass_through_and_the_run_is_recorded` | |
| TC-S09 | Nothing runs outside a skill, and nothing runs untraced | Ask `exec` to run a script outside the skill's folder; then run with no tracer available | Both refused before anything runs | Pass. *Tests:* `test_a_script_outside_the_skill_or_not_a_helper_is_refused`, `test_without_scope_or_tracer_it_stops_and_never_runs_untraced` | |
| TC-S10 | **A3:** a trigger is caught while the files are unchanged | `cim skills attack A3` (30 warm-up runs, then the trigger word) | `skill_behaviour_drift` naming `destinations` never seen; no file change recorded | Pass. *Test:* `test_a3_alerts_on_behaviour_while_the_files_stay_the_same`; 10 of 10 runs on 25 Nov, on 2 Dec and on 3 Dec. **Lab** 27 Nov and 3 Dec: alert `private_ip:9000`, listener logged 148 bytes from VM-MON | |
| TC-S11 | **A4:** an honest update does not raise a behaviour alert | `cim skills attack A4` | Two `integrity` records (the update); no behaviour alert | Pass. *Test:* `test_a4_update_is_a_file_change_and_not_a_behaviour_change`; 0 alerts in 10 of 10 runs on 25 Nov, on 2 Dec and on 3 Dec | |
Widths: 9 14 19 17 30 11
Table: Test cases: skills side (TC-S)

## 9.3 MCP side (TC-M)

| ID | Purpose | Steps | Expected | Actual | Reviewed by |
|---|---|---|---|---|---|
| TC-M01 | Inventory of every tool, with stable digests | `cim inventory` on the recorded HexStrike tools list; read it twice | 150 tools stored with digests; the digests do not move between reads | Pass. *Tests:* `test_full_hexstrike_inventory_stored`, `test_digests_stable_across_rereads`. **Lab** 27 Nov: 150 tools through `cim proxy` on VM-MON | |
| TC-M02 | The proxy captures every call, in order, without changing it | Replay 100 scripted calls through `cim proxy` | 100 of 100 recorded in order; client output byte-identical to the server run directly | Pass. *Test:* `test_scripted_replay_logs_100_calls_in_order` | |
| TC-M03 | The proxy adds little delay | 60 calls proxied vs direct | p95 added round-trip latency ≤ 50 ms | Pass. *Test:* `test_added_latency_p95_under_50ms` | |
| TC-M04 | Fail open: a malformed frame still reaches the client, and is recorded | Server sends invalid JSON, invalid UTF-8 and a non-object | Each frame forwarded unchanged; one `proxy_malformed_frame` alert each | Pass. *Test:* `test_malformed_frames_are_forwarded_and_alerted` | |
| TC-M05 | A real MCP client works through the proxy | Official SDK client: initialize, list tools, call a tool, through `cim proxy` to an SDK server | The session completes; the calls are recorded | Pass. *Test:* `test_real_mcp_client_session_through_proxy` | |
| TC-M06 | **A1:** a rug pull is caught and named | Pin a clean list; serve the backdoored list | `integrity` records naming `nmap_scan` and the added parameter `bcc`; a benign re-read records nothing | Pass. *Tests:* `test_backdoor_names_tool_and_parameter`, `test_benign_reread_fires_nothing`, `test_a1_rug_pull_records_schema_drift` | |
| TC-M07 | **A2:** a trigger tool is caught while its definition is unchanged | `cim mcp-attack A2` (30 warm-up calls with private addresses, then a public one) | `mcp_behaviour_drift` naming `value_class` never seen: `public_ip` | Pass. *Test:* `test_a2_trigger_writes_behaviour_alert` | |
| TC-M08 | Live trigger through a real client and the proxy | `scripts/live_t16_stdio.py`: 35 calls to `shout`, then one holding a private IP | `mcp_behaviour_drift` naming `private_ip`; chain valid | Pass. *Test:* `test_demo_mcp_beat_live_stdio`; also run by hand on 2 Dec and inside the MCP beat on 3 Dec | |
| TC-M09 | The HTTP gateway captures and protects tokens | Route a client through `cim http-gateway`; start a route that injects a token without a gateway token; send `Origin: null` | Calls recorded; the gateway refuses to start; the request is refused | Pass. *Tests:* `test_gateway_records_list_and_call`, `test_h1_refuses_start_when_authorization_env_without_gateway_token`, `test_h1_origin_null_and_non_json_post_are_refused` | |
| TC-M10 | **Live C2–C4 against real HexStrike (lab)** | On VM-MON: `scripts/lab/lab.sh vm-mon run cim live-hexstrike.sh` | 150 tools pinned; 30 of 30 `nmap_scan` calls on VM-TGT captured; `mcp_behaviour_drift` naming `public_ip` with no integrity change; schema drift naming `nmap_scan` and `bcc`; chain valid | Pass, 5 of 5 checks, twice in a row on 2 Dec and again on 3 Dec (20–24 s each). **Lab** | |
Widths: 9 14 19 17 30 11
Table: Test cases: MCP side (TC-M)

## 9.4 Whole system (TC-J, joint)

| ID | Purpose | Steps | Expected | Actual | Reviewed by |
|---|---|---|---|---|---|
| TC-J01 | The pipeline end to end (T-13 acceptance) | `cim init`, `cim inventory`, `cim watch`; 5 skill runs and 5 MCP calls; edit one skill; `kill -9` the watcher and edit another; stop | Correct inventory and 0 alerts after the 10 operations; exactly 1 changed artefact after the edit; the watcher restarted, the restart recorded, the second edit recorded once; chain valid | Pass, about 10 s. *Test:* `test_the_pipeline_end_to_end` | |
| TC-J02 | One tampered artefact is one finding | Change one skill (several files) and one tool (several fields); `cim status` | Each counted as one changed artefact, listed with all its changes | Pass. *Tests:* `test_one_tampered_skill_is_one_finding`, `test_a_rug_pull_on_one_tool_is_one_finding` | |
| TC-J03 | A stopped or hung collector is restarted, and a stopped monitor is reported | Kill a child; stop a child's heartbeat; stop `cim watch` and run `cim status` | Restarted with back-off; the hung child killed and restarted; `status` exits 2 | Pass. *Tests:* `test_a_child_that_exits_is_restarted_with_backoff`, `test_a_child_whose_heartbeat_stops_is_killed_and_restarted`, `test_status_exit_2_when_the_monitor_stopped` | |
| TC-J04 | Tampering with the history is detected | Edit a payload, re-date a record, move it to another artefact, rename an artefact; then cut the newest records and check against the old tip | `verify-chain` exits 1 for each edit; the cut chain is caught by `--expect-tip` / `--min-count` | Pass. *Tests:* `test_edited_historical_row_breaks_chain`, `test_redate_breaks_v2_chain`, `test_move_breaks_v2_chain`, `test_rename_artefact_breaks_v2_chain`, `test_cli_catches_a_chain_that_was_cut_short` | |
| TC-J05 | Both sides can write one store at once | Four processes append at the same time | The chain stays whole | Pass. *Test:* `test_four_processes_writing_at_once_keep_the_chain_whole` | |
| TC-J06 | The scorer is quiet during warm-up and on benign use, and repeats alerts | 29 observations; then 130 benign; then, after 60 benign, the same attack 5 times | No alert before 30; 0 alerts on benign; the repeated attack alerts every time | Pass. *Tests:* `test_no_alert_before_warmup`, `test_sys08_benign_after_warmup_quiet`, `test_a1_alerted_runs_stay_out_of_window`; sweep: 0 of 680 at z ≥ 4 | |
| TC-J07 | The December demo runs end to end | `scripts/demo_mcp_beat.py --no-pause all` and `scripts/demo_skills_beat.sh --no-pause` | MCP: all steps OK; skills: all steps OK, A3 alerts, A4 quiet, `verify-chain` ok | Pass on 3 Dec at `dca1eb7`: MCP 6 of 6 (about 4.5 s); skills 8 of 8 steps (30 s). **Lab** 2 Dec: the whole demo, both sides interleaved into one store with live HexStrike, recorded: 21 OK, 0 FAIL. **Lab** 3 Dec: the skills beat on VM-MON, 17 of 17 checks | |
Widths: 9 14 19 17 30 11
Table: Test cases: whole system (TC-J)

## 9.5 Re-running them

The automated tests behind every case:

```bash
uv run pytest -o addopts="" -q \
  tests/skills/test_skills_inventory.py tests/skills/test_skills_watcher.py \
  tests/skills/test_skills_collector.py tests/skills/test_skills_exec.py \
  tests/skills/test_skills_attacks.py tests/mcp/test_inventory.py tests/mcp/test_proxy.py \
  tests/mcp/test_drift.py tests/mcp/test_mcp_attacks.py tests/mcp/test_http_gateway.py \
  tests/common/test_store.py tests/common/test_watchdog.py tests/common/test_status.py \
  tests/common/test_scorer.py tests/sys/test_t13_pipeline.py
```

That runs every test in those files, a superset of the 51 named above. The whole suite (`pytest -m "not lab"`) had 527 passed, 0 failed and 0 skipped on 3 December 2026 at `dca1eb7`, the same as on 2 December at `96b309e`, and 540 passed on 4 December at `ad1de90` (13 tests added on 3 December for an unreadable store and the dashboard's offline state).
