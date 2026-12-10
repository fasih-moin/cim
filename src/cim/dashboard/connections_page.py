"""The Connections page (design §7): a status table, a panel per connection, a live feed.

The HTML carries no data: the script fetches `/api/connections` every two seconds, and
`/api/connections/<id>` for the selected connection, and builds every element with
`textContent`. Tool names, findings and details come from MCP servers and skills, so they are
untrusted text and never markup. The page is served with a Content-Security-Policy that allows
only its own inline style and script (by a per-response nonce) and requests to itself.

**Connect** and **Disconnect** appear only when the dashboard was started with `--actions`.
They send the per-run token, and the server also checks Host and Origin. There is no Approve
button: re-trusting a definition needs the full review in a terminal (decision D5).
"""

from __future__ import annotations

import html

POLL_MS = 2000

_STYLE = """
:root {
  color-scheme: dark;
  --bg: #0b0f14; --surface: #111821; --surface-2: #17202b; --ink: #e6edf3; --muted: #8b98a8;
  --line: rgba(148, 163, 184, 0.14); --line-2: rgba(148, 163, 184, 0.24);
  --accent: #5b8def; --ok: #34b37b; --warn: #e3a23b; --bad: #f05d5d; --info: #5b8def;
  --sans: "Inter", system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
  --mono: ui-monospace, "JetBrains Mono", "SFMono-Regular", Menlo, Consolas, monospace;
}
:root[data-theme="light"] {
  color-scheme: light;
  --bg: #f4f6f9; --surface: #ffffff; --surface-2: #f6f8fb; --ink: #0f172a; --muted: #5b6676;
  --line: rgba(15, 23, 42, 0.09); --line-2: rgba(15, 23, 42, 0.16);
  --accent: #2f6fe4; --ok: #15803d; --warn: #b45309; --bad: #c81e1e; --info: #2f6fe4;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.5 var(--sans); }
a { color: var(--accent); }
.mono, code, td.mono { font-family: var(--mono); font-size: 12.5px; }
header { display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 14px 24px; border-bottom: 1px solid var(--line); }
header h1 { margin: 0; font-size: 16px; }
header .muted { color: var(--muted); font-size: 12.5px; }
main { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 16px;
  padding: 16px 24px; }
@media (max-width: 960px) { main { grid-template-columns: 1fr; } }
section { background: var(--surface); border: 1px solid var(--line); border-radius: 12px;
  padding: 14px 16px; min-width: 0; }
section h2 { margin: 0 0 10px; font-size: 13px; text-transform: uppercase; letter-spacing: .06em;
  color: var(--muted); }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line);
  vertical-align: top; }
th { color: var(--muted); font-weight: 500; font-size: 12px; }
tr.row { cursor: pointer; }
tr.row:hover, tr.row.selected { background: var(--surface-2); }
.status { font-weight: 600; }
.s-connected { color: var(--ok); }
.s-quarantined, .s-error { color: var(--bad); }
.s-connecting { color: var(--info); }
.s-disconnected { color: var(--muted); }
.banner { padding: 10px 14px; border-radius: 10px; border: 1px solid var(--line-2);
  margin: 12px 24px 0; }
.banner.bad { border-color: var(--bad); color: var(--bad); }
.banner.note { border-color: var(--accent); }
.feed { list-style: none; margin: 0; padding: 0; max-height: 420px; overflow: auto; }
.feed li { font-family: var(--mono); font-size: 12px; padding: 3px 0;
  border-bottom: 1px dashed var(--line); overflow-wrap: anywhere; }
.e-bad { color: var(--bad); } .e-warn { color: var(--warn); } .e-ok { color: var(--ok); }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 0 0 10px; }
dt { color: var(--muted); } dd { margin: 0; overflow-wrap: anywhere; }
button { font: inherit; padding: 6px 12px; border-radius: 8px; border: 1px solid var(--line-2);
  background: var(--surface-2); color: var(--ink); cursor: pointer; }
button:disabled { opacity: .5; cursor: default; }
button.danger { border-color: var(--bad); color: var(--bad); }
.controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0; }
.controls input { flex: 1; min-width: 140px; font: inherit; padding: 6px 8px; border-radius: 8px;
  border: 1px solid var(--line-2); background: var(--bg); color: var(--ink); }
.findings li { font-family: var(--mono); font-size: 12px; overflow-wrap: anywhere; }
.muted { color: var(--muted); }
.full { grid-column: 1 / -1; }
"""

_SCRIPT = """
"use strict";
const ACTIONS = document.body.dataset.actions === "1";
const TOKEN = (document.querySelector('meta[name="cim-token"]') || {}).content || "";
const BAD = ["connection.quarantined", "policy.violation", "call.refused", "call.error",
  "broker.client_refused"];
const WARN = ["connection.disconnected", "connection.process_exited", "worker.warning"];
const GOOD = ["connection.connected", "connection.approved"];
const SHOWN = ["reason", "by", "trigger", "ok", "tool", "call_id", "is_error", "withheld",
  "rule", "action", "manifest_hash", "turn", "model", "stop_reason", "warning", "scope",
  "method", "detail"];
let selected = null;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}

function short(value, size) {
  if (value === null || value === undefined || value === "") return "-";
  const text = String(value);
  return text.length > size ? text.slice(0, size) : text;
}

function describe(item) {
  const event = item.event || {};
  const parts = [];
  for (const key of SHOWN) {
    let value = event[key];
    if (value === undefined || value === null || value === "") continue;
    if (key === "manifest_hash") value = String(value).slice(0, 12);
    let text = String(value);
    if (text.length > 120) text = text.slice(0, 120) + "...";
    parts.push(key + "=" + text);
  }
  const who = event.connection || event.session || "-";
  return String(item.ts || "").slice(11) + "  " + event.event + "  " + who + "  " +
    parts.join(" ");
}

function eventClass(item) {
  const kind = (item.event || {}).event;
  if (BAD.includes(kind)) return "e-bad";
  if (WARN.includes(kind)) return "e-warn";
  if (GOOD.includes(kind)) return "e-ok";
  return "";
}

function fillFeed(list, events) {
  list.replaceChildren();
  for (const item of events.slice().reverse()) {
    list.append(el("li", describe(item), eventClass(item)));
  }
  if (!events.length) list.append(el("li", "No events yet.", "muted"));
}

function renderTable(states) {
  const body = document.getElementById("rows");
  body.replaceChildren();
  if (!states.length) {
    const row = el("tr");
    const cell = el("td", "No connections. Add one with: cim connections add", "muted");
    cell.colSpan = 7;
    row.append(cell);
    body.append(row);
    return;
  }
  for (const s of states) {
    const row = el("tr", null, "row" + (s.id === selected ? " selected" : ""));
    row.dataset.id = s.id;
    row.append(el("td", s.id, "mono"), el("td", s.type),
      el("td", s.status, "status s-" + s.status), el("td", short(s.status_reason, 28)),
      el("td", s.calls + " / " + s.errors), el("td", short(s.last_activity, 20), "mono"),
      el("td", short(s.pinned_manifest_hash, 12), "mono"));
    row.addEventListener("click", function () { selected = s.id; refresh(); });
    body.append(row);
  }
}

function renderDetail(found) {
  const panel = document.getElementById("detail");
  panel.replaceChildren();
  if (!found) { panel.append(el("p", "Select a connection.", "muted")); return; }
  const s = found.state;
  panel.append(el("h3", s.id + " (" + s.type + ")"));
  const facts = el("dl");
  const add = function (name, value) { facts.append(el("dt", name), el("dd", value)); };
  add("status", s.status + (s.status_reason ? " (" + s.status_reason + ")" : ""));
  add("source", s.source || "-");
  add("pin", s.pinned_manifest_hash || "none (not approved yet)");
  add("approved", s.approved_at || "-");
  add("connected since", s.connected_at || "-");
  add("calls", s.calls + " (errors " + s.errors + ", refused " + s.refused + ", " +
    s.consecutive_errors + " in a row)");
  add("lifetime", s.total_calls + " calls, " + s.total_errors + " errors");
  const limits = Object.entries(s.thresholds || {}).map(function (kv) { return kv.join("="); });
  add("thresholds", limits.join(", ") || "-");
  panel.append(facts);
  if (ACTIONS) panel.append(controls(s));
  if (s.status === "quarantined") {
    panel.append(el("p", "Review and approve it in a terminal: cim connections review " + s.id,
      "banner note"));
  }
  panel.append(el("h4", "Findings at the last read (" + found.findings.length + ")"));
  const findings = el("ul", null, "findings");
  for (const f of found.findings) findings.append(el("li", f));
  panel.append(findings);
  panel.append(el("h4", "Recent events"));
  const list = el("ul", null, "feed");
  fillFeed(list, found.events);
  panel.append(list);
}

function controls(s) {
  const box = el("div", null, "controls");
  const connect = el("button", "Connect");
  connect.disabled = !(s.status === "disconnected" || s.status === "error");
  connect.addEventListener("click", function () { act(s.id, "connect", ""); });
  const reason = el("input");
  reason.placeholder = "Reason (logged)";
  reason.maxLength = 200;
  const disconnect = el("button", "Disconnect", "danger");
  disconnect.disabled = s.status === "disconnected";
  disconnect.addEventListener("click", function () { act(s.id, "disconnect", reason.value); });
  box.append(connect, reason, disconnect);
  return box;
}

async function act(id, action, reason) {
  const note = document.getElementById("note");
  note.hidden = true;
  try {
    const response = await fetch("/api/connections/" + encodeURIComponent(id) + "/" + action, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-CIM-Token": TOKEN},
      body: JSON.stringify({reason: reason}),
    });
    const found = await response.json().catch(function () { return {}; });
    note.textContent = response.ok
      ? id + ": " + found.state.status + (found.next ? ". " + found.next : "")
      : action + " refused: " + (found.error || response.status);
    note.className = "banner " + (response.ok ? "note" : "bad");
    note.hidden = false;
  } catch (error) {
    note.textContent = action + " failed: " + error;
    note.className = "banner bad";
    note.hidden = false;
  }
  refresh();
}

async function refresh() {
  const down = document.getElementById("down");
  try {
    const response = await fetch("/api/connections", {cache: "no-store"});
    const found = await response.json();
    down.hidden = found.daemon;
    if (!found.daemon) down.textContent = "No broker daemon: " + found.error +
      ". Start it with: cim broker serve";
    document.getElementById("broker").textContent = found.daemon
      ? "broker pid " + found.broker.pid + ", " + found.broker.sessions + " session(s)" : "";
    renderTable(found.connections);
    fillFeed(document.getElementById("feed"), found.events);
    if (selected && found.connections.some(function (s) { return s.id === selected; })) {
      const one = await fetch("/api/connections/" + encodeURIComponent(selected),
        {cache: "no-store"});
      renderDetail(one.ok ? await one.json() : null);
    } else {
      selected = null;
      renderDetail(null);
    }
  } catch (error) {
    down.hidden = false;
    down.textContent = "The dashboard is not answering: " + error;
  }
}

document.getElementById("theme").addEventListener("click", function () {
  const root = document.documentElement;
  const light = root.getAttribute("data-theme") === "light";
  root.setAttribute("data-theme", light ? "dark" : "light");
  this.textContent = light ? "Light mode" : "Dark mode";
});
refresh();
setInterval(refresh, __POLL_MS__);
"""


def render_connections_page(*, nonce: str, token: str = "", actions: bool = False) -> str:
    """The page. `token` is embedded only when `actions` is on."""
    meta = (
        f'<meta name="cim-token" content="{html.escape(token, quote=True)}">'
        if actions and token
        else ""
    )
    mode = (
        "Connect and Disconnect are on (started with --actions). Approve stays in the terminal."
        if actions
        else "Read-only. Start the dashboard with --actions for Connect and Disconnect."
    )
    safe_nonce = html.escape(nonce, quote=True)
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="en" data-theme="dark">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            "<title>CIM: Connections</title>",
            meta,
            f'<style nonce="{safe_nonce}">{_STYLE}</style>',
            "</head>",
            f'<body data-actions="{1 if actions else 0}">',
            "<header><div><h1>Connections</h1>",
            f'<span class="muted">{html.escape(mode)}</span></div>',
            '<div><span class="muted" id="broker"></span> <a href="/">Status board</a> '
            '<button type="button" id="theme">Light mode</button></div></header>',
            '<p class="banner bad" id="down" hidden></p>',
            '<p class="banner note" id="note" hidden></p>',
            "<main>",
            '<section class="full"><h2>Connections</h2><table><thead><tr>',
            "<th>ID</th><th>Type</th><th>Status</th><th>Reason</th><th>Calls / errors</th>",
            '<th>Last activity</th><th>Pin</th></tr></thead><tbody id="rows"></tbody></table>',
            "</section>",
            '<section><h2>Connection</h2><div id="detail"></div></section>',
            '<section><h2>Live events</h2><ul class="feed" id="feed"></ul></section>',
            "</main>",
            f'<script nonce="{safe_nonce}">{_SCRIPT.replace("__POLL_MS__", str(POLL_MS))}</script>',
            "</body></html>",
        ]
    )
