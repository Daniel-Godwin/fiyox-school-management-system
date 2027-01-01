"""A test on paper, for a day without light or internet: the question paper, and
on its own sheet, the answers.

Paper A is in the teacher's order. B, C and D hold the same questions in another
order, for students who sit close together. Each letter always gives the same
paper, and the code at the foot of both sheets shows that they belong together.
"""
import hashlib
import random
from io import BytesIO
from pathlib import Path

from PIL import Image as Picture
from reportlab.lib import colors
from reportlab.lib.fonts import addMapping
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
    TableStyle,
)
from xml.sax.saxutils import escape

from app.models.cbt import Q_BOOLEAN, Q_MULTIPLE, Q_SHORT, Q_SINGLE, Q_THEORY
from app.services.cbt_scores import in_words
from app.services.receipt_pdf import _brand, _image_flowable

VERSIONS = "ABCD"
FONT, BOLD = "FiyoxSans", "FiyoxSans-Bold"      # has ₦, √, ≤ and π, which the built-in ones lack
SOFT = colors.HexColor("#4A5568")
WIDTH = A4[0] - 32 * mm - 12         # the page leaves 6 points on each side


def _fonts() -> None:
    if FONT in pdfmetrics.getRegisteredFontNames():
        return
    at = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    pdfmetrics.registerFont(TTFont(FONT, at / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont(BOLD, at / "DejaVuSans-Bold.ttf"))
    for bold in (0, 1):
        for italic in (0, 1):
            addMapping(FONT, bold, italic, BOLD if bold else FONT)


# ------------------------------------------------------------------- the words
def _close(t: str, i: int) -> int:
    deep = 0
    for j in range(i, len(t)):
        deep += (t[j] == "{") - (t[j] == "}")
        if deep == 0:
            return j
    return -1


def _bar(t: str) -> int:
    deep = 0
    for j, c in enumerate(t):
        deep += (c == "{") - (c == "}")
        if c == "/" and deep == 0:
            return j
    return -1


def _simple(t: str) -> bool:
    return len(t) < 12 and not any(c in t for c in "{}^_√ +-−=×÷/")


def rich(t: str, small: bool = False) -> str:
    """What components/Rich.tsx does on the screen, for paper. A fraction of
    single numbers is set small, a longer one on one line with brackets."""
    out, i = [], 0
    while i < len(t):
        c = t[i]
        if c in "^_√" and t[i + 1:i + 2] == "{" and (end := _close(t, i + 1)) > 0:
            inner = t[i + 2:end]
            if c == "√":
                out.append("√" + (escape(inner) if _simple(inner) else f"({rich(inner, small)})"))
            elif small:                 # a power of a power
                out.append(f"{'^' if c == '^' else ''}({rich(inner, True)})")
            else:
                tag = "super" if c == "^" else "sub"
                out.append(f"<{tag}>{rich(inner, True)}</{tag}>")
            i = end + 1
            continue
        if c == "^" and i and (t[i - 1].isalnum() or t[i - 1] in ")]}°"):
            j = i + 1 + (t[i + 1:i + 2] in ("-", "+", "−"))
            k = j
            while k < len(t) and t[k].isdigit():
                k += 1
            if k == j and j == i + 1 and t[j:j + 1].isalpha() and t[j].isascii():
                k = j + 1
            if k > j:
                out.append(f"<super>{escape(t[i + 1:k])}</super>" if not small else escape(t[i:k]))
                i = k
                continue
        if c == "{" and (end := _close(t, i)) > 0:
            body = t[i + 1:end]
            at = _bar(body)
            if at > 0 and body[at + 1:].strip():
                top, low = body[:at].strip(), body[at + 1:].strip()
                if _simple(top) and _simple(low) and not small:
                    out.append(f"<super>{escape(top)}</super>\u2044<sub>{escape(low)}</sub>")
                else:
                    a, b = (rich(x, small) if _simple(x) else f"({rich(x, small)})" for x in (top, low))
                    out.append(f"{a}/{b}")
                i = end + 1
                continue
        out.append("<br/>" if c == "\n" else escape(c))
        i += 1
    return "".join(out)


# ------------------------------------------------------------------- the paper
def arrange(questions: list, exam_id: str, version: str) -> list[tuple]:
    """[(question, its options in order)] for one version."""
    def options(q) -> list[dict]:
        if q.type == Q_BOOLEAN:
            return [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]
        return list(q.options or []) if q.type in (Q_SINGLE, Q_MULTIPLE) else []

    first = [q for q in questions if q.type != Q_THEORY]
    theory = [q for q in questions if q.type == Q_THEORY]
    out = [(q, options(q)) for q in first]
    if version != "A":
        rng = random.Random(f"{exam_id}:{version}")
        rng.shuffle(out)
        for q, o in out:
            if q.type != Q_BOOLEAN:
                rng.shuffle(o)
    return out + [(q, []) for q in theory]


def code_of(paper: list[tuple]) -> str:
    seen = "|".join(f"{q.id}{q.text}{q.correct}{[o['id'] for o in o_]}" for q, o_ in paper)
    return hashlib.sha256(seen.encode()).hexdigest()[:5].upper()


def _full(paper: list[tuple], choose: int) -> tuple[int, int, float]:
    """(questions to answer, theory questions on the paper, full marks)."""
    theory = [q.marks for q, _ in paper if q.type == Q_THEORY]
    spare = sorted(theory, reverse=True)[choose:] if choose else []
    return len(paper) - len(spare), len(theory), sum(q.marks for q, _ in paper) - sum(spare)


def _num(n: float) -> str:
    return f"{n:g}"


def _marks(n: float) -> str:
    return f"{_num(n)} mark{'' if n == 1 else 's'}"


class _Numbered(Canvas):
    """Knows how many pages there are, so a lost sheet is noticed."""
    left = ""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pages: list[dict] = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for i, page in enumerate(self._pages, 1):
            self.__dict__.update(page)
            self.setFont(FONT, 8)
            self.setFillColor(SOFT)
            self.drawString(16 * mm + 6, 9 * mm, self.left)
            self.drawRightString(A4[0] - 16 * mm - 6, 9 * mm, f"Page {i} of {len(self._pages)}")
            super().showPage()
        super().save()


def _styles(color: str | None) -> dict:
    base = ParagraphStyle("base", fontName=FONT, fontSize=10, leading=14)
    def s(name: str, **k) -> ParagraphStyle:
        return ParagraphStyle(name, parent=base, **k)
    return {
        "q": base, "h1": s("h1", fontName=BOLD, fontSize=14, leading=18, textColor=_brand(color)),
        "title": s("title", fontName=BOLD, fontSize=12, leading=16),
        "part": s("part", fontName=BOLD, fontSize=11, leading=15, spaceBefore=8, spaceAfter=4),
        "sub": s("sub", fontSize=9, leading=12.5, textColor=SOFT),
    }


def _head(t: dict, school: dict, st: dict, what: str) -> list:
    words = [Paragraph(escape(school["name"]), st["h1"]), Paragraph(what, st["title"]),
             Paragraph(escape(", ".join(x for x in (t["subject"], t["class"], t["term"]) if x)), st["sub"])]
    logo = _image_flowable(school.get("logo_url"), 17 * mm, 17 * mm)
    top = Table([[logo, words]] if logo else [[words]],
                colWidths=[21 * mm, WIDTH - 21 * mm] if logo else [WIDTH])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("LINEBELOW", (0, 0), (-1, -1), 1.2, _brand(school.get("color"))),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    return [top, Spacer(1, 8)]


def _options(options: list[dict], st: dict) -> Table:
    """Side by side where they fit, to save paper."""
    words = [f"{chr(65 + i)}.&nbsp;&nbsp;{rich(str(o.get('text') or ''))}" for i, o in enumerate(options)]
    longest = max(pdfmetrics.stringWidth(f"A.  {o.get('text') or ''}", FONT, 10) for o in options)
    inside = WIDTH - 9 * mm
    across = next((n for n in (4, 2) if longest < inside / n - 10 and (n == 2 or len(options) == 4)), 1)
    cells = [Paragraph(w, st["q"]) for w in words]
    rows = [cells[i:i + across] for i in range(0, len(cells), across)]
    rows[-1] += [""] * (across - len(rows[-1]))
    t = Table(rows, colWidths=[inside / across] * across)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    return t


def _picture(raw: bytes) -> Image:
    png = BytesIO()
    Picture.open(BytesIO(raw)).convert("RGB").save(png, "PNG")
    w, h = ImageReader(png).getSize()
    k = min(80 * mm / w, 55 * mm / h, 0.5)
    png.seek(0)
    return Image(png, width=w * k, height=h * k, hAlign="LEFT")


def _rules(n: int) -> list:
    return [HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#B8C0CC"), spaceBefore=22,
                       spaceAfter=0) for _ in range(n)]


def _numbered(i: int, parts: list) -> Table:
    t = Table([[Paragraph(f"{i}.", ParagraphStyle("n", fontName=BOLD, fontSize=10, leading=14)), parts]],
              colWidths=[9 * mm, WIDTH - 9 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def _document(buf: BytesIO, t: dict, school: dict, title: str):
    _fonts()
    foot = f"{t['title']}. Paper {t['version']}, code {t['code']}"
    while pdfmetrics.stringWidth(foot, FONT, 8) > WIDTH - 30 * mm:
        foot = foot[:len(foot) // 2 - 2] + "…" + foot[len(foot) // 2 + 2:]
    kind = type("Numbered", (_Numbered,), {"left": foot})
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=13 * mm, bottomMargin=17 * mm,
                            leftMargin=16 * mm, rightMargin=16 * mm, title=title, author=school["name"])
    return doc, kind


def question_paper(t: dict, school: dict, paper: list[tuple], images: dict[str, bytes],
                   space: bool) -> bytes:
    """`t`: title, subject, class, term, minutes, instructions, version, code."""
    buf = BytesIO()
    doc, kind = _document(buf, t, school, f"{t['title']}, paper {t['version']}")
    st = _styles(school.get("color"))
    answer, theory, total = _full(paper, t.get("choose", 0))
    chosen = f"Answer any {t['choose']} of the {theory} theory questions" if answer < len(paper) else ""
    story = _head(t, school, st, escape(t["title"]))
    line = ParagraphStyle("line", parent=st["q"], leading=20)
    who = Table([[Paragraph("Name:", line), "", Paragraph("Admission no:", line), ""],
                 [Paragraph("Date:", line), "", Paragraph("Score:", line),
                  Paragraph(f"<para alignment='right'>out of {_num(total)}</para>", line)]],
                colWidths=[15 * mm, WIDTH - 93 * mm, 33 * mm, 45 * mm])
    who.setStyle(TableStyle([("LINEBELOW", (1, 0), (1, -1), 0.6, SOFT), ("LINEBELOW", (3, 0), (3, -1), 0.6, SOFT),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0), ("LEFTPADDING", (2, 0), (2, -1), 8),
                             ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    story += [who, Spacer(1, 7), Paragraph(
        f"Time: {t['minutes']} minutes. {answer} question{'' if answer == 1 else 's'} to answer, {_marks(total)}. "
        f"Paper {t['version']}.", st["q"])]
    if chosen:
        story.append(Paragraph(f"<b>{chosen}.</b>", st["q"]))
    if t["instructions"].strip():
        story.append(Paragraph(rich(t["instructions"].strip()), st["q"]))
    story.append(Spacer(1, 6))

    both = {q.type == Q_THEORY for q, _ in paper} == {True, False}
    theory_began = False
    for i, (q, options) in enumerate(paper, 1):
        lead = []
        if both and i == 1:
            lead = [Paragraph("Section A: objective questions", st["part"])]
        elif both and q.type == Q_THEORY and not theory_began:
            lead = [Paragraph("Section B: theory questions" + (f". Answer any {t['choose']}" if chosen else ""), st["part"])]
        theory_began = theory_began or q.type == Q_THEORY
        more = " Choose every right answer." if q.type == Q_MULTIPLE else ""
        parts = [Paragraph(f"{rich(q.text.strip())} <font color='#4A5568' size='8.5'>({_marks(q.marks)}){more}</font>",
                           st["q"])]
        if q.image_id in images:
            parts += [Spacer(1, 4), _picture(images[q.image_id])]
        if options:
            parts += [Spacer(1, 2), _options(options, st)]
        elif q.type == Q_SHORT:
            parts += _rules(1)
        story.append(KeepTogether([*lead, _numbered(i, parts)]))
        if q.type == Q_THEORY and space:
            story += [*_rules(max(4, min(18, round(q.marks * 2)))), Spacer(1, 10)]
    doc.build(story, canvasmaker=kind)
    return buf.getvalue()


def answer_sheet(t: dict, school: dict, paper: list[tuple]) -> bytes:
    buf = BytesIO()
    doc, kind = _document(buf, t, school, f"{t['title']}, answers to paper {t['version']}")
    st = _styles(school.get("color"))
    story = _head(t, school, st, f"Answers: {escape(t['title'])}")
    story += [Paragraph(f"<b>For teachers only.</b> These answers are for paper {t['version']} with the code "
                        f"{t['code']} at the foot of each page. Another paper has another order.", st["q"]),
              Spacer(1, 8)]
    head = ParagraphStyle("head", parent=st["q"], fontName=BOLD, textColor=colors.white)
    rows = [[Paragraph(x, head) for x in ("No.", "Answer", "Question", "Marks")]]
    for i, (q, options) in enumerate(paper, 1):
        said = rich(in_words(q, q.correct))
        if q.type == Q_THEORY:
            said = f"<b>Marking guide</b><br/>{said}" if said else "Marked by the teacher"
        elif options:
            key = {str(x).lower() for x in (q.correct if isinstance(q.correct, list) else [q.correct])}
            letters = ", ".join(chr(65 + n) for n, o in enumerate(options) if str(o["id"]).lower() in key)
            said = f"<b>{letters}</b>&nbsp;&nbsp;{said}"
        words = " ".join(q.text.split())
        if len(words) > 90 and not any(c in words for c in "{}"):
            words = words[:88] + "…"
        rows.append([Paragraph(f"{i}", st["q"]), Paragraph(said, st["q"]), Paragraph(rich(words), st["sub"]),
                     Paragraph(_num(q.marks), st["q"])])
    rows.append(["", Paragraph("<b>Total</b>" + (f"<br/>Any {t['choose']} theory answers count" if t.get("choose") else ""), st["q"]), "", Paragraph(f"<b>{_num(_full(paper, t.get('choose', 0))[2])}</b>", st["q"])])
    table = Table(rows, repeatRows=1, colWidths=[12 * mm, 70 * mm, WIDTH - 102 * mm, 20 * mm])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), _brand(school.get("color"))),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#D9DEE7")),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story.append(table)
    doc.build(story, canvasmaker=kind)
    return buf.getvalue()
