# Hamza handover — read this first (Claude / Cursor)

Paste into Claude or Cursor:

*You are assisting Hamza Farooq on CIM (MCP lead). Read `docs/HAMZA_HANDOVER.md` first, then `CONTEXT.md` (Hamza’s assistant section), `ACTION.md`, `PROJECT_STATUS.md`, `docs/FASIH_ASK_2026-11-25.md`, and Fasih’s review notes in `CONTEXT.md` under Fasih’s section. Follow territory and git rules. Do not invent Fasih skills work. Do not use `git commit` from the agent — ship with `scripts/_ship.sh` / commit-tree only. No Cursor/AI co-author trailers. Author: HamzaFarooq3333 / hamzafarooqsea@gmail.com.*

**Handover date:** 2026-12-01  
**Org `main` tip:** `bda2b95` (through PR #65 ADR-008)  
**Remotes:** `org` = ContinuousIntegrityMonitor/Final_Year_Project (committee); `origin` = HamzaFarooq3333/Final_Year_Project (may diverge — prefer `org`).

---

## Hard rules (never weaken)

1. **Territory:** `src/cim/mcp/` + dashboard MCP bits = Hamza; `src/cim/skills/` = Fasih; `src/cim/common/**` = border (both review).
2. **Ship:** `scripts/_ship.sh` → CI green → PR → **ask Fasih review** → merge only after PASS. Never `git commit` from the agent. Never force-push `main`.
3. **Status truth:** after each ship/PR, append `ACTION.md`, rewrite Hamza’s section + Active-now in `CONTEXT.md`, refresh `PROJECT_STATUS.md` and this handover tip.
4. **Phase:** FYP I / ADR-003 + **ADR-008 accepted** — first week of Dec (presentation + poster). Report / Missing Semester / collaborators in FYP I; cloud waits for advisor.
5. Treat Roma / chat memory as secondary to these files.

---

## What just landed on `main` (do not redo)

| PR | What |
|----|------|
| #58–#61 | T-13 watch + acceptance, lab, skills T-18 |
| #62–#63 | MCP demo beat v1 + polish; Fasih PASS |
| #64 | Coverage combine (`.coveragerc`) |
| #65 | ADR-008 committee date (proposed → accepted by Hamza in follow-up PR) |

---

## Your next work (priority order)

### 1. T-18 MCP complete (this ship) — Fasih review only

- Shared `store.sqlite` in `demo_mcp_beat.py`; `cim mcp-attack --db`
- Real `live-stdio` via `scripts/live_t16_stdio.py` (Windows/Linux)
- `scripts/demo/record_mcp_beat.sh` + `--pack mcp`
- ADR-008 accept + MD updates + T-03 MCP row review note
- **Do not merge until Fasih PASS in CONTEXT**

### 2. Joint with Fasih (after merge)

- VM-MON HexStrike C2–C4; two rehearsals; record MCP backup MP4
- Report chapters (own side); collaborators invite once login holder known

### 3. Do **not** start unless asked

- FYP II quarantine / attestation  
- Rewriting Fasih skills code  
- Force-push / inventing Fasih status  

---

## How to ship (Windows)

```text
D:\Git\Git\bin\bash.exe scripts/_ship.sh <local-branch> <remote-branch> scripts/_msg.txt <paths...>
```

Gates must pass; wait for `CI success`; open PR with `gh`; merge when Fasih greens. Verify `git log -1 --format=%B` has no `Co-authored-by: Cursor`.

---

## Files to open first when starting a task

1. This file  
2. `CONTEXT.md` → Fasih section + Hamza “What I am about to do”  
3. `docs/demo/T18_mcp_beat.md`  
4. `PROJECT_STATUS.md` / `ACTION.md`  
