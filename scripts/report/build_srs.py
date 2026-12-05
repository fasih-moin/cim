"""Build the FYP I report in the university's SRS template.

The text lives in ``docs/report/srs/srs.md``; the template (the FoS "FYP-1-SRS Template",
converted from .doc to .docx by LibreOffice) in ``docs/report/srs/FYP-1-SRS-Template.docx``;
the figures in ``docs/report/figures/srs/``. This script fills the template in place, so its
cover page, logo, header, footer, styles, table of contents and use-case and defect tables
are the template's own, then asks LibreOffice to update the table of contents and to write
the .docx and the .pdf into ``docs/report/build/``.

Usage::

    uv run --no-project --with python-docx python scripts/report/build_srs.py

Needs LibreOffice (``soffice``) and its Python bridge (``python3 -c 'import uno'``).

Source syntax (one block per blank-line-separated paragraph):

* ``# Title`` and ``## Title``: the template's numbered Heading 1 and Heading 2;
  ``### Title``: Heading 3; ``#### Title``: an unnumbered sub-heading.
* ``@appendix Appendix B: Title``: an appendix title (the template's TOCEntry style,
  new page); ``@aheading Title``: an unnumbered appendix section heading.
* ``@figure name | caption``: a figure from figures/srs/``name``.png, numbered, on a portrait
  page at the full text width (every figure the same width, as the figures are drawn for it:
  ``scripts/report/srs_figures.py``); ``{fig:name}`` anywhere in the text becomes "Figure N".
* A pipe table, then optionally ``Table: caption {#label}``; ``{tab:label}`` becomes "Table N".
* ``@usecase`` ... ``@end``: one use case in the template's own use-case table.
* ``@defects`` ... ``@end``: rows for the template's defect table (Appendix F).
* ``@refs`` ... ``@end``: IEEE references, 8 pt Times New Roman as the template asks.
* ``- item`` bullets; ``1. item`` numbered lines; ``@pagebreak``.
* Fenced code blocks and ``> quote`` lines (used by the FYP I report's chapters,
  ``scripts/report/build_thesis.py``, which shares this parser); a backslash before a
  pipe keeps it inside a table cell.
* Inline: ``**bold**``, ``*italic*``, ```code```.
"""

from __future__ import annotations

import argparse
import copy
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
SRS = ROOT / "docs" / "report" / "srs"
FIGS = ROOT / "docs" / "report" / "figures" / "srs"
OUT = ROOT / "docs" / "report" / "build"
TNR = "Times New Roman"
MONO = "Courier New"

FRONT = {
    "title": "CIM: Continuous Integrity Monitor",
    "subtitle": (
        "Monitoring the tools and skills of AI agents for silent change and behavioural drift"
    ),
    "advisor": "Dr. Adnan Noor Mian (Advisor) · Mr. Sheryar (Co-advisor)",
    "group": "Group ID: 58",
    "students": [("BSCS23057", "Muhammad Hamza Farooq"), ("BSCS23160", "Muhammad Fasih Ud Din")],
    "team": "Team CIM",
    "members": [
        (
            "Muhammad Hamza Farooq",
            "MCP side: MCP inventory, stdio proxy, HTTP gateway, schema drift, "
            "MCP behaviour profile, dashboard",
        ),
        (
            "Muhammad Fasih Ud Din",
            "Skills side: event contract, skill runner and corpus, skills inventory and "
            "watcher, host collector, skills behaviour profile, lab",
        ),
        (
            "Both (joint)",
            "Threat model, evidence store, command line and supervisor, shared scorer, "
            "attack pack, demo, this document",
        ),
    ],
    "version": "1.0",
    "revisions": [
        (
            "M. Hamza Farooq, M. Fasih Ud Din",
            "3 Dec 2026",
            "First draft sent to the advisor (research-outline form)",
            "0.9",
        ),
        (
            "M. Hamza Farooq, M. Fasih Ud Din",
            "4 Dec 2026",
            "Rewritten in the SRS template; the advisor's first comments: "
            "experimental-setup diagram, cgroup explanation, attack walkthroughs, "
            "readable figures",
            "1.0",
        ),
    ],
}


# --------------------------------------------------------------------------- helpers


def set_cell_text(cell, text: str, *, bold: bool = False, size: float = 10, align=None) -> None:
    """Replace a table cell's text, keeping its first paragraph's properties."""
    paras = cell.paragraphs
    for extra in paras[1:]:
        extra._p.getparent().remove(extra._p)
    p = paras[0]
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    add_inline(p, text, size=size, bold=bold)
    if align is not None:
        p.alignment = align


def add_run(
    p,
    text: str,
    *,
    size: float | None = None,
    bold: bool = False,
    italic: bool = False,
    mono: bool = False,
    color: RGBColor | None = None,
):
    r = p.add_run(text)
    r.font.name = MONO if mono else TNR
    rpr = r._r.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(k), MONO if mono else TNR)
    if size is not None:
        r.font.size = Pt(size * (0.9 if mono else 1))
    r.bold = bold or None
    r.italic = italic or None
    if color is not None:
        r.font.color.rgb = color
    return r


INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)")


def add_inline(
    p, text: str, *, size: float | None = None, bold: bool = False, italic: bool = False
) -> None:
    for tok in INLINE.split(text):
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            add_inline(p, tok[2:-2], size=size, bold=True, italic=italic)
        elif tok.startswith("`") and tok.endswith("`"):
            add_run(p, tok[1:-1], size=size, bold=bold, italic=italic, mono=True)
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            add_inline(p, tok[1:-1], size=size, bold=bold, italic=True)
        else:
            add_run(p, tok, size=size, bold=bold, italic=italic)


def ensure_styles(d) -> None:
    from docx.enum.style import WD_STYLE_TYPE

    normal = d.styles["Normal"]
    normal.font.name = TNR
    if "SRS Body" not in [s.name for s in d.styles]:
        s = d.styles.add_style("SRS Body", WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = normal
        s.font.name = TNR
        s.font.size = Pt(12)
        pf = s.paragraph_format
        pf.space_after = Pt(6)
        pf.space_before = Pt(0)
        pf.line_spacing = 1.5
        pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if "SRS Table" not in [s.name for s in d.styles]:
        s = d.styles.add_style("SRS Table", WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = normal
        s.font.name = TNR
        s.font.size = Pt(10)
        pf = s.paragraph_format
        pf.space_after = Pt(0)
        pf.space_before = Pt(0)
        pf.line_spacing = 1.0
    if "SRS Caption" not in [s.name for s in d.styles]:
        s = d.styles.add_style("SRS Caption", WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = d.styles["Caption"]
        s.font.name = TNR
        s.font.size = Pt(10)
        s.font.bold = True
        pf = s.paragraph_format
        pf.space_before = Pt(4)
        pf.space_after = Pt(10)
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if "Appendix Heading" not in [s.name for s in d.styles]:
        s = d.styles.add_style("Appendix Heading", WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = d.styles["Heading 2"]
        ppr = s.element.get_or_add_pPr()
        num = OxmlElement("w:numPr")
        ilvl = OxmlElement("w:ilvl")
        ilvl.set(qn("w:val"), "0")
        nid = OxmlElement("w:numId")
        nid.set(qn("w:val"), "0")
        num.append(ilvl)
        num.append(nid)
        ppr.insert(0, num)
        lvl = OxmlElement("w:outlineLvl")
        lvl.set(qn("w:val"), "1")
        ppr.append(lvl)
    if "SRS Sub" not in [s.name for s in d.styles]:
        s = d.styles.add_style("SRS Sub", WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = normal
        s.font.name = TNR
        s.font.size = Pt(12)
        s.font.bold = True
        pf = s.paragraph_format
        pf.space_before = Pt(10)
        pf.space_after = Pt(4)
        pf.keep_with_next = True


def borders(table) -> None:
    tbl = table._tbl
    tblPr = tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), "000000")
        b.append(e)
    tblPr.append(b)


def shade(cell, fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), fill)
    tcPr.append(sh)


HEAD_FILL = "D9E2EC"


def header_row(row, *, size: float = 10) -> None:
    """Give a template table's header row the same look as every other table's header."""
    seen = set()
    for cell in row.cells:
        if id(cell._tc) in seen:
            continue
        seen.add(id(cell._tc))
        shade(cell, HEAD_FILL)
        set_cell_text(cell, cell.text.strip(), bold=True, size=size)


def repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    trPr.append(h)


def no_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    c = OxmlElement("w:cantSplit")
    c.set(qn("w:val"), "true")
    trPr.append(c)


# --------------------------------------------------------------------------- builder


class Builder:
    def __init__(self, template: Path, text: str) -> None:
        self.d = docx.Document(str(template))
        ensure_styles(self.d)
        self.text = text
        self.fig_no: dict[str, int] = {}
        self.tab_no: dict[str, int] = {}
        self.n_fig = 0
        self.n_tab = 0
        body = list(self.d.element.body.iterchildren())
        # template tables to copy: the use-case table and the defect table (and its caption)
        self.uc_tpl = copy.deepcopy(
            next(e for e in body if e.tag == qn("w:tbl") and "Identifier" in self._txt(e))
        )
        self.def_tpl = copy.deepcopy(
            next(e for e in body if e.tag == qn("w:tbl") and "Defect Description" in self._txt(e))
        )
        self._fill_front(body)
        # delete the template's sample body (everything after the front matter's last section break)
        last_break = max(
            i
            for i, e in enumerate(body)
            if e.tag == qn("w:p") and e.findall(".//" + qn("w:sectPr"))
        )
        for e in body[last_break + 1 :]:
            if e.tag != qn("w:sectPr"):
                self.d.element.body.remove(e)
        self.width = self._text_width()

    @staticmethod
    def _txt(e) -> str:
        return "".join(t.text or "" for t in e.iter(qn("w:t")))

    def _text_width(self) -> float:
        s = self.d.sections[-1]
        return (s.page_width - s.left_margin - s.right_margin) / 914400

    # ---- front matter
    def _replace_in_par(self, p, old: str, new: str) -> bool:
        if old not in p.text:
            return False
        for r in p.runs:
            if old in r.text:
                r.text = r.text.replace(old, new)
                return True
        # spread over runs: put everything in the first run
        full = p.text.replace(old, new)
        for r in p.runs[1:]:
            r.text = ""
        p.runs[0].text = full
        return True

    def _fill_front(self, body) -> None:
        d = self.d
        paras = d.paragraphs
        f = FRONT
        for p in paras[:40]:
            self._replace_in_par(p, "[Project title]", f["title"])
            self._replace_in_par(p, "<Advisor Name>", f["advisor"])
            self._replace_in_par(p, "Group ID: xxxxxxx", f["group"])
            self._replace_in_par(p, "<Project Name>", f["title"])
            self._replace_in_par(p, "Team <ID>", f["team"])
            self._replace_in_par(p, "Version 1.0", f"Version {f['version']}")
        # students: the two empty lines after "Student ID#  Student Name"
        idx = next(i for i, p in enumerate(paras) if p.text.startswith("Student ID#"))
        for k, (sid, name) in enumerate(f["students"]):
            p = paras[idx + 1 + k]
            for r in list(p.runs):
                r._r.getparent().remove(r._r)
            add_run(p, f"{sid}\t\t\t{name}", size=12)
        # team table and revision history
        team = d.tables[0]
        for k, (name, resp) in enumerate(f["members"]):
            row = team.rows[1 + k]
            set_cell_text(row.cells[0], name, size=11)
            set_cell_text(row.cells[1], resp, size=11)
        header_row(team.rows[0], size=11)
        for extra in team.rows[1 + len(f["members"]) :]:
            extra._tr.getparent().remove(extra._tr)
        rev = d.tables[1]
        for k, row_data in enumerate(f["revisions"]):
            for c, val in enumerate(row_data):
                set_cell_text(rev.rows[1 + k].cells[c], val, size=10)
        header_row(rev.rows[0])
        for extra in rev.rows[1 + len(f["revisions"]) :]:
            extra._tr.getparent().remove(extra._tr)
        # headers and footers
        for s in d.sections:
            for part in (s.header, s.footer, s.first_page_header, s.first_page_footer):
                for p in part.paragraphs:
                    for t in p._p.iter(qn("w:t")):
                        if t.text and "<" in t.text:
                            t.text = (
                                t.text.replace("<Project Name>", f["title"])
                                .replace("<Team #>", f["team"])
                                .replace("SRS <Version #>", f"SRS Version {f['version']}")
                            )
        # subtitle under the title on the second page
        for p in paras[:30]:
            if p.text == f["title"] and p.style.name == "Heading":
                sub = p.insert_paragraph_before("")
                # move it after: insert before the next paragraph instead
                p._p.addnext(sub._p)
                add_run(sub, f["subtitle"], size=14, italic=True)
                sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
                break

    # ---- blocks
    def para(self, text: str, style: str = "SRS Body", *, size: float | None = None):
        p = self.d.add_paragraph(style=style)
        add_inline(p, self.refs(text), size=size)
        return p

    def refs(self, text: str) -> str:
        text = re.sub(r"\{fig:([\w-]+)\}", lambda m: f"Figure {self.fig_no[m.group(1)]}", text)
        return re.sub(r"\{tab:([\w-]+)\}", lambda m: f"Table {self.tab_no[m.group(1)]}", text)

    def bullet(self, text: str, numbered: str | None = None) -> None:
        p = self.d.add_paragraph(style="SRS Body")
        pf = p.paragraph_format
        pf.left_indent = Inches(0.35)
        pf.first_line_indent = Inches(-0.25)
        pf.space_after = Pt(2)
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        add_run(p, (numbered or "•") + "  ")
        add_inline(p, self.refs(text))

    def caption(self, text: str) -> None:
        p = self.d.add_paragraph(style="SRS Caption")
        add_inline(p, self.refs(text))

    def figure(self, name: str, caption: str) -> None:
        path = FIGS / f"{name}.png"
        p = self.d.add_paragraph(style="SRS Body")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        width = self.width
        head = path.read_bytes()[16:24]
        ratio = int.from_bytes(head[4:8], "big") / int.from_bytes(head[0:4], "big")
        sec = self.d.sections[-1]
        max_h = (sec.page_height - sec.top_margin - sec.bottom_margin) / 914400 - 1.0
        if width * ratio > max_h:
            width = max_h / ratio
        p.add_run().add_picture(str(path), width=Inches(width))
        self.caption(f"Figure {self.fig_no[name]}: {caption}")

    def table(
        self,
        rows: list[list[str]],
        caption: str | None,
        label: str | None,
        widths: list[float] | None,
    ) -> None:
        ncol = len(rows[0])
        t = self.d.add_table(rows=len(rows), cols=ncol)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        borders(t)
        if widths is None:
            lens = [max(len(r[c]) for r in rows) for c in range(ncol)]
            lens = [min(max(L, 6), 60) for L in lens]
            tot = sum(lens)
            widths = [L / tot for L in lens]
        for i, r in enumerate(rows):
            row = t.rows[i]
            no_split(row)
            for c, val in enumerate(r):
                cell = row.cells[c]
                cell.width = Inches(self.width * widths[c])
                cell.paragraphs[0].style = self.d.styles["SRS Table"]
                set_cell_text(cell, self.refs(val), bold=(i == 0), size=10)
                if i == 0:
                    shade(cell, HEAD_FILL)
            if i == 0:
                repeat_header(row)
        tw = [int(self.width * w * 1440) for w in widths]
        grid = t._tbl.tblGrid
        for gc, w in zip(grid.findall(qn("w:gridCol")), tw, strict=True):
            gc.set(qn("w:w"), str(w))
        tblPr = t._tbl.tblPr
        tblW = tblPr.find(qn("w:tblW"))
        if tblW is None:
            tblW = OxmlElement("w:tblW")
            tblPr.append(tblW)
        tblW.set(qn("w:w"), str(sum(tw)))
        tblW.set(qn("w:type"), "dxa")
        lay = OxmlElement("w:tblLayout")
        lay.set(qn("w:type"), "fixed")
        tblPr.append(lay)
        if caption:
            self.caption(f"Table {self.tab_seq.pop(0)}: {caption}")
        else:
            self.d.add_paragraph(style="SRS Table")

    def usecase(self, uc: dict) -> None:
        tbl = copy.deepcopy(self.uc_tpl)
        body = self.d.element.body
        body.insert(len(body) - 1, tbl)
        from docx.table import Table

        t = Table(tbl, self.d._body)
        rows = t.rows
        val = {
            "Identifier": uc["id"],
            "Purpose": uc["purpose"],
            "Priority": uc["priority"],
            "Pre-conditions": uc["pre"],
            "Post-conditions": uc["post"],
        }
        for row in rows[:5]:
            key = row.cells[0].text.strip()
            if key in val:
                set_cell_text(row.cells[-1], val[key], size=10)
                set_cell_text(row.cells[0], key, size=10, bold=True)
        typ_hdr = next(
            i for i, r in enumerate(rows) if r.cells[0].text.strip() == "Typical Course of Action"
        )
        alt_hdr = next(
            i for i, r in enumerate(rows) if r.cells[0].text.strip() == "Alternate Course of Action"
        )
        for row in rows[:5]:
            shade(row.cells[0], HEAD_FILL)
        for i in (typ_hdr, typ_hdr + 1, alt_hdr, alt_hdr + 1):
            header_row(rows[i])
        typ_rows = [rows[i]._tr for i in range(typ_hdr + 2, typ_hdr + 6)]
        alt_rows = [rows[i]._tr for i in range(alt_hdr + 2, alt_hdr + 6)]
        sample = copy.deepcopy(typ_rows[0])
        anchor_typ = rows[typ_hdr + 1]._tr
        anchor_alt = rows[alt_hdr + 1]._tr
        for tr in typ_rows + alt_rows:
            tbl.remove(tr)
        from docx.table import _Row

        def put(anchor, steps):
            prev = anchor
            for n, actor, system in steps:
                tr = copy.deepcopy(sample)
                prev.addnext(tr)
                prev = tr
                r = _Row(tr, t)
                cells = r.cells
                set_cell_text(cells[0], n, size=10)
                set_cell_text(cells[1], self.refs(actor), size=10)
                set_cell_text(cells[-1], self.refs(system), size=10)
                no_split(r)

        for tr in tbl.findall(qn("w:tr"))[:-1]:
            for pp in tr.iter(qn("w:p")):
                ppr = pp.find(qn("w:pPr"))
                if ppr is None:
                    ppr = OxmlElement("w:pPr")
                    pp.insert(0, ppr)
                kn = OxmlElement("w:keepNext")
                ppr.insert(0, kn)
        put(anchor_typ, uc["typical"])
        if uc["alternate"]:
            put(anchor_alt, uc["alternate"])
        else:
            put(anchor_alt, [("—", "None", "—")])
        self.caption(f"Table {self.tab_seq.pop(0)}: {uc['id']} {uc['name']}")

    def defects(self, items: list[list[str]]) -> None:
        tbl = copy.deepcopy(self.def_tpl)
        body = self.d.element.body
        body.insert(len(body) - 1, tbl)
        from docx.table import Table, _Row

        t = Table(tbl, self.d._body)
        rows = t.rows
        header_row(rows[0])
        header_row(rows[1])
        sample = copy.deepcopy(rows[2]._tr)
        anchor = rows[1]._tr
        for r in rows[2:]:
            tbl.remove(r._tr)
        prev = anchor
        for it in items:
            tr = copy.deepcopy(sample)
            prev.addnext(tr)
            prev = tr
            cells = _Row(tr, t).cells
            for c, v in enumerate(it):
                set_cell_text(cells[c], v, size=10)
        self.caption(f"Table {self.tab_seq.pop(0)}: List of non-trivial defects")

    def references(self, lines: list[str]) -> None:
        for ln in lines:
            p = self.d.add_paragraph(style="SRS Table")
            p.paragraph_format.left_indent = Inches(0.35)
            p.paragraph_format.first_line_indent = Inches(-0.35)
            p.paragraph_format.space_after = Pt(3)
            add_inline(p, ln, size=8)

    # ---- driver
    def number(self, blocks: list[tuple[str, object]]) -> None:
        """Number figures and captioned tables in document order, before anything is written."""
        self.tab_seq: list[int] = []
        for kind, data in blocks:
            if kind == "figure":
                self.n_fig += 1
                self.fig_no[data[0]] = self.n_fig  # type: ignore[index]
            elif kind in ("usecase", "defects") or (kind == "table" and data[1]):  # type: ignore[index]
                self.n_tab += 1
                self.tab_seq.append(self.n_tab)
                if kind == "table" and data[2]:  # type: ignore[index]
                    self.tab_no[data[2]] = self.n_tab  # type: ignore[index]
                if kind == "usecase":
                    self.tab_no["uc-" + data["id"]] = self.n_tab  # type: ignore[index]

    def run(self) -> None:
        blocks = parse(self.text)
        self.number(blocks)
        for kind, data in blocks:
            if kind == "h":
                level, title = data  # type: ignore[misc]
                style = {1: "Heading 1", 2: "Heading 2", 3: "Heading 3", 4: "SRS Sub"}[level]
                p = self.d.add_paragraph(style=style)
                add_inline(p, title)
            elif kind == "appendix":
                p = self.d.add_paragraph(style="TOCEntry")
                p.paragraph_format.page_break_before = True
                lvl = OxmlElement("w:outlineLvl")
                lvl.set(qn("w:val"), "0")
                p._p.get_or_add_pPr().append(lvl)
                add_run(p, data)  # type: ignore[arg-type]
            elif kind == "aheading":
                p = self.d.add_paragraph(style="Appendix Heading")
                add_inline(p, data)  # type: ignore[arg-type]
            elif kind == "p":
                self.para(data)  # type: ignore[arg-type]
            elif kind == "bullets":
                for num, item in data:  # type: ignore[misc]
                    self.bullet(item, num)
            elif kind == "figure":
                name, cap = data  # type: ignore[misc]
                self.figure(name, cap)
            elif kind == "table":
                rows, cap, label, widths = data  # type: ignore[misc]
                self.table(rows, cap, label, widths)
            elif kind == "usecase":
                self.usecase(data)  # type: ignore[arg-type]
            elif kind == "defects":
                self.defects(data)  # type: ignore[arg-type]
            elif kind == "refs":
                self.references(data)  # type: ignore[arg-type]
            elif kind == "pagebreak":
                self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            elif kind == "signature":
                p = self.d.add_paragraph(style="SRS Body")
                add_run(p, data)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- parser


def parse(text: str) -> list[tuple[str, object]]:
    lines = text.splitlines()
    out: list[tuple[str, object]] = []
    i = 0
    buf: list[str] = []

    def flush() -> None:
        if buf:
            out.append(("p", " ".join(s.strip() for s in buf)))
            buf.clear()

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("<!--"):
            while "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        if not s:
            flush()
            i += 1
            continue
        m = re.match(r"^(#{1,4}) (.*)$", s)
        if m:
            flush()
            out.append(("h", (len(m.group(1)), m.group(2).strip())))
            i += 1
            continue
        if s.startswith("@appendix "):
            flush()
            out.append(("appendix", s[len("@appendix ") :].strip()))
            i += 1
            continue
        if s.startswith("@aheading "):
            flush()
            out.append(("aheading", s[len("@aheading ") :].strip()))
            i += 1
            continue
        if s.startswith("@signature "):
            flush()
            out.append(("signature", s[len("@signature ") :].replace("\\t", "\t")))
            i += 1
            continue
        if s == "@pagebreak":
            flush()
            out.append(("pagebreak", None))
            i += 1
            continue
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while not lines[i].strip().startswith("```"):
                code.append(lines[i].rstrip())
                i += 1
            i += 1
            out.append(("code", code))
            continue
        if s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(("quote", " ".join(q for q in quote if q)))
            continue
        if s.startswith("@figure "):
            flush()
            name, cap = (x.strip() for x in s[len("@figure ") :].split("|", 1))
            out.append(("figure", (name, cap)))
            i += 1
            continue
        if s in ("@usecase", "@defects", "@refs"):
            flush()
            kind = s[1:]
            body = []
            i += 1
            while lines[i].strip() != "@end":
                body.append(lines[i])
                i += 1
            i += 1
            if kind == "usecase":
                out.append(("usecase", parse_uc(body)))
            elif kind == "defects":
                out.append(
                    (
                        "defects",
                        [
                            [c.strip() for c in b.strip().strip("|").split("|")]
                            for b in body
                            if b.strip()
                        ],
                    )
                )
            else:
                refs: list[str] = []
                for b in body:
                    if b.strip().startswith("["):
                        refs.append(b.strip())
                    elif b.strip() and refs:
                        refs[-1] += " " + b.strip()
                out.append(("refs", refs))
            continue
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [
                    c.strip().replace("\\|", "|")
                    for c in re.split(r"(?<!\\)\|", lines[i].strip().strip("|"))
                ]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            cap = label = None
            widths = None
            while i < len(lines) and lines[i].strip().startswith(("Table:", "Widths:")):
                t = lines[i].strip()
                if t.startswith("Widths:"):
                    nums = [float(x) for x in t[len("Widths:") :].split()]
                    widths = [n / sum(nums) for n in nums]
                else:
                    cap = t[len("Table:") :].strip()
                    lm = re.search(r"\{#([\w-]+)\}", cap)
                    if lm:
                        label = lm.group(1)
                        cap = cap[: lm.start()].strip()
                i += 1
            out.append(("table", (rows, cap, label, widths)))
            continue
        bm = re.match(r"^(- |\d+\. )(.*)$", s)
        if bm:
            flush()
            items = []
            while i < len(lines):
                t = lines[i]
                bm2 = re.match(r"^\s*(- |\d+\. )(.*)$", t)
                if bm2:
                    num = None if bm2.group(1) == "- " else bm2.group(1).strip()
                    items.append([num, bm2.group(2).strip()])
                elif t.strip() and t.startswith("  ") and items:
                    items[-1][1] += " " + t.strip()
                else:
                    break
                i += 1
            out.append(("bullets", [tuple(x) for x in items]))
            continue
        buf.append(s)
        i += 1
    flush()
    return out


def parse_uc(body: list[str]) -> dict:
    uc: dict = {"typical": [], "alternate": []}
    mode = None
    for ln in body:
        s = ln.strip()
        if not s:
            continue
        if s in ("typical:", "alternate:"):
            mode = s[:-1]
            continue
        if mode and s.startswith("|"):
            n, a, sysr = (c.strip() for c in s.strip("|").split("|"))
            uc[mode].append((n, a, sysr))
            continue
        k, v = s.split(":", 1)
        uc[k.strip()] = v.strip()
    return uc


# --------------------------------------------------------------------------- LibreOffice


UNO_SCRIPT = r"""
import sys, time, uno
from com.sun.star.beans import PropertyValue
def pv(n, v):
    p = PropertyValue(); p.Name = n; p.Value = v; return p
src, docx_out, pdf_out, port = sys.argv[1:5]
local = uno.getComponentContext()
smgr = local.ServiceManager
resolver = smgr.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
for _ in range(60):
    try:
        url = f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
        ctx = resolver.resolve(url)
        break
    except Exception:
        time.sleep(0.5)
desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
doc = desktop.loadComponentFromURL(uno.systemPathToFileUrl(src), "_blank", 0, (pv("Hidden", True),))
for _ in range(2):
    idx = doc.getDocumentIndexes()
    for k in range(idx.getCount()):
        idx.getByIndex(k).update()
    doc.refresh()
doc.storeToURL(uno.systemPathToFileUrl(docx_out), (pv("FilterName", "MS Word 2007 XML"),))
doc.storeToURL(uno.systemPathToFileUrl(pdf_out), (pv("FilterName", "writer_pdf_Export"),))
doc.close(True)
try:
    desktop.terminate()
except Exception:
    pass
"""


def finish_with_libreoffice(raw: Path, docx_out: Path, pdf_out: Path) -> None:
    port = "2083"
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile"
        script = Path(tmp) / "uno_update.py"
        script.write_text(UNO_SCRIPT)
        office = subprocess.Popen(
            [
                "soffice",
                f"-env:UserInstallation=file://{profile}",
                "--headless",
                "--invisible",
                "--nologo",
                "--norestore",
                f"--accept=socket,host=127.0.0.1,port={port};urp;",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            subprocess.run(
                ["/usr/bin/python3", str(script), str(raw), str(docx_out), str(pdf_out), port],
                check=True,
                timeout=300,
            )
        finally:
            try:
                office.wait(timeout=20)
            except subprocess.TimeoutExpired:
                office.kill()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", type=Path, default=SRS / "srs.md")
    ap.add_argument("--template", type=Path, default=SRS / "FYP-1-SRS-Template.docx")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument(
        "--no-office", action="store_true", help="write only the raw .docx (no TOC update, no PDF)"
    )
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    b = Builder(a.template, a.source.read_text(encoding="utf-8"))
    b.run()
    raw = a.out / "CIM_FYP1_SRS.raw.docx"
    b.d.save(str(raw))
    if a.no_office:
        print(f"wrote {raw}")
        return 0
    if shutil.which("soffice") is None:
        print("soffice not found: wrote only the raw .docx", file=sys.stderr)
        return 1
    docx_out, pdf_out = a.out / "CIM_FYP1_SRS.docx", a.out / "CIM_FYP1_SRS.pdf"
    finish_with_libreoffice(raw.resolve(), docx_out.resolve(), pdf_out.resolve())
    raw.unlink()
    print(f"wrote {docx_out} and {pdf_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
