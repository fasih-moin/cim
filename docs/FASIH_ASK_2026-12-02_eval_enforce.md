# Fasih ask: evaluation enforce — auto-disconnect + all calls through CIM (2026-12-02)

**From:** Hamza  
**To:** Fasih  
**Owner:** Fasih (implement + test). Hamza reviews the MCP side of your PRs.

ADR-008 put full product auto-disconnect / no-bypass in FYP II. **Hamza still wants a working evaluation demo of both behaviours now**, so the committee / evaluators can see them live. Treat this as an **evaluation enforce** slice (T-29 soft + T-18 facade), not the full desktop app.

---

## 1. Auto-disconnect (MCP + skills)

When suspicious behaviour is detected (integrity rug-pull **or** behaviour drift alert), CIM must **auto-disconnect** that MCP tool/server and/or that skill so further calls are refused until the operator acknowledges.

**Minimum for evaluation**

- Soft refuse on the next call after the alert (proxy / skills runner)
- Dashboard shows disconnected / paused clearly (not the old false “disconnected on any alert”)
- Disconnect (and later reconnect) written on the hash chain
- Demo path: trigger A1 or A2 (MCP) and A3 (skills) → call again → **refused** → show on board

Wire the existing proxy enforcement hook (`cim.mcp.proxy` T-29 stub) and the matching skills refuse path. Document the state machine in the PR.

---

## 2. Facade: every agent call goes through our layer

Cursor / Claude (and Codex if used) must use **our** interface so MCP tool calls and skill runs go through CIM (proxy / gateway / `cim skills exec`), get recorded, scored, and (after §1) can be refused.

**Minimum for evaluation**

- Documented Cursor (and Claude) config that points only at `cim proxy` / `cim http-gateway` / skills via CIM
- No “direct to HexStrike / direct helper” path in the evaluation setup
- Facade / acceptance tests that prove calls hit our layers

---

## 3. Tests Fasih must add and run (PASS required)

| ID | What |
|----|------|
| E1 | After MCP behaviour or integrity alert, next tool call through proxy is **refused**; chain has a disconnect (or refuse) record |
| E2 | After skills behaviour alert (A3), next `cim skills exec` of that skill is **refused** |
| E3 | Operator reconnect / release restores calls; recorded on the chain |
| E4 | Facade: MCP SDK (or Cursor-shaped) client configured only via CIM → every `tools/call` appears as a behaviour record in the store (count before/after) |
| E5 | Bypass check (negative): a call that does **not** go through CIM is **not** in the store; the evaluation runbook forbids that config |
| E6 | Dashboard shows disconnected state for the refused tool/skill during E1/E2 |

Also: `pytest -m "not lab"` green; a short runbook section under `docs/demo/` for the evaluation show (commands + expected board).

---

## 4. Out of scope for this PR

- Full desktop app (FYP-36)
- Hyperframes 5-min video (FYP-40)
- Monitor as its own Linux user / cloud

---

## 5. How to reply

Implement on a branch, open a PR with a `T-XX:` title, reply **PASS/FAIL** of E1–E6 in `CONTEXT.md` (Fasih’s section). Do not merge yourself if the PR touches Hamza MCP files without his review comment — or merge only after Hamza greens if he is offline and you already own the handoff.
