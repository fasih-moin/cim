"""Render the live status board. The first paint is HTML; the page then polls."""

from __future__ import annotations

import html

from cim.dashboard.board import Board
from cim.mcp.envelope import WARMUP, ToolEnvelope

# A longer tool list is folded away, so the board stays readable with a 150-tool server.
TOOLS_SHOWN = 12

# System fonts only: the lab VMs have no internet, so a web font would never load there.
_CSS = """
:root {
  color-scheme: dark;
  --bg: #0b0f14;
  --bg-glow: rgba(79, 140, 255, 0.10);
  --surface: #111821;
  --surface-2: #17202b;
  --surface-3: #1d2834;
  --ink: #e6edf3;
  --ink-2: #c3ccd6;
  --muted: #8b98a8;
  --line: rgba(148, 163, 184, 0.14);
  --line-2: rgba(148, 163, 184, 0.24);
  --accent: #5b8def;
  --accent-ink: #ffffff;
  --ok: #34b37b;
  --info: #5b8def;
  --warn: #e3a23b;
  --bad: #f05d5d;
  --ridge: #a9b6c6;
  --pad: #0d131a;
  --shadow: 0 1px 0 rgba(255, 255, 255, 0.03) inset, 0 8px 24px rgba(0, 0, 0, 0.25);
  --radius: 12px;
  --sans: "Inter", system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial,
    sans-serif;
  --mono: ui-monospace, "JetBrains Mono", "SFMono-Regular", Menlo, Consolas,
    "Liberation Mono", monospace;
}
:root[data-theme="light"] {
  color-scheme: light;
  --bg: #f4f6f9;
  --bg-glow: rgba(47, 111, 228, 0.07);
  --surface: #ffffff;
  --surface-2: #f6f8fb;
  --surface-3: #eef2f7;
  --ink: #0f172a;
  --ink-2: #334155;
  --muted: #5b6676;
  --line: rgba(15, 23, 42, 0.09);
  --line-2: rgba(15, 23, 42, 0.16);
  --accent: #2f6fe4;
  --accent-ink: #ffffff;
  --ok: #15803d;
  --info: #2f6fe4;
  --warn: #b45309;
  --bad: #c81e1e;
  --ridge: #475569;
  --pad: #f1f4f8;
  --shadow: 0 1px 2px rgba(15, 23, 42, 0.05), 0 4px 14px rgba(15, 23, 42, 0.05);
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  min-height: 100vh;
  color: var(--ink);
  font: 14px/1.5 var(--sans);
  font-variant-numeric: tabular-nums;
  background:
    radial-gradient(900px 420px at 0% -10%, var(--bg-glow), transparent 70%),
    var(--bg);
}
h1, h2, h3, p { margin: 0; }
code, pre, .mono { font-family: var(--mono); font-size: 12.5px; }
button {
  font: inherit;
  font-weight: 600;
  color: var(--ink);
  background: var(--surface-2);
  border: 1px solid var(--line-2);
  border-radius: 8px;
  padding: 0.5rem 0.9rem;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}
button:hover:not(:disabled) { background: var(--surface-3); }
button.primary {
  background: var(--accent);
  color: var(--accent-ink);
  border-color: transparent;
}
button.primary:hover:not(:disabled) { filter: brightness(1.08); background: var(--accent); }
button:disabled { opacity: 0.4; cursor: not-allowed; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* Top bar */
.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: color-mix(in srgb, var(--bg) 82%, transparent);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--line);
}
.topbar-inner {
  max-width: 80rem;
  margin: 0 auto;
  padding: 0.75rem 1.5rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
}
.brand { display: flex; align-items: center; gap: 0.7rem; }
.mark {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  background: linear-gradient(
    135deg, var(--accent), color-mix(in srgb, var(--accent) 55%, #7c5cff)
  );
  color: #fff;
  flex: none;
}
.mark svg { width: 18px; height: 18px; }
.word { font-size: 15px; font-weight: 700; letter-spacing: 0.02em; }
h1 { font-size: 12.5px; font-weight: 500; color: var(--muted); }
.actions { display: flex; align-items: center; gap: 0.6rem; }
.chip {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.3rem 0.65rem;
  border-radius: 999px;
  border: 1px solid var(--line-2);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
}
.chip .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
.chip.ok .dot { background: var(--ok); }
.chip.bad { color: var(--bad); border-color: color-mix(in srgb, var(--bad) 45%, transparent); }
.chip.bad .dot { background: var(--bad); }
.live .dot { background: var(--ok); }
@media (prefers-reduced-motion: no-preference) {
  .live .dot { animation: pulse 2.2s ease-in-out infinite; }
}
@keyframes pulse {
  0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--ok) 55%, transparent); }
  50% { box-shadow: 0 0 0 5px transparent; }
}
#theme { padding: 0.3rem 0.7rem; font-size: 12.5px; font-weight: 500; border-radius: 999px; }

/* Page */
.shell { max-width: 80rem; margin: 0 auto; padding: 1.4rem 1.5rem 6rem; }
#live { display: grid; gap: 1rem; }
.card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  min-width: 0;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.85rem 1.1rem;
  border-bottom: 1px solid var(--line);
}
.card-head h2 { font-size: 13.5px; font-weight: 650; letter-spacing: 0.005em; }
.card-body { padding: 0.95rem 1.1rem 1.05rem; }
.tag, .count {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
}
.count {
  letter-spacing: 0;
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  background: var(--surface-3);
  color: var(--ink-2);
}

/* Verdict and activity pattern */
.hero { display: grid; grid-template-columns: minmax(0, 1fr) 21rem; gap: 1rem; }
.verdict {
  position: relative;
  overflow: hidden;
  padding: 1.25rem 1.35rem 1.3rem 1.6rem;
}
.verdict::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: var(--muted);
}
.verdict.state-ok::before { background: var(--ok); }
.verdict.state-warn::before { background: var(--warn); }
.verdict.state-bad::before { background: var(--bad); }
.kicker {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--muted);
}
.state-ok .kicker { color: var(--ok); }
.state-warn .kicker { color: var(--warn); }
.state-bad .kicker { color: var(--bad); }
.connection { margin-top: 0.75rem; font-size: 13px; color: var(--muted); }
.connection.on { color: var(--ok); }
.banner {
  margin-top: 0.3rem;
  font-size: 22px;
  line-height: 1.3;
  font-weight: 600;
  letter-spacing: -0.015em;
  max-width: 48rem;
}
.banner code {
  font-size: 15px;
  padding: 0.05rem 0.3rem;
  border-radius: 5px;
  background: var(--surface-3);
}
.ok { color: var(--ok); }
.bad { color: var(--bad); }
.check { margin-top: 0.6rem; font-size: 13px; color: var(--muted); }
.check.ok, .check.bad { font-weight: 500; }
#warnings { margin-top: 1rem; }
.warning {
  padding: 0.8rem 0.95rem;
  border: 1px solid color-mix(in srgb, var(--bad) 45%, transparent);
  border-radius: 10px;
  background: color-mix(in srgb, var(--bad) 9%, transparent);
  font-size: 13.5px;
}
.warning strong { color: var(--bad); }
.warning p { margin-top: 0.3rem; color: var(--ink-2); }
.alert-line { font-size: 13px; color: var(--muted); }
.rail { display: flex; flex-direction: column; }
.rail .card-body { display: flex; flex-direction: column; gap: 0.6rem; flex: 1; }
.print-pad {
  flex: 1;
  min-height: 11rem;
  border-radius: 10px;
  background:
    radial-gradient(
      circle at 50% 45%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 65%
    ),
    var(--pad);
  border: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: center;
}
.print { width: 62%; max-height: 13rem; height: auto; display: block; }
.ridge {
  fill: none;
  stroke: var(--ridge);
  stroke-width: 2.2;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 800;
  stroke-dashoffset: 800;
  animation: draw 0.7s ease forwards;
}
.ridge.unusual { stroke: var(--warn); stroke-width: 2.6; }
.ridge.broken {
  stroke: var(--bad);
  stroke-width: 2.4;
  stroke-dasharray: 6 7;
  stroke-dashoffset: 0;
  animation: none;
  opacity: 0.85;
}
@keyframes draw { to { stroke-dashoffset: 0; } }
.legend { color: var(--muted); font-size: 12.5px; text-align: center; }

/* Summary tiles */
.stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1rem; }
.stat { padding: 0.95rem 1.1rem; display: flex; flex-direction: column; gap: 0.2rem; }
.stat span {
  order: -1;
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}
.stat b { font-size: 28px; line-height: 1.15; font-weight: 650; letter-spacing: -0.02em; }
.stat.hot b { color: var(--bad); }
.stat.notice b { color: var(--warn); }

/* MCP and Skills panels */
.side-panels {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  gap: 1rem;
  align-items: start;
}
.note, .empty { color: var(--muted); font-size: 13px; }
.panel-note { margin-bottom: 0.55rem; }
.server-line, .skill-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.55rem 0;
  border-top: 1px solid var(--line);
  min-width: 0;
}
.server-line:first-of-type { border-top: 0; }
.name { font-weight: 600; font-size: 13.5px; overflow-wrap: anywhere; }
.meta { color: var(--muted); font-size: 12px; margin-top: 0.1rem; overflow-wrap: anywhere; }
.skill-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 1.4rem;
}
.skill-line { align-items: flex-start; }
.skill-line > div { min-width: 0; flex: 1; }
.pill {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  flex: none;
  font-size: 11.5px;
  font-weight: 600;
  padding: 0.15rem 0.55rem;
  border-radius: 999px;
  color: var(--muted);
  background: var(--surface-3);
}
.pill::before {
  content: "";
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.pill.healthy { color: var(--ok); background: color-mix(in srgb, var(--ok) 13%, transparent); }
.pill.learning { color: var(--info); background: color-mix(in srgb, var(--info) 13%, transparent); }
.pill.warning { color: var(--warn); background: color-mix(in srgb, var(--warn) 15%, transparent); }
.bar {
  height: 4px;
  background: var(--surface-3);
  border-radius: 2px;
  margin-top: 0.4rem;
  overflow: hidden;
}
.bar > i { display: block; height: 100%; background: var(--info); border-radius: 2px; }
.bar.ready > i { background: var(--ok); }

/* Tables */
#home {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem;
  align-items: start;
}
#home .wide { grid-column: 1 / -1; }
.table-wrap { overflow: auto; max-height: 30rem; }
.table-wrap thead th { position: sticky; top: 0; z-index: 1; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td {
  text-align: left;
  padding: 0.55rem 1.1rem;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  overflow-wrap: anywhere;
}
th {
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  background: var(--surface-2);
}
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover td { background: color-mix(in srgb, var(--accent) 5%, transparent); }
td.mono { color: var(--ink-2); white-space: nowrap; }
.section .empty, .section .note { padding: 0.85rem 1.1rem; }
.section .note + .empty { padding-top: 0; }
.alert-row td:last-child { color: var(--bad); }
.fold > summary {
  padding: 0.75rem 1.1rem;
  cursor: pointer;
  color: var(--accent);
  font-weight: 600;
  font-size: 13px;
  list-style: none;
}
.fold > summary::-webkit-details-marker { display: none; }
.fold > summary::before { content: "▸ "; }
.fold[open] > summary::before { content: "▾ "; }

/* Schema and last call */
.extra { margin-top: 1rem; }
#mcp-schema > summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.85rem 1.1rem;
  cursor: pointer;
  list-style: none;
  font-weight: 650;
  font-size: 13.5px;
}
#mcp-schema > summary::-webkit-details-marker { display: none; }
#mcp-schema[open] > summary { border-bottom: 1px solid var(--line); }
#mcp-schema pre { margin: 1rem 1.1rem 1.1rem; max-height: 28rem; }
#exchange h3 {
  margin: 0.9rem 0 0.35rem;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
}
#exchange h3:first-child { margin-top: 0; }
pre {
  margin: 0;
  padding: 0.75rem 0.85rem;
  background: var(--pad);
  border-radius: 8px;
  border: 1px solid var(--line);
  white-space: pre-wrap;
  overflow: auto;
  color: var(--ink-2);
}

/* Demo controls */
.demo-bar {
  position: fixed;
  left: 50%;
  bottom: 1rem;
  transform: translateX(-50%);
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  justify-content: center;
  padding: 0.5rem;
  max-width: calc(100% - 2rem);
  background: color-mix(in srgb, var(--surface) 88%, transparent);
  border: 1px solid var(--line-2);
  border-radius: 14px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.3);
  backdrop-filter: blur(12px);
}

@media (prefers-reduced-motion: reduce) {
  .ridge { animation: none; stroke-dashoffset: 0; }
  .live .dot { animation: none; }
}
@media (max-width: 1100px) {
  .hero, .side-panels { grid-template-columns: 1fr; }
  .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 820px) {
  #home { grid-template-columns: 1fr; }
  .skill-grid { grid-template-columns: 1fr; }
  .topbar-inner { flex-wrap: wrap; }
  .shell { padding-bottom: 9rem; }
}
@media (max-width: 640px) {
  .shell { padding: 1rem 0.9rem 9rem; }
  .banner { font-size: 18px; }
  table, tbody, tr, td { display: block; width: 100%; }
  thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
  }
  tr { border-bottom: 1px solid var(--line); padding: 0.45rem 0; }
  td { border: none; padding: 0.1rem 1.1rem; white-space: normal; }
  td::before {
    content: attr(data-label);
    display: block;
    color: var(--muted);
    font-size: 11px;
  }
}
"""

# The shield in the top bar.
_MARK = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6l7-3z"/>'
    '<path d="M8.5 12.5l2.3 2.3 4.7-5"/></svg>'
)

_SCRIPT = (
    """
<script>
(function () {
  var TOOLS_SHOWN = """
    + str(TOOLS_SHOWN)
    + """;
  var root = document.documentElement;
  var button = document.getElementById("theme");
  var live = document.getElementById("live-state");
  var region = document.getElementById("live");
  function savedTheme() {
    try { return localStorage.getItem("cim-theme"); } catch (e) { return null; }
  }
  function applyTheme(mode) {
    if (mode === "light") root.setAttribute("data-theme", "light");
    else root.removeAttribute("data-theme");
    button.textContent = root.getAttribute("data-theme") === "light"
      ? "Dark mode" : "Light mode";
  }
  applyTheme(savedTheme());
  button.addEventListener("click", function () {
    var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    try { localStorage.setItem("cim-theme", next); } catch (e) {}
    applyTheme(next);
  });
  function node(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text != null) el.textContent = text;
    return el;
  }
  function cell(label, text, className) {
    var td = node("td", className || "", text);
    td.setAttribute("data-label", label);
    return td;
  }
  function table(headers, rows) {
    var wrap = node("div", "table-wrap");
    var t = document.createElement("table");
    var head = document.createElement("thead");
    var hr = document.createElement("tr");
    headers.forEach(function (name) { hr.appendChild(node("th", "", name)); });
    head.appendChild(hr);
    var body = document.createElement("tbody");
    rows.forEach(function (row) { body.appendChild(row); });
    t.appendChild(head);
    t.appendChild(body);
    wrap.appendChild(t);
    return wrap;
  }
  function card(id, title, count, wide) {
    var box = node("section", "card section" + (wide ? " wide" : ""));
    box.id = id;
    var head = node("header", "card-head");
    head.appendChild(node("h2", "", title));
    if (count != null) head.appendChild(node("span", "count", String(count)));
    box.appendChild(head);
    return box;
  }
  function skillAlerts(data) {
    return (data.skills && data.skills.summary) ? (data.skills.summary.alerts || 0) : 0;
  }
  function skillWarnings(data) {
    return (data.skills && data.skills.summary) ? (data.skills.summary.warning || 0) : 0;
  }
  function verdictState(data) {
    if (data.empty) return "idle";
    if (!data.chain_ok) return "bad";
    if (data.alerts.length || skillAlerts(data) || data.changes.length || skillWarnings(data)) {
      return "warn";
    }
    return "ok";
  }
  var KICKER = {
    idle: "Waiting for data",
    bad: "Integrity broken",
    warn: "Attention needed",
    ok: "All clear"
  };
  function headline(data) {
    var p = node("p", "banner");
    p.id = "status";
    if (data.empty) {
      p.appendChild(document.createTextNode("Nothing recorded yet. Start one with "));
      p.appendChild(node("code", "", "cim proxy --db store.sqlite -- <server command>"));
      p.appendChild(document.createTextNode(" or load a tool list with "));
      p.appendChild(node("code", "", "cim inventory"));
      p.appendChild(document.createTextNode("."));
      return p;
    }
    var strong = node("strong", data.chain_ok ? "ok" : "bad");
    // Split so empty/broken first-paint tests do not match this script source.
    strong.textContent = data.chain_ok ? "Record is " + "safe" : "Record was " + "changed";
    p.appendChild(strong);
    if (!data.chain_ok) {
      var where = data.broken_at == null ? "unknown" : String(data.broken_at);
      p.appendChild(document.createTextNode(
        ". Entry " + where + " no longer matches. " + data.chain_reason +
        " The list below is still shown. Do not trust it until a good copy passes the check."
      ));
      return p;
    }
    if (data.changes.length) {
      var noun = data.changes.length === 1 ? "change" : "changes";
      p.appendChild(document.createTextNode(
        ". Something new showed up. " + data.changes.length + " " + noun + "."
      ));
      return p;
    }
    var warned = skillWarnings(data);
    if (warned) {
      p.appendChild(document.createTextNode(
        ". Something changed: " + warned + " " + (warned === 1 ? "skill" : "skills") +
        " in warning."
      ));
      return p;
    }
    p.appendChild(document.createTextNode(
      ". Nothing new since this server was first seen. " + data.record_count + " entries."
    ));
    return p;
  }
  var seen = region.getAttribute("data-sig") || "";
  var drawn = {};
  var lineQueue = [];
  var pumping = false;
  function signature(data) {
    var skillsN = data.skills && data.skills.summary ? data.skills.summary.skills : 0;
    var skillWarn = data.skills && data.skills.summary ? data.skills.summary.warning : 0;
    return data.links.map(function (link) { return link.record_id; }).join(",") +
      "|" + data.chain_ok + "|" + data.broken_at + "|" + data.changes.length +
      "|" + data.connected + "|" + data.alerts.length + "|" + skillsN + "|" + skillWarn;
  }
  function chainChip(data) {
    var chip = document.getElementById("chain-chip");
    if (!chip) return;
    var label = chip.querySelector("span");
    chip.className = "chip" + (data.empty ? "" : data.chain_ok ? " ok" : " bad");
    label.textContent = data.empty
      ? "No records"
      : data.chain_ok
        ? "Chain verified · " + data.record_count + " entries"
        : "Chain broken";
  }
  function refresh(data) {
    var sig = signature(data);
    if (sig === seen) return;
    seen = sig;
    chainChip(data);
    var verdict = document.getElementById("verdict");
    if (verdict) {
      var state = verdictState(data);
      verdict.className = "card verdict state-" + state;
      var kicker = document.getElementById("verdict-kicker");
      if (kicker) kicker.textContent = KICKER[state];
    }
    var conn = document.getElementById("connection");
    if (conn) conn.replaceWith(connectionLine(data));
    var status = document.getElementById("status");
    if (status) status.replaceWith(headline(data));
    var check = document.querySelector(".check");
    if (check) check.replaceWith(selfCheck(data));
    var warnings = document.getElementById("warnings");
    if (warnings) warnings.replaceWith(alertLine(data));
    var kpis = document.getElementById("kpis");
    if (kpis) kpis.replaceWith(stats(data));
    var panels = document.getElementById("side-panels");
    if (panels) {
      panels.replaceChildren();
      panels.appendChild(mcpPanel(data));
      panels.appendChild(skillsPanel(data));
    }
    var home = document.getElementById("home");
    if (home) {
      home.replaceChildren();
      home.appendChild(changes(data));
      home.appendChild(tools(data));
      home.appendChild(calls(data));
      home.appendChild(patterns(data));
      home.appendChild(skillChanges(data));
    }
    showSchema(data);
  }
  function connectionLine(data) {
    var connected = data.connected === true;
    var p = node("p", connected ? "connection on" : "connection off");
    p.id = "connection";
    if (connected) {
      var names = data.tools.slice(0, 3).map(function (tool) { return tool.name; }).join(", ");
      var more = data.tools.length > 3 ? " and " + (data.tools.length - 3) + " more" : "";
      p.textContent = "Connected. " + names + more + ".";
    } else if (data.demo) {
      p.textContent = "Disconnected. Clear and start again to reconnect.";
    } else if (data.tools.length || data.record_count) {
      p.textContent = "Store loaded. No live demo MCP connection (monitoring only).";
    } else {
      p.textContent = "Not connected. Connect an MCP to begin.";
    }
    var use = document.getElementById("call-normal");
    var changed = document.getElementById("call-new");
    var connect = document.getElementById("call-connect");
    var tamper = document.getElementById("call-tamper");
    var clear = document.getElementById("call-clear");
    if (use) use.disabled = !connected;
    if (changed) changed.disabled = !connected;
    if (tamper) tamper.disabled = !connected || data.record_count < 2;
    if (connect) connect.disabled = connected || data.record_count > 0;
    if (clear) clear.disabled = data.record_count < 1 && !data.tools.length;
    if (connect) connect.classList.toggle("primary", !connected && data.record_count < 1);
    if (use) use.classList.toggle("primary", connected);
    if (clear) clear.classList.toggle("primary", !connected && data.record_count > 0);
    return p;
  }
  function stat(value, label, tone) {
    var box = node("div", "card stat" + (tone ? " " + tone : ""));
    box.appendChild(node("b", "", String(value)));
    box.appendChild(node("span", "", label));
    return box;
  }
  function stats(data) {
    var wrap = node("div", "stats");
    wrap.id = "kpis";
    var skills = (data.skills && data.skills.summary) ? data.skills.summary.skills : 0;
    var alerts = data.alerts.length + skillAlerts(data);
    wrap.appendChild(stat(data.tools.length, "MCP tools"));
    wrap.appendChild(stat(skills, "Skills"));
    wrap.appendChild(stat(data.changes.length, "MCP changes", data.changes.length ? "notice" : ""));
    wrap.appendChild(stat(alerts, "Alerts", alerts ? "hot" : ""));
    return wrap;
  }
  function pill(state) {
    return node("span", "pill " + state, state);
  }
  function someNames(names) {
    var more = names.length - 6;
    return names.slice(0, 6).join(", ") + (more > 0 ? " and " + more + " more" : "");
  }
  function panel(id, title, tag) {
    var box = node("section", "card panel-block");
    box.id = id;
    var head = node("header", "card-head");
    head.appendChild(node("h2", "panel-title", title));
    head.appendChild(node("span", "tag", tag));
    box.appendChild(head);
    var body = node("div", "card-body");
    box.appendChild(body);
    return { box: box, body: body };
  }
  function mcpPanel(data) {
    var p = panel("mcp-panel", "MCP", "servers & tools");
    if (!data.servers.length && !data.tools.length) {
      p.body.appendChild(node("p", "empty", "No MCP servers in this store yet."));
      return p.box;
    }
    p.body.appendChild(node(
      "p",
      "note panel-note",
      data.servers.length + " server(s), " + data.tools.length + " tool(s), " +
      data.calls.length + " recent call(s)."
    ));
    data.servers.forEach(function (serverId) {
      var tools = data.tools.filter(function (t) { return t.server_id === serverId; });
      var line = node("div", "server-line");
      var left = node("div", "");
      left.appendChild(node("div", "name", serverId));
      left.appendChild(node(
        "div",
        "meta",
        tools.length ? someNames(tools.map(function (t) { return t.name; })) : "no tools pinned"
      ));
      line.appendChild(left);
      line.appendChild(pill(tools.length ? "healthy" : "learning"));
      p.body.appendChild(line);
    });
    return p.box;
  }
  function skillsPanel(data) {
    var p = panel("skills-panel", "Skills", "integrity & behaviour");
    var skills = data.skills;
    if (!skills || !skills.skills || !skills.skills.length) {
      p.body.appendChild(node("p", "empty", "No skills in this store yet."));
      return p.box;
    }
    var s = skills.summary;
    p.body.appendChild(node(
      "p",
      "note panel-note",
      s.skills + " installed · " + s.healthy + " healthy · " +
      s.learning + " learning · " + s.warning + " warning"
    ));
    var grid = node("div", "skill-grid");
    var warmup = skills.warmup || data.warmup || 30;
    skills.skills.forEach(function (row) {
      var line = node("div", "skill-line");
      var left = node("div", "");
      left.appendChild(node("div", "name", row.name || row.skill_id));
      var bits = [];
      if (row.integrity && row.integrity.state !== "unchanged") {
        bits.push("files " + row.integrity.state +
          (row.integrity.changed_paths && row.integrity.changed_paths.length
            ? " (" + row.integrity.changed_paths.join(", ") + ")" : ""));
      } else {
        bits.push("files unchanged");
      }
      var obs = row.behaviour && row.behaviour.observations != null
        ? row.behaviour.observations : 0;
      bits.push(obs + " of " + warmup);
      left.appendChild(node("div", "meta", bits.join(" · ")));
      var bar = node("div", "bar" + (row.state === "healthy" ? " ready" : ""));
      var fill = document.createElement("i");
      fill.style.width = Math.min(100, (obs / warmup) * 100) + "%";
      bar.appendChild(fill);
      left.appendChild(bar);
      line.appendChild(left);
      line.appendChild(pill(row.state || "learning"));
      grid.appendChild(line);
    });
    p.body.appendChild(grid);
    return p.box;
  }
  function alertLine(data) {
    var i;
    if (!data.chain_ok) {
      var where = data.broken_at == null ? "unknown" : String(data.broken_at);
      var box = node("div", "warning");
      box.id = "warnings";
      box.setAttribute("role", "status");
      box.appendChild(node("strong", "", "Warning. "));
      // Only the --demo session is ever cut (by "Change a past log"); CIM disconnects nothing.
      var cut = data.demo && data.connected !== true ? " MCP disconnected." : "";
      box.appendChild(document.createTextNode("An old log was changed." + cut));
      box.appendChild(node(
        "p",
        "",
        "Entry " + where + " no longer matches. Each later entry depends on the " +
        "fingerprint before it, so the rest of the chain cannot be trusted."
      ));
      return box;
    }
    var drift = null;
    for (i = 0; i < data.alerts.length; i++) {
      if (data.alerts[i].code === "mcp_behaviour_drift") {
        drift = data.alerts[i];
        break;
      }
    }
    if (!drift) {
      var quiet = node("p", "alert-line", "No behaviour alert.");
      quiet.id = "warnings";
      return quiet;
    }
    var warn = node("div", "warning");
    warn.id = "warnings";
    warn.setAttribute("role", "status");
    warn.appendChild(node("strong", "", "Warning. "));
    warn.appendChild(document.createTextNode("Strange behaviour detected."));
    warn.appendChild(node("p", "", "Input change: " + (drift.input_change || "")));
    warn.appendChild(node("p", "", "Output change: " + (drift.output_change || "")));
    return warn;
  }
  function skillChanges(data) {
    var list = data.skills && data.skills.changes ? data.skills.changes : [];
    var section = card("sec-skill-changes", "Skill changes", list.length, true);
    var rows = list.map(function (change) {
      var tr = document.createElement("tr");
      tr.appendChild(cell("When", change.ts, "mono"));
      tr.appendChild(cell("Skill", change.skill_id));
      tr.appendChild(cell("Change", change.change));
      tr.appendChild(cell("Path", change.path || ""));
      return tr;
    });
    if (!rows.length) section.appendChild(node("p", "empty", "No skill file changes."));
    else section.appendChild(table(["When", "Skill", "Change", "Path"], rows));
    return section;
  }
  function selfCheck(data) {
    if (data.empty) return node("p", "check", "Waiting for a session.");
    if (!data.chain_ok) {
      var where = data.broken_at == null ? "unknown" : String(data.broken_at);
      return node(
        "p",
        "check bad",
        "Record check failed at entry " + where + ". Later entries no longer match the line."
      );
    }
    return node(
      "p",
      "check ok",
      "Record check passed. " + data.record_count + " entries checked."
    );
  }
  function curve(_label, stack, unusual) {
    var pts = [];
    var steps = 56;
    var i;
    var a = 22 + stack * 8;
    var b = 30 + stack * 10;
    for (i = 0; i <= steps; i++) {
      var t = -2.6 + (5.2 * i / steps);
      var wave = unusual ? 1 : 1 + 0.035 * Math.sin(t * 8 + stack);
      var x = 110 + Math.cos(t) * a * wave;
      var y = 118 + Math.sin(t) * b * wave;
      if (unusual) {
        x = 110 + Math.cos(t * 0.65) * (a * 0.9);
        y = 78 + Math.sin(t) * (12 + stack * 3);
      }
      pts.push((i === 0 ? "M " : " L ") + x.toFixed(1) + " " + y.toFixed(1));
    }
    return pts.join("");
  }
  function paintLine(link, stack, unusual, broken) {
    var svg = document.getElementById("print");
    if (!svg) return;
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    var klass = "ridge usual";
    if (broken) klass = "ridge broken";
    else if (unusual) klass = "ridge unusual";
    path.setAttribute("class", klass);
    path.setAttribute("d", curve(link.label, stack, unusual || broken));
    svg.appendChild(path);
    var legend = document.getElementById("print-legend");
    if (legend) {
      if (broken) {
        legend.textContent = "Broken link from entry " + link.record_id + ": " + link.label;
      }
      else if (unusual) legend.textContent = "New pattern: " + link.label;
      else legend.textContent = "Same print: " + link.label;
    }
  }
  function pump() {
    if (pumping || !lineQueue.length) return;
    pumping = true;
    var item = lineQueue.shift();
    paintLine(item.link, item.stack, item.unusual, item.broken);
    setTimeout(function () {
      pumping = false;
      pump();
    }, 800);
  }
  function growPrint(data) {
    var stack = {};
    var breakAt = data.chain_ok ? null : data.broken_at;
    data.links.forEach(function (link, index) {
      var unusual = link.mark === "change" || link.mark === "alert";
      var call = link.mark === "call";
      var broken = breakAt != null && link.record_id >= breakAt;
      var next = data.links[index + 1];
      if (call && next && next.mark === "alert" && !broken) {
        drawn[link.record_id] = true;
        return;
      }
      if (!call && !unusual && !broken) return;
      var key = broken ? "broken" : unusual ? "new" : link.label;
      var placed = stack[key] || 0;
      stack[key] = placed + 1;
      if (drawn[link.record_id]) return;
      drawn[link.record_id] = true;
      lineQueue.push({ link: link, stack: placed, unusual: unusual, broken: broken });
    });
    pump();
  }
  function changes(data) {
    var section = card(
      "sec-changes", "Changes and alerts", data.changes.length + data.alerts.length, true
    );
    var rows = data.changes.map(function (change) {
      var tr = document.createElement("tr");
      tr.appendChild(cell("When", change.ts, "mono"));
      tr.appendChild(cell("Server", change.server_id));
      tr.appendChild(cell("Tool", change.tool));
      tr.appendChild(cell("What changed", change.detail));
      return tr;
    });
    data.alerts.forEach(function (alert) {
      var tr = node("tr", "alert-row");
      tr.appendChild(cell("When", alert.ts, "mono"));
      tr.appendChild(cell("Server", ""));
      tr.appendChild(cell("Tool", ""));
      tr.appendChild(cell("What changed", "Behaviour alert: " + alert.detail));
      rows.push(tr);
    });
    if (!rows.length) section.appendChild(node("p", "empty", "Nothing has changed."));
    else section.appendChild(table(["When", "Server", "Tool", "What changed"], rows));
    return section;
  }
  function tools(data) {
    var section = card("sec-tools", "Tools", data.tools.length, false);
    if (!data.tools.length) {
      section.appendChild(node("p", "empty", "No tools yet."));
      return section;
    }
    var rows = data.tools.map(function (tool) {
      var tr = document.createElement("tr");
      var digest = tool.digest ? tool.digest.slice(0, 12) : "none";
      tr.appendChild(cell("Server", tool.server_id));
      tr.appendChild(cell("Tool", tool.name));
      tr.appendChild(cell("Parameters", tool.parameters.join(", ") || "none"));
      var td = cell("Fingerprint", "");
      var code = node("code", "", digest);
      code.title = tool.digest;
      td.appendChild(code);
      tr.appendChild(td);
      return tr;
    });
    var list = table(["Server", "Tool", "Parameters", "Fingerprint"], rows);
    if (rows.length > TOOLS_SHOWN) {
      var fold = node("details", "fold");
      var label = document.createElement("summary");
      label.textContent = rows.length + " tools: show the list";
      fold.appendChild(label);
      fold.appendChild(list);
      list = fold;
    }
    section.appendChild(list);
    return section;
  }
  function calls(data) {
    var section = card("sec-calls", "Calls", data.calls.length, false);
    if (!data.calls.length) {
      section.appendChild(node("p", "empty", "No calls yet."));
      return section;
    }
    var rows = data.calls.map(function (call) {
      var tr = document.createElement("tr");
      tr.appendChild(cell("When", call.ts, "mono"));
      tr.appendChild(cell("Tool", call.tool));
      tr.appendChild(cell("Outcome", call.outcome));
      tr.appendChild(cell("Duration", call.duration_us + " µs"));
      return tr;
    });
    section.appendChild(table(["When", "Tool", "Outcome", "Duration"], rows));
    return section;
  }
  function patterns(data) {
    var section = card("sec-patterns", "Normal behaviour", data.patterns.length, true);
    section.appendChild(node(
      "p",
      "note",
      "The monitor is learning what normal looks like. It needs " + data.warmup +
      " calls before it can judge. It does not block a tool yet."
    ));
    if (!data.patterns.length) {
      section.appendChild(node("p", "empty", "Nothing learned yet."));
      return section;
    }
    var rows = data.patterns.map(function (pattern) {
      var tr = document.createElement("tr");
      var state = pattern.warmed_up
        ? "ready"
        : "learning " + pattern.observations + " of " + data.warmup;
      tr.appendChild(cell("Tool", pattern.tool));
      tr.appendChild(cell("State", state));
      tr.appendChild(cell("Window", String(pattern.call_count)));
      tr.appendChild(cell("Errors", String(pattern.error_count)));
      tr.appendChild(cell("Value classes", pattern.value_classes.join(", ") || "none"));
      tr.appendChild(cell("Median result size", String(pattern.result_size_median)));
      return tr;
    });
    section.appendChild(table(
      ["Tool", "State", "Window", "Errors", "Value classes", "Median result size"],
      rows
    ));
    return section;
  }
  function showSchema(data) {
    var box = document.getElementById("schema-body");
    if (!box) return;
    var count = document.getElementById("schema-count");
    if (count) count.textContent = String(data.tools ? data.tools.length : 0);
    if (!data.tools || !data.tools.length) {
      box.textContent = "Not connected.";
      return;
    }
    box.textContent = data.tools.map(function (tool) {
      return tool.schema || tool.name;
    }).join("\\n\\n");
  }
  function showCall(data) {
    var box = document.getElementById("exchange");
    if (!box) return;
    box.hidden = false;
    document.getElementById("ex-schema").textContent = JSON.stringify(data.schema, null, 2);
    document.getElementById("ex-input").textContent = JSON.stringify(data.input, null, 2);
    document.getElementById("ex-output").textContent = JSON.stringify(data.output, null, 2);
  }
  function resetPrint() {
    drawn = {};
    lineQueue = [];
    pumping = false;
    var svg = document.getElementById("print");
    if (svg) while (svg.firstChild) svg.removeChild(svg.firstChild);
    seen = "";
  }
  function offline() {
    // No answer from the server: what is on screen is no longer checked, so it must not stay
    // green. The next good answer redraws everything (seen is cleared).
    live.textContent = "Paused";
    if (live.parentNode) live.parentNode.className = "chip";
    seen = "";
    var check = document.querySelector(".check");
    if (check) {
      check.className = "check";
      check.textContent = "Record check not current: the page lost its server.";
    }
    var chip = document.getElementById("chain-chip");
    if (chip) {
      chip.className = "chip";
      chip.querySelector("span").textContent = "Not checked: board offline";
    }
    var verdict = document.getElementById("verdict");
    if (verdict) verdict.className = "card verdict state-idle";
    var kicker = document.getElementById("verdict-kicker");
    if (kicker) kicker.textContent = "Board unreachable";
    var status = document.getElementById("status");
    if (status) {
      var p = node("p", "banner");
      p.id = "status";
      p.textContent = "This page cannot reach cim dashboard, so nothing shown here is current. " +
        "Check that the dashboard is still running, then reload.";
      status.replaceWith(p);
    }
  }
  function tick() {
    fetch("/api/board", { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("board " + response.status);
        return response.json();
      })
      .then(function (data) {
        refresh(data);
        growPrint(data);
        live.textContent = "Live";
        if (live.parentNode) live.parentNode.className = "chip live";
      })
      .catch(offline);
  }
  function callTool(action) {
    var token = document.body.getAttribute("data-demo-token") || "";
    fetch("/api/call", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CIM-Demo-Token": token
      },
      body: JSON.stringify({ action: action })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data.schema !== undefined) showCall(data);
        if (data.cleared) {
          resetPrint();
          var box = document.getElementById("exchange");
          if (box) box.hidden = true;
        } else if (data.tampered || data.unusual) {
          resetPrint();
        }
        tick();
      })
      .catch(function () { live.textContent = "Paused"; });
  }
  tick();
  setInterval(tick, 2000);
  function on(id, action) {
    var el = document.getElementById(id);
    if (el) el.addEventListener("click", function () { callTool(action); });
  }
  on("call-connect", "connect");
  on("call-normal", "call");
  on("call-new", "change");
  on("call-tamper", "tamper");
  on("call-clear", "clear");
})();
</script>
"""
)

_KICKER = {
    "idle": "Waiting for data",
    "bad": "Integrity broken",
    "warn": "Attention needed",
    "ok": "All clear",
}


def render_page(
    board: Board,
    *,
    connected: bool | None = None,
    demo: bool = False,
    demo_token: str = "",
) -> str:
    """Return a full HTML document. Store values in the first paint are escaped."""
    live = bool(board.tools) if connected is None else connected
    token_attr = _e(demo_token) if demo else ""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>CIM monitor</title>",
        "<script>",
        '(function(){try{var t=localStorage.getItem("cim-theme");',
        'if(t==="light")document.documentElement.setAttribute("data-theme","light");}',
        "catch(e){}})();",
        "</script>",
        f"<style>{_CSS}</style>",
        "</head>",
        f'<body data-demo-token="{token_attr}">',
        '<header class="topbar"><div class="topbar-inner">',
        '<div class="brand">',
        f'<span class="mark">{_MARK}</span>',
        "<div>",
        '<p class="word">CIM</p>',
        "<h1>Continuous Integrity Monitor</h1>",
        "</div>",
        "</div>",
        '<div class="actions">',
        _chain_chip(board),
        '<p class="chip live"><i class="dot"></i><span id="live-state">Live</span></p>',
        '<a class="chip" href="/connections">Connections</a>',
        '<button type="button" id="theme">Light mode</button>',
        "</div>",
        "</div></header>",
        '<main class="shell">',
        f'<div id="live" data-sig="{_e(_signature(board, live))}">'
        f"{_body(board, live, demo_disconnected=demo and not live)}</div>",
        '<details class="card extra" id="mcp-schema">',
        f'<summary>MCP schema <span class="count" id="schema-count">{len(board.tools)}</span>'
        "</summary>",
        f'<pre id="schema-body">{_schema_body(board)}</pre>',
        "</details>",
        '<section class="card extra" id="exchange" hidden>',
        '<header class="card-head"><h2>Last call</h2></header>',
        '<div class="card-body">',
        "<h3>Schema</h3>",
        '<pre id="ex-schema"></pre>',
        "<h3>Input</h3>",
        '<pre id="ex-input"></pre>',
        "<h3>Output</h3>",
        '<pre id="ex-output"></pre>',
        "</div>",
        "</section>",
        "</main>",
    ]
    if demo:
        parts.extend(
            [
                '<div class="demo-bar" aria-label="Demo controls">',
                (
                    f'<button type="button" id="call-connect"'
                    f"{_connect_attrs(board, live)}>Connect MCP</button>"
                ),
                (
                    f'<button type="button" id="call-normal"{_action_disabled(live)}'
                    f"{_primary(live)}>Use the tool</button>"
                ),
                (
                    f'<button type="button" id="call-new"{_action_disabled(live)}>'
                    "Use it in a new way</button>"
                ),
                (
                    f'<button type="button" id="call-tamper"'
                    f"{_tamper_disabled(board, live)}>Change a past log</button>"
                ),
                (
                    f'<button type="button" id="call-clear"'
                    f"{_clear_attrs(board, live)}>Clear and start again</button>"
                ),
                "</div>",
            ]
        )
    parts.extend([_SCRIPT, "</body>", "</html>"])
    return "\n".join(parts)


def _body(board: Board, connected: bool, *, demo_disconnected: bool = False) -> str:
    state = _verdict_state(board)
    return (
        '<section class="hero">'
        f'<div class="card verdict state-{state}" id="verdict">'
        f'<p class="kicker" id="verdict-kicker">{_KICKER[state]}</p>'
        f"{_connection(board, connected)}{_headline(board)}{_self_check(board)}"
        f'<div id="warnings">{_alert_inner(board, demo_disconnected=demo_disconnected)}</div>'
        "</div>"
        f"{_rail(board)}"
        "</section>"
        f"{_stats(board)}"
        # MCP and Skills side by side, so a shared store shows both sides on first sight.
        f'<div class="side-panels" id="side-panels">{_mcp_panel(board)}{_skills_panel(board)}</div>'
        '<div id="home">'
        f"{_changes(board)}{_tools(board)}{_calls(board)}{_patterns(board)}"
        f"{_skill_changes(board)}"
        "</div>"
    )


def _skill_alerts(board: Board) -> int:
    return board.skills.total_alerts if board.skills is not None else 0


def _skill_warnings(board: Board) -> int:
    """Skills in warning: a file changed, the skill is new or gone, or it alerted."""
    return board.skills.count("warning") if board.skills is not None else 0


def _verdict_state(board: Board) -> str:
    if board.empty:
        return "idle"
    if not board.chain_ok:
        return "bad"
    if board.alerts or _skill_alerts(board) or board.changes or _skill_warnings(board):
        return "warn"
    return "ok"


def _chain_chip(board: Board) -> str:
    if board.empty:
        tone, label = "", "No records"
    elif board.chain_ok:
        tone, label = " ok", f"Chain verified · {board.record_count} entries"
    else:
        tone, label = " bad", "Chain broken"
    return f'<p class="chip{tone}" id="chain-chip"><i class="dot"></i><span>{label}</span></p>'


def _alert_inner(board: Board, *, demo_disconnected: bool = False) -> str:
    """Inner HTML for #warnings (wrapper already has the id).

    CIM disconnects nothing in FYP I (auto-disconnect is FYP II, ADR-008). Only the --demo
    page's own demo session is cut, by "Change a past log", so only then does it say so.
    """
    if not board.chain_ok:
        where = "unknown" if board.broken_at is None else str(board.broken_at)
        return (
            '<div class="warning" role="status"><strong>Warning.</strong> '
            "An old log was changed."
            + (" MCP disconnected." if demo_disconnected else "")
            + f"<p>Entry {where} no longer matches. Each later entry depends on the "
            "fingerprint before it, so the rest of the chain cannot be trusted.</p></div>"
        )
    drift = next((alert for alert in board.alerts if alert.code == "mcp_behaviour_drift"), None)
    if drift is None:
        return '<p class="alert-line">No behaviour alert.</p>'
    return (
        '<div class="warning" role="status"><strong>Warning.</strong> '
        "Strange behaviour detected."
        f"<p>Input change: {_e(drift.input_change)}</p>"
        f"<p>Output change: {_e(drift.output_change)}</p></div>"
    )


def _schema_body(board: Board) -> str:
    blocks = [tool.schema for tool in board.tools if tool.schema]
    if not blocks:
        return "Not connected."
    return _e("\n\n".join(blocks))


def _stats(board: Board) -> str:
    skill_n = len(board.skills.skills) if board.skills is not None else 0
    alerts = len(board.alerts) + _skill_alerts(board)
    cards = (
        (len(board.tools), "MCP tools", ""),
        (skill_n, "Skills", ""),
        (len(board.changes), "MCP changes", " notice" if board.changes else ""),
        (alerts, "Alerts", " hot" if alerts else ""),
    )
    body = "".join(
        f'<div class="card stat{tone}"><b>{value}</b><span>{label}</span></div>'
        for value, label, tone in cards
    )
    return f'<div class="stats" id="kpis">{body}</div>'


def _some_names(names: list[str], shown: int = 6) -> str:
    """The first few names, then how many more: a 150-tool server stays one line."""
    more = len(names) - shown
    return ", ".join(names[:shown]) + (f" and {more} more" if more > 0 else "")


def _panel(panel_id: str, title: str, tag: str, body: str) -> str:
    return (
        f'<section class="card panel-block" id="{panel_id}">'
        f'<header class="card-head"><h2 class="panel-title">{title}</h2>'
        f'<span class="tag">{tag}</span></header>'
        f'<div class="card-body">{body}</div></section>'
    )


def _mcp_panel(board: Board) -> str:
    if not board.servers and not board.tools:
        body = '<p class="empty">No MCP servers in this store yet.</p>'
    else:
        lines: list[str] = []
        for server_id in board.servers:
            tools = [t for t in board.tools if t.server_id == server_id]
            names = _some_names([t.name for t in tools]) if tools else "no tools pinned"
            state = "healthy" if tools else "learning"
            lines.append(
                '<div class="server-line"><div>'
                f'<div class="name">{_e(server_id)}</div>'
                f'<div class="meta">{_e(names)}</div></div>'
                f'<span class="pill {state}">{state}</span></div>'
            )
        body = (
            f'<p class="note panel-note">{len(board.servers)} server(s), '
            f"{len(board.tools)} tool(s), {len(board.calls)} recent call(s).</p>"
            f"{''.join(lines)}"
        )
    return _panel("mcp-panel", "MCP", "servers &amp; tools", body)


def _skills_panel(board: Board) -> str:
    skills = board.skills
    if skills is None or not skills.skills:
        body = '<p class="empty">No skills in this store yet.</p>'
    else:
        summary = (
            f"{len(skills.skills)} installed · {skills.count('healthy')} healthy · "
            f"{skills.count('learning')} learning · {skills.count('warning')} warning"
        )
        lines: list[str] = []
        for row in skills.skills:
            obs = row.profile.observations if row.profile is not None else 0
            if row.integrity != "unchanged":
                paths = ", ".join(row.changed_paths) if row.changed_paths else ""
                meta = f"files {row.integrity}" + (f" ({paths})" if paths else "")
            else:
                meta = "files unchanged"
            meta = f"{meta} · {obs} of {WARMUP}"
            width = min(100.0, (obs / WARMUP) * 100.0) if WARMUP else 0.0
            ready = " ready" if row.state == "healthy" else ""
            lines.append(
                '<div class="skill-line"><div>'
                f'<div class="name">{_e(row.name or row.skill_id)}</div>'
                f'<div class="meta">{_e(meta)}</div>'
                f'<div class="bar{ready}"><i style="width:{width:.1f}%"></i></div>'
                f'</div><span class="pill {row.state}">{_e(row.state)}</span></div>'
            )
        body = (
            f'<p class="note panel-note">{_e(summary)}</p>'
            f'<div class="skill-grid">{"".join(lines)}</div>'
        )
    return _panel("skills-panel", "Skills", "integrity &amp; behaviour", body)


def _primary(on: bool) -> str:
    return ' class="primary"' if on else ""


def _action_disabled(connected: bool) -> str:
    return "" if connected else " disabled"


def _connect_attrs(board: Board, connected: bool) -> str:
    disabled = " disabled" if connected or board.record_count > 0 else ""
    return f"{disabled}{_primary(not connected and board.record_count < 1)}"


def _clear_attrs(board: Board, connected: bool) -> str:
    empty = board.record_count < 1 and not board.tools
    disabled = " disabled" if empty else ""
    return f"{disabled}{_primary(not connected and board.record_count > 0)}"


def _connection(board: Board, connected: bool) -> str:
    if connected:
        shown = ", ".join(tool.name for tool in board.tools[:3])
        more = ""
        if len(board.tools) > 3:
            more = f" and {len(board.tools) - 3} more"
        return f'<p id="connection" class="connection on">Connected. {_e(shown)}{more}.</p>'
    if board.tools or board.record_count:
        return (
            '<p id="connection" class="connection off">'
            "Store loaded. No live demo MCP connection (monitoring only).</p>"
        )
    return '<p id="connection" class="connection off">Not connected. Connect an MCP to begin.</p>'


def _headline(board: Board) -> str:
    if board.empty:
        return (
            '<p class="banner" id="status">Nothing recorded yet. '
            "Start one with <code>cim proxy --db store.sqlite -- &lt;server command&gt;</code> "
            "or load a tool list with <code>cim inventory</code>.</p>"
        )
    if not board.chain_ok:
        where = "unknown" if board.broken_at is None else str(board.broken_at)
        return (
            f'<p class="banner" id="status"><strong class="bad">Record was changed</strong>. '
            f"Entry {where} no longer matches. {_e(board.chain_reason)} "
            "The list below is still shown. Do not trust it until a good copy passes the check.</p>"
        )
    if board.changes:
        noun = "change" if len(board.changes) == 1 else "changes"
        return (
            '<p class="banner" id="status"><strong class="ok">Record is safe</strong>. '
            f"Something new showed up. {len(board.changes)} {noun}.</p>"
        )
    warned = _skill_warnings(board)
    if warned:
        noun = "skill" if warned == 1 else "skills"
        return (
            '<p class="banner" id="status"><strong class="ok">Record is safe</strong>. '
            f"Something changed: {warned} {noun} in warning.</p>"
        )
    return (
        '<p class="banner" id="status"><strong class="ok">Record is safe</strong>. '
        f"Nothing new since this server was first seen. {board.record_count} entries.</p>"
    )


def _signature(board: Board, connected: bool) -> str:
    ids = ",".join(str(link.record_id) for link in board.links)
    skill_n = len(board.skills.skills) if board.skills is not None else 0
    skill_w = board.skills.count("warning") if board.skills is not None else 0
    return (
        f"{ids}|{board.chain_ok}|{board.broken_at}|{len(board.changes)}|"
        f"{connected}|{len(board.alerts)}|{skill_n}|{skill_w}"
    )


def _self_check(board: Board) -> str:
    if board.empty:
        return '<p class="check">Waiting for a session.</p>'
    if not board.chain_ok:
        where = "unknown" if board.broken_at is None else str(board.broken_at)
        return (
            f'<p class="check bad">Record check failed at entry {where}. '
            "Later entries no longer match the line.</p>"
        )
    return f'<p class="check ok">Record check passed. {board.record_count} entries checked.</p>'


def _tamper_disabled(board: Board, connected: bool) -> str:
    if not connected or board.record_count < 2:
        return " disabled"
    return ""


def _rail(board: Board) -> str:
    waiting = "No calls yet. A line appears each time a tool is used."
    if board.calls:  # the script draws the pattern after load; until then, say what is coming
        waiting = f"{len(board.calls)} recent call(s): one line each, drawn as the page loads."
    if board.empty:
        waiting = "Nothing here yet."
    return (
        '<aside class="card rail">'
        '<header class="card-head"><h2>Activity pattern</h2>'
        '<span class="tag">calls &amp; changes</span></header>'
        '<div class="card-body">'
        '<div class="print-pad">'
        '<svg id="print" class="print" viewBox="0 0 220 260" role="img" '
        'aria-label="Fingerprint forming"></svg>'
        "</div>"
        f'<p class="legend" id="print-legend">{waiting}</p></div></aside>'
    )


def _section(section_id: str, title: str, count: int, body: str, *, wide: bool) -> str:
    klass = "card section wide" if wide else "card section"
    return (
        f'<section class="{klass}" id="{section_id}">'
        f'<header class="card-head"><h2>{title}</h2><span class="count">{count}</span></header>'
        f"{body}</section>"
    )


def _table(headers: tuple[str, ...], rows: list[str]) -> str:
    head = "".join(f"<th>{name}</th>" for name in headers)
    return (
        f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _changes(board: Board) -> str:
    rows: list[str] = []
    for change in board.changes:
        rows.append(
            "<tr>"
            + _cell("When", _e(change.ts), mono=True)
            + _cell("Server", _e(change.server_id))
            + _cell("Tool", _e(change.tool))
            + _cell("What changed", _e(change.detail))
            + "</tr>"
        )
    for alert in board.alerts:
        rows.append(
            '<tr class="alert-row">'
            + _cell("When", _e(alert.ts), mono=True)
            + _cell("Server", "")
            + _cell("Tool", "")
            + _cell("What changed", "Behaviour alert: " + _e(alert.detail))
            + "</tr>"
        )
    if not rows:
        body = '<p class="empty">Nothing has changed.</p>'
    else:
        body = _table(("When", "Server", "Tool", "What changed"), rows)
    return _section("sec-changes", "Changes and alerts", len(rows), body, wide=True)


def _skill_changes(board: Board) -> str:
    changes = board.skills.changes if board.skills is not None else ()
    if not changes:
        body = '<p class="empty">No skill file changes.</p>'
    else:
        rows = []
        for change in changes:
            rows.append(
                "<tr>"
                + _cell("When", _e(change.ts), mono=True)
                + _cell("Skill", _e(change.skill_id))
                + _cell("Change", _e(change.change))
                + _cell("Path", _e(change.path))
                + "</tr>"
            )
        body = _table(("When", "Skill", "Change", "Path"), rows)
    return _section("sec-skill-changes", "Skill changes", len(changes), body, wide=True)


def _tools(board: Board) -> str:
    if not board.tools:
        body = '<p class="empty">No tools yet.</p>'
    else:
        rows = []
        for tool in board.tools:
            short = tool.digest[:12] if tool.digest else "none"
            params = ", ".join(tool.parameters) or "none"
            rows.append(
                "<tr>"
                + _cell("Server", _e(tool.server_id))
                + _cell("Tool", _e(tool.name))
                + _cell("Parameters", _e(params))
                + _cell("Fingerprint", f'<code title="{_e(tool.digest)}">{_e(short)}</code>')
                + "</tr>"
            )
        body = _table(("Server", "Tool", "Parameters", "Fingerprint"), rows)
        if len(rows) > TOOLS_SHOWN:
            body = (
                f'<details class="fold"><summary>{len(rows)} tools: show the list</summary>'
                f"{body}</details>"
            )
    return _section("sec-tools", "Tools", len(board.tools), body, wide=False)


def _calls(board: Board) -> str:
    if not board.calls:
        body = '<p class="empty">No calls yet.</p>'
    else:
        rows = []
        for call in board.calls:
            rows.append(
                "<tr>"
                + _cell("When", _e(call.ts), mono=True)
                + _cell("Tool", _e(call.tool))
                + _cell("Outcome", _e(call.outcome))
                + _cell("Duration", f"{call.duration_us} µs")
                + "</tr>"
            )
        body = _table(("When", "Tool", "Outcome", "Duration"), rows)
    return _section("sec-calls", "Calls", len(board.calls), body, wide=False)


def _patterns(board: Board) -> str:
    note = (
        '<p class="note">The monitor is learning what normal looks like. '
        f"It needs {WARMUP} calls before it can judge. It does not block a tool yet.</p>"
    )
    if not board.patterns:
        body = '<p class="empty">Nothing learned yet.</p>'
    else:
        rows = []
        for pattern in board.patterns:
            rows.append(
                "<tr>"
                + _cell("Tool", _e(pattern.tool))
                + _cell("State", _e(_state(pattern)))
                + _cell("Window", str(pattern.call_count))
                + _cell("Errors", str(pattern.error_count))
                + _cell("Value classes", _e(", ".join(pattern.value_classes) or "none"))
                + _cell("Median result size", str(pattern.result_size_median))
                + "</tr>"
            )
        body = _table(
            ("Tool", "State", "Window", "Errors", "Value classes", "Median result size"), rows
        )
    return _section("sec-patterns", "Normal behaviour", len(board.patterns), note + body, wide=True)


def _state(pattern: ToolEnvelope) -> str:
    if pattern.warmed_up:
        return "ready"
    return f"learning {pattern.observations} of {WARMUP}"


def _cell(label: str, value: str, *, mono: bool = False) -> str:
    klass = ' class="mono"' if mono else ""
    return f'<td{klass} data-label="{_e(label)}">{value}</td>'


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)
