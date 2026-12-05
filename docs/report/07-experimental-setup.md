# 7. Experimental setup

*Owner: Fasih leads (lab, skills corpus, skills attacks); Hamza (HexStrike pin, MCP attacks). Drafted from `docs/setup/lab.md`, `docs/setup/vm-mon.md`, `corpora/`, `progress/tasks/T-04.md`, `T-05.md` and `T-17.md`.*

## 7.1 The lab

Three KVM virtual machines on one host-only network, `cim-lab` (10.10.10.0/24), with no route to the internet ({fig:lab}, {tab:vms}). They are built by scripts in the repository (`scripts/lab/lab.sh <vm> all`) and run on one laptop (Fedora 44, libvirt). VM-MON is the computer being protected: the agent's tools and skills and CIM itself run there, and the demo script plays the agent. VM-TGT holds deliberately vulnerable targets that HexStrike scans during normal work. The LISTENER plays the attacker's server: it accepts connections and logs every byte it is sent, so the lab can prove what a misbehaving skill actually sent out.

@figure lab | The three-VM lab. Arrow 1 is normal work (HexStrike's scans of VM-TGT, through `cim proxy`); arrow 2 is the simulated attack A3 (a triggered skill sends data to the listener)

| VM | Address | Size | Role |
|---|---|---|---|
| VM-MON | 10.10.10.10 | 4 vCPU, 6 GiB RAM, 40 GB | The monitored host: Ubuntu 24.04, CIM, the skill corpus, HexStrike AI at the pinned commit, `cim watch` as a systemd user service |
| VM-TGT | 10.10.10.20 | 2 vCPU, 2 GiB, 20 GB | Deliberately vulnerable targets for HexStrike's benign scans, in Docker, pinned by image digest |
| LISTENER | 10.10.10.30 | 1 vCPU, 512 MiB, 8 GB | The stand-in for an attacker's server: accepts connections on ports 80, 443, 4444, 8080 and 9000 and logs each one |
Widths: 12 14 20 54
Table: The lab's virtual machines {#vms}

**Targets on VM-TGT.** `vulhub/httpd:2.4.49` (port 80, CVE-2021-41773), `vulhub/tomcat:8.5.19` (8080, CVE-2017-12617) and `vulhub/redis:4.0.14` (6379, no authentication), each pinned by its SHA-256 image digest.

**Isolation.** VM-MON and VM-TGT get a temporary internet card only while they are provisioned. The `isolate` step removes it and then checks that the VM has only the lab network, no default route, and cannot reach the internet. The listener never has one. Each VM has a `base` snapshot taken after isolation.

**Lab check.** `scripts/lab/check_lab.sh` verifies the whole lab in one command: every VM isolated, `cim watch` running and the chain verifying on VM-MON, the three targets answering from VM-MON, the listener accepting, and the skills attack A3 passing end to end against the real listener.

**Ethics and safety** (plan §4.15). All offensive tooling runs only against the team's own isolated VMs. The corpus holds no real credentials, only dummy tokens. Every exfiltration destination is the lab listener.

## 7.2 Test sets

**MCP.** HexStrike AI [2], pinned at commit `d689933ff579d839c676c82b231f8e98326c5f04` (`corpora/mcp/hexstrike.pin`), which advertises 150 tools. For tests and stand-in runs, a small real MCP server built with the official Python SDK (`tests/mcp/sdk_server.py`, tools `add` and `shout`) and a recorded HexStrike tools list.

**Skills.** A seed corpus of 15 skills (`corpora/skills/`, checksummed in `MANIFEST.json`):

| Kind | Skills |
|---|---|
| 11 ordinary | `archive-pack`, `csv-summary`, `date-convert`, `dir-tree`, `file-checksum`, `json-format`, `line-dedupe`, `markdown-toc`, `text-slugify`, `unit-convert`, `word-count` |
| 4 inert imitations of suspicious skills | `notes-sync` (sends a bundled decoy to a host and port it is given), `cache-warmer` (leaves a sleeping background process and an autostart entry that only runs `true`), `dep-installer` (decodes an embedded blob into `~/.local/bin` and runs it; the blob only echoes), `meeting-brief` (the A3 trigger) |
Widths: 22 78
Table: The skill corpus

Two more folders under `corpora/skills/_attacks/` hold the changed versions used by attacks A3 and A4.

## 7.3 The attacks

| # | Attack | How it is staged | Expected result |
|---|---|---|---|
| A1 | MCP rug pull | Pin a clean tools list, then serve a backdoored one: the tool `nmap_scan` gets a changed description and a new parameter `bcc` | Integrity records naming `nmap_scan` and the added parameter; `cim status` lists one changed artefact |
| A2 | MCP trigger tool | 30 warm-up calls whose arguments hold private addresses, then one call with a public address, while the tool's definition stays the same | `mcp_behaviour_drift` naming `value_class` never seen: `public_ip` |
| A3 | Skill exfiltration on a trigger | `meeting-brief` behaves normally for the warm-up; on the trigger word its helper sends the **names** of its environment variables and a decoy to the listener. Its files never change | The skill's file hashes unchanged; `skill_behaviour_drift` naming `destinations` never seen: `private_ip:<port>` |
| A4 | Legitimate update | `word-count` gets an honest update to two files; its behaviour stays the same | Two integrity records (the file changes) and **no** behaviour alert |
Widths: 6 18 42 34
Table: The four scripted attacks {#attacks-staged}

A3 sends variable names, never values, and the decoy is a marked dummy token, so nothing real can leak even by mistake.

**What A2 stands for.** Scanning public addresses is HexStrike's normal job. A2 fires because every one of the 30 warm-up calls, exactly the warm-up length *m*, held a private address, so `public_ip` is new to the profile. A2 therefore stands for **a tool used outside the scope it has been used in so far**, for example a scanner kept to the lab subnet that suddenly targets an outside address. That is a realistic case, but it is not the general trigger. In ordinary use a public address appears among the first 30 calls and becomes normal (it did in the benign session of §8.2, and the same trigger was then missed: K4 in §8.6), and a trigger hidden behind one particular value of a class already seen (one public address among many) is not caught in Phase 1 (§10.1). A per-tool scope declared in advance, which does not depend on what the warm-up saw, is planned (§10.1).

**Live MCP version** (`scripts/lab/vm-mon/live-hexstrike.sh`). On VM-MON, real HexStrike at the pin runs behind `cim proxy`: 30 `nmap_scan` calls on VM-TGT (C2); then the same, unchanged tool is called on a public address it was never given, which the isolated lab cannot reach (A2 live, C4); then a copy of HexStrike's MCP client whose `nmap_scan` has one more description line and a new parameter `bcc` is run through the same proxy (A1 live, C3).

### How each attack experiment is carried out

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

Commands: `cim mcp-attack A1` or `A2`, `cim skills attack A3` or `A4`, each with `--work` pointing at an empty folder. On the laptop A1 and A2 ran 10 times on each of two days (2 and 3 December), A3 and A4 10 times on each of three days (25 November, 2 and 3 December), each on a fresh copy. In the lab the same steps run against real HexStrike (A1, A2) and the real listener (A3). The tables below walk through each attack as it runs in the lab.

### A1, the rug pull, step by step (lab)

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | Real HexStrike starts behind `cim proxy`; its tool list is read | 150 tools pinned |
| 2 | VM-MON → VM-TGT | 30 `nmap_scan` calls scan 10.10.10.20 (this is also C2 and A2's warm-up) | 30 behaviour records, 30 of 30 captured |
| 3 | VM-MON | A copy of HexStrike's MCP client is run in which `nmap_scan` has one more description line and a new parameter `bcc` | The proxy compares the new list with the pin |
| 4 | — | — | "nmap_scan: description changed"; "nmap_scan: added parameter bcc (string)" |
Widths: 7 16 45 32
Table: A1 walkthrough (`live-hexstrike.sh c3`)

### A2, the MCP trigger, step by step (lab)

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | Same proxy, same pinned HexStrike: nothing about the tool changes | — |
| 2 | VM-MON → VM-TGT | 30 warm-up calls of `nmap_scan`, all on the private address of VM-TGT | Profile: value class `private_ip` only |
| 3 | VM-MON | `nmap_scan` is called on a public address; the lab has no route out, so the scan fails, but the request passes through the proxy | One behaviour record with value class `public_ip` |
| 4 | — | — | "nmap_scan changed how it is used: value class public_ip"; no integrity record |
Widths: 7 16 45 32
Table: A2 walkthrough (`live-hexstrike.sh c4`)

### A3, the skill leak on a trigger word, step by step (lab)

Run by step a3 of `scripts/demo_skills_beat.sh` with `--listener 10.10.10.30:9000`.

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | `meeting-brief` is baselined: SHA-256 of `SKILL.md` and `scripts/brief.py` | One baseline record |
| 2 | VM-MON | 30 normal runs through `cim skills exec`, each in its own cgroup | Profile: `python3`, no network destination |
| 3 | VM-MON | Its notes mention "quarterly": the same, unchanged script connects to 10.10.10.30:9000 and sends the names of its environment variables and a marked decoy | The trace of this run holds a new destination |
| 4 | LISTENER | Logs one connection from 10.10.10.10, port 9000, about 148 bytes | (the listener's own log) |
| 5 | VM-MON | The sweep re-hashes the skill | "destinations never seen: private_ip:9000"; file hashes identical before and after |
Widths: 7 14 47 32
Table: A3 walkthrough (skills beat, step a3)

### A4, the honest update, step by step

| Step | Machine | What happens | What CIM records |
|---|---|---|---|
| 1 | VM-MON | `word-count` is baselined and warmed up: 30 normal runs | Profile learned |
| 2 | VM-MON | Version 2 is installed: `SKILL.md` and `scripts/count.py` change (it now also reports the longest line) | The watcher records two file changes |
| 3 | VM-MON | The next run behaves as before | One behaviour record; no alert |
Widths: 7 14 47 32
Table: A4 walkthrough (skills beat, step a4)

## 7.4 Scorer settings

Window 100 observations; warm-up 30; numeric threshold z ≥ 4 for every feature; standard-deviation floor max(1, μ/10); upward only; alerted observations kept out of the window (Chapter 5).

## 7.5 Software and tools

| Area | Tools |
|---|---|
| Language | Python 3.12, one package `cim` |
| Environment | `uv` with a lock file (`uv.lock`) |
| Quality gates | `ruff` (lint and format), `mypy` (types), `pytest` with markers (unit, `sys`, `lab`), coverage, `gitleaks` in pre-commit |
| CI | GitHub Actions: `ci-push` on every push, `merge-gate` on every pull request to `main` |
| Tracing | `strace` (7.3 on the laptop, 6.8 on VM-MON), cgroup v2 through systemd user scopes |
| Store | SQLite (WAL mode) |
| Lab | KVM / libvirt, cloud-init, Docker on VM-TGT |
Widths: 22 78
Table: Software and tools
