# Ask Fasih: choose the FYP II learned-detector package (and what to start now)

**From:** Hamza  
**Date:** 4 December 2026  
**Full report:** [`docs/FYP2_LEARNED_RUNTIME_IDS.md`](FYP2_LEARNED_RUNTIME_IDS.md) (methods, citations, risks, architecture)

The advisor said FYP I is not novel enough and asked about using a model / fine-tuning. The report argues the novelty for FYP II is a **learned runtime IDS on CIM’s dual-plane hash-chained traces**, not another policy gateway. Please read the report and **choose**.

---

## What I need from you

Reply in your `CONTEXT.md` section (and a PR comment) with:

### 1. Core detector (pick one)

- [ ] **A** — SENTINEL-style label-free sequence model (recommended default)  
- [ ] **B** — AegisMCP-style graph detector  
- [ ] **A+B**  
- [ ] **A+F first** — content embeddings ablation, then A  

### 2. Fine-tune / LoRA step guard (Option D)

- [ ] In FYP II scope now  
- [ ] Later  
- [ ] No  

### 3. Skills syscall LM (Option E)

- [ ] Yes  
- [ ] Later  
- [ ] No  

### 4. Early FYP II product work (so ML is possible) — please choose **more** of this now

Doing the learned detector in FYP II means we must also complete a real slice of FYP II product work **now** (or right after the FYP I presentation). Otherwise there is no training distribution and nowhere for a model verdict to act. Default package in the report §7.3:

| Do soon | Item |
|---|---|
| P0 | Trace export schema from the store |
| P0 | Benign + attack corpus runner (lab + AgentDrift/AgentDojo) |
| P0 | Pluggable scorer API (rules / content / sequence / graph) |
| P1 | **FYP-38 slice:** auto-disconnect / quarantine hook on verdict |
| P1 | **FYP-37 slice:** force demo/eval traffic through CIM |
| P1 | Off-host tip / `--expect-tip` in eval |
| P2 | Scanner → trust prior stub |

Please pick **at least the P0 trio + one P1** (preferably both FYP-37/38 slices). If you can take more, add it:

- [ ] **Accept default package (P0+P1+P2 as above)** — recommended  
- [ ] Accept default **plus** more early work: _______________  
- [ ] Accept with these drops: _______________  

### 5. Defer (recommended)

Desktop app (FYP-36), Hyperframes video (FYP-40), cloud, monitor-as-own-user — until the first detector ablation table exists. Tick if you agree, or say what you still want earlier:

- [ ] Agree to defer  
- [ ] I still want earlier: _______________  

### 6. Anything else for FYP II

Add freely — and if you want **more** of FYP II started early (beyond §4), list it so Hamza can schedule MCP-side help. Hamza will align once you choose.

---

## Why some FYP II work must start now

Without P0–P1, there is no versioned training distribution and nowhere for a fine-tuned guard to act (`allow_call` is still always true). The report §7 explains this with references to OWASP MCP08 and the AgentDrift result that surface rules miss ~half of injection trajectories.
