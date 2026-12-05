# Connections layer: research (Phase 2, Part 3a)

Research for the Connections layer: connecting, disconnecting and brokering **MCP servers** and
**Agent Skills** for a worker model, with every request, response and lifecycle event logged as a
hash-chained CIM event. No design decisions are made here; they go in
`docs/phase2/design/connections.md`.

Sources were checked on **2026-12-06**. Primary sources (the specification, the SDK docs, PyPI,
vendor repositories) are linked inline. Points taken from secondary or summarised pages are marked
*(secondary)*.

## Key findings

1. **The current MCP spec is `2026-07-28`, and it is stateless.** The claim is verified:
   protocol sessions, the `Mcp-Session-Id` header and the `initialize` handshake are gone. Every
   request carries its protocol version and client capabilities in `_meta`, servers MUST
   implement the new `server/discover`, and Streamable HTTP POSTs need new
   `Mcp-Method`/`Mcp-Name` headers. Older (`2025-11-25` and earlier) servers still use
   `initialize`, and clients are told to probe and fall back.
2. **MCP Python SDK: latest stable is `mcp` 2.3.0 (2026-10-02); v1 is in maintenance (1.30.0).**
   v2 removes `streamablehttp_client` (now `streamable_http_client(url, http_client=...)`), renames
   FastMCP to `MCPServer`, moves from `httpx` to `httpx2`, and adds a high-level `Client` that
   probes `server/discover` and falls back to `initialize`. **Recommendation: pin
   `mcp>=2.3,<3`**, migrated in its own PR. Phase 1's `src/cim` does not import the SDK; only
   8 test and script files do.
3. **Agent Skills:** only `name` and `description` are required; `allowed-tools` is a
   space-separated, **experimental** field with no defined enforcement semantics. Skills load
   progressively: metadata at startup, the body on activation, files on demand.
4. **Gateways and audit proxies agree on a set of controls:** pin the *whole* tool definition,
   quarantine on drift until a human re-approves, never auto-accept a new definition, fail closed,
   log every call in a hash chain anchored outside the log, give servers no inherited
   environment, reject tool-name collisions, and treat tool output as untrusted. Two known limits:
   pinning cannot catch a definition that is poisoned the first time it is seen, and it cannot
   catch a change in behaviour behind an unchanged definition.
5. **Worker model: Phase 1 configures none.** There is only an empty Ollama `adjudicator`
   placeholder. **Decided (2026-12-06): Claude Sonnet 5.5 (`claude-sonnet-5-5`) at effort
   `low`, on the Messages API, with a tool-use loop CIM runs itself**, so the broker gates every
   call. **Claude tool names must
   match `^[a-zA-Z0-9_-]{1,128}$`**, so `mcp.<server>.<tool>` cannot be used as a model-facing name
   (use `mcp__<server>__<tool>`).
6. **Phase 1 already has most of the evidence plane:** canonical JSON, the event envelope, an
   append-only SQLite store with a v2 hash chain and `cim verify-chain`, per-tool digests and an
   append-only drift pin, the skills runner with one systemd user scope per invocation, and a
   local dashboard. Phase 2 extends these; nothing should be duplicated.

---

## 1. MCP specification

### 1.1 Current version and what changed

- **Current version: `2026-07-28`**
  ([versioning](https://modelcontextprotocol.io/specification/versioning)). The previous
  revision is `2025-11-25`. The spec calls `2025-11-25` and earlier "legacy" and `2026-07-28`
  and later "modern".
- Full changelog:
  [2026-07-28/changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog).
  The [basic overview](https://modelcontextprotocol.io/specification/2026-07-28/basic/index)
  now says "MCP is a **stateless protocol**".

| Change (2026-07-28) | Effect on CIM |
|---|---|
| Protocol sessions and the `Mcp-Session-Id` header removed (SEP-2567). List results must not vary per connection; state between calls goes in server-minted handles passed as tool arguments | A pinned `tools/list` is a property of the server and its authorization, not of a session, which is good for pinning. The Phase 1 gateway already falls back to a per-request key when `Mcp-Session-Id` is absent |
| `initialize`/`notifications/initialized` removed (SEP-2575). Each request carries `_meta`: `io.modelcontextprotocol/protocolVersion` (required), `io.modelcontextprotocol/clientCapabilities` (required), `io.modelcontextprotocol/clientInfo` (SHOULD). Results SHOULD carry `io.modelcontextprotocol/serverInfo` | The Phase 1 proxy's "session" record is built from the `initialize` result (`proxy.py`); for modern servers it must come from `server/discover` instead |
| **`server/discover`** added. Servers MUST implement it. Result: `supportedVersions`, `capabilities`, `serverInfo` (in `_meta`), optional `instructions`, `ttlMs`, `cacheScope` ([discover](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)) | A natural place to read the server identity and **instructions**, which are text the model sees and so belong in the pin |
| `subscriptions/listen` replaces the HTTP GET stream and `resources/subscribe`. `notifications/tools/list_changed` arrives on a listen stream opened with `toolsListChanged: true` | The broker can be told about a tool-list change instead of only polling. Either way it is a drift trigger |
| `ping`, `logging/setLevel` and `notifications/roots/list_changed` removed. Roots, Sampling and Logging deprecated (SEP-2577). Server-to-client requests replaced by Multi Round-Trip Requests (`resultType: "input_required"`) | The broker can refuse `input_required` rounds by policy, so no server-initiated prompts reach the model unseen |
| All results carry `resultType` (`"complete"` or `"input_required"`); a missing value from older servers means `"complete"` | Results must be parsed in a way that tolerates both eras |
| SSE resumability (`Last-Event-ID`) removed: a broken stream loses the in-flight request | Re-issue it with a new id, and log it as a separate attempt |
| Error codes moved: `HeaderMismatch` -32020, `MissingRequiredClientCapability` -32021, `UnsupportedProtocolVersion` -32022 | Map these to broker error events |
| Tools: `inputSchema`/`outputSchema` may use any JSON Schema 2020-12 keyword; `structuredContent` may be any JSON value; servers SHOULD return `tools/list` in a deterministic order | Pin order-independently and walk schemas with bounds |

### 1.2 Transports

**stdio**
([spec](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio))
- Newline-delimited JSON-RPC in UTF-8, with no embedded newlines. The server MUST NOT write
  anything to stdout that is not an MCP message. It MAY log to stderr, and the client SHOULD NOT
  treat stderr output as an error.
- There is no handshake: the client launches the server as a subprocess. Shutdown: the client
  closes stdin, waits, then SIGTERM, then SIGKILL. Cancellation uses `notifications/cancelled`.
  An unexpected exit loses in-flight requests, and the client SHOULD restart the server.
- Detecting the era: send `server/discover` first. A `DiscoverResult` or a recognised modern
  error means a modern server. Any other error, or a timeout, means a legacy server, so fall back
  to `initialize`.
- [Security best practices](https://modelcontextprotocol.io/specification/2026-07-28/basic/security_best_practices),
  stdio in proxy scenarios: a proxy **MUST NOT be a generic spawner**. It SHOULD sandbox and
  log spawns and restrict file access. This matches CIM launching only configured servers, each
  in its own scope.

**Streamable HTTP**
([spec](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http))
- A single endpoint that takes POST. Each JSON-RPC message is its own POST. The response is
  `application/json` or `text/event-stream`, and the client must support both. The GET stream is
  gone.
- Servers MUST NOT send independent requests on any stream. Closing an SSE response counts as
  cancellation.
- The server MUST validate `Origin` (`403` if it is invalid) and SHOULD bind to `127.0.0.1` when
  local.

| Request header | Rule |
|---|---|
| `MCP-Protocol-Version` | MUST on every POST and must equal `_meta.io.modelcontextprotocol/protocolVersion`. Mismatch: `400` / -32020 |
| `Mcp-Method` | Required on all requests (copied from `method`) |
| `Mcp-Name` | Required for `tools/call`, `resources/read`, `prompts/get` (from `params.name`/`uri`; base64 sentinel `=?base64?…?=` if not safe ASCII) |
| `Mcp-Param-{Name}` | Mirrors tool parameters annotated with `x-mcp-header`. Clients MUST leave invalid tools out of `tools/list` |
| `Accept` | MUST list both `application/json` and `text/event-stream` |
| `Content-Type` | `application/json` in every example (the page states no explicit MUST) |
| `Authorization` | Per the authorization spec. Token passthrough is forbidden: servers MUST NOT accept tokens not issued for them |

Errors: unsupported version gives `400` / -32022 with `data.supported`; an unknown method gives
`404` / -32601; missing required `_meta` gives `400` / -32602.

### 1.3 `tools/list` and `tools/call`

([tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools))
- `tools/list` params: `cursor`. The result has `tools[]`, `nextCursor`, `ttlMs`, `cacheScope`
  and `resultType`.
- **Tool fields:** `name` (SHOULD be 1–128 characters and unique per server), `title`,
  `description`, `icons`, `inputSchema` (MUST be a JSON Schema object), `outputSchema` and
  `annotations` (behaviour hints; clients MUST treat them as untrusted unless the server is
  trusted).
- `tools/call` params: `name` and `arguments` (plus `inputResponses`/`requestState` on
  `input_required` retries). The result has `content[]` (text, image, audio, `resource_link`,
  `resource`), `structuredContent` and `isError`. A tool execution failure is reported as
  `isError: true`, and a protocol failure as a JSON-RPC error.
- The spec tells clients to **validate tool results before passing them to the LLM**. It has no
  section named "tool poisoning".

### 1.4 Not verified

The pagination, caching and tasks-extension pages were not read; nor was the full `schema.ts`.
The exact `annotations` sub-fields come from older spec knowledge (`readOnlyHint`,
`destructiveHint`, `idempotentHint`, `openWorldHint`) and should be checked against the schema
before the pin format is frozen. There is one inconsistency in the spec: the notification-POST
header requirements are described both as "not defined" and as "MUST on each POST".

---

## 2. MCP Python SDK

Sources: [PyPI](https://pypi.org/project/mcp/),
[What's new in v2](https://py.sdk.modelcontextprotocol.io/whats-new/),
[Migration guide](https://py.sdk.modelcontextprotocol.io/migration/),
[Client](https://py.sdk.modelcontextprotocol.io/client/),
[Transports](https://py.sdk.modelcontextprotocol.io/client/transports/),
[Subscriptions](https://py.sdk.modelcontextprotocol.io/client/subscriptions/),
[Protocol versions](https://py.sdk.modelcontextprotocol.io/protocol-versions/),
[Releases](https://github.com/modelcontextprotocol/python-sdk/releases).

### 2.1 Versions

| Line | Latest | Notes |
|---|---|---|
| 2.x (stable) | **2.3.0**, 2026-10-02 | 2.0.0 shipped on 2026-07-28 alongside the new spec. Speaks `2026-07-28` and the older handshake revisions. Requires Python ≥ 3.10; depends on `httpx2>=2.10`, `pydantic>=2.12`, `anyio>=4.9`, `mcp-types==2.3.0`, `opentelemetry-api` |
| 1.x (maintenance) | 1.30.0, 2026-09-07 | Critical and security fixes only. **This is what Phase 1 locks** (`mcp>=1.6.0,<2`, locked 1.30.0) |

The SDK documents no formal SemVer or LTS policy for 2.x. Behaviour changes ship in minor
releases and are called out in the release notes; for example, 2.3.0 requires
`httpx2>=2.10`, and 2.2.0 allows redirects only within the same origin. Hence the
recommendation of **`mcp>=2.3,<3`, with exact versions locked in `uv.lock`**, and reading the
release notes before raising the lock.

### 2.2 Breaking changes from v1 to v2 that matter to CIM

- **Transports:** `streamablehttp_client` removed. Use
  `streamable_http_client(url, *, http_client=None, terminate_on_close=True, max_sse_event_size=1 MiB)`,
  which yields 2 streams (no `get_session_id`). Headers, auth and timeouts move onto a
  caller-built `httpx2.AsyncClient`, which the SDK does **not** close. The WebSocket transport is
  removed.
- **`httpx` → `httpx2`:** exceptions and `Auth` subclasses change. The Anthropic SDK 1.x is also
  built on `httpx2`, so the two agree.
- **Client:** a new high-level `Client` with `mode="auto"` by default (probes `server/discover`,
  falls back to `initialize`). `ClientSession.get_server_capabilities()` is removed (use
  `.server_capabilities`, `.server_info`, `.instructions`, `.protocol_version`). Timeouts are
  float seconds. A request timeout raises `MCPError` code -32001. Non-2xx HTTP responses become
  per-request `MCPError`s.
- **Types:** snake_case attributes (`input_schema`, `is_error`, `structured_content`,
  `next_cursor`). Use `model_dump(by_alias=True)` for the wire form. **Extra fields are dropped
  on MCP types.** This matters for pinning: hash the raw JSON the server sent, not a parsed SDK
  model, or unknown fields disappear from the pin. `McpError` → `MCPError`.
- **Server side (test fakes):** FastMCP → `from mcp.server import MCPServer`, with transport
  options moved to `run()`. Low-level server decorators are replaced by `on_list_tools=` and
  `on_call_tool=` constructor arguments.
- **stdio:** `StdioServerParameters(command, args, env, cwd, …)`. The child gets only
  `get_default_environment()` (POSIX: `HOME LOGNAME PATH SHELL TERM USER`) merged with `env`. On
  graceful exit, the server's child processes are left alive on POSIX; a server that is still
  running after the grace period is killed with its process group. **This is a reason to keep
  CIM's own systemd scope**, which kills the whole cgroup.

### 2.3 v2 client API (condensed from the docs)

```python
from mcp import Client, StdioServerParameters
from mcp.client.subscriptions import ToolsListChanged

params = StdioServerParameters(command="systemd-run", args=[...], env={...})
async with Client(params) as client:                       # connects; mode="auto"
    page = await client.list_tools(cursor=None)            # .tools, .next_cursor
    result = await client.call_tool("add", {"a": 1, "b": 2}, read_timeout_seconds=30)
    # result.is_error, result.content, result.structured_content
    async with client.listen(tools_list_changed=True) as sub:   # 2026-07-28 servers only
        async for event in sub:
            if isinstance(event, ToolsListChanged): ...         # re-fetch and re-pin
```

There is no public `Client.discover()`. The probe result is kept on
`client.session.discover_result`, and the low-level `ClientSession.discover()` is the explicit
entry point. `listen()` raises `ListenNotSupportedError` on legacy connections; those need
polling.

### 2.4 Impact on Phase 1

- `src/cim` imports nothing from `mcp`: the proxy and gateway parse JSON-RPC frames themselves.
- v1 API users to migrate: `tests/mcp/sdk_server.py` (FastMCP), `tests/mcp/test_proxy.py`,
  `tests/sys/test_t13_pipeline.py`, `scripts/live_t16_stdio.py`, `scripts/scorer_sweep.py` and
  three lab shell scripts with embedded Python.
- The proxy's capture of `initialize` must learn `server/discover`; `allow_call()` is already the
  stub for enforcement (T-29).

---

## 3. Agent Skills

Sources: [Specification](https://agentskills.io/specification),
[Adding skills support (clients)](https://agentskills.io/client-implementation/adding-skills-support.md),
[Using scripts](https://agentskills.io/skill-creation/using-scripts.md),
[agentskills/agentskills](https://github.com/agentskills/agentskills) (incl. `skills-ref`),
[anthropics/skills](https://github.com/anthropics/skills).

### 3.1 `SKILL.md`

YAML frontmatter followed by Markdown instructions.

| Field | Required | Constraint |
|---|---|---|
| `name` | yes | 1–64 characters; `a-z`, `0-9` and `-` only; no leading, trailing or double hyphen; **must match the parent directory name** |
| `description` | yes | 1–1024 characters; what the skill does and when to use it |
| `license` | no | Licence name or a reference to a bundled licence file |
| `compatibility` | no | 1–500 characters; environment requirements |
| `metadata` | no | Map of string to string |
| `allowed-tools` | no | **Experimental.** A *space-separated string* of pre-approved tools, e.g. `Bash(git:*) Bash(jq:*) Read`. No grammar and no enforcement semantics are defined, and support "may vary between agent implementations" |

Clients are told to be lenient: a name mismatch or an over-long name means "warn, load anyway",
while a missing description or unparseable YAML means skip the skill.

### 3.2 Layout and progressive disclosure

- `scripts/`: executable code the agent runs, using paths relative to the skill root. Scripts
  must not prompt, and should support `--help`, write structured stdout and send diagnostics to
  stderr. `references/`: documents read on demand. `assets/`: templates, images, data. Any
  other files are allowed.
- **Progressive disclosure:**
  1. At startup, only `name` and `description` are loaded (about 50–100 tokens per skill).
  2. On activation, the full `SKILL.md` body is loaded (keep it under 5,000 tokens and 500
     lines).
  3. Resources are loaded only when needed, and references should be one level deep.
- **Client integration:** discover skills in project and user directories (`.agents/skills/`,
  plus client-specific ones), gate project skills on a trust check, and inject a catalog
  (`<available_skills><skill><name/><description/><location/></skill>…`). Activate by having the
  model read the file, or through a dedicated activation tool whose name parameter is an enum,
  returning `<skill_content>` and listing resources without reading them. The spec does **not**
  define sandboxing or confirmation for script execution; that is left to the client.
- Validator: `skills-ref validate <dir>` (Apache-2.0, marked "demonstration purposes only").

### 3.3 Public skills to consider for live testing

`anthropics/skills` holds 19 skills. Confirmed to contain `scripts/`: **docx** and **pdf**
(Python helpers). The docx and pptx licences read are Apache-2.0, and the README says the
document skills are Apache-2.0. The other 17 skills were not checked for scripts. The README
says the skills are for "demonstration and educational purposes". Each script will be reviewed
before use (Part 3d).

### 3.4 Implications

- Phase 1's `parse_frontmatter` covers `name`/`description` but is "not a YAML parser". Checking
  `allowed-tools` and the name constraints needs a proper parse, plus `skills-ref`-equivalent
  validation in tests.
- With no defined enforcement for `allowed-tools`, CIM's broker defines it: the skill's scripts
  run only through the Phase 1 runner, and any tool use outside the declared list is a policy
  violation.
- The integrity pin for a skill must cover **every file** (`SKILL.md`, `scripts/`,
  `references/`, `assets/`), because the model sees references and the runner executes scripts.

---

## 4. MCP gateways and audit proxies: what to borrow

| Source | Mechanisms |
|---|---|
| Trail of Bits **mcp-context-protector** ([repo](https://github.com/trailofbits/mcp-context-protector), archived 2026-11-06; [launch post](https://blog.trailofbits.com/2025/07/28/we-built-the-security-layer-mcp-always-needed/)) | Trust on first use: the server's **instructions, tool descriptions and input schemas** are pinned and compared semantically, ignoring order. Server identity = transport plus the exact command or URL (any change means a new server). A new server's tools are not forwarded until approved. **Granular blocking:** a changed or new tool blocks that tool; changed server instructions block the whole server. Review through a CLI. The ESC byte is shown as `ESC` so hidden ANSI text is visible. Pluggable `GuardrailProvider`. Flagged responses are quarantined and released by a human |
| **Docker MCP Gateway** ([repo](https://github.com/docker/mcp-gateway), [security](https://github.com/docker/mcp-gateway/blob/main/docs/security.md)) | Servers in containers that **do not get the host environment**, with no-new-privileges and CPU/memory limits; read-only binds by default; per-server secrets; `--block-secrets` scans before and after a call; **`--log-calls` records the tool name and argument shape only**; signed images; remote URLs must be public HTTPS (private and metadata IPs refused); **tool-name collisions are rejected**; schemas are treated as untrusted, with depth and node limits on any walk |
| Microsoft **Agent Governance Toolkit** MCP Security Gateway ([tutorial](https://microsoft.github.io/agent-governance-toolkit/tutorials/07-mcp-security-gateway/), [ADR-0017](https://microsoft.github.io/agent-governance-toolkit/adr/0017-merkle-chain-for-audit-tamper-evidence/), spec *(secondary)*) | Fixed policy order: deny → allow-list → sensitive-tool approval → rate limit → allow. **Fail closed** on errors, and no approval callback means deny. Responses go through BLOCK / SANITIZE / LOG (BLOCK by default). Audit entries carry `previous_hash` and `entry_hash` over canonical JSON, with `verify_chain()`. The stated limit is that **a hash chain cannot detect wholesale replacement without an external anchor**. Anti-pattern: its spec accepts a drifted definition as the new state after alerting. *Do not copy that* |
| **OWASP MCP Security Cheat Sheet** ([page](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html)) | Hash the **complete** definition, including `inputSchema`, **`outputSchema` and `annotations`** (a flipped `readOnlyHint` changes approval behaviour). Re-prompt the user when a definition changes. Validate and label outputs as untrusted. Log every invocation with parameters, context and timestamps, **and** redact secrets and PII (a tension we must resolve per field). Sandbox local servers ("stdio does not restrict file system, network or credentials"). Isolate servers so one server's description cannot steer another's tools |
| **OWASP MCP Top 10** ([page](https://owasp.org/www-project-mcp-top-10/)) | MCP01 token and secret exposure · MCP02 scope creep · **MCP03 tool poisoning** · MCP04 supply chain · MCP05 command injection · **MCP06 prompt injection via content** · MCP07 weak authentication/authorization · **MCP08 lack of audit and telemetry** (immutable trails) · MCP09 shadow servers · MCP10 context over-sharing |
| **Snyk agent-scan** (formerly Invariant mcp-scan) ([repo](https://github.com/snyk/agent-scan), [risks](https://github.com/snyk/agent-scan/blob/main/docs/risks.md)) | Risk classes: `prompt_injection_tool_desc`, `untrusted_content`, `private_data`, `destructive_capabilities`. The last three together form a "toxic flow" (an untrusted source and private data reaching a destructive sink). Secret detection for skills. Consent before running a stdio command. Its proxy mode and pin format were not confirmed from its own docs |

**What to borrow for CIM's broker**
1. Pin the full definition (name, title, description, inputSchema, outputSchema, annotations)
   plus the server's `instructions`, using canonical JSON with order-independent tool sets.
   Server identity = connection id plus the exact command and arguments or URL.
2. Nothing new is exposed until approved, and drift → **quarantine** until a human re-approves.
   Tool-level drift blocks the tool; instruction-level drift blocks the server. Never auto-accept.
3. Default deny: a fixed policy order, fail closed on any broker error, and a per-connection
   tool allow-list.
4. Isolation: the child gets an explicit allow-listed environment only, its own scope with
   limits, no network unless the connection declares it, and per-connection secrets.
5. Namespacing with collision rejection at registration.
6. Hidden-content checks on descriptions, instructions and results: control and ESC bytes,
   zero-width and bidi characters, tag-like markup, instruction phrasing aimed at the model, and
   references to other servers' tools. These raise flags only, since filters are not proof of
   safety.
7. A hash-chained audit log anchored outside the log (an exported tip), so truncation and
   wholesale replacement are detectable.
8. Logs keep redacted copies with size limits, while the hash covers the full payload, so the
   evidence stays verifiable without storing secrets.

**Known limits** (to state in the threat model): pinning does not detect first-sight poisoning or
a change in behaviour behind an unchanged definition. Pattern filters are probabilistic. Human
review fatigues when servers update often.

---

## 5. Worker model

### 5.1 What Phase 1 has

None. `src/cim/adjudicator/__init__.py` is a one-line placeholder ("LLM adjudication via Ollama
(T-32)"), and `.env.example` has commented-out `OLLAMA_HOST`/`OLLAMA_MODEL` marked "Phase 2
only". No Anthropic, OpenAI or Ollama client code exists.

### 5.2 Decision: Claude via the Anthropic Messages API, with CIM running the tool loop

Sources: [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools),
[API primer](https://platform.claude.com/docs/en/claude_api_primer).

- **Model (owner's choice, 2026-12-06):** Claude Sonnet 5.5 (`claude-sonnet-5-5`, $2 / $10
  per million input/output tokens) with `output_config.effort = "low"`, kept configurable. On
  this model `thinking: {type: "disabled"}` returns a 400 (`{type: "between_tools"}` is the
  thinking-off mode), and effort defaults to `high` if unset, so CIM always sends it explicitly.
  The original proposal was Claude Opus 5.5.
- **Loop:** CIM runs the `stop_reason == "tool_use"` loop itself rather than handing it to a
  hosted agent. The Claude docs recommend the manual loop when you need human-in-the-loop
  approval, custom logging or conditional execution, which is the broker's whole job. Each
  `tool_use` block becomes a broker call. A refused call returns a `tool_result` with
  `is_error: true`, so the model sees the refusal. Parallel tool calls are answered in a single
  user message.
- **Why not Managed Agents or the Claude Agent SDK:** Managed Agents run tools in Anthropic's
  sandbox, and the Agent SDK ships built-in Bash/Read/Write tools. Both would give the model a
  path to tools that does not go through CIM's broker on this machine.
- **Tool names:** must match `^[a-zA-Z0-9_-]{1,128}$`, so there are **no dots**. The broker maps
  `mcp__<server>__<tool>` and `skill__<name>__<action>` to its internal ids
  `mcp.<server>.<tool>` and `skill.<name>`, and rejects names that are too long or collide after
  sanitising.
- **Model-specific API rules:** forced `tool_choice` (`any`/`tool`) returns a 400 on this model,
  so use `auto`. Handle `stop_reason: "refusal"` (Claude Sonnet 5.5 reports `stop_details`
  categories such as `cyber` and `general_harms`); server-side fallbacks (`fallbacks: "default"`,
  beta `server-side-fallback-2026-07-01`) are available. Parse tool inputs as JSON, never by
  string matching.
- **Credentials:** `ant auth login` (Claude Console sign-in, no key to handle) or
  `ANTHROPIC_API_KEY` in the gitignored `.env`. The key is never printed, committed or stored in
  CIM events. **CI uses a scripted fake model client** and never calls the API.
- **Alternative:** a local model via Ollama (the Phase 1 placeholder). It costs nothing to run
  but has weaker tool use, and would need its own adapter behind the same interface.

---

## 6. What Phase 1 already gives us (reuse map)

| Need | Phase 1 code | Reuse | Gap for Phase 2 |
|---|---|---|---|
| Canonical JSON for hashing | `cim.common.schema.canonical.canonical_json`: sorted keys, no whitespace, UTF-8, **floats rejected**, lone surrogates rejected | As is | MCP payloads can contain floats: use `cim.mcp.inventory.hashable` (decimal → string) before hashing, as Phase 1 already does |
| Event envelope | `cim.common.schema.envelope.Event`: `schema_version`, `ts` (UTC seconds), `artefact {type: mcp_server\|mcp_tool\|skill\|monitor, ids}`, `kind ∈ {artefact, integrity, behaviour, alert}`, validated `payload` | Extend | Connection lifecycle and broker call events need new payload models, and either new kinds or `record` sub-types (the store's `_KINDS` is a fixed set). This is a **contract change** (envelope v1.2) |
| Hash-chained log | `cim.common.store.BaselineStore` (SQLite WAL): `record_hash = SHA256(canonical_json(["cim-record/2", prev_hash, artefact_id, type, name, origin, kind, ts, payload]))`; `verify_chain()` catches edits, deletions inside the chain and missing ids; `cim verify-chain` | As is; `cim log verify` can wrap it | **Tail truncation and wholesale rebuild are not detectable** without an external anchor (export the tip; already "P1" in `docs/FYP2_LEARNED_RUNTIME_IDS.md`). Stored payload = hashed payload, so "hash full, store redacted" needs a `full_sha256` field inside the stored payload |
| MCP tool digests | `cim.mcp.inventory`: per-tool digest over `DIGEST_FIELDS = {name, description, input_schema_digest}`; whole-tool `tool_digest` (contract 1.1) | Partly | The pin must also cover `outputSchema`, `annotations`, `title` and server `instructions`. Changing `DIGEST_FIELDS` changes every stored digest, so add a new pin version rather than editing it |
| Drift (rug pull) | `cim.mcp.drift`: append-only pin, per-tool and per-parameter differences, order-independent `list_digest`, "report once" per list state | As is (detector) | Phase 1 only *reports*; the broker must **quarantine** and require re-approval |
| stdio interception | `cim.mcp.proxy`: byte-for-byte forwarding, capture on a separate thread, **fail-open** (ADR-004), `allow_call()` stub for T-29 | Ideas and framing | The broker is a different role: CIM is the MCP *client*, and enforcement is **fail-closed**. Keep the proxy for observe-only Phase 1 use |
| HTTP interception | `cim.mcp.http_gateway`: Origin/Host checks, never stores `Authorization`/`Cookie`, per-route token injection from env | Header filtering and secret handling | 2026-07-28 headers (`Mcp-Method`, `Mcp-Name`, `MCP-Protocol-Version`) |
| Skills runner | `cim.skills.runner`: discover skills, `parse_frontmatter`, `helper_command` (`.py`/`.sh`), `clean_env` (`PATH=/usr/bin:/bin`, temporary `HOME`, `LANG`, `PYTHONDONTWRITEBYTECODE`), output capped at 1 MB | As is | Full frontmatter validation and the `allowed-tools` field |
| Per-invocation systemd scopes | `cim.skills.scoped.run_script_scoped`: `systemd-run --user --scope --unit=…`, environment cleaned *inside* the scope with `env -i`, a start gate so the cgroup is known before the helper runs, leaked processes killed, timeout | As is for skills | stdio MCP servers are **long-running** with live pipes. Factor the scope primitives (unit name, gate, member read, kill) into a shared module rather than copy them. Known limit (ADR-007): a same-user process can move a PID out of its user scope. ADR-007 plans option C for FYP II: the monitor and store run as their own `cim` user, scopes are created by a root-owned launcher, and events go to **one store writer** instead of each command opening the store, which fits a broker that is the single path |
| Skill exec with evidence | `cim.skills.execute` (`cim skills exec`): find skill, resolve script, run scoped, store a behaviour record | Call it from the broker's skills adapter | Refuse-path for quarantine (#77 E2) |
| Config | `cim.common.config` (`cim.toml`, pydantic): `[store]`, `[skills]`, `[mcp]` (servers, gateway), `[dashboard]`, `[scorer]`, `[watchdog]` | Extend | A `connections` section or `connections.toml`, decided in the design |
| UI | `cim dashboard` (`cim.dashboard`): localhost page polling `/api/board`; writes only in `--demo`, with a per-run token and Host/Origin checks | **Add a Connections page here** (the brief's rule: Phase 1 has a UI) plus a `cim connections …` CLI | Connect and disconnect are write actions and need the token and Origin model outside demo mode |
| Acceptance ideas | `docs/FASIH_ASK_2026-12-02_eval_enforce.md` (#77): E1–E6 | Reuse as acceptance tests | E1 refuse after alert, E2 skills refuse, E3 recorded reconnect, E4 every call recorded, E5 a bypass is absent from the store, E6 dashboard shows the state |

---

## 7. Owner decisions (2026-12-06)

1. **Worker model:** Claude Sonnet 5.5 (`claude-sonnet-5-5`), effort `low`, through the
   Messages API with CIM's own tool loop (section 5.2).
2. **MCP SDK:** move to `mcp>=2.3,<3` as the first implementation PR (tests and scripts migrate;
   `src/cim` is unaffected).
3. **Phase 1 proxy and gateway:** kept as an observe-only path next to the broker.

## Sources

- MCP spec 2026-07-28: [versioning](https://modelcontextprotocol.io/specification/versioning) ·
  [changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog) ·
  [basic](https://modelcontextprotocol.io/specification/2026-07-28/basic/index) ·
  [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) ·
  [Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) ·
  [tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) ·
  [server/discover](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) ·
  [subscriptions](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions) ·
  [security best practices](https://modelcontextprotocol.io/specification/2026-07-28/basic/security_best_practices)
- Secondary write-ups consistent with the spec: [WorkOS](https://workos.com/blog/mcp-stateless-spec-2026-07-28) ·
  [mcpstepbystep](https://mcpstepbystep.com/learn/the-2026-reset/)
- MCP Python SDK: [PyPI](https://pypi.org/project/mcp/) ·
  [what's new](https://py.sdk.modelcontextprotocol.io/whats-new/) ·
  [migration](https://py.sdk.modelcontextprotocol.io/migration/) ·
  [client](https://py.sdk.modelcontextprotocol.io/client/) ·
  [transports](https://py.sdk.modelcontextprotocol.io/client/transports/) ·
  [subscriptions](https://py.sdk.modelcontextprotocol.io/client/subscriptions/) ·
  [protocol versions](https://py.sdk.modelcontextprotocol.io/protocol-versions/) ·
  [releases](https://github.com/modelcontextprotocol/python-sdk/releases)
- Agent Skills: [specification](https://agentskills.io/specification) ·
  [client implementation](https://agentskills.io/client-implementation/adding-skills-support.md) ·
  [using scripts](https://agentskills.io/skill-creation/using-scripts.md) ·
  [agentskills/agentskills](https://github.com/agentskills/agentskills) ·
  [anthropics/skills](https://github.com/anthropics/skills)
- Gateways: [mcp-context-protector](https://github.com/trailofbits/mcp-context-protector) ·
  [Trail of Bits post](https://blog.trailofbits.com/2025/07/28/we-built-the-security-layer-mcp-always-needed/) ·
  [Docker MCP Gateway](https://github.com/docker/mcp-gateway) ·
  [Docker gateway security](https://github.com/docker/mcp-gateway/blob/main/docs/security.md) ·
  [Microsoft AGT MCP gateway](https://microsoft.github.io/agent-governance-toolkit/tutorials/07-mcp-security-gateway/) ·
  [AGT ADR-0017](https://microsoft.github.io/agent-governance-toolkit/adr/0017-merkle-chain-for-audit-tamper-evidence/) ·
  [OWASP MCP cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html) ·
  [OWASP MCP Top 10](https://owasp.org/www-project-mcp-top-10/) ·
  [Snyk agent-scan](https://github.com/snyk/agent-scan) ·
  [agent-scan risks](https://github.com/snyk/agent-scan/blob/main/docs/risks.md)
- Claude API: [define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) ·
  [API primer](https://platform.claude.com/docs/en/claude_api_primer)
