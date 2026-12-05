"""Draw the diagrams of the SRS report (docs/report/figures/srs/*.png).

Every diagram is drawn for a portrait page: the same width (1040 px, which fills the text
width of the SRS template), the same background, the same box styles and the same text
sizes, so the figures look alike throughout the report and their text prints at about the
size of the body text. The dashboard figures are screenshots and are not made here
(see HANDOFF / the report's Appendix C.4 for how they were taken).

Usage::

    python3 scripts/report/srs_figures.py --out <dir> [--fonts <dir>] [--chrome <binary>]

Writes one HTML file per figure into --out. With --chrome (a Chrome or chrome-headless-shell
binary), also renders each one to PNG at twice the size. --fonts is a folder holding
Inter.woff2 and JetBrainsMono.woff2 (Google Fonts, OFL); without it the system sans is used.
"""

# ruff: noqa: E501, UP031  (figure layouts and CSS read best one item per line; the CSS keeps % formatting because of its braces)
from __future__ import annotations

import argparse
import html
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

W = 1040
BG = "#F4F6F9"
BLUE, GREEN, AMBER, ORANGE, INK, GREY = (
    "#1F63C4",
    "#2E7D4F",
    "#9A6700",
    "#A9530C",
    "#13212E",
    "#7D8A97",
)

CSS = """
body{margin:0;background:%(bg)s}
.fig{position:relative;width:%(w)spx;background:%(bg)s;overflow:hidden;font-family:Inter,Arial,sans-serif}
.n{position:absolute;box-sizing:border-box;border:3px solid #CBD5DE;background:#FFFFFF;border-radius:14px;
   padding:12px 18px;display:flex;flex-direction:column;justify-content:center;gap:4px}
.n p{margin:0}
.l{font-size:20px;font-weight:700;letter-spacing:1.5px;line-height:1.25;color:%(blue)s}
.t{font-size:24px;font-weight:700;line-height:1.25;color:%(ink)s}
.d{font-size:22px;line-height:1.32;color:#3F4C59}
.m{font-family:'JetBrains Mono','Courier New',monospace;font-size:21px;line-height:1.35;color:%(ink)s}
.c{align-items:center;text-align:center}
.top{justify-content:flex-start}
.mcp{border-color:%(blue)s;background:#E3EDFA}
.skill{border-color:%(green)s;background:#E1F1E6}
.skill .l{color:%(green)s}
.shared{border-color:%(amber)s;background:#F8EDCF}
.shared .l{color:%(amber)s}
.ext{border-style:dashed;border-color:%(grey)s;background:#EEF1F4}
.hot{border-color:%(orange)s;background:#FBEADB}
.hot .l{color:%(orange)s}
.dark{border-color:%(ink)s;background:%(ink)s}
.dark .d{color:#AEBDCB}
.oval{border-radius:42px;padding:6px 18px}
.lbl{position:absolute;margin:0;font-size:22px;line-height:1.3;color:#3F4C59}
.frame{position:absolute;box-sizing:border-box;border-radius:20px}
.badge{width:52px;height:52px;border-radius:26px;background:%(blue)s;color:#FFFFFF;font-size:26px;
   font-weight:700;display:flex;align-items:center;justify-content:center;flex:none}
""" % {
    "bg": BG,
    "w": W,
    "blue": BLUE,
    "green": GREEN,
    "amber": AMBER,
    "orange": ORANGE,
    "ink": INK,
    "grey": GREY,
}


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def top(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y)

    @property
    def bottom(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h)

    @property
    def left(self) -> tuple[float, float]:
        return (self.x, self.y + self.h / 2)

    @property
    def right(self) -> tuple[float, float]:
        return (self.x + self.w, self.y + self.h / 2)


@dataclass
class Fig:
    name: str
    h: int
    under: list[str] = field(default_factory=list)
    over: list[str] = field(default_factory=list)
    svg: list[str] = field(default_factory=list)

    def box(
        self, x: float, y: float, w: float, h: float, cls: str, inner: str, style: str = ""
    ) -> Box:
        self.under.append(
            f'<div class="n {cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;{style}">{inner}</div>'
        )
        return Box(x, y, w, h)

    def frame(self, x: float, y: float, w: float, h: float, style: str) -> None:
        self.under.insert(
            0,
            f'<div class="frame" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;{style}"></div>',
        )

    def label(self, x: float, y: float, w: float, inner: str, style: str = "") -> None:
        self.over.append(
            f'<p class="lbl" style="left:{x}px;top:{y}px;width:{w}px;{style}">{inner}</p>'
        )

    def arrow(
        self,
        pts: list[tuple[float, float]],
        color: str = INK,
        width: float = 3,
        head: str = "end",
        dash: bool = False,
    ) -> None:
        q = list(pts)
        hl = 4 * width

        def cut(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
            d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
            return (b[0] - (b[0] - a[0]) / d * hl * 0.9, b[1] - (b[1] - a[1]) / d * hl * 0.9)

        if head in ("end", "both"):
            q[-1] = cut(pts[-2], pts[-1])
        if head == "both":
            q[0] = cut(pts[1], pts[0])
        dashes = ' stroke-dasharray="11 8"' if dash else ""
        d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in q)
        self.svg.append(
            f'<path d="{d}" stroke="{color}" stroke-width="{width}" fill="none" '
            f'stroke-linejoin="round" stroke-linecap="round"{dashes}/>'
        )
        if head in ("end", "both"):
            self.svg.append(_head(pts[-2], pts[-1], width, color))
        if head == "both":
            self.svg.append(_head(pts[1], pts[0], width, color))

    def line(
        self, a: tuple[float, float], b: tuple[float, float], color: str = INK, width: float = 3
    ) -> None:
        self.arrow([a, b], color, width, head="none")

    def actor(self, cx: float, cy: float) -> None:
        s = (
            f'<circle cx="{cx}" cy="{cy}" r="20" fill="#FFFFFF" stroke="{INK}" stroke-width="4"/>'
            f'<path d="M{cx} {cy + 20} L{cx} {cy + 75} M{cx - 34} {cy + 42} L{cx + 34} {cy + 42} '
            f'M{cx} {cy + 75} L{cx - 28} {cy + 120} M{cx} {cy + 75} L{cx + 28} {cy + 120}" '
            f'stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/>'
        )
        self.svg.append(s)

    def html(self) -> str:
        svg = f'<svg width="{W}" height="{self.h}" style="position:absolute;left:0;top:0">{"".join(self.svg)}</svg>'
        body = "".join(self.under) + svg + "".join(self.over)
        return f'<div class="fig" id="{self.name}" style="height:{self.h}px">{body}</div>'


def _head(a: tuple[float, float], b: tuple[float, float], w: float, color: str) -> str:
    d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
    ux, uy = (b[0] - a[0]) / d, (b[1] - a[1]) / d
    s = 4 * w
    bx, by = b[0] - ux * s, b[1] - uy * s
    px, py = -uy * s * 0.55, ux * s * 0.55
    return (
        f'<polygon points="{b[0]:.1f},{b[1]:.1f} {bx + px:.1f},{by + py:.1f} {bx - px:.1f},{by - py:.1f}" '
        f'fill="{color}"/>'
    )


def t(s: str) -> str:
    return f'<p class="t">{s}</p>'


def d(s: str) -> str:
    return f'<p class="d">{s}</p>'


def lab(s: str) -> str:
    return f'<p class="l">{s}</p>'


def m(s: str) -> str:
    return f'<p class="m">{html.escape(s)}</p>'


# ----------------------------------------------------------------------------- figures


def usecases() -> Fig:
    f = Fig("usecases", 908)
    f.frame(180, 24, 680, 860, f"border:3px solid {INK};background:#FFFFFF")
    f.label(180, 34, 680, "CIM", f"text-align:center;font-weight:700;color:{GREY}")
    rows = [76, 186, 296, 416, 560, 700]
    left = [
        "UC-1|Initialise CIM",
        "UC-2|Take an inventory",
        "UC-3|Watch skill files",
        "UC-12|Supervise the collectors",
        "UC-4|Capture MCP tool calls",
        "UC-6|Run a skill under trace",
    ]
    right = [
        "UC-8|Check status and events",
        "UC-9|Verify the chain",
        "UC-10|Watch the dashboard",
        "UC-11|Run attacks and the demo",
        "UC-5|Detect a rug pull",
        "UC-7|Detect behaviour drift",
    ]
    boxes: dict[str, Box] = {}
    for col, x in ((left, 200), (right, 550)):
        for i, item in enumerate(col):
            uid, name = item.split("|")
            cls = "shared" if uid in ("UC-5", "UC-7") else "mcp"
            boxes[uid] = f.box(
                x, rows[i], 290, 84, f"{cls} oval c", d(f'<b style="color:{INK}">{uid}</b> {name}')
            )
    f.actor(92, 210)
    f.actor(92, 620)
    f.actor(948, 210)
    f.label(12, 340, 160, f'<b style="color:{INK}">Operator</b>', "text-align:center")
    f.label(12, 750, 160, f'<b style="color:{INK}">Agent harness</b>', "text-align:center")
    f.label(868, 340, 160, f'<b style="color:{INK}">Operator or examiner</b>', "text-align:center")
    for u in ("UC-1", "UC-2", "UC-3", "UC-12"):
        f.line((126, 252), boxes[u].left)
    for u in ("UC-4", "UC-6"):
        f.line((126, 662), boxes[u].left)
    for u in ("UC-8", "UC-9", "UC-10", "UC-11"):
        f.line((914, 252), boxes[u].right)
    f.arrow([boxes["UC-4"].right, boxes["UC-5"].left], AMBER, dash=True)
    f.arrow([(490, 620), (550, 728)], AMBER, dash=True)
    f.arrow([boxes["UC-6"].right, boxes["UC-7"].left], AMBER, dash=True)
    f.arrow([boxes["UC-12"].top, boxes["UC-3"].bottom], AMBER, dash=True)
    f.label(
        200,
        812,
        640,
        f'<span style="color:{AMBER}">Dashed arrows: «include», a step CIM performs itself as part of another use case</span>',
    )
    return f


def architecture() -> Fig:
    f = Fig("architecture", 1014)
    ag = f.box(24, 24, 992, 96, "c", t("AI agent client: Cursor, Claude, or the demo script"))
    px = f.box(
        24,
        180,
        300,
        120,
        "mcp",
        t('cim proxy, <span style="white-space:nowrap">http-gateway</span>')
        + d("records every tool call"),
    )
    ex = f.box(
        716, 180, 300, 120, "skill", t("cim skills exec") + d("traced run in its own cgroup")
    )
    sv = f.box(24, 360, 300, 110, "ext", t("MCP server") + d("HexStrike AI, 150 tools"))
    sk = f.box(716, 360, 300, 110, "ext", t("Skill folder") + d("SKILL.md + helper scripts"))
    sc = f.box(
        24,
        530,
        646,
        120,
        "shared c",
        t("Shared scorer") + d("never-seen values · z ≥ 4 · names the top 3 features"),
    )
    iw = f.box(
        716,
        530,
        300,
        120,
        "skill",
        t("Integrity watcher") + d("file hashes; tool lists vs the pin"),
    )
    st = f.box(
        24,
        710,
        992,
        110,
        "shared c",
        t("Evidence store") + d("SQLite · every record hash-chained to the one before"),
    )
    vw = f.box(
        24,
        880,
        470,
        110,
        "shared",
        t("cim status, events, dashboard") + d("read the store; write nothing"),
    )
    f.box(
        546,
        880,
        470,
        110,
        "shared",
        t("cim watch") + d("supervises the collectors; restarts one that stops"),
    )
    f.arrow([(174, ag.y + ag.h), px.top], BLUE)
    f.arrow([(866, ag.y + ag.h), ex.top], GREEN)
    f.arrow([px.bottom, sv.top], BLUE, head="both")
    f.arrow([ex.bottom, sk.top], GREEN)
    f.arrow([sk.bottom, iw.top], GREEN)
    f.arrow([px.right, (400, 240), (400, sc.y)], BLUE)
    f.arrow([ex.left, (640, 240), (640, sc.y)], GREEN)
    f.arrow([(347, sc.y + sc.h), (347, st.y)], AMBER)
    f.arrow([iw.bottom, (866, st.y)], GREEN)
    f.arrow([(259, st.y + st.h), (259, vw.y)], AMBER)
    f.label(188, 318, 140, "unchanged")
    f.label(414, 380, 212, "one observation per call or run", "text-align:center")
    f.label(700, 318, 152, "runs a helper", "text-align:right")
    return f


def lab_fig() -> Fig:
    f = Fig("lab", 880)
    f.frame(24, 24, 992, 832, f"border:3px dashed {GREY};background:#FAFBFC")
    f.label(
        56,
        44,
        928,
        "ONE LAPTOP (KVM) · PRIVATE NETWORK 10.10.10.0/24 · NO INTERNET",
        "font-size:20px;font-weight:700;letter-spacing:1.5px;color:#5E6B78",
    )
    mon = f.box(
        56,
        90,
        928,
        330,
        "mcp top",
        lab("VM-MON · 10.10.10.10")
        + t("The monitored host")
        + d(
            "<b>Agent stand-in:</b> the demo script calls tools and runs skills, the way Cursor or Claude would"
        )
        + d("<b>HexStrike AI:</b> the MCP server, 150 security tools, at a pinned commit")
        + d("<b>15 skills:</b> 11 benign, 4 inert suspicious stand-ins")
        + d(
            "<b>CIM:</b> cim watch as a service, cim proxy, cim skills exec, the evidence store and the dashboard"
        ),
        "padding:20px 26px;gap:8px",
    )
    tgt = f.box(
        56,
        600,
        440,
        230,
        "top",
        lab("VM-TGT · 10.10.10.20")
        + t("Safe practice targets")
        + d("httpd 2.4.49, tomcat 8.5.19 and redis 4.0.14 in Docker, pinned by image digest"),
        "padding:20px 26px;gap:8px",
    )
    lst = f.box(
        544,
        600,
        440,
        230,
        "hot top",
        lab("LISTENER · 10.10.10.30")
        + t("The fake attacker’s server")
        + d("Listens on ports 80, 443, 4444, 8080 and 9000 and logs every byte it is sent"),
        "padding:20px 26px;gap:8px",
    )
    f.arrow([(tgt.top[0], mon.y + mon.h), tgt.top], BLUE, width=4)
    f.arrow([(lst.top[0], mon.y + mon.h), lst.top], ORANGE, width=4, dash=True)
    f.label(
        292,
        446,
        220,
        f'<b style="color:{BLUE}">① Normal work:</b> HexStrike scans the targets through cim proxy',
    )
    f.label(
        780,
        446,
        210,
        f'<b style="color:{ORANGE}">② Simulated attack (A3):</b> a triggered skill sends data here',
    )
    return f


def integrity() -> Fig:
    f = Fig("integrity", 840)
    cols = [
        (
            24,
            "skill",
            GREEN,
            "SKILLS",
            [
                ("FILES", "Every file of every skill: SKILL.md and its scripts"),
                ("BASELINE", "SHA-256 of each file; one baseline record per skill"),
                ("WATCH", "inotify says “look now”; a sweep re-hashes every interval"),
                ("RECORD", "“modify scripts/toc.py”, written once, within about 2 s"),
            ],
        ),
        (
            540,
            "mcp",
            BLUE,
            "MCP",
            [
                ("TOOL LIST", "The server’s answer to tools/list"),
                ("PIN", "A digest per tool over its name, description and schema"),
                ("COMPARE", "Every later list (a sweep, or live in the proxy) against the pin"),
                ("RECORD", "“nmap_scan: added parameter bcc”, one per changed field"),
            ],
        ),
    ]
    for x, cls, color, head, steps in cols:
        f.box(
            x + 158,
            24,
            160,
            46,
            "c",
            f'<p class="l" style="color:#FFFFFF">{head}</p>',
            f"background:{color};border-color:{color};border-radius:23px;padding:4px",
        )
        prev = None
        for i, (lb, text) in enumerate(steps):
            b = f.box(
                x,
                100 + i * 170,
                476,
                120,
                f"{cls} top",
                lab(lb) + d(text),
                "padding:14px 20px;gap:6px",
            )
            if prev:
                f.arrow([prev.bottom, b.top], color)
            prev = b
    f.label(
        24,
        768,
        992,
        f'<b style="color:{INK}">Only a hash decides what changed: reading a file, or writing '
        "the same bytes back, records nothing.</b>",
        "text-align:center",
    )
    return f


def proxy() -> Fig:
    f = Fig("proxy", 938)
    a = f.box(24, 24, 420, 110, "", t("Agent client") + d("Cursor, Claude, the demo script"))
    p = f.box(24, 194, 420, 120, "mcp", t("cim proxy") + d("forwards every byte, both ways"))
    s = f.box(24, 374, 420, 110, "ext", t("MCP server") + d("HexStrike AI, started by the proxy"))
    o = f.box(
        520,
        164,
        496,
        190,
        "mcp top",
        t("One observation per tools/call")
        + d(
            "tool · order in the session · argument shape · value classes (private_ip, public_ip, "
            "domain, path) · outcome · result size · duration"
        ),
        "background:#FFFFFF;padding:14px 20px",
    )
    sc = f.box(
        520,
        414,
        496,
        110,
        "shared",
        t("Scorer, then the store") + d("alert if a value is new or a size is far from normal"),
    )
    f.arrow([a.bottom, p.top], BLUE, head="both")
    f.arrow([p.bottom, s.top], BLUE, head="both")
    f.arrow([p.right, (o.x, p.right[1])], BLUE)
    f.arrow([(768, o.y + o.h), (768, sc.y)], AMBER)
    f.label(250, 146, 180, "JSON-RPC")
    f.label(250, 326, 180, "unchanged")
    props = [
        ("Fails open", "A frame CIM cannot parse still reaches the client, and leaves an alert"),
        (
            "Never slows the agent",
            "Writes run on their own thread: +0.09 ms per call (median), 0.50 ms at p95",
        ),
        (
            "HTTP too",
            "cim http-gateway does the same; Authorization and Cookie are passed on, never stored",
        ),
    ]
    for i, (tt, dd) in enumerate(props):
        f.box(24, 574 + i * 120, 992, 100, "", t(tt) + d(dd))
    return f


def cgroup() -> Fig:
    f = Fig("cgroup", 1028)
    s1 = f.box(
        24,
        24,
        992,
        110,
        "",
        t("1 · The agent runs a helper through CIM")
        + m("cim skills exec meeting-brief -- scripts/brief.py notes.md"),
    )
    f.frame(24, 194, 992, 500, f"border:4px solid {GREEN};background:#E1F1E6")
    f.label(
        52,
        210,
        936,
        "CGROUP made for this one run: a systemd user scope named after the skill",
        f"font-weight:700;color:{GREEN}",
    )
    procs = [
        f.box(64, 270 + i * 120, 380, 76, "skill", m(c), "background:#FFFFFF")
        for i, c in enumerate(["python3 brief.py", "bash", "curl"])
    ]
    for a, b in zip(procs, procs[1:], strict=False):
        f.arrow([a.bottom, b.top], GREEN)
    f.label(268, 352, 120, "starts")
    f.label(268, 472, 120, "starts")
    tr = f.box(
        484,
        270,
        500,
        316,
        "top",
        t("strace -f records, for this box only")
        + d("Programs: python3, bash, curl")
        + d("Files written: ~/notes/…")
        + d("Connections: 10.10.10.30:9000"),
        "padding:18px 22px;gap:10px",
    )
    f.arrow([(444, 428), (tr.x, 428)], GREEN, dash=True)
    f.label(
        64,
        610,
        920,
        f'<b style="color:{INK}">2 · What it starts stays inside:</b> bash, curl or any child '
        "is born in the same box, however many times it forks.",
    )
    s3 = f.box(
        24,
        754,
        992,
        130,
        "shared",
        t("3 · One record, under this skill")
        + d(
            "meeting-brief, run 31: programs, folders written, destinations and their counts; "
            "the scorer compares it with the skill’s normal"
        ),
    )
    f.arrow([(520, 694), s3.top], AMBER)
    f.box(
        24,
        914,
        992,
        90,
        "ext",
        d(
            f'<b style="color:{INK}">Outside the box:</b> the browser, the editor, '
            "the agent itself. Nothing they do is counted for the skill."
        ),
    )
    _ = s1
    return f


def chain() -> Fig:
    f = Fig("chain", 884)
    recs = [
        ("RECORD 1 · INVENTORY", "0000…", "a3f9…"),
        ("RECORD 2 · TOOL CALL", "a3f9…", "7c12…"),
        ("RECORD 3 · SKILL RUN", "7c12…", "e04b…"),
        ("RECORD 4 · ALERT", "e04b…", "91d0…"),
    ]
    prev = None
    for i, (lb, pv, hs) in enumerate(recs):
        b = f.box(24, 24 + i * 160, 440, 116, "", lab(lb) + m(f"prev {pv}") + m(f"hash {hs}"))
        if prev:
            f.arrow([prev.bottom, b.top], BLUE)
        prev = b
    f.box(
        504,
        24,
        512,
        116,
        "",
        lab("EACH RECORD STORES") + m("h[i] = SHA-256( h[i−1], artefact, kind, time, payload )"),
    )
    f.box(
        504,
        170,
        512,
        170,
        "hot top",
        lab("EDIT THE PAST: CAUGHT")
        + d(
            "Change record 2 and its hash changes, so record 3 no longer matches: verify-chain names record 2."
        ),
        "padding:16px 20px",
    )
    f.box(
        504,
        370,
        512,
        170,
        "top",
        lab("THE HONEST LIMIT")
        + d(
            "Deleting the newest records, or rebuilding the whole chain, passes; only a tip kept elsewhere "
            "(--expect-tip, --min-count) catches it."
        ),
        "padding:16px 20px",
    )
    f.box(
        24,
        660,
        992,
        90,
        "dark",
        d("$ cim verify-chain")
        + '<p class="m" style="color:#9FD3AE">verify-chain: ok (315 records) tip=f7c1334f…</p>',
    )
    f.box(
        24,
        770,
        992,
        90,
        "dark",
        d("after one date in record 2 is edited")
        + '<p class="m" style="color:#F2A65A">verify-chain: broken at record 2 (exit 1)</p>',
    )
    return f


def experiment() -> Fig:
    f = Fig("experiment", 798)
    steps = [
        (
            "1",
            "Fresh copy",
            "The skills or the tool list are copied to an empty folder, with a new, empty store",
            BLUE,
            "",
        ),
        (
            "2",
            "Baseline",
            "cim inventory hashes every skill file and pins every tool’s schema",
            BLUE,
            "",
        ),
        (
            "3",
            "Warm-up",
            "30 normal runs or calls through CIM; it learns normal, and no alert may fire",
            BLUE,
            "",
        ),
        ("4", "Attack", "Exactly one change: the attack’s own step (A1 to A4)", ORANGE, "hot"),
        (
            "5",
            "Check",
            "The store is checked: PASS only if the expected record names the feature and nothing else fires",
            BLUE,
            "",
        ),
    ]
    prev = None
    for i, (n, tt, dd, color, cls) in enumerate(steps):
        inner = (
            f'<div style="display:flex;gap:20px;align-items:center"><div class="badge" style="background:{color}">{n}</div>'
            f'<div style="display:flex;flex-direction:column;gap:4px">{t(tt)}{d(dd)}</div></div>'
        )
        b = f.box(24, 24 + i * 158, 992, 118, cls, inner, "padding:12px 20px")
        if prev:
            f.arrow([(70, prev.y + prev.h), (70, b.y)], INK)
        prev = b
    return f


FIGURES = [usecases, architecture, lab_fig, integrity, proxy, cgroup, chain, experiment]


def page(fig: Fig, fonts: Path | None) -> str:
    face = ""
    if fonts:
        face = (
            f"@font-face{{font-family:'Inter';font-weight:100 900;src:url('{(fonts / 'Inter.woff2').as_uri()}')}}"
            f"@font-face{{font-family:'JetBrains Mono';font-weight:100 800;"
            f"src:url('{(fonts / 'JetBrainsMono.woff2').as_uri()}')}}"
        )
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{face}{CSS}</style></head><body>{fig.html()}</body></html>'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--fonts", type=Path)
    ap.add_argument("--chrome", help="Chrome or chrome-headless-shell binary, to render PNGs")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    for make in FIGURES:
        fig = make()
        src = a.out / f"{fig.name}.html"
        src.write_text(page(fig, a.fonts.resolve() if a.fonts else None), encoding="utf-8")
        if a.chrome:
            subprocess.run(
                [
                    a.chrome,
                    "--headless",
                    "--hide-scrollbars",
                    "--allow-file-access-from-files",
                    f"--window-size={W},{fig.h}",
                    "--force-device-scale-factor=2",
                    f"--screenshot={(a.out / f'{fig.name}.png').resolve()}",
                    src.resolve().as_uri(),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        print(f"{fig.name}: {W}x{fig.h}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
