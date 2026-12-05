# FYP II research direction: learned runtime IDS on CIM traces

**From:** Hamza (MCP side)  
**To:** Fasih (to choose scope and own implementation order)  
**Date:** 4 December 2026  
**Status:** Proposal for FYP II. Not an instruction to start coding until Fasih picks options.  
**Companion ask:** [`docs/FASIH_ASK_2026-12-04_fyp2_direction.md`](FASIH_ASK_2026-12-04_fyp2_direction.md)

This document summarises a literature-backed path to answer the advisor’s concern that FYP I “does not solve a novel problem,” and the request to “use a model and fine-tune.” Every technical claim cites a public paper, standard, or repository. It also lists which FYP II product tasks should be started early so the ML work has real inputs and a place to hang enforcement.

---

## 1. Purpose

FYP I delivered Continuous Integrity Monitor (CIM): a dual-plane (MCP + skills) observe-only monitor with per-artefact pins, categorical behaviour scoring (never-seen values and z-scores), skill syscall tracing under cgroups, and a hash-chained evidence store [ADR-008](decisions/ADR-008-fyp1-committee-date.md). Related tools already provide scanners and policy gateways (MCP-Scan / Snyk Agent Scan, Cisco MCP Scanner, Microsoft MCP Security Gateway) [see FYP I report §2]. Pitching CIM only as “another proxy” is therefore weak.

FYP II should turn the **evidence plane we already built** into a **learned runtime intrusion detector** for agent tool and skill use, with optional enforcement. That is where current research and OWASP guidance are moving, and where fine-tuning a small model is justified.

---

## 2. Advisor feedback and the claimed gap

| Advisor point | Response grounded in sources |
|---|---|
| “Not novel” if CIM = MCP proxy / rules | Correct for gateways and SIEM rules alone. Microsoft’s MCP Security Gateway is policy-based (allow/deny, approval, rate limits, schema drift) [R17 in FYP I report; Microsoft AGT MCP Gateway tutorial](https://microsoft.github.io/agent-governance-toolkit/tutorials/07-mcp-security-gateway/). |
| Want a model / fine-tune | Feasible as a **detector or step guard on CIM traces**, not as replacing the whole monitor with a chat LLM. Published LoRA guards and sequence models target tool-call trajectories specifically (see §5). |
| What remains open | Scanners miss most generated malicious MCP servers; rug-pulls succeed at high rates; injection **sequences** need trajectory models; OWASP asks for immutable logs + behavioural baselines (§3). |

**One-sentence thesis for FYP II:**  
*From categorical never-seen / z-score rules on a dual-plane hash-chained store, to a learned trajectory / graph detector (and optional LoRA step guard), evaluated against public agent-security benchmarks and the CIM lab corpus.*

---

## 3. Evidence that the problem is not solved

### 3.1 Scanners and static audit leave a large hole

Wang et al. generate malicious MCP servers across twelve attack categories. **mcp-scan detected 4 of 120**; AI-Infra-Guard did better on some classes but remained incomplete, costly (~USD 0.50 and ~10 minutes per scan), and unstable because it relies on an LLM judge [[1]](#ref-1).

End-to-end MCP ecosystem attacks (tool poisoning, puppet attacks, rug pulls, malicious external resources) were demonstrated including upload to aggregator platforms and harmful local actions [[2]](#ref-2).

MCPSecBench reports **rug-pull attack success around 86.7%** across host/model trials in their playground [[3]](#ref-3).

McpSafetyScanner shows serious exploits (code execution, remote access, credential theft) against MCP-connected agents and offers a multi-agent **pre-deployment** audit, not a learned runtime IDS [[4]](#ref-4).

Descriptor-level attacks (poisoning, shadowing, rug pull) still produce unsafe tool invocations in a large fraction of trials even under layered descriptor defenses [[5]](#ref-5).

### 3.2 Standards now demand telemetry, baselines, and drift

- **OWASP Top 10 for Agentic Applications 2026** calls for immutable logs of tool invocations, monitoring of anomalous rates and **unusual tool-chaining**, pinning of tools by content hash, staged rollout, and rollback on hash or behavioural drift [[6]](#ref-6).
- **OWASP MCP Top 10 — MCP08 Lack of Audit and Telemetry** requires structured tamper-evident logs, SIEM integration, and **behavioral baselines** with anomaly detection [[7]](#ref-7).
- OWASP MCP Security Cheat Sheet: log invocations; feed SIEM; alert on new tools, admin queries, abnormal frequency [[8]](#ref-8).

CIM FYP I already implements a large part of the **telemetry / pin / chain** half. FYP II should implement the **learned baseline / anomaly** half that the standards name but scanners do not deliver.

### 3.3 Why categorical rules are not enough

A 2026 study of MCP tool-call attack detection finds **metadata-only** features plateau near **AUROC 0.64**, while **content embeddings** of arguments and responses push AUROC **above 0.89** (and often above 0.97 for tree ensembles on pooled embeddings). Self-supervised pre-training plus fine-tuning matches supervised training at full labels but does not beat it under matched architecture [[9]](#ref-9).

**AgentDrift** releases 12,536 synthetic trajectories with 71,024 step labels (benign, injection point, hijacked, failed injection). A surface-feature logistic regression recovers only **55.4%** of attacks (F1 0.647), and only **8.2%** of partial hijacks — nearly half the attacks require modelling the **behavioural sequence** [[10]](#ref-10).

These numbers justify moving beyond CIM’s current never-seen / z-score scorer for FYP II novelty.

---

## 4. Related FYP II product items (already decided)

From ADR-008 and [`docs/FASIH_OWN_2026-12-01.md`](FASIH_OWN_2026-12-01.md), FYP II already includes:

| Roma / plan id | Item |
|---|---|
| FYP-36 | Desktop app + HCI dashboard |
| FYP-37 | Cursor / Claude **no-bypass** agent bridge |
| FYP-38 | Fingerprints, version updates, **auto-disconnect / quarantine** (T-29) |
| FYP-40 | Hyperframes 5-minute video (after 36–38) |
| (ADR-008) | Monitor as own Linux user; cloud; full adversarial evaluation (T-33–T-36) |
| (plan) | Scanner fusion / trust score (T-19, T-20 historically) |

The ML direction does **not** replace these. It **depends** on a subset of them for training data and for acting on model verdicts (§7).

---

## 5. Candidate methods (what to implement — Fasih chooses)

### Option A — Label-free sequence detector (recommended core)

**SENTINEL** learns normal agent behaviour from **unlabeled benign** tool-call traces with a masked autoencoder over sequences, scores anomalies with Mahalanobis distance, and adapts to distribution shift with experience replay and elastic weight consolidation (**+16.4 AUROC** vs a static detector when the domain shifts). Training needs no attack labels [[11]](#ref-11).

**Map to CIM:** export hash-chained sessions from `store.sqlite` as traces (tool id, order, value classes, sizes, durations, skill id, egress). Pretrain on lab warm-ups; evaluate on A2/A3 and AgentDrift.

### Option B — Heterogeneous graph intrusion detection

**AegisMCP** builds streaming heterogeneous temporal graphs (agent, MCP server, tool, remote, file, session) and detects with GraphSAGE (+ SSL). Reported **AUROC 0.985**, AP 0.947; at **2% FPR**, recall **55.7%** of attack sessions. A light random-forest stage is competitive for edge screening [[12]](#ref-12).

**Map to CIM:** MCP destinations + skills file/egress edges already exist in observations. Windowed graphs over the store.

### Option C — Execution provenance / functionality graphs

**Agent-Sentry** derives benign / ambiguous / adversarial **functionality graphs** from control flow and data provenance (whether action-tool arguments come from the user prompt or from prior tool outputs) [[13]](#ref-13). Related work uses intent graphs and Mahalanobis identity fingerprints over tool frequency, parameter entropy, and timing [[14]](#ref-14).

**Map to CIM:** links injection → later exfil even when each call looks in-distribution for never-seen rules.

### Option D — Small LoRA step guard (“fine-tune” for the advisor)

Practical fine-tunes already published:

| Artifact | Method | Reported result | Stated limit |
|---|---|---|---|
| Qwen3-0.6B LoRA tool guard [[15]](#ref-15) | Binary harmful/benign on one step | F1 0.984 in-distribution | Red-team bypass rate 0.37 (Unicode/base64/OOD) |
| Decider-2B LoRA [[16]](#ref-16) | CONTINUE / ASK / BLOCK; AgentDojo-derived data; ~87 min on RTX A6000 | Acc ~0.80 on seen/unseen tools | “Not a security boundary”; ASSEBench still lets ~half of unsafe through |
| Gemma toolcall-guard LoRA [[17]](#ref-17) | Distill teacher → local LoRA | ~0.62 attack block @ FPR 0.08 on real traffic vs ~0.98 for Gemini | First pass only |
| ToolSafe / TS-Guard [[18]](#ref-18) | Multi-task step-level guard + feedback | Research framework | Needs rich interaction logs |

**Map to CIM:** call the adapter inside the existing `allow_call` stub (today always `True`) once FYP-38 exists. Keep pin + deny lists.

### Option E — Skills-plane syscall language model

Fine-tune DistilBERT / BERT-style models on syscall n-grams (ADFA-LD comparative study [[19]](#ref-19); sysBERT [[20]](#ref-20); LLM transfer on syscalls [[21]](#ref-21)).  

**Map to CIM:** unique vs pure MCP gateways — CIM already attributes strace to a skill cgroup run.

### Option F — Content features without full LoRA (cheap ablation)

SBERT / MiniLM embeddings of tool arguments and results → classical ML (XGBoost / MLP). Supported by the AUROC gap in [[9]](#ref-9). Good intermediate milestone before Options A–D.

### Recommended package (default if Fasih agrees)

1. **Keep** integrity pin + hash chain (rug-pull / file change).  
2. **Add Option A or B** as the main learned detector (novelty + measurable vs today’s scorer).  
3. **Add Option F** early as an ablation.  
4. **Add Option D** only after FYP-38 hook exists (enforcement).  
5. **Add Option E** if skills-plane capacity allows (differentiator).  
6. **Defer** desktop app polish and Hyperframes until the detector path has a first evaluation table.

---

## 6. Datasets and evaluation protocol

| Dataset | Role | Citation |
|---|---|---|
| AgentDrift | Train/eval trajectory detectors; step localization | [[10]](#ref-10) |
| AgentDojo | Live agent tasks + injections; generate traces through CIM proxy | [[22]](#ref-22) |
| InjecAgent | Indirect prompt injection cases | [[23]](#ref-23) |
| RAS-Eval | Real-world agent security; MCP-format tools | [[24]](#ref-24) |
| MCPSecBench | MCP attack playground (rug-pull, poisoning, …) | [[3]](#ref-3) |
| CIM lab | HexStrike + skills seed + A1–A4; domain ablation | FYP I evaluation report |

**Required metrics (report all):** AUROC; F1; recall at fixed low FPR (e.g. 1% and 2%, as in AegisMCP); per-pattern recall on AgentDrift (full / partial / delayed); false-alarm rate on benign HexStrike session (compare to FYP I’s 3/300 at z ≥ 4); latency per call or per session; ablation **rules-only vs content vs sequence/graph vs hybrid**.

**Leakage caution:** AgentDrift authors document template concentration and world-identity leakage; follow their masking guidance when claiming generalization [[10]](#ref-10).

---

## 7. FYP II tasks to complete *early* so the ML work is possible

If we commit to Options A–F, a large slice of classic FYP II work must start **before** or **in parallel with** model training. Otherwise there is no clean training distribution and nowhere to apply verdicts.

### 7.1 Must start soon (prerequisites — choose these first)

| Priority | Task | Why it is required for the ML path | Owner suggestion |
|---|---|---|---|
| P0 | **Trace export schema** from `store.sqlite` → AgentTrace / graph windows (versioned JSON/Parquet) | Every method in §5 needs this | Joint (Hamza MCP fields; Fasih skills fields) |
| P0 | **Benign + attack corpus runner** (lab + AgentDojo/AgentDrift import) with labels | Training and ablation | Fasih (+ Hamza MCP attack scripts) |
| P0 | **Scorer interface** that can swap rules / content / sequence / graph behind one API | Fair comparison; no rewrite of proxy | Border (`common/`) |
| P1 | **FYP-38 evaluation slice: auto-disconnect / quarantine hook** consuming a verdict (WARN/BLOCK) | Without this, fine-tune cannot “do” anything in the product; matches advisor T-29 | Fasih (Hamza reviews MCP `allow_call`) |
| P1 | **FYP-37 evaluation facade: force demo traffic through CIM** (even if full no-bypass waits) | Training on real Cursor/Claude paths, not only demo scripts | Fasih |
| P1 | **Off-host tip / expect-tip in demo and eval** | OWASP MCP08 integrity; model eval must not trust a silently rebuilt chain | Joint |
| P2 | **Scanner fusion stub (Cisco / SkillSpector → trust prior)** | Complements learned detector; scanners alone fail [[1]](#ref-1) | Fasih |

### 7.2 Can wait until after first ML ablation

| Task | Note |
|---|---|
| FYP-36 full desktop app | Browser dashboard + API is enough for detector eval |
| FYP-40 Hyperframes video | After detector + enforcement demo exists |
| Full cloud hosting | ADR-008; optional attested log sink later |
| Monitor as separate OS user (ADR-007 C) | Hardening; not required for first AUROC table |
| Full T-33–T-36 adversarial programme | Use AgentDrift + lab first; expand later |

### 7.3 Suggested “do more now” set for Fasih to tick

Fasih should **choose a package**. Default recommendation:

1. **P0 trio** (export + corpus + scorer interface) — start immediately after FYP I presentation.  
2. **P1 auto-disconnect hook + CIM facade** — enough of FYP-37/38 to feed and enforce the model.  
3. **ML Option A (or B) + Option F ablation** — main novelty.  
4. **Optional:** Option D LoRA once the hook exists; Option E if skills bandwidth allows.  
5. **Defer:** FYP-36 desktop, FYP-40 video, cloud, own-user monitor.

If capacity is tight, drop Option E and Option D first; keep P0 + A/F.

---

## 8. Architecture sketch (FYP II)

```text
Agent (Cursor / Claude / lab script)
        │
        ▼
┌─────────────────── CIM runtime ───────────────────┐
│  proxy / http-gateway / skills exec + watch         │
│  integrity pin (unchanged)                          │
│  observations → BaselineStore (hash chain)          │
│                      │                              │
│         ┌────────────┼────────────┐                 │
│         ▼            ▼            ▼                 │
│   rules scorer   content ML   sequence/graph ML     │
│   (FYP I)        (Opt F)      (Opt A/B/C)           │
│         └────────────┼────────────┘                 │
│                      ▼                              │
│            verdict: OK / WARN / BLOCK               │
│                      │                              │
│         LoRA step guard (Opt D, optional)           │
│                      │                              │
│         auto-disconnect / refuse (FYP-38)           │
└─────────────────────────────────────────────────────┘
        │
        ▼
  dashboard / status / SIEM export
```

FYP I already has the left column through the store. FYP II adds the middle/right detectors and the enforcement edge.

---

## 9. Risks and honest limits (cite them in the proposal)

- LoRA guards are **not** a security boundary [[16]](#ref-16)[[17]](#ref-17).  
- Graph detectors at low FPR still miss many attacks (AegisMCP recall 55.7% @ 2% FPR) [[12]](#ref-12).  
- Synthetic trajectory data can leak templates [[10]](#ref-10).  
- Mimicry attacks against learned profiles remain a classic limit (Wagner and Soto; already in FYP I §10) [[25]](#ref-25).  
- Descriptor poisoning remains hard even with LLM vetting [[5]](#ref-5).

---

## 10. Decision requested from Fasih

Please reply in `CONTEXT.md` (Fasih section) and on the PR with:

1. **Core detector:** A, B, A+B, or A+F first.  
2. **Fine-tune:** include Option D in FYP II scope? yes / later / no.  
3. **Skills syscall LM (E):** yes / later / no.  
4. **Early FYP II package:** accept §7.3 default, or list adds/drops.  
5. **Anything else** you want in FYP II now (desktop, video, cloud, …) so Hamza can align MCP-side help.

Hamza will help on MCP trace fields, `allow_call` integration, and MCP attack corpora once the package is chosen.

---

## References

<a id="ref-1"></a>[1] Wang et al., “When MCP Servers Attack: Taxonomy, Feasibility, and Mitigation,” arXiv:2509.24272, 2025. https://arxiv.org/abs/2509.24272  

<a id="ref-2"></a>[2] “Beyond the Protocol: Unveiling Attack Vectors in the Model Context Protocol (MCP) Ecosystem,” arXiv:2506.02040, 2025. https://arxiv.org/abs/2506.02040  

<a id="ref-3"></a>[3] “MCPSecBench: A Systematic Security Benchmark and Playground for Testing Model Context Protocols,” arXiv:2508.13220, 2025. https://arxiv.org/abs/2508.13220  

<a id="ref-4"></a>[4] Halloran et al., “MCP Safety Audit: LLMs with the Model Context Protocol Allow Major Security Exploits,” arXiv:2504.03767, 2025. https://arxiv.org/abs/2504.03767  

<a id="ref-5"></a>[5] “Semantic Attacks on Tool-Augmented LLMs: Securing the Model Context Protocol Against Descriptor-Level Manipulation,” arXiv:2512.06556, 2025. https://arxiv.org/html/2512.06556v2  

<a id="ref-6"></a>[6] OWASP GenAI Security Project, “OWASP Top 10 for Agentic Applications 2026,” Dec 2025. https://genai.owasp.org/download/52117/  

<a id="ref-7"></a>[7] OWASP, “MCP Top 10 — MCP08:2025 Lack of Audit and Telemetry.” https://owasp.org/projects/mcp-top-10  

<a id="ref-8"></a>[8] OWASP, “MCP Security Cheat Sheet.” https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html  

<a id="ref-9"></a>[9] “Content-Aware Attack Detection in LLM Agent Tool-Call Traffic…,” arXiv:2605.11053, 2026. https://arxiv.org/html/2605.11053v3  

<a id="ref-10"></a>[10] “AgentDrift: A Step-Labeled Benchmark of Injection-Hijacked LLM Agent Trajectories,” arXiv:2609.06972, 2026. https://arxiv.org/abs/2609.06972 — dataset https://github.com/asif-0209/agentdrift  

<a id="ref-11"></a>[11] Garnier, SENTINEL (masked autoencoder + Mahalanobis; continual learning), SiMLA 2026. https://github.com/jake-garnier/sentinel  

<a id="ref-12"></a>[12] “AegisMCP: Online Graph Intrusion Detection for Tool-Augmented LLMs on Edge Devices,” arXiv:2510.19462, 2025. https://arxiv.org/html/2510.19462  

<a id="ref-13"></a>[13] “Agent-Sentry: Bounding LLM Agents via Execution Provenance,” arXiv:2603.22868, 2026. https://arxiv.org/abs/2603.22868  

<a id="ref-14"></a>[14] “Least-Privilege Auditing of Agent Tool Calls with Intent Graphs and Reasoning-Guided Escalation,” arXiv:2611.11305, 2025. https://arxiv.org/pdf/2611.11305  

<a id="ref-15"></a>[15] Hugging Face, “tool-guardrail-qwen3-0.6b-lora.” https://huggingface.co/Aditi20/tool-guardrail-qwen3-0.6b-lora  

<a id="ref-16"></a>[16] Hugging Face, “decider-2b-toolcall-guard-lora.” https://huggingface.co/johannhartmann/decider-2b-toolcall-guard-lora  

<a id="ref-17"></a>[17] “toolcall-guard” (Gemma LoRA distillation). https://github.com/brej-29/toolcall-guard  

<a id="ref-18"></a>[18] “ToolSafe: Enhancing Tool Invocation Safety of LLM-based Agents…,” arXiv:2601.10156, 2026. https://arxiv.org/abs/2601.10156  

<a id="ref-19"></a>[19] “A Comparative Study of Fine-Tuned Pretrained BERT Models for Host-Based Intrusion Detection Using the ADFA-LD Dataset,” Atlantis Press. https://www.atlantis-press.com/article/126028682.pdf  

<a id="ref-20"></a>[20] “sysBERT: Improved Behavioral Malware Detection using BERT Trained on sys2vec Embeddings,” HICSS 2025. https://doi.org/10.24251/hicss.2025.851  

<a id="ref-21"></a>[21] “Transfer Learning in Pre-Trained Large Language Models for Malware Detection Based on System Calls,” MILCOM 2024. https://doi.org/10.1109/milcom61039.2024.10773857  

<a id="ref-22"></a>[22] “AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents,” arXiv:2406.13352. https://arxiv.org/abs/2406.13352  

<a id="ref-23"></a>[23] “InjecAgent: Benchmarking Indirect Prompt Injections in Tool-Integrated LLM Agents,” arXiv:2403.02691. https://arxiv.org/abs/2403.02691  

<a id="ref-24"></a>[24] “RAS-Eval: A Comprehensive Benchmark for Security Evaluation of LLM Agents…,” arXiv:2506.15253. https://arxiv.org/abs/2506.15253  

<a id="ref-25"></a>[25] Wagner and Soto, “Mimicry Attacks on Host-Based Intrusion Detection Systems,” CCS 2002 (classic limit cited in FYP I report §2.3 / §10).  

<a id="ref-26"></a>[26] Datadog, “MCP security risks: How to build SIEM detection rules.” https://www.datadoghq.com/blog/mcp-detection-rules/  

<a id="ref-27"></a>[27] Microsoft Agent Governance Toolkit, MCP Security Gateway tutorial. https://microsoft.github.io/agent-governance-toolkit/tutorials/07-mcp-security-gateway/  

<a id="ref-28"></a>[28] “TraceAegis: Securing LLM-Based Agents via Hierarchical and Behavioral Anomaly Detection,” arXiv:2510.11203. https://arxiv.org/abs/2510.11203  

<a id="ref-29"></a>[29] “TrajAD: Trajectory Anomaly Detection for Trustworthy LLM Agents,” arXiv:2602.06443. https://arxiv.org/pdf/2602.06443  

<a id="ref-30"></a>[30] CIM FYP I: ADR-008, `docs/FASIH_OWN_2026-12-01.md`, evaluation report, threat model v0.13 (repo).
