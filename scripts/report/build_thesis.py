"""Build the FYP I report in the university's report template.

The text lives in the chapters ``docs/report/*.md``; the template (the FoS "FYP Report" template,
``~/Downloads/FYP-II Report.docx`` as the university gave it) in
``docs/report/thesis/FYP-Report-Template.docx``; the figures in ``docs/report/figures/srs/``
(the same figures as the SRS, drawn by ``scripts/report/srs_figures.py``). The script keeps the
template's cover, title page, declaration and certification page and fills them in, writes the
acknowledgement, dedication, table of contents, lists of tables and figures, abbreviations and
abstract in the order the template gives, then the chapters, references and appendices, in the
template's format: Times New Roman, body 12 pt with 1.5 line spacing, headings 16 pt, IEEE
references, appendices A, B. LibreOffice then fills the table of contents and both lists and
writes the .docx and the .pdf into ``docs/report/build/``.

Usage::

    uv run --no-project --with python-docx python scripts/report/build_thesis.py [--short]

``--short`` builds the short version from ``docs/report/short/`` into
``CIM_FYP1_Report_Short.{docx,pdf}``; the full version is unchanged by it. The short version
drops the template's cover page, the degree statement, group ID and committee line of the title
page, the declaration, the certification page, the acknowledgement and the dedication; its lists
of tables, figures and abbreviations follow one another without page breaks, and its
abbreviations are not bold.

Needs LibreOffice (``soffice``) and its Python bridge (``python3 -c 'import uno'``).

Source syntax: the parser of ``build_srs.py`` (headings, paragraphs, bullets, pipe tables with an
optional ``Table: caption {#label}`` and ``Widths:`` line, ``@figure name | caption``, ``@refs``,
fenced code, ``> quote``), plus:

* ``# 4. Title`` in a chapter file: the chapter heading ("CHAPTER FOUR", the title);
  ``# Appendix A. Title``: an appendix; ``# References``: the reference list.
* A paragraph that starts with ``*Owner`` (the drafting note under a chapter heading) is skipped.
* Figures and captioned tables are numbered per chapter (Figure 4.1, Table A.2);
  ``{fig:name}`` and ``{tab:label}`` become "Figure 4.1" and "Table 4.2".
* ``00-front.md`` gives the abstract, acknowledgement, dedication and abbreviations, each under
  its own ``##`` heading.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import docx
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_srs as S  # noqa: E402  (the shared parser and table helpers)

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs" / "report"
FIGS = REPORT / "figures" / "srs"
OUT = REPORT / "build"
TEMPLATE = REPORT / "thesis" / "FYP-Report-Template.docx"
NAME = "CIM_FYP1_Report"
TNR = S.TNR

CHAPTERS = [
    "01-introduction.md",
    "02-literature-review.md",
    "03-problem-and-scope.md",
    "04-methodology.md",
    "05-formulation.md",
    "06-design.md",
    "07-experimental-setup.md",
    "08-results.md",
    "09-test-cases.md",
    "10-limitations-fyp2.md",
    "references.md",
    "appendix-a-missing-semester.md",
    "appendix-b-running.md",
]

# The short version (``--short``): its own chapters in docs/report/short/, the same references,
# template and figures; its own abstract and abbreviations, and fewer front pages.
SHORT_CHAPTERS = [
    "short/01-introduction.md",
    "short/02-related-work.md",
    "short/03-methodology.md",
    "short/04-results.md",
    "short/05-conclusion.md",
    "references.md",
    "short/appendix-a-missing-semester.md",
]

FRONT = {
    "title": "CIM: Continuous Integrity Monitor",
    "subtitle": (
        "Monitoring the Tools and Skills of AI Agents for Silent Change and Behavioural Drift"
    ),
    # (name, roll number), in roll-number order, as on the SRS
    "students": [("Muhammad Hamza Farooq", "BSCS23057"), ("Muhammad Fasih Ud Din", "BSCS23160")],
    # the degree session, from the roll numbers (intake 2023, four-year BSCS)
    "session": "2023–2027",
    "group": "Group ID: 58",
    "supervisor": "Dr. Adnan Noor Mian",
    "co_supervisor": "Mr. Sheryar",
    # Not known to the team when this was built: leave empty and the template's highlighted
    # placeholders stay, to be filled in by hand or here before a rebuild.
    "committee": [],
    "head_of_department": "",
}

ORDINAL = "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN ELEVEN TWELVE".split()
FIG_STYLE = "Figure Caption"
TAB_STYLE = "Table Caption"


# --------------------------------------------------------------------------- styles


def _style(d, name: str, base: str = "Normal"):
    if name in [s.name for s in d.styles]:
        return d.styles[name]
    s = d.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    s.base_style = d.styles[base]
    s.font.name = TNR
    return s


def _outline(style, level: int) -> None:
    ppr = style.element.get_or_add_pPr()
    lvl = OxmlElement("w:outlineLvl")
    lvl.set(qn("w:val"), str(level))
    ppr.append(lvl)


def ensure_styles(d) -> None:
    d.styles["Normal"].font.name = TNR
    body = _style(d, "Thesis Body")
    body.font.size = Pt(12)
    pf = body.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(6)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for name, size, level, before, after, center in (
        ("Heading 1", 16, 0, 0, 24, True),
        ("Heading 2", 14, 1, 14, 6, False),
        ("Heading 3", 12, 2, 10, 4, False),
    ):
        h = _style(d, name)
        h.font.size = Pt(size)
        h.font.bold = True
        h.font.color.rgb = RGBColor(0, 0, 0)
        hp = h.paragraph_format
        hp.space_before = Pt(before)
        hp.space_after = Pt(after)
        hp.line_spacing = 1.15
        hp.keep_with_next = True
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
        if level == 0:
            hp.page_break_before = True
        _outline(h, level)

    front = _style(d, "Front Heading")
    front.font.size = Pt(16)
    front.font.bold = True
    fp = front.paragraph_format
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.space_after = Pt(18)
    fp.page_break_before = True
    fp.keep_with_next = True

    sub = _style(d, "Thesis Sub")
    sub.font.size = Pt(12)
    sub.font.bold = True
    sub.font.italic = True
    sub.paragraph_format.space_before = Pt(8)
    sub.paragraph_format.space_after = Pt(4)
    sub.paragraph_format.keep_with_next = True

    tab = _style(d, "Thesis Table")
    tab.font.size = Pt(10)
    tab.paragraph_format.line_spacing = 1.0
    tab.paragraph_format.space_before = Pt(0)
    tab.paragraph_format.space_after = Pt(0)
    tab.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT

    for name in (FIG_STYLE, TAB_STYLE):
        cap = _style(d, name)
        cap.font.size = Pt(11)
        cap.font.bold = True
        cp = cap.paragraph_format
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.line_spacing = 1.15
        cp.space_before = Pt(6) if name == FIG_STYLE else Pt(10)
        cp.space_after = Pt(12) if name == FIG_STYLE else Pt(4)
        cp.keep_with_next = name == TAB_STYLE

    fnote = _style(d, "Figure Note")
    fnote.font.size = Pt(10)
    fnp = fnote.paragraph_format
    fnp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fnp.line_spacing = 1.1
    fnp.space_before = Pt(0)
    fnp.space_after = Pt(12)
    fnp.left_indent = Inches(0.3)
    fnp.right_indent = Inches(0.3)

    code = _style(d, "Thesis Code")
    code.font.name = S.MONO
    code.font.size = Pt(8.5)
    cpf = code.paragraph_format
    cpf.line_spacing = 1.0
    cpf.space_before = Pt(0)
    cpf.space_after = Pt(0)
    cpf.left_indent = Inches(0.2)
    cpf.alignment = WD_ALIGN_PARAGRAPH.LEFT

    quote = _style(d, "Thesis Quote")
    quote.font.size = Pt(12)
    quote.font.italic = True
    qp = quote.paragraph_format
    qp.left_indent = Inches(0.45)
    qp.right_indent = Inches(0.45)
    qp.line_spacing = 1.3
    qp.space_before = Pt(4)
    qp.space_after = Pt(8)
    qp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    ref = _style(d, "Thesis Reference")
    ref.font.size = Pt(11)
    rp = ref.paragraph_format
    rp.line_spacing = 1.15
    rp.space_after = Pt(4)
    rp.left_indent = Inches(0.45)
    rp.first_line_indent = Inches(-0.45)
    rp.alignment = WD_ALIGN_PARAGRAPH.LEFT

    toc = _style(d, "Thesis TOC")
    toc.font.size = Pt(12)


# --------------------------------------------------------------------------- inline text

LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|mailto:)[^)]+\)")
AUTOLINK = re.compile(r"<((?:https?://)[^>]+)>")
CODE_SPAN = re.compile(r"`([^`]+)`")


def clean(text: str) -> str:
    """Markdown links to their text, autolinks to the bare URL, escaped pipes to pipes."""
    text = LINK.sub(r"\1", text)
    text = AUTOLINK.sub(r"\1", text)
    return text.replace("\\|", "|")


def breakable(text: str) -> str:
    """Let long identifiers in table cells wrap: a zero-width space after _ and / inside code."""
    return CODE_SPAN.sub(lambda m: "`" + re.sub(r"([_/])", "\\1\u200b", m.group(1)) + "`", text)


def field_run(p, instr: str, placeholder: str = "") -> None:
    """A complex field (PAGE, TOC …) in paragraph p; LibreOffice or Word fills it in."""

    def fld(kind: str):
        r = OxmlElement("w:r")
        f = OxmlElement("w:fldChar")
        f.set(qn("w:fldCharType"), kind)
        if kind == "begin":
            f.set(qn("w:dirty"), "true")
        r.append(f)
        return r

    p._p.append(fld("begin"))
    r = OxmlElement("w:r")
    t = OxmlElement("w:instrText")
    t.set(qn("xml:space"), "preserve")
    t.text = f" {instr} "
    r.append(t)
    p._p.append(r)
    p._p.append(fld("separate"))
    if placeholder:
        S.add_run(p, placeholder)
    p._p.append(fld("end"))


def clear_runs(p) -> None:
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)


def remove(p) -> None:
    p._p.getparent().remove(p._p)


# --------------------------------------------------------------------------- source


class Unit:
    """One source file: a chapter, an appendix or the references."""

    def __init__(self, path: Path) -> None:
        self.blocks = S.parse(path.read_text(encoding="utf-8"))
        kind, (level, title) = self.blocks[0]  # type: ignore[misc]
        assert kind == "h" and level == 1, f"{path.name} must start with a level-1 heading"
        self.blocks = self.blocks[1:]
        m = re.match(r"^Appendix ([A-Z])\.?\s+(.*)$", title)
        if m:
            self.kind, self.label, self.title = "appendix", m.group(1), m.group(2)
        elif title.strip().lower() == "references":
            self.kind, self.label, self.title = "references", "", "References"
        else:
            self.kind, self.label = "chapter", ""
            self.title = re.sub(r"^\d+\.\s*", "", title).strip()


def front_sections(path: Path) -> dict[str, list[tuple[str, object]]]:
    sections: dict[str, list[tuple[str, object]]] = {}
    current = None
    for kind, data in S.parse(path.read_text(encoding="utf-8")):
        if kind == "h" and data[0] == 2:  # type: ignore[index]
            current = data[1].strip().lower()  # type: ignore[index]
            sections[current] = []
        elif current is not None:
            sections[current].append((kind, data))
    return sections


# --------------------------------------------------------------------------- builder


class Thesis:
    def __init__(
        self, template: Path, units: list[Unit], front: dict, *, short: bool = False
    ) -> None:
        self.short = short
        self.keep_tables = short
        self.d = docx.Document(str(template))
        ensure_styles(self.d)
        self.units = units
        self.front = front
        self.fig_no: dict[str, str] = {}
        self.tab_no: dict[str, str] = {}
        self._number()
        self._fill_template_pages()
        if short:
            self._short_front_pages()
        s = self.d.sections[-1]
        self.width = (s.page_width - s.left_margin - s.right_margin) / 914400
        self.max_h = (s.page_height - s.top_margin - s.bottom_margin) / 914400 - 1.2

    # ---- numbering (figures and captioned tables, per chapter)
    def _number(self) -> None:
        chapter = 0
        self.tab_seq: list[str] = []
        for u in self.units:
            if u.kind == "chapter":
                chapter += 1
                u.label = str(chapter)
                u.ordinal = ORDINAL[chapter - 1]
            nf = nt = 0
            for kind, data in u.blocks:
                if kind == "figure":
                    nf += 1
                    self.fig_no[data[0]] = f"{u.label}.{nf}"  # type: ignore[index]
                elif kind == "table" and data[1]:  # type: ignore[index]
                    nt += 1
                    num = f"{u.label}.{nt}"
                    self.tab_seq.append(num)
                    if data[2]:  # type: ignore[index]
                        self.tab_no[data[2]] = num  # type: ignore[index]

    def refs(self, text: str) -> str:
        text = re.sub(r"\{fig:([\w-]+)\}", lambda m: f"Figure {self.fig_no[m.group(1)]}", text)
        return re.sub(r"\{tab:([\w-]+)\}", lambda m: f"Table {self.tab_no[m.group(1)]}", text)

    # ---- the template's own pages: cover, title page, declaration, certification
    def _set(self, p, text: str, *, size: float | None = None, bold: bool = False, italic=False):
        clear_runs(p)
        S.add_run(p, text, size=size, bold=bold, italic=italic)

    def _fill_template_pages(self) -> None:
        f = self.front
        paras = self.d.paragraphs
        title_ps = [p for p in paras if "[INSERT PROJECT TITLE" in p.text]
        for p in title_ps:
            self._set(p, f["title"], size=16, bold=True)
            sub = p.insert_paragraph_before("")
            p._p.addnext(sub._p)
            sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
            S.add_run(sub, f["subtitle"], size=14, italic=True)

        all_slots = [p for p in paras if p.text.startswith("[Insert Student Name")]
        half = len(all_slots) // 2  # four on the cover, four on the title page
        for slots in (all_slots[:half], all_slots[half:]):
            for p, (name, roll) in zip(slots, f["students"], strict=False):
                self._set(p, f"{name}\u2003\u2003{roll}\u2003\u2003Session {f['session']}", size=12)
                p.runs[0].bold = False
            for p in slots[len(f["students"]) :]:
                remove(p)
            last = slots[len(f["students"]) - 1]
            gid = last.insert_paragraph_before("")
            last._p.addnext(gid._p)
            gid.style = last.style
            gid.alignment = WD_ALIGN_PARAGRAPH.CENTER
            gid.paragraph_format.space_before = Pt(10)
            S.add_run(gid, f["group"], size=12, bold=True)

        for p in self.d.paragraphs:
            t = p.text
            if t.startswith("[Insert Supervisor"):
                self._set(p, f"Supervisor: {f['supervisor']}", size=14)
            elif t.startswith("[Insert Co-Supervisor"):
                self._set(p, f"Co-Supervisor: {f['co_supervisor']}", size=14)
            elif t.startswith("[Insert Final Year Project Committee]") and f["committee"]:
                self._set(p, "Final Year Project Committee: " + ", ".join(f["committee"]), size=14)
            elif t.startswith("The undersigned hereby certify"):
                names = " and ".join(n for n, _ in f["students"])
                self._set(
                    p,
                    "The undersigned hereby certify that they have read and recommend this "
                    f"project entitled \u201c{f['title']}\u201d by {names} for the degree of "
                    "Bachelor of Science in Computer Science.",
                )
            elif t.strip() == "[Supervisor Name]":
                self._set(p, f"{f['supervisor']}, Supervisor")
            elif t.strip() == "[Co-Supervisor Name]":
                self._set(p, f"{f['co_supervisor']}, Co-Supervisor")
            elif "Head of the Department" in t and f["head_of_department"]:
                self._set(p, f"{f['head_of_department']}, Head of the Department")

        self._trim_title_page()

        members = [p for p in self.d.paragraphs if "Final Year Project Committee Member" in p.text]
        for p, name in zip(members, f["committee"], strict=False):
            self._set(p, f"{name}, Final Year Project Committee Member")

        # declaration: one signature line and one name line per student
        sig = [p for p in self.d.paragraphs if p.text.strip().startswith("Signature:")]
        names = [p for p in self.d.paragraphs if p.text.strip().startswith("[Insert Student Name]")]
        pairs = [
            (f["students"][k][0], f["students"][k + 1][0] if k + 1 < len(f["students"]) else "")
            for k in range(0, len(f["students"]), 2)
        ]
        for k, (left, right) in enumerate(pairs):
            for p, text in (
                (
                    sig[k],
                    "Signature: ………………………\tSignature: ………………………"
                    if right
                    else "Signature: ………………………",
                ),
                (names[k], f"{left}\t{right}"),
            ):
                self._set(p, text)
                p.paragraph_format.tab_stops.add_tab_stop(Inches(3.4), WD_TAB_ALIGNMENT.LEFT)
        for p in sig[len(pairs) :] + names[len(pairs) :]:
            remove(p)

        # Everything after the certification page is rebuilt below: the template's
        # placeholders for the acknowledgement onward and its page of guidelines.
        body = self.d.element.body
        children = list(body.iterchildren())
        start = next(
            i
            for i, e in enumerate(children)
            if e.tag == qn("w:p") and S.Builder._txt(e).strip() == "ACKNOWLEDGEMENT"
        )
        for e in children[start:]:
            if e.tag != qn("w:sectPr"):
                body.remove(e)
        # the template's page break before the acknowledgement: Front Heading breaks instead
        last = self.d.paragraphs[-1]
        if 'w:type="page"' in last._p.xml and not last.text.strip():
            remove(last)

    def _trim_title_page(self) -> None:
        """The subtitle and the group line make the title page two lines longer than the
        template's, so its empty padding would push the page break onto a blank page: drop the
        empty paragraphs just before that break, and one from each run of three or more."""
        ps = self.d.paragraphs
        start = [k for k, p in enumerate(ps) if p.text == self.front["title"]][1]
        end = next(k for k in range(start, len(ps)) if 'w:type="page"' in ps[k]._p.xml)
        empty = [not ps[k].text.strip() and "graphic" not in ps[k]._p.xml for k in range(len(ps))]
        drop = []
        k = end - 1
        while empty[k]:
            drop.append(k)
            k -= 1
        run: list[int] = []
        for k in range(start, end):
            if empty[k] and k not in drop:
                run.append(k)
                continue
            if len(run) >= 3:
                drop.append(run[0])
            run = []
        for k in sorted(drop, reverse=True):
            remove(ps[k])

    def _short_front_pages(self) -> None:
        """The short version: no cover page, no declaration, no certification page, and a title
        page without the degree statement, the group ID and the committee placeholder."""
        body = self.d.element.body
        children = list(body.iterchildren())
        cover_end = next(
            i for i, e in enumerate(children) if e.tag == qn("w:p") and 'w:type="page"' in e.xml
        )
        for e in children[: cover_end + 1]:
            body.remove(e)
        lines = ("Degree of Bachelor of Science in", "Computer Science", self.front["group"])
        starts = ("A final year project submitted", "[Insert Final Year Project Committee]")
        for p in list(self.d.paragraphs):
            t = p.text.strip()
            if t in lines or t.startswith(starts):
                remove(p)
        # the removed lines leave a long run of empty paragraphs: keep three of each run
        ps = self.d.paragraphs
        title_end = next(k for k, p in enumerate(ps) if 'w:type="page"' in p._p.xml)
        run: list[Any] = []
        for p in ps[: title_end + 1]:
            if not p.text.strip() and "graphic" not in p._p.xml and 'w:type="page"' not in p._p.xml:
                run.append(p)
                continue
            for extra in run[3:]:
                remove(extra)
            run = []
        # everything after the title page (declaration, certification) goes, and with it the
        # title page's own page break: the next Front Heading starts a new page
        ps = self.d.paragraphs
        title_end = next(k for k, p in enumerate(ps) if 'w:type="page"' in p._p.xml)
        for p in ps[title_end + 1 :]:
            remove(p)
        if not ps[title_end].text.strip():
            remove(ps[title_end])

    # ---- blocks
    def para(self, text: str, style: str = "Thesis Body"):
        p = self.d.add_paragraph(style=style)
        S.add_inline(p, self.refs(clean(text)))
        return p

    def bullet(self, text: str, numbered: str | None) -> None:
        p = self.d.add_paragraph(style="Thesis Body")
        pf = p.paragraph_format
        pf.left_indent = Inches(0.4)
        pf.first_line_indent = Inches(-0.25)
        pf.space_after = Pt(3)
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        S.add_run(p, (numbered or "•") + "\t")
        p.paragraph_format.tab_stops.add_tab_stop(Inches(0.4))
        S.add_inline(p, self.refs(clean(text)))

    def code(self, lines: list[str]) -> None:
        for k, ln in enumerate(lines):
            p = self.d.add_paragraph(style="Thesis Code")
            S.add_run(p, ln or " ", mono=True, size=8.5 / 0.9)
            ppr = p._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "F2F2F2")
            ppr.append(shd)
            if k == 0:
                p.paragraph_format.space_before = Pt(4)
            if k == len(lines) - 1:
                p.paragraph_format.space_after = Pt(8)
            else:
                p.paragraph_format.keep_with_next = True

    def figure(self, name: str, caption: str) -> None:
        path = FIGS / f"{name}.png"
        p = self.d.add_paragraph(style="Thesis Body")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_before = Pt(6)
        head = path.read_bytes()[16:24]
        ratio = int.from_bytes(head[4:8], "big") / int.from_bytes(head[0:4], "big")
        width = min(self.width, self.max_h / ratio)
        p.add_run().add_picture(str(path), width=Inches(width))
        m = re.match(r"^(.*?)(?::|\.)\s+(.*)$", caption)
        title, note = (m.group(1), m.group(2)) if m else (caption, "")
        cap = self.d.add_paragraph(style=FIG_STYLE)
        S.add_inline(cap, f"Figure {self.fig_no[name]}: " + self.refs(clean(title)))
        if note:
            cap.paragraph_format.space_after = Pt(2)
            cap.paragraph_format.keep_with_next = True
            n = self.d.add_paragraph(style="Figure Note")
            note = note[0].upper() + note[1:]
            S.add_inline(n, self.refs(clean(note)) + ("" if note.endswith(".") else "."))

    def table(self, rows, caption, label, widths) -> None:
        if caption:
            cap = self.d.add_paragraph(style=TAB_STYLE)
            S.add_inline(cap, f"Table {self.tab_seq.pop(0)}: " + self.refs(clean(caption)))
        ncol = len(rows[0])
        size = 9 if ncol >= 6 else 10
        t = self.d.add_table(rows=len(rows), cols=ncol)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        S.borders(t)
        if widths is None:
            lens = [max(len(r[c]) for r in rows) for c in range(ncol)]
            lens = [min(max(L, 6), 60) for L in lens]
            widths = [L / sum(lens) for L in lens]
        for i, r in enumerate(rows):
            row = t.rows[i]
            S.no_split(row)
            for c in range(ncol):
                val = r[c] if c < len(r) else ""
                cell = row.cells[c]
                cell.width = Inches(self.width * widths[c])
                cell.paragraphs[0].style = self.d.styles["Thesis Table"]
                S.set_cell_text(cell, breakable(self.refs(clean(val))), bold=(i == 0), size=size)
                if i == 0:
                    S.shade(cell, S.HEAD_FILL)
            if i == 0:
                S.repeat_header(row)
        tw = [int(self.width * w * 1440) for w in widths]
        for gc, w in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), tw, strict=True):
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
        if self.keep_tables and len(rows) <= 12:  # short table: one page, with its caption
            for tr in t.rows[:-1]:
                for cell in tr.cells:
                    for cp in cell.paragraphs:
                        cp.paragraph_format.keep_with_next = True
        gap = self.d.add_paragraph(style="Thesis Table")
        gap.paragraph_format.space_after = Pt(8)

    def references(self, lines: list[str]) -> None:
        for ln in lines:
            m = re.match(r"^(\[\d+\])\s*(.*)$", ln)
            p = self.d.add_paragraph(style="Thesis Reference")
            p.paragraph_format.tab_stops.add_tab_stop(Inches(0.45))
            if m:
                S.add_run(p, m.group(1) + "\t")
                S.add_inline(p, clean(m.group(2)))
            else:
                S.add_inline(p, clean(ln))

    def blocks(self, blocks) -> None:
        for kind, data in blocks:
            if kind == "h":
                level, title = data
                style = {2: "Heading 2", 3: "Heading 3", 4: "Thesis Sub"}[level]
                p = self.d.add_paragraph(style=style)
                S.add_inline(p, clean(title))
            elif kind == "p":
                if data.startswith("*Owner"):
                    continue
                self.para(data)
            elif kind == "bullets":
                for num, item in data:
                    self.bullet(item, num)
            elif kind == "table":
                self.table(*data)
            elif kind == "figure":
                self.figure(*data)
            elif kind == "code":
                self.code(data)
            elif kind == "quote":
                self.para(data, "Thesis Quote")
            elif kind == "refs":
                self.references(data)
            else:
                raise ValueError(f"unsupported block {kind}")

    # ---- front matter (after the template's own pages)
    def heading_front(self, text: str, *, in_toc: bool = True, new_page: bool = True) -> None:
        p = self.d.add_paragraph(style="Front Heading")
        S.add_run(p, text, size=16, bold=True)
        if not new_page:
            p.paragraph_format.page_break_before = False
            p.paragraph_format.space_before = Pt(24)
        if in_toc:
            lvl = OxmlElement("w:outlineLvl")
            lvl.set(qn("w:val"), "0")
            p._p.get_or_add_pPr().append(lvl)

    def index_field(self, instr: str) -> None:
        p = self.d.add_paragraph(style="Thesis TOC")
        field_run(p, instr, "Update the field to fill this list.")

    def front_matter(self, sections: dict) -> None:
        if not self.short:
            self.heading_front("ACKNOWLEDGEMENT")
            self.blocks(sections["acknowledgement"])
            self.heading_front("DEDICATION", in_toc=False)
            for _kind, data in sections["dedication"]:
                p = self.para(data)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(120)
                for r in p.runs:
                    r.italic = True
        self.heading_front("TABLE OF CONTENTS", in_toc=False)
        self.index_field('TOC \\o "1-2" \\h \\z \\u')
        self.heading_front("LIST OF TABLES")
        self.index_field(f'TOC \\h \\z \\t "{TAB_STYLE},1"')
        self.heading_front("LIST OF FIGURES", new_page=not self.short)
        self.index_field(f'TOC \\h \\z \\t "{FIG_STYLE},1"')
        self.heading_front("LIST OF ABBREVIATIONS", new_page=not self.short)
        for kind, data in sections["abbreviations"]:
            if kind == "table":
                self.abbreviations(data[0])
            else:
                self.blocks([(kind, data)])
        self.heading_front("ABSTRACT")
        self.blocks(sections["abstract"])

    def abbreviations(self, rows: list[list[str]]) -> None:
        t = self.d.add_table(rows=len(rows) - 1, cols=2)
        for i, (abbr, meaning) in enumerate(rows[1:]):
            S.set_cell_text(t.rows[i].cells[0], clean(abbr), bold=not self.short, size=12)
            S.set_cell_text(t.rows[i].cells[1], clean(meaning), size=12)
            for c, w in ((0, 1.4), (1, self.width - 1.4)):
                t.rows[i].cells[c].width = Inches(w)
                t.rows[i].cells[c].paragraphs[0].paragraph_format.space_after = Pt(3)
        for gc, w in zip(
            t._tbl.tblGrid.findall(qn("w:gridCol")), (1.4, self.width - 1.4), strict=True
        ):
            gc.set(qn("w:w"), str(int(w * 1440)))

    # ---- page numbers: none on the cover, roman in the front matter, arabic from chapter 1
    def page_numbers(self) -> None:
        front, body = self.d.sections[0], self.d.sections[-1]
        foot = front.footer
        foot.is_linked_to_previous = False
        paras = foot.paragraphs
        for extra in paras[1:]:
            remove(extra)
        p = paras[0]
        clear_runs(p)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        field_run(p, "PAGE", "i")
        for r in p.runs:
            r.font.name = TNR
            r.font.size = Pt(12)

        def pgnum(sect, fmt: str | None) -> None:
            sp = sect._sectPr
            old = sp.find(qn("w:pgNumType"))
            if old is not None:
                sp.remove(old)
            pn = OxmlElement("w:pgNumType")
            if fmt:
                pn.set(qn("w:fmt"), fmt)
            pn.set(qn("w:start"), "1")
            # schema order: pgNumType comes before cols/titlePg/docGrid
            anchor = sp.find(qn("w:cols"))
            if anchor is not None:
                anchor.addprevious(pn)
            else:
                sp.append(pn)

        pgnum(front, "lowerRoman")
        pgnum(body, "decimal")
        tp = body._sectPr.find(qn("w:titlePg"))
        if tp is not None:
            body._sectPr.remove(tp)

    # ---- driver
    def run(self, sections: dict) -> None:
        self.front_matter(sections)
        self.d.add_section(WD_SECTION.NEW_PAGE)
        for u in self.units:
            if u.kind == "chapter":
                p = self.d.add_paragraph(style="Heading 1")
                S.add_run(p, f"CHAPTER {u.ordinal}", size=16, bold=True)
                p.add_run().add_break()
                S.add_run(p, u.title.upper(), size=16, bold=True)
            elif u.kind == "appendix":
                p = self.d.add_paragraph(style="Heading 1")
                S.add_run(p, f"APPENDIX {u.label}", size=16, bold=True)
                p.add_run().add_break()
                S.add_run(p, u.title.upper(), size=16, bold=True)
            else:
                p = self.d.add_paragraph(style="Heading 1")
                S.add_run(p, "REFERENCES", size=16, bold=True)
            self.blocks(u.blocks)
        self.page_numbers()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--template", type=Path, default=TEMPLATE)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument(
        "--no-office", action="store_true", help="write only the raw .docx (no TOC, no PDF)"
    )
    ap.add_argument(
        "--short", action="store_true", help="build the short version (docs/report/short/)"
    )
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    name = f"{NAME}_Short" if a.short else NAME
    units = [Unit(REPORT / c) for c in (SHORT_CHAPTERS if a.short else CHAPTERS)]
    t = Thesis(a.template, units, FRONT, short=a.short)
    sections = front_sections(REPORT / "00-front.md")
    if a.short:
        sections.update(front_sections(REPORT / "short" / "00-front.md"))
    t.run(sections)
    raw = a.out / f"{name}.raw.docx"
    t.d.save(str(raw))
    if a.no_office:
        print(f"wrote {raw}")
        return 0
    if shutil.which("soffice") is None:
        print("soffice not found: wrote only the raw .docx", file=sys.stderr)
        return 1
    docx_out, pdf_out = a.out / f"{name}.docx", a.out / f"{name}.pdf"
    S.finish_with_libreoffice(raw.resolve(), docx_out.resolve(), pdf_out.resolve())
    raw.unlink()
    print(f"wrote {docx_out} and {pdf_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
