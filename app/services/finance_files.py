"""The finance report on paper (PDF) and as a workbook (Excel)."""
from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.due import nice
from app.services.receipt_pdf import _brand, _image_flowable, _t

LEDGER, SANCTION = colors.HexColor("#1E7A4F"), colors.HexColor("#B4232A")


def _money(n: float) -> str:
    return f"-{-n:,.2f}" if n < 0 else f"{n:,.2f}"


def lines(r: dict) -> list[tuple[str, str, float, float | None]]:
    """(kind, name, now, before) for every row, shared by the PDF and the workbook.
    kind: head, part or total."""
    b = r["before"]

    def pair(field: str) -> list[tuple[str, str, float, float | None]]:
        now = {x["name"]: x["amount"] for x in r[field]}
        then = {x["name"]: x["amount"] for x in b[field]} if b else {}
        names = [*now, *(n for n in then if n not in now)]
        return [("part", n, now.get(n, 0.0), then.get(n, 0.0) if b else None) for n in names]

    def one(kind: str, name: str, field: str):
        return (kind, name, r[field], b[field] if b else None)

    return [
        ("head", "Money in", 0, None),
        one("sum", "School fees", "fees"), *pair("fees_by_method"),
        one("sum", "Other income", "other_income"), *pair("income_by_source"),
        one("total", "Total money in", "money_in"),
        ("head", "Money out", 0, None),
        one("sum", "Expenses", "expenses"), *pair("expenses_by_category"),
        one("sum", "Salaries", "salaries"),
        one("total", "Total money out", "money_out"),
        one("total", "What is left", "left"),
    ]


def _month(m: str) -> str:
    return f"{date.fromisoformat(m + '-01'):%b %Y}"


def _days(r: dict) -> str:
    return (f"{nice(r['start'])} to {nice(r['end'])}" if r["start"] != r["end"] else nice(r["start"])
            ) + (" (so far)" if r.get("running") else "")


def notes(r: dict) -> list[str]:
    out = []
    if r["before"]:
        out.append(f"Compared with {r['before']['label']}: {_days(r['before'])}.")
    elif r["nothing_before"]:
        out.append(f"Nothing was recorded in Fiyox for {r['nothing_before']}, so there is nothing "
                   "to compare with.")
    if r["taken_back"]:
        out.append(f"School fees are after NGN {_money(r['taken_back'])} taken back for payments "
                   "cancelled or refunded in this period.")
    out.append("Money is counted on the day it was received or paid. A term includes the "
               "holiday that follows it.")
    return out


def build_pdf(r: dict, school: dict, made_by: str, made_on: str) -> bytes:
    buf = BytesIO()
    brand = _brand(school.get("color"))
    base = getSampleStyleSheet()["Normal"]
    width = A4[0] - 36 * mm
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=brand)
    sub = ParagraphStyle("sub", parent=base, fontSize=9, leading=12, textColor=colors.HexColor("#4A5568"))
    title = ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=13, leading=17)
    cell = ParagraphStyle("cell", parent=base, fontSize=10, leading=13)
    part = ParagraphStyle("part", parent=cell, leftIndent=12, textColor=colors.HexColor("#4A5568"))
    bold = ParagraphStyle("bold", parent=cell, fontName="Helvetica-Bold")

    def foot(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#4A5568"))
        canvas.drawString(18 * mm, 10 * mm, f"Made in Fiyox by {made_by} on {made_on}".replace("\u20a6", "NGN "))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=16 * mm, bottomMargin=18 * mm,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            title=f"Finance report, {r['label']}", author=school["name"])
    head = [Paragraph(_t(school["name"]), h1)]
    where = ", ".join(x for x in (school.get("address"), school.get("state")) if x)
    if where:
        head.append(Paragraph(_t(where), sub))
    logo = _image_flowable(school.get("logo_url"), 18 * mm, 18 * mm)
    top = Table([[logo, head]] if logo else [[head]],
                colWidths=[22 * mm, width - 22 * mm] if logo else [width])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("LINEBELOW", (0, 0), (-1, -1), 1.2, brand),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story = [top, Spacer(1, 10), Paragraph(f"Finance report: {_t(r['label'])}", title),
             Paragraph(f"{_days(r)}. All amounts in naira (NGN).", sub), Spacer(1, 8)]

    compared = r["before"] is not None
    rows = [["", "This period"] + (["Before", "Change"] if compared else [])]
    style = [("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("BACKGROUND", (0, 0), (-1, 0), brand), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
             ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 10),
             ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#D9DEE7")),
             ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]
    for kind, name, now, then in lines(r):
        i = len(rows)
        if kind == "head":
            rows.append([Paragraph(name, bold)] + [""] * (len(rows[0]) - 1))
            style += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#EEF1F6")), ("SPAN", (0, i), (-1, i))]
            continue
        rows.append([Paragraph(_t(name), part if kind == "part" else bold if kind == "total" else cell),
                     _money(now)] + ([_money(then), _money(round(now - then, 2))] if compared else []))
        if kind == "total":
            style.append(("FONTNAME", (1, i), (-1, i), "Helvetica-Bold"))
        if name == "What is left":
            style += [("TEXTCOLOR", (1, i), (1, i), LEDGER if now >= 0 else SANCTION),
                      ("LINEABOVE", (0, i), (-1, i), 1.2, brand)]
    money = 31 * mm
    table = Table(rows, repeatRows=1,
                  colWidths=[width - money * (len(rows[0]) - 1)] + [money] * (len(rows[0]) - 1))
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 12)]

    def small(heading: str, header: list[str], body: list[list[str]]):
        t = Table([header, *body], colWidths=[width / len(header)] * len(header), repeatRows=1)
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#D9DEE7"))]))
        return [Paragraph(heading, bold), Spacer(1, 3), t, Spacer(1, 12)]

    if r["bills"]:
        x = r["bills"]
        story += small("Bills for this period's terms, as they stand today",
                       ["Billed", "Discounts, scholarships", "Paid", "Still owed"],
                       [[_money(x[k]) for k in ("billed", "discounts", "paid", "owed")]])
    if len(r["months"]) > 1:
        story += small("Month by month", ["Month", "Money in", "Money out", "Left"],
                       [[_month(m["month"]), _money(m["in"]), _money(m["out"]), _money(round(m["in"] - m["out"], 2))]
                        for m in r["months"]])
    story += [Paragraph(_t(n), sub) for n in notes(r)]
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list], money: tuple[int, ...]):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B1F3A")
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"           # typed-in text is never run as a formula
            elif c.column in money:
                c.number_format = "#,##0.00"
    for i, _ in enumerate(headers, 1):
        longest = max((len(str(ws.cell(row=n, column=i).value or "")) for n in range(1, ws.max_row + 1)))
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(longest + 3, 18 if i in money else 12), 48)
    ws.freeze_panes = "A2"
    return ws


def build_xlsx(r: dict, school_name: str, entries: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    compared = r["before"] is not None
    rows = []
    for kind, name, now, then in lines(r):
        rows.append([name] if kind == "head" else
                    [f"    {name}" if kind == "part" else name, now]
                    + ([then, round(now - then, 2)] if compared else []))
    ws = _sheet(wb, "Summary", [f"{r['label']} (NGN)", "This period"]
                + (["Before", "Change"] if compared else []), rows, (2, 3, 4))
    for (kind, *_), row in zip(lines(r), ws.iter_rows(min_row=2)):
        if kind in ("head", "total"):
            for c in row:
                c.font = Font(bold=True)
    extra = [school_name, _days(r), *notes(r)]
    if r["bills"]:
        x = r["bills"]
        extra.append(f"Bills today: {_money(x['billed'])} billed, {_money(x['discounts'])} discounts, "
                     f"{_money(x['paid'])} paid, {_money(x['owed'])} still owed.")
    ws.append([])
    for text in extra:
        ws.append([text])
        c = ws.cell(row=ws.max_row, column=1)
        c.data_type, c.alignment = "s", Alignment(wrap_text=True, vertical="top")
    _sheet(wb, "By month", ["Month", "Money in", "Money out", "Left"],
           [[_month(m["month"]), m["in"], m["out"], round(m["in"] - m["out"], 2)] for m in r["months"]], (2, 3, 4))
    _sheet(wb, "Fee payments", ["Date", "Receipt", "Student", "Admission No", "Bill", "Method",
                                "Reference", "What", "Amount"], entries["payments"], (9,))
    _sheet(wb, "Other income", ["Date", "Source", "Description", "Method", "Amount"], entries["income"], (5,))
    _sheet(wb, "Expenses", ["Date", "Category", "Description", "Paid to", "Method", "Amount"],
           entries["expenses"], (6,))
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
