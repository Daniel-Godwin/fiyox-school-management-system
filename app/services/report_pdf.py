"""Report card PDF — the document a parent actually holds.

Design intent: a Nigerian secondary-school report sheet a principal would be
happy to sign — school crest and name at the top, the subject grid as the
centre of gravity, a summary that places the child against the class, then the
two comments that give the numbers meaning, closed by the principal's
signature and the school stamp.
"""
from functools import lru_cache
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from PIL import Image as Picture
from reportlab.platypus import (
    Flowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.services.branding import data_uri_to_bytes


def _brand(hexstr: str | None) -> colors.Color:
    try:
        return colors.HexColor(hexstr)
    except Exception:
        return colors.HexColor("#0B1F3A")


@lru_cache(maxsize=24)
def _asset(uri: str, max_w: float, max_h: float):
    """A crest, signature or stamp made ready once: no sharper than print needs
    (300 dots an inch), and kept, because a class uses the same three on every
    card. Returns (reader, width, height)."""
    raw = data_uri_to_bytes(uri)
    if not raw:
        return None
    try:
        pic = Picture.open(BytesIO(raw))
        iw, ih = pic.size
        if not iw or not ih:
            return None
        scale = min(max_w / iw, max_h / ih)
        w, h = iw * scale, ih * scale
        dots = (max(1, round(w / 72 * 300)), max(1, round(h / 72 * 300)))
        if dots[0] < iw:
            pic = pic.convert("RGBA").resize(dots, Picture.Resampling.LANCZOS)
        buf = BytesIO()
        pic.save(buf, "PNG")
        reader = ImageReader(BytesIO(buf.getvalue()))
        reader.getRGBData()
        return reader, w, h
    except Exception:
        return None


class _Asset(Flowable):
    """One of those pictures on the page. The file holds it once."""
    _fixedWidth = _fixedHeight = 1

    def __init__(self, reader, width: float, height: float):
        super().__init__()
        self.hAlign = "CENTER"
        self.reader, self.drawWidth, self.drawHeight = reader, width, height

    def wrap(self, *_):
        return self.drawWidth, self.drawHeight

    def draw(self):
        self.canv.drawImage(self.reader, 0, 0, self.drawWidth, self.drawHeight, mask="auto")


def _image_flowable(uri: str | None, max_w: float, max_h: float):
    """The picture at a bounded size, or None when the school has not uploaded
    one or it cannot be read."""
    ready = _asset(uri, max_w, max_h) if uri else None
    return _Asset(*ready) if ready else None


def _num(value) -> str:
    """8.0 reads 8, and 86.33 stays 86.33."""
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


_HEAD_FONT = "Helvetica-Bold"
_HEAD_SIZE = 7.5
_HEAD_PAD = 2  # points either side of a score-column heading
_SCORE_COL = 12 * mm


def _score_columns(components: list[dict], slack: float) -> list[tuple[str, float, float]]:
    """Fit each score column's heading: (text, column width, font size).

    Schools name their own score columns, so a heading can be any length. It
    wraps between words; a column whose longest word is still too wide grows
    into `slack` (space the Remark column can spare), and whatever cannot grow
    far enough drops to a smaller type size rather than running into its
    neighbour.
    """
    def widest(text: str, size: float = _HEAD_SIZE) -> float:
        return max((stringWidth(w, _HEAD_FONT, size) for w in text.split()), default=0)

    pad = 2 * _HEAD_PAD
    labels = [f"{c['name']} /{c['max']}" for c in components]
    extra = [max(0.0, widest(t) + pad + 0.5 - _SCORE_COL) for t in labels]
    share = min(1.0, max(0.0, slack) / sum(extra)) if sum(extra) else 0.0

    out = []
    for c, label, need in zip(components, labels, extra):
        width = _SCORE_COL + need * share
        room = width - pad
        size = min(_HEAD_SIZE, _HEAD_SIZE * room / max(widest(label), 1))
        lines: list[str] = []
        for word in str(c["name"]).split():
            joined = f"{lines[-1]} {word}" if lines else word
            if lines and stringWidth(joined, _HEAD_FONT, size) <= room:
                lines[-1] = joined
            else:
                lines.append(word)
        out.append(("\n".join([*lines, f"/{c['max']}"]), width, size))
    return out


def build_report_pdf(data: dict) -> bytes:
    return build_class_pdf([data], f"Report card - {data['student']['name']}")


def build_class_pdf(cards: list[dict], title: str) -> bytes:
    """Every card in one document, each child on a new page."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            leftMargin=14 * mm, rightMargin=14 * mm, title=title)
    story: list = []
    for n, data in enumerate(cards):
        if n:
            story.append(PageBreak())
        story.extend(_card(data))
    doc.build(story)
    return buf.getvalue()


def _card(data: dict) -> list:
    school = data["school"]
    brand = _brand(school.get("color"))
    styles = getSampleStyleSheet()

    s_name = ParagraphStyle("sname", parent=styles["Title"], fontSize=16,
                            textColor=brand, spaceAfter=0, alignment=TA_CENTER,
                            leading=19)
    s_addr = ParagraphStyle("saddr", parent=styles["Normal"], fontSize=8,
                            textColor=colors.grey, alignment=TA_CENTER)
    s_band = ParagraphStyle("band", parent=styles["Normal"], fontSize=10,
                            alignment=TA_CENTER, textColor=colors.white,
                            backColor=brand, spaceBefore=6, spaceAfter=8,
                            borderPadding=(4, 2, 4, 2))
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8.5,
                           leading=11)
    cmt = ParagraphStyle("cmt", parent=styles["Normal"], fontSize=9, leading=12)
    story = []

    # letterhead
    logo = _image_flowable(school.get("logo_url"), 22 * mm, 22 * mm)
    head_text = [Paragraph(escape(school["name"]), s_name)]
    addr = " - ".join(x for x in [school.get("address"), school.get("state")] if x)
    if addr:
        head_text.append(Paragraph(escape(addr), s_addr))
    show_positions = data.get("show_positions", True)
    head_text.append(Paragraph(data.get("title_label", "STUDENT REPORT CARD"), s_band))

    if logo:
        head = Table([[logo, head_text]], colWidths=[24 * mm, 158 * mm])
        head.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(head)
    else:
        story.extend(head_text)

    # student strip
    st = data["student"]
    summ = data["summary"]
    term_name = str(data["term"]["name"]).split(".")[-1].title()
    if data["term"].get("session"):
        term_name += f", {data['term']['session']}"
    meta = [
        [Paragraph(f"<b>Name:</b> {escape(st['name'])}", small),
         Paragraph(f"<b>Admission No:</b> {st['admission_number']}", small),
         Paragraph(f"<b>Class:</b> {st['class']}", small)],
        [Paragraph(f"<b>Term:</b> {term_name}", small),
         Paragraph(f"<b>Subjects:</b> {summ['subjects_count']}", small),
         Paragraph(f"<b>Class size:</b> {summ['class_size']}", small)],
    ]
    mt = Table(meta, colWidths=[74 * mm, 54 * mm, 54 * mm])
    mt.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, brand),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(mt)
    story.append(Spacer(1, 8))

    # subject grid
    comps = [c["name"] for c in data["components"]]
    tail_head = ["Total\n/100", "Grade", "Class\nAvg.", "High", "Low"]
    if show_positions:
        tail_head.append("Pos.")
    tail_head.append("Remark")
    tail_widths = [12 * mm, 11 * mm, 13 * mm, 11 * mm, 11 * mm]
    if show_positions:
        tail_widths.append(10 * mm)
    # the Remark column can give up space down to 22 mm for long score headings
    slack = (182 - 36 - 22) * mm - _SCORE_COL * len(comps) - sum(tail_widths)
    score_cols = _score_columns(data["components"], slack)
    header = ["Subject"] + [text for text, _, _ in score_cols] + tail_head
    rows = [header]
    for r in data["subjects"]:
        bd = r["breakdown"] or {}
        row = [
            r["subject"],
            *[_num(bd.get(c, "-")) for c in comps],
            _num(r["total"]), r["grade"], _num(r["class_average"]),
            _num(r.get("class_highest", "-")), _num(r.get("class_lowest", "-")),
        ]
        if show_positions:
            row.append(str(r["position"]))
        row.append(r["remark"])
        rows.append(row)

    n_comp = len(comps)
    widths = [36 * mm] + [w for _, w, _ in score_cols] + tail_widths
    widths.append(max(18 * mm, 182 * mm - sum(widths)))

    # closer rows for a long subject list, so the card stays on one sheet
    gap = 4 if len(rows) <= 10 else 2.5 if len(rows) <= 14 else 0.6
    grid = Table(rows, colWidths=widths, repeatRows=1)
    grid.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), brand),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("LEADING", (0, 0), (-1, 0), 8.5),
        *[("FONTSIZE", (i, 0), (i, 0), size)
          for i, (_, _, size) in enumerate(score_cols, start=1)],
        *([("LEFTPADDING", (1, 0), (n_comp, 0), _HEAD_PAD),
           ("RIGHTPADDING", (1, 0), (n_comp, 0), _HEAD_PAD)] if n_comp else []),
        ("ALIGN", (1, 0), (-2, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F4F6FA")]),
        ("TOPPADDING", (0, 0), (-1, -1), gap),
        ("BOTTOMPADDING", (0, 0), (-1, -1), gap),
    ]))
    story.append(grid)
    story.append(Spacer(1, 8))

    # summary: the child against the class
    class_avg = summ.get("class_average") or 0
    delta = round(summ["average"] - class_avg, 1) if class_avg else 0
    if not class_avg:
        stand = "-"
    elif delta > 0:
        stand = f"{delta:.1f} above class average"
    elif delta < 0:
        stand = f"{-delta:.1f} below class average"
    else:
        stand = "at the class average"

    row_cards = [
        Paragraph(f"<b>Total</b><br/>{_num(summ['grand_total'])}", small),
        Paragraph(f"<b>Average</b><br/>{_num(summ['average'])}%", small),
        Paragraph(f"<b>Class average</b><br/>{_num(class_avg)}%", small),
    ]
    card_widths = [28 * mm, 30 * mm, 34 * mm]
    if show_positions:
        row_cards.append(
            Paragraph(f"<b>Position</b><br/>{summ['position']} of {summ['class_size']}", small))
        card_widths.append(36 * mm)
    row_cards.append(Paragraph(f"<b>Standing</b><br/>{stand}", small))
    card_widths.append(54 * mm if show_positions else 90 * mm)
    cards = [row_cards]
    ct = Table(cards, colWidths=card_widths)
    ct.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, brand),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7F8F5")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(ct)
    story.append(Spacer(1, 8))

    # attendance — parents read this as closely as the marks
    att = data.get("attendance") or {}
    if att.get("days_recorded"):
        pct = att.get("percentage")
        arows = [[
            Paragraph(f"<b>Times school opened</b><br/>{att['days_recorded']}", small),
            Paragraph(f"<b>Times present</b><br/>{att['present']}", small),
            Paragraph(f"<b>Times absent</b><br/>{att['absent']}", small),
            Paragraph(f"<b>Late</b><br/>{att['late']}", small),
            Paragraph(f"<b>Attendance</b><br/>{_num(pct)}%" if pct is not None
                      else "<b>Attendance</b><br/>-", small),
        ]]
        at = Table(arows, colWidths=[42 * mm, 34 * mm, 32 * mm, 24 * mm, 50 * mm])
        at.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.6, brand),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7F8F5")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(at)
        story.append(Spacer(1, 8))

    # cumulative session result (third-term cards only)
    cum = data.get("cumulative")
    if cum:
        story.append(Paragraph(
            f"<b>Cumulative result — {cum.get('session', '')} session</b>", small))
        story.append(Spacer(1, 3))
        head = [t["term"] for t in cum["per_term"]] + ["Cumulative\nAverage"]
        if show_positions:
            head.append("Position")
        vals = [(f"{_num(t['average'])}%" if t["average"] is not None else "-")
                for t in cum["per_term"]]
        vals.append(f"{_num(cum['cumulative_average'])}%")
        if show_positions:
            vals.append(f"{cum['cumulative_position']} of {cum['class_size']}")
        n = len(head)
        cw = [min(40 * mm, 182 * mm / n)] * n
        cumt = Table([head, vals], colWidths=cw)
        cumt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), brand),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (-1, 1), (-1, 1), "Helvetica-Bold"),
            ("FONTNAME", (-2, 1), (-2, 1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(cumt)
        story.append(Spacer(1, 5))

        # promotion outcome banner
        promo = cum.get("promotion")
        if promo:
            tone = {"promote": colors.HexColor("#1F7A4D"),
                    "graduate": colors.HexColor("#1F7A4D"),
                    "repeat": colors.HexColor("#B4232A")}.get(promo["action"], brand)
            promo_style = ParagraphStyle("promo", parent=small, textColor=colors.white,
                                         alignment=TA_CENTER, fontSize=10)
            prow = Table([[Paragraph(f"<b>RESULT: {escape(promo['label']).upper()}</b>", promo_style)]],
                         colWidths=[182 * mm])
            prow.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), tone),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            story.append(prow)
        story.append(Spacer(1, 8))

    # behaviour & skills — full-width rows, one after the other
    badge = ParagraphStyle("badge", parent=small, leading=12.5)

    def _rating_row(title: str, ratings: dict) -> None:
        if not ratings:
            return
        story.append(Paragraph(f"<b>{title}</b>", small))
        story.append(Spacer(1, 3))
        chips = "&nbsp;&nbsp;".join(
            f'<font backColor="#E7EAF0">&nbsp;{escape(str(k))}&nbsp;'
            f'<b>{escape(str(v))}</b>&nbsp;</font>'
            for k, v in ratings.items())
        story.append(Paragraph(chips, badge))
        story.append(Spacer(1, 7))

    aff = data.get("affective") or {}
    psy = data.get("psychomotor") or {}
    _rating_row("Affective traits (character)", aff)
    _rating_row("Psychomotor skills", psy)
    if aff or psy:
        story.append(Spacer(1, 2))

    # comments — plain, no surrounding box
    comments = data.get("comments") or {}
    ft = escape(comments.get("form_teacher") or "-")
    pc = escape(comments.get("principal") or "-")
    story.append(Paragraph("<b>Form teacher's comment:</b>", small))
    story.append(Paragraph(ft, cmt))
    story.append(Spacer(1, 5))
    story.append(Paragraph("<b>Principal's comment:</b>", small))
    story.append(Paragraph(pc, cmt))
    story.append(Spacer(1, 10))

    # grading key — the scale parents read the grades against
    gk = data.get("grading_key") or []
    if gk:
        legend = ParagraphStyle("legend", parent=small, fontSize=7.5,
                                textColor=colors.HexColor("#444444"), leading=10)
        parts = " &nbsp;&middot;&nbsp; ".join(
            f"<b>{escape(g['grade'])}</b> {g['min']}-{g['max']} {escape(g['remark'])}"
            for g in gk)
        story.append(Paragraph(f"<b>Grading key:</b> {parts}", legend))
        if aff or psy:
            story.append(Paragraph(
                "<b>Rating key:</b> 5 Excellent &nbsp;&middot;&nbsp; 4 Very Good "
                "&nbsp;&middot;&nbsp; 3 Good &nbsp;&middot;&nbsp; 2 Fair &nbsp;&middot;&nbsp; 1 Poor",
                legend))
        story.append(Spacer(1, 8))

    # signature + stamp
    sig = _image_flowable(school.get("signature_url"), 45 * mm, 16 * mm)
    stamp = _image_flowable(school.get("stamp_url"), 26 * mm, 26 * mm)
    principal = escape(school.get("principal_name") or "")

    sig_top = sig if sig else Spacer(1, 14 * mm)
    sig_block = Table([[sig_top],
                       [Paragraph("_" * 34, small)],
                       [Paragraph(f"<b>{principal}</b><br/>Principal" if principal else "Principal", small)]],
                      colWidths=[70 * mm])
    sig_block.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))

    stamp_cell = stamp if stamp else Paragraph("", small)
    foot = Table([[sig_block, stamp_cell]], colWidths=[120 * mm, 62 * mm])
    foot.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("ALIGN", (1, 0), (1, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(foot)

    nxt = data["term"].get("next_term_begins")
    if nxt:
        story.append(Spacer(1, 8))
        resume = Table([[Paragraph(
            f"<b>NEXT TERM BEGINS:</b> &nbsp;{nxt}", small)]],
            colWidths=[182 * mm])
        resume.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.8, brand),
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#E7EAF0")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(resume)

    story.append(Spacer(1, 4))
    story.append(Paragraph("Generated by Fiyox School Management System.", s_addr))
    return story
