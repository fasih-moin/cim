# T-18: the stage running order (live lab, both halves, one store)

What to type, in which order, on the presentation day. Both halves run live on the lab: real
HexStrike behind `cim proxy` on VM-MON, the skills beat with the lab listener, **one store and one
dashboard**. It is the order `scripts/demo/record_full_demo.sh` used for the backup video, split into
one command per step so the presenter can talk first and then press Enter.

**Dry run:** 3 Dec 2026 (night), VM-MON at `ca99d1c`, exactly as written here. Every step OK, about
52 s of machine time in all. Then the examiner requests in
[T18_live_requests.md](T18_live_requests.md) were tried on the same store, and each gave the result
listed there.

## Roles

| Who | Where | Types |
|---|---|---|
| Fasih | Terminal **A**, on VM-MON as `cim` | the `skills …` steps |
| Hamza | Terminal **B**, on VM-MON as `cim` | the `live …` steps |
| either | Terminal **C**, on the laptop | the pre-flight, the dashboard tunnel, the listener's log after A3 |
| — | Browser on the laptop | <http://127.0.0.1:8766>: one dashboard for both halves |

Everything runs on Fasih's laptop. Agree before the day whether Hamza types on it or Fasih types
while Hamza talks.

## Setup (about 20 minutes before; nothing on the projector yet)

1. Laptop on power. Sleep, screen lock and notifications off. No Wi-Fi needed: the lab is offline.
2. Terminal C, from the repository: start the lab, check it, and run the live HexStrike part once in
   its own throwaway store.

   ```bash
   for vm in vm-tgt listener vm-mon; do virsh --connect qemu:///system start "$vm"; done
   for vm in vm-tgt listener vm-mon; do scripts/lab/lab.sh "$vm" wait; done
   scripts/lab/check_lab.sh                                    # last line: check-lab: PASS
   scripts/lab/lab.sh vm-mon run cim live-hexstrike.sh </dev/null   # PASS: 5/5, about 20 s
   ```

3. Terminals A and B: `scripts/lab/vm_mon.sh ssh cim`, then paste this block into each. It only
   defines short names for the long commands. Type `type skills` to show an examiner what one
   stands for.

   ```bash
   cd ~/cim
   cim()    { ~/.local/bin/uv run --quiet --project ~/cim cim "$@"; }
   skills() { (cd ~/cim && scripts/demo_skills_beat.sh --work ~/demo --listener 10.10.10.30:9000 --origin vm-mon "$@"); }
   live()   { (cd ~ && STORE=$HOME/demo/store.sqlite WORK=$HOME/demo-live bash ~/cim/scripts/lab/vm-mon/live-hexstrike.sh "$@"); }
   sql()    { python3 -c 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); n=c.execute(sys.argv[2]).rowcount; c.commit(); print(n, "row(s) changed")' ~/demo/store.sqlite "$1"; }
   ```

4. Terminal A: a clean demo store. The operator's own store (`~/cim-data/`) is never touched.

   ```bash
   skills stop; rm -rf ~/demo-live; skills reset           # reset: OK
   ```

5. Terminal C: the tunnel to VM-MON's dashboard. Leave it running.

   ```bash
   ssh -i ~/.ssh/cim_lab_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=~/.cache/cim-lab/known_hosts \
     -N -L 8766:127.0.0.1:8766 cim@10.10.10.10
   ```

6. Large font in A and B, at least 120 columns. Ready but hidden: the slides and the backup video
   `~/Videos/cim/CIM_FYP1_demo_2026-12-02.mp4`.

## The run

Each step prints `OK` or `PASS` lines; the last line is what to look for. "Dashboard" is the page
after the step. Machine times are from the dry run.

| # | Who, where | Type | What it shows | Expect | Time |
|---|---|---|---|---|---|
| 1 | Fasih, A | `skills inventory` | C1, skills: every installed skill baselined; the dashboard starts | `OK 15 skills baselined, chain ok`. Now open the browser: 15 skills, "learning", **All clear** | 1 s |
| 2 | Fasih, A | `skills watch` | the watcher under its supervisor | `OK cim watch running, skills watcher running` | 1 s |
| 3 | Hamza, B | `live c2` | C1 + C2, MCP: real HexStrike through `cim proxy`, its tool list pinned, 30 `nmap_scan` calls on VM-TGT | `OK tools/list: 150 tools, pinned in the store`, `OK 30 of 30 calls captured`, `PASS: 2/2`. Dashboard: 150 MCP tools | 10 s |
| 4 | Fasih, A | `skills warmup` | C2, skills: 30 traced runs each of two skills; the profiles learn | `OK meeting-brief and word-count warmed up, no alert` | 18 s |
| 5 | Hamza, B | `live c4` | C4, MCP (A2): the unchanged `nmap_scan` on a public address it was never given | `alert: nmap_scan changed how it is used: value class public_ip`, `OK no integrity change`, `PASS: 2/2`. Dashboard: **Attention needed** | 9 s |
| 6 | Fasih, A | `skills tamper` | integrity: one helper file edited | `OK the watcher recorded the edit (within 2 s)`. Dashboard: `markdown-toc` in warning | 1 s |
| 7 | Fasih, A | `skills a3` | C4, skills (A3): a keyword makes a skill send data; its files are unchanged | `behaviour alert: … destinations never seen: private_ip:9000`, `OK file hashes identical before and after` | 2 s |
| 7b | either, C | `scripts/lab/lab.sh listener ssh labadmin 'sudo tail -1 /var/log/cim-listener/connections.jsonl'` | what the skill really sent: variable names and a decoy, never values | one line from `10.10.10.10`, port 9000, about 148 bytes | 2 s |
| 8 | Hamza, B | `live c3` | C3, MCP (A1): a backdoored HexStrike client, a rug pull | `drift: nmap_scan: description changed`, `drift: nmap_scan: added parameter bcc (string)`, `PASS: 1/1` | 9 s |
| 9 | Fasih, A | `skills a4` | control: a legitimate update | `OK the update recorded as two file changes`, `OK no behaviour alert after the update` | 2 s |
| 10 | Fasih, A | `skills status` | C5: both sides in one status, events, chain | `chain ok`, findings for MCP `nmap_scan` and the two skills, `2 behaviour alerts`, `status: OK` | 1 s |
| 11 | Fasih, A | `cim verify-chain --db ~/demo/store.sqlite` | the tip: **write the count and the tip down off the laptop** (phone or board) | `verify-chain: ok (N records) tip=…` | 1 s |
| 12 | Hamza or an examiner, A | `sql "UPDATE record SET kind = 'behaviour' WHERE kind = 'alert'"` then `cim verify-chain --db ~/demo/store.sqlite` | C5, "editing any past row breaks the chain": try to hide both alerts | `2 row(s) changed`, then `verify-chain: broken at record M: record_hash does not match the stored payload`. Dashboard turns red within 2 s: **Chain broken**, **Integrity broken** | 2 s |

Step 12 is the last thing done on this store, because the chain stays broken from then on. If
examiners want to try things on a clean store first, use
[T18_live_requests.md](T18_live_requests.md) between steps 11 and 12, and note the tip again just
before the store is handed over.

## If a step fails

Say what happened in one sentence, then use the first fix that applies. Do not debug on stage.

| Fails | Fix |
|---|---|
| Any `skills` step | The skills runbook's table ([T18_skills_beat.md](T18_skills_beat.md) §8): taken port → `skills --dashboard-port 8767 inventory` and tunnel `-L 8767:127.0.0.1:8767`; watcher dead → `cim watch` restarts it within about 2 s; `cim watch` not running → `skills watch`, then the step again; A3 with no alert → `skills warmup`, then `skills a3` |
| A `live` step | Run the same step once more. If it fails again, play that part of the backup video |
| Dashboard does not load | Terminal C: is the tunnel running? `bind: Address already in use` → another tunnel or a laptop dashboard holds 8766: stop it, or tunnel to 8767 and browse there |
| The page goes grey ("Board unreachable") | The dashboard process or the tunnel stopped. Restart the tunnel; if that is not it, `skills inventory` (safe to re-run) starts the dashboard again |
| Anything else, or a second failure | The backup video. If VM-MON itself is broken: `virsh --connect qemu:///system snapshot-revert vm-mon cim-ca99d1c`, then `scripts/lab/check_lab.sh` |

To start the whole run again from step 1: terminal A, `skills stop; rm -rf ~/demo-live; skills reset`
(about 1 s), then the steps again (about 1 minute of machine time).

## After the Q&A

Terminal A: `skills stop`. Terminal C: stop the tunnel (Ctrl-C), then shut the lab down:
`for vm in vm-mon vm-tgt listener; do virsh --connect qemu:///system shutdown "$vm"; done`.
