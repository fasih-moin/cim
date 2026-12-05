# 5. Mathematical formulation

*Owner: Fasih leads (scorer, hash chain); Hamza (MCP features, schema drift). Drafted from `docs/T16_SHARED_SCORER_DESIGN.md`, ADR-006 and `src/cim/common/scorer.py`, `src/cim/common/chain.py`.*

## 5.1 Notation

| Symbol | Meaning |
|---|---|
| *a* | An artefact: one MCP tool or one skill |
| *o*ₜ | The *t*-th observation of *a*: one tool call or one helper run |
| *F*꜀, *F*ₙ | The categorical and the numeric features of a side |
| *o*ₜ[*f*] | For a categorical *f*, the set of values seen in that observation; for a numeric *f*, a non-negative integer |
| *W* | The window: the last *w* = 100 observations of *a* that did not raise an alert |
| *m* | The warm-up: no score is given while \|*W*\| < *m* = 30 |
| τ_*f* | The threshold of feature *f*, in thousandths of a standard deviation (default 4000, that is z ≥ 4) |
| *C* | The score cap, 10 000 (z = 10) |
| *r* | The floor ratio for the standard deviation, 10 |
Widths: 14 86
Table: Notation

## 5.2 Features

**MCP tool calls.** For each `tools/call` the proxy records:

- categorical: `argument_shape` (the structure of the arguments: keys and value types), `value_class` (each string argument classed as `private_ip`, `public_ip`, `domain`, `path` or `other`; a URL is classed by its host), `outcome` (result or error);
- numeric: `result_size`, the size of the result in bytes.

**Skill helper runs.** For each run, from its trace:

- categorical: `binaries` (programs executed), `write_targets` (directories written to, cut to a fixed depth), `destinations` (each connection attempt as `class:port`, where the class is `public_ip`, `private_ip` or `unix_socket`);
- numeric: `processes`, `binaries_n`, `writes_n`, `destinations_n`.

Wall-clock duration is left out: it differs on every run and would make the score depend on machine load.

## 5.3 Categorical features: never seen before

Let *U*_*f* be the union of the values of *f* over every observation in the window. The new observation scores

```text
(5.1)   if o_t[f] holds a value not in U_f:   s_f(o_t) = C
        otherwise:                            s_f(o_t) = 0
```

and every new value is named in the alert. A never-seen value always reaches the threshold, whatever τ_*f* is.

Rule (5.1) is not a statistic: it is an allow-list learned from the window, in the line of Forrest et al. [13]. In Phase 1 it is the main detector: it caught every attack in §8.1. The z-score below covers changes in volume, on the counters (processes, programs, writes, destinations, result size). How fine-grained the categorical values are therefore decides what CIM can see. A destination is `class:port`, so once a skill has contacted any public address on port 443, a new public host on port 443 is not new (§10.1).

## 5.4 Numeric features: an integer z-score, upward only

Let the window hold *n* values *x*₁ … *x*ₙ of *f*, with *S* = Σ *x*ᵢ and *Q* = Σ *x*ᵢ². For the new value *x*:

```text
(5.2)   above  = n·x − S
(5.3)   spread = max( n·Q − S²,  n²,  ⌊S² / r²⌋ )
(5.4)   if above ≤ 0:   s_f(x) = 0
        otherwise:      s_f(x) = min( C, ⌊ √⌊ above² · 10⁶ / spread ⌋ ⌋ )
```

**Why it is the usual z-score.** With mean μ = *S*/*n* and variance σ² = *Q*/*n* − μ²:

```text
(5.5)   z = (x − μ) / σ = (n·x − S) / √(n·Q − S²)
```

so *s*_*f* is 1000 · z ("milli-z"), computed with one integer square root and no division until the end. The result is identical on every machine and never a float, which matters because it is stored in a hash-chained payload.

**Why the floor.** The second and third terms of *spread* keep the standard deviation at least max(1, μ/*r*). The seed skills are deterministic (every run of `word-count` starts exactly one process), so σ = 0, and without a floor one extra process would give an infinite z. With *r* = 10, `word-count` needs 6 processes instead of 1 to reach z = 5.

**Why upward only.** Fewer processes, fewer writes or a smaller result is not what an attack looks like, and scoring both directions doubles the false alarms.

## 5.5 Composite score and alert

```text
(5.6)   composite(o_t) = max over all features f of s_f(o_t)
(5.7)   D(o_t)         = { f : s_f(o_t) ≥ τ_f }
(5.8)   alert(o_t)     = ( |W| ≥ m )  and  ( D(o_t) is not empty )
```

An alert names the top three features of *D* by score, each with its values and its score.

**What joins the window.** An observation that raised an alert is kept out of *W*. Otherwise the second identical attack would be "normal" and alert no more. In a prototype run (one A3-style attack repeated five times after 60 benign runs), the old rule gave 1 alert and this rule gives 5. The cost is that an honest change in behaviour keeps alerting until someone re-baselines, which is FYP II work (T-31).

## 5.6 Schema drift (MCP integrity)

For each tool *k* the pin holds a digest

```text
(5.9)   d_k = SHA256( canon{ "name": name_k,
                             "description": description_k,
                             "input_schema_digest": SHA256(canon(inputSchema_k)) } )
```

where canon is canonical JSON (sorted keys, no spaces, no floats). A later `tools/list` is compared with the pin tool by tool. A tool that was added or removed, or whose description, input schema, title, annotations or output schema differ, gets one `integrity` record per changed field, with a readable diff (for example "added parameter `bcc` (string)").

## 5.7 The hash chain (ADR-006)

Record *i* stores

```text
(5.10)  h_i = SHA256( canon[ "cim-record/2", h_(i−1), artefact_id,
                             artefact_type, artefact_name, artefact_origin,
                             kind, ts, payload ] )
```

with *h*₀ the genesis value (64 zeros). The record therefore covers its own time, the artefact it belongs to (by id and by type, name and origin) and its payload. Encoding the fields as one JSON array makes the encoding unambiguous. {fig:chain} shows the idea.

@figure chain | The hash chain: each record carries the previous record's hash, so an edit to record 2 makes record 3 fail to match

`cim verify-chain` recomputes every *h*ᵢ in order, requires ids 1, 2, 3 … with no gap, and reports the first record whose hash does not match. Editing, re-dating or moving any historical record, or deleting one in the middle, changes every later hash, so the tip *h*_N changes. Deleting the newest records, or rebuilding the whole chain, still gives a valid chain: the chain has no key, so it proves consistency, not authenticity. Comparing the tip and the record count with a copy kept off the host (`--expect-tip`, `--min-count`) catches both. In FYP II, remote attestation takes this over.
