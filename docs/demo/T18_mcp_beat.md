# T-18: MCP part of the December demo (runbook)

- **Covers:** Hamza’s MCP beats (C1–C5 MCP half). Skills beats: [`T18_skills_beat.md`](T18_skills_beat.md).
- **Script (stand-in / laptop):** [`scripts/demo_mcp_beat.py`](../../scripts/demo_mcp_beat.py) — **one shared `store.sqlite`**: inventory → live-stdio (C2) → A1 → A2 → status.
- **Backup video (C6 MCP half):** [`scripts/demo/record_mcp_beat.sh`](../../scripts/demo/record_mcp_beat.sh) (stand-in path). Live HexStrike on VM-MON: section 6 (joint).

## 1. Decisions (Hamza, 2026-11-28; store wiring 2026-12-01)

| Question (skills runbook §2) | Decision |
|---|---|
| One store or two? | **One shared store on stage** (`<work>/store.sqlite`). `cim mcp-attack --db` appends A1/A2 into it. Skills script can take the same `cim.toml` when Fasih wires it. |
| Dashboard port | **MCP uses 8765** (default). Skills beat keeps **8766**. |
| Running order | **Accept Fasih’s interleaved minute marks** in `T18_skills_beat.md` §2. |

## 2. What the MCP beat shows

| Step | Audience sees | Criterion |
|---|---|---|
| `reset` | Fresh workspace + `cim.toml` pointing at HexStrike tools list | setup |
| `inventory` | `cim inventory --side mcp` baselines tools + pin into `store.sqlite` | **C1** (MCP) |
| `live-stdio` | Real MCP SDK client → `cim proxy` → SDK server; warm-up + `private_ip` drift | **C2** (laptop stand-in) |
| `a1` | Rug-pull into the **same** store; `cim status` shows **changed artefact** | **C3** |
| `a2` | Warm-up then trigger → `mcp_behaviour_drift` in the **same** store | **C4** |
| `status` | `cim status` (inventory + findings + alerts) + `verify-chain` | **C5** |

## 3. Laptop / CI rehearsal (stand-in)

```bash
# from repo root (Windows: .venv\Scripts\python.exe)
uv run python scripts/demo_mcp_beat.py --no-pause all
# or step by step (Enter between steps; type q to quit):
uv run python scripts/demo_mcp_beat.py reset inventory live-stdio a1 a2 status
```

Expect every step `OK` and a final `PASS: N/N steps`. Use `--allow-skip-live` only on hosts where the MCP SDK path cannot run (not for the staged demo).

## 3b. One board with the skills beat

`--db <store>` writes every step into another store instead of `<work>/store.sqlite`, such as the skills beat's, so one dashboard shows both sides. Running order and commands: [`T18_skills_beat.md`](T18_skills_beat.md) §4b. Rehearsed three times on 2026-12-02: all steps OK.

## 4. How Fasih should review / test this PR

1. `uv sync --all-extras`
2. `uv run ruff check src tests && uv run mypy src`
3. `uv run pytest -m "not lab" -q`  → full suite green
4. Focused:  
   `uv run pytest tests/mcp/test_mcp_attacks.py tests/mcp/test_dashboard_both_sides.py tests/mcp/test_mcp_polish.py -q`
5. Demo beat (real live-stdio, shared store):  
   `uv run python scripts/demo_mcp_beat.py --no-pause all`
6. Confirm `cim status --db <work>/store.sqlite` after the beat shows inventory **and** findings **and** a behaviour alert; `verify-chain` ok.
7. Optional: `cim mcp-attack A1 --work /tmp/a1 --db /tmp/shared.sqlite` then A2 with the same `--db`.

Reply **PASS/FAIL** in `CONTEXT.md` (Fasih’s section). **Hamza will merge only after your green signal.**

## 5. Polish already on main (#62–#65)

- Proxy/gateway Typer help: escape `\[…]`
- Gateway SIGTERM → clears heartbeat
- A1 report: `drift records:` wording
- Dashboard Alerts tile = MCP + skills; ADR-008 date PR merged

## 6. VM-MON live HexStrike (joint)

**Live C2–C5 in one command** (Fasih, 2026-12-02), from the laptop:

```bash
scripts/lab/lab.sh vm-mon run cim live-hexstrike.sh     # about 20 s; PASS 5/5
```

It starts HexStrike's server at the pin on VM-MON and, through `cim proxy` into a fresh demo store
(`~/demo-live/store.sqlite`, the operator store is left alone): **C2** 30 `nmap_scan` calls on VM-TGT,
all captured; **C4** the same unchanged tool on a public address it was never given →
`mcp_behaviour_drift` naming `public_ip` and no integrity change; **C3** a backdoored copy of
HexStrike's MCP client (`nmap_scan`: one more description line, a new parameter `bcc`) → schema drift
naming both; **C5** `cim status` and `cim verify-chain` on the demo store. Run twice in a row on
2026-12-02: PASS 5/5 both times. VM-MON needs `nmap` (in `provision-root.sh` since 2026-12-02).
Show it on the dashboard: `scripts/lab/vm_mon.sh ssh cim 'cd ~ && .local/bin/uv run --project cim cim dashboard --db demo-live/store.sqlite --port 8765'`
with the tunnel `-L 8765:127.0.0.1:8765`.

The older stand-in commands, on VM-MON as `cim`, with HexStrike at the pin and `cim watch` up:

```bash
# Prefer one shared store for the stage dashboard
cim inventory --side mcp   # C1 if not already done at provision
# C2 — live HexStrike tools/list / tool calls through cim proxy (lab scripts)
# C3 / C4 — real backdoored HexStrike or stand-in into the shared store:
cim mcp-attack A1 --work ~/demo/a1 --db <shared-store>
cim mcp-attack A2 --work ~/demo/a2 --db <shared-store>
cim status --require-watch
cim verify-chain --db <shared-store>
cim dashboard --db <shared-store>   # port 8765
```

## 7. C6 — backup video (MCP half)

```bash
# laptop or VM-MON checkout; output is never committed
scripts/demo/record_mcp_beat.sh
# default: ~/Videos/cim/T18_mcp_beat_backup.mp4
```

Stand-in C1–C5 for the tape. Joint HexStrike live recording stays with the rehearsal on VM-MON.

## 8. ADR-008 (Hamza, 2026-12-01)

Hamza **agrees** ADR-008: FYP I ends first week of December; report + Missing Semester + collaborators in FYP I; cloud waits for the advisor. Report split: each writes own-side chapters; shared chapters joint; one assembles. Collaborators / `fyp26_cim@gmail.com`: confirm offline who holds the login.
