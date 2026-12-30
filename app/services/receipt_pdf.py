"""Payment receipt PDF — school-branded proof of a single payment.

Shows the payment itself plus the invoice position after it (amount, discount,
paid so far, balance, status), so a parent holding the receipt knows exactly
where they stand. It carries the school crest in the header and, in the footer,
the bursar's and principal's signatures alongside the school's official stamp —
the same branding assets used on the report card — so the receipt reads as an
official school document, not a bare printout. A5, pure reportlab.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.services.branding import data_uri_to_bytes
from app.services.due import nice


def _brand(hexstr: str | None) -> colors.Color:
    try:
        return colors.HexColor(hexstr)
    except Exception:
        return colors.HexColor("#0B1F3A")


def _image_flowable(uri: str | None, max_w: float, max_h: float):
    """Render a stored data-URI asset (logo/signature/stamp) at a bounded size,
    preserving aspect ratio. Returns None when the asset is absent or invalid,
    so the receipt degrades gracefully for a school that hasn't uploaded one."""
    raw = data_uri_to_bytes(uri)
    if not raw:
        return None
    try:
        reader = ImageReader(BytesIO(raw))
        iw, ih = reader.getSize()
        if not iw or not ih:
            return None
        scale = min(max_w / iw, max_h / ih)
        return Image(BytesIO(raw), width=iw * scale, height=ih * scale)
    except Exception:
        return None


def _t(value) -> str:
    """Typed-in text made safe for a Paragraph, which reads < and & as markup.
    The built-in fonts have no naira sign, so it is written out."""
    return escape(str(value if value is not None else "").replace("\u20a6", "NGN "))


def build_receipt_pdf(data: dict) -> bytes:
    """Expected keys (as passed by the fees router):
    school{name,address,state,color,logo_url,signature_url,stamp_url,principal_name},
    receipt_number, student_name, admission_number, invoice_number, method,
    reference, amount, paid_at, invoice{amount,discount,paid,balance,status},
    received_by (optional).
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A5,
                            topMargin=11 * mm, bottomMargin=10 * mm,
                            leftMargin=12 * mm, rightMargin=12 * mm)
    school = data["school"]
    brand = _brand(school.get("color"))
    styles = getSampleStyleSheet()
    h_school = ParagraphStyle("school", parent=styles["Title"], fontSize=13,
                              textColor=brand, spaceAfter=1, alignment=0)
    h_sub = ParagraphStyle("sub", parent=styles["Normal"], alignment=1,
                           fontSize=8, textColor=colors.grey)
    h_sub_left = ParagraphStyle("subl", parent=styles["Normal"], alignment=0,
                                fontSize=8, textColor=colors.grey)
    h_title = ParagraphStyle("rtitle", parent=styles["Normal"], alignment=1,
                             fontSize=10, spaceBefore=4, spaceAfter=6,
                             textColor=colors.white, backColor=brand)
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8)
    sig_style = ParagraphStyle("sig", parent=styles["Normal"], fontSize=7.5,
                               textColor=colors.grey, alignment=1)
    story = []

    # ---- header: crest + school name ----
    logo = _image_flowable(school.get("logo_url"), 18 * mm, 18 * mm)
    name_block = [Paragraph(_t(school["name"]), h_school)]
    addr = " · ".join(x for x in [school.get("address"), school.get("state")] if x)
    if addr:
        name_block.append(Paragraph(_t(addr), h_sub_left))
    if logo:
        head = Table([[logo, name_block]], colWidths=[20 * mm, 104 * mm])
        head.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(head)
    else:
        for f in name_block:
            story.append(f)
    story.append(Spacer(1, 3))
    story.append(Paragraph("&nbsp;OFFICIAL PAYMENT RECEIPT&nbsp;", h_title))

    if data.get("cancelled"):
        story.append(Paragraph(
            f"<b>CANCELLED</b> {_t(data['cancelled'])}<br/>This is not proof of payment.",
            ParagraphStyle("void", parent=styles["Normal"], alignment=1, fontSize=9,
                           spaceAfter=6, borderPadding=4, leading=12,
                           textColor=colors.white, backColor=colors.HexColor("#B4232A"))))
        story.append(Spacer(1, 4))

    if data.get("refunded"):
        story.append(Paragraph(
            f"<b>NGN {data['refunded']:,.2f} of this payment was refunded.</b>",
            ParagraphStyle("back", parent=styles["Normal"], alignment=1, fontSize=9,
                           spaceAfter=6, borderPadding=4, leading=12,
                           textColor=colors.white, backColor=colors.HexColor("#B4232A"))))
        story.append(Spacer(1, 4))

    method = str(data["method"]).split(".")[-1].upper()
    meta = [
        [Paragraph(f"<b>Receipt No:</b> {_t(data['receipt_number'])}", small),
         Paragraph(f"<b>Date:</b> {nice(data['paid_at']) if data['paid_at'] else ''}", small)],
        [Paragraph(f"<b>Student:</b> {_t(data['student_name'])}", small),
         Paragraph(f"<b>Admission No:</b> {_t(data['admission_number'])}", small)],
        [Paragraph(f"<b>Invoice:</b> {_t(data['invoice_number'])}", small),
         Paragraph(f"<b>Method:</b> {method} · Ref: {_t(data['reference'])}", small)],
    ]
    mt = Table(meta, colWidths=[62 * mm, 62 * mm])
    mt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.grey),
                            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story.append(mt)
    story.append(Spacer(1, 8))

    # ---- the payment itself, prominent ----
    amt = Table([["AMOUNT RECEIVED", f"NGN {data['amount']:,.2f}"]],
                colWidths=[62 * mm, 62 * mm])
    amt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), brand),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 11),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(amt)
    story.append(Spacer(1, 8))

    inv = data["invoice"]
    status = str(inv["status"]).split(".")[-1].replace("_", " ").upper()

    # ---- what the fees are actually for ----
    # A parent handed a receipt should see the bill itemised, not a bare total.
    # These lines are the ones frozen when the invoice was issued, so they match
    # what was billed even if the school later changes its fee structure.
    items = data.get("items") or []
    if items:
        rows = [["FEES BILLED", ""]]
        rows += [[str(i["name"]).replace("\u20a6", "NGN "), f"{i['amount']:,.2f}"] for i in items]
        it = Table(rows, colWidths=[70 * mm, 40 * mm])
        it.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, 0), (-1, 0), brand),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, brand),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]))
        story.append(it)
        story.append(Spacer(1, 6))

    totals = [
        ["Invoice amount", f"{inv['amount']:,.2f}"],
        ["Discount", f"{inv['discount']:,.2f}"],
        ["Paid so far", f"{inv['paid']:,.2f}"],
        (["Kept as credit", f"{-inv['balance']:,.2f}"] if inv["balance"] < 0
         else ["Outstanding balance", f"{inv['balance']:,.2f}"]),
        ["Invoice status", status],
    ]
    tt = Table(totals, colWidths=[70 * mm, 40 * mm])
    tt.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LINEABOVE", (0, 3), (-1, 3), 0.5, brand),
        ("FONTNAME", (0, 3), (-1, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(tt)
    story.append(Spacer(1, 12))

    # ---- signatures + official stamp ----
    # Left: the bursar / cashier who received the money (name over a ruled line).
    # Middle: the principal's signature image over their name.
    # Right: the school's official stamp. Any asset the school hasn't uploaded
    # simply falls back to a blank ruled line, so the receipt is never broken.
    received_by = data.get("received_by") or ""
    sig_img = _image_flowable(school.get("signature_url"), 34 * mm, 12 * mm)
    stamp_img = _image_flowable(school.get("stamp_url"), 22 * mm, 22 * mm)
    principal = _t(school.get("principal_name") or "Principal")

    line = "____________________"

    bursar_cell = [
        Spacer(1, 12),
        Paragraph(line, sig_style),
        Paragraph(f"Received by{(': ' + _t(received_by)) if received_by else ''}", sig_style),
        Paragraph("Bursar / Cashier", sig_style),
    ]
    principal_cell = ([sig_img, Paragraph(principal, sig_style),
                       Paragraph("Principal", sig_style)]
                      if sig_img else
                      [Spacer(1, 12), Paragraph(line, sig_style),
                       Paragraph(principal, sig_style),
                       Paragraph("Principal", sig_style)])
    stamp_cell = ([stamp_img, Paragraph("Official stamp", sig_style)]
                  if stamp_img else
                  [Spacer(1, 12), Paragraph("(stamp)", sig_style)])

    foot = Table([[bursar_cell, principal_cell, stamp_cell]],
                 colWidths=[44 * mm, 44 * mm, 36 * mm])
    foot.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(foot)
    story.append(Spacer(1, 6))
    if data.get("as_of_today"):
        story.append(Paragraph("The invoice figures are as they stand on the day of "
                               "printing.", h_sub))
    if data.get("check_url"):
        size = 21 * mm
        code = qr.QrCodeWidget(data["check_url"], barLevel="M", barBorder=0)
        x0, y0, x1, y1 = code.getBounds()
        art = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
        art.add(code)
        where = data["check_url"].split("//")[-1].rsplit("/", 1)[0]
        check = Table([[art, Paragraph(
            "<b>Is this receipt genuine?</b><br/>Scan the code, or open "
            f"{_t(where)} and type<br/><b>{_t(data['check_code'])}</b>", small)]],
            colWidths=[size + 5 * mm, 80 * mm])
        check.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("LEFTPADDING", (0, 0), (0, 0), 0)]))
        check.hAlign = "LEFT"
        story.append(check)

    doc.build(story)
    return buf.getvalue()
