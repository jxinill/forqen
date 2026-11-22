"""Invoice and quotation PDFs (ReportLab, pure Python): business details and logo, customer details, line items, the
tax breakdown when GST applies, totals in figures and in words (lakh and crore), bank details, payment terms and notes,
and for an issued invoice of a business with a UPI ID, a UPI QR code for the exact amount due with the invoice number
as reference, plus the UPI ID written out. Fonts: Noto Sans (static/fonts), which has the rupee sign."""

from __future__ import annotations

from forqen.i18n import in_language, tr

import io
from decimal import Decimal

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from forqen.models.business import BusinessProfile
from forqen.models.dates import long_date
from forqen.models.pdf_brand import brand_footer
from forqen.models.pdf_fonts import pdf_language, pdf_paragraph, register_fonts
from forqen.models.wording import quantity_noun
from forqen.models.money import format_inr
from forqen.models.payments import upi_link
from forqen.models.words import rupees_in_words

from .billing import BillingDoc, DocKind, DocStatus, GstMode

INK, MUTED, LINE, ACCENT = colors.HexColor("#111827"), colors.HexColor("#4B5563"), colors.HexColor("#D1D5DB"), colors.HexColor("#4338CA")
_fonts = register_fonts


def _p(text: str, *, size: float = 9, bold: bool = False, color=INK, align: int = 0) -> Paragraph:
    return pdf_paragraph(text, size=size, bold=bold, color=color, align=align)


def _money(paise: int) -> str:
    return format_inr(paise, decimals=2)


def _qty(q: Decimal) -> str:
    text = format(q.normalize(), "f")
    return text


def upi_qr_payload(business: BusinessProfile, doc: BillingDoc, amount_paise: int) -> str:
    """What the UPI QR code holds: payee, name, exact amount and the invoice number as the note."""
    return upi_link(business.upi_id, business.payment_name, amount_paise, f"Invoice {doc.number}")


def render_pdf(doc: BillingDoc, business: BusinessProfile, *, logo: bytes | None = None, amount_due_paise: int | None = None) -> bytes:
    """In the document's own language, whatever language the person making it uses."""
    _fonts()
    with in_language(pdf_language(doc.language)):
        return _render(doc, business, logo, amount_due_paise)


def _render(doc: BillingDoc, business: BusinessProfile, logo: bytes | None, amount_due_paise: int | None) -> bytes:
    buffer = io.BytesIO()
    title = (tr("pdf.tax_invoice") if doc.gst_mode is not GstMode.NONE else tr("pdf.invoice")) if doc.kind is DocKind.INVOICE else tr("pdf.quotation")
    pdf = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"{title} {doc.number or 'draft'}", author=business.invoice_name)  # fmt: skip
    width = A4[0] - 32 * mm
    story: list = []

    # ---- header: business (with logo) on the left, document details on the right
    left = []
    if logo:
        reader = ImageReader(io.BytesIO(logo))
        w, h = reader.getSize()
        scale = min(45 * mm / w, 18 * mm / h, 1)
        left.append(Image(io.BytesIO(logo), width=w * scale, height=h * scale, hAlign="LEFT"))
        left.append(Spacer(1, 2 * mm))
    left.append(_p(business.invoice_name, size=13, bold=True))
    for text in (business.address, business.state):
        if text:
            left.append(_p(text, size=8.5, color=MUTED))
    if business.gstin:
        left.append(_p(f"GSTIN: {business.gstin}", size=8.5, color=MUTED))
    status = tr("pdf.cancelled_mark") if doc.status is DocStatus.CANCELLED else (tr("pdf.draft_mark") if doc.status is DocStatus.DRAFT else "")
    right = [_p(title.upper() + status, size=14, bold=True, color=colors.HexColor("#B91C1C") if doc.status is DocStatus.CANCELLED else ACCENT, align=TA_RIGHT),
             _p(tr("pdf.number", number=doc.number) if doc.number else tr("pdf.not_yet_numbered"), size=9, bold=True, align=TA_RIGHT),
             _p(tr("pdf.date", day=long_date(doc.doc_date)), size=8.5, align=TA_RIGHT),
             _p(tr("pdf.due" if doc.kind is DocKind.INVOICE else "pdf.valid_until", day=long_date(doc.due_date)), size=8.5, align=TA_RIGHT)]  # fmt: skip
    if doc.status is DocStatus.CANCELLED and doc.cancel_reason:
        right.append(_p(tr("pdf.cancelled_reason", reason=doc.cancel_reason), size=8, color=MUTED, align=TA_RIGHT))
    header = Table([[left, right]], colWidths=[width * 0.6, width * 0.4])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 6 * mm)]

    # ---- customer
    bill_to = [_p(tr("pdf.bill_to") if doc.kind is DocKind.INVOICE else tr("pdf.prepared_for"), size=8, bold=True, color=MUTED), _p(doc.customer_name, size=10, bold=True)]
    for text in (doc.customer_address, doc.customer_state):
        if text:
            bill_to.append(_p(text, size=8.5))
    if doc.customer_gstin:
        bill_to.append(_p(f"GSTIN: {doc.customer_gstin}", size=8.5))
    supply = []
    if doc.gst_mode is not GstMode.NONE:
        supply = [_p(tr("pdf.place_of_supply"), size=8, bold=True, color=MUTED), _p(doc.customer_state or business.state, size=9),
                  _p(doc.gst_mode.label, size=8, color=MUTED)]  # fmt: skip
    party = Table([[bill_to, supply]], colWidths=[width * 0.6, width * 0.4])
    party.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("BOX", (0, 0), (-1, -1), 0, colors.white)]))
    story += [party, Spacer(1, 5 * mm)]

    # ---- lines
    gst = doc.gst_mode is not GstMode.NONE
    head = ["#", tr("pdf.description"), tr("pdf.qty"), tr("pdf.rate"), tr("pdf.discount")] + ([tr("pdf.taxable"), "GST"] if gst else []) + [tr("pdf.amount")]
    rows = [[_p(h, size=8, bold=True, color=colors.white, align=TA_RIGHT if i >= 2 else 0) for i, h in enumerate(head)]]
    for line in doc.lines:
        desc = line.description + (f"\nHSN/SAC {line.hsn_sac}" if line.hsn_sac else "")
        cells = [_p(str(line.line_no), size=8.5), _p(desc, size=8.5), _p(quantity_noun(_qty(line.quantity), line.unit), size=8.5, align=TA_RIGHT),
                 _p(_money(line.rate_paise), size=8.5, align=TA_RIGHT), _p(_money(line.discount_paise) if line.discount_paise else "—", size=8.5, align=TA_RIGHT)]  # fmt: skip
        if gst:
            cells += [_p(_money(line.taxable_paise), size=8.5, align=TA_RIGHT), _p(f"{line.gst_rate.normalize():f}%", size=8.5, align=TA_RIGHT)]
        cells.append(_p(_money(line.total_paise if gst else line.taxable_paise), size=8.5, align=TA_RIGHT))
        rows.append(cells)
    widths = ([8 * mm, None, 18 * mm, 24 * mm, 20 * mm, 24 * mm, 13 * mm, 26 * mm] if gst else [8 * mm, None, 22 * mm, 28 * mm, 24 * mm, 30 * mm])
    fixed = sum(w for w in widths if w)
    widths = [w or width - fixed for w in widths]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))  # fmt: skip
    story += [table, Spacer(1, 4 * mm)]

    # ---- totals
    totals = [(tr("pdf.subtotal"), doc.subtotal_paise)]
    if doc.discount_paise:
        totals.append((tr("pdf.discount"), -doc.discount_paise))
    if gst:
        totals.append((tr("pdf.taxable_value"), doc.taxable_paise))
        totals += [("CGST", doc.cgst_paise), ("SGST", doc.sgst_paise)] if doc.gst_mode is GstMode.INTRA else [("IGST", doc.igst_paise)]
    total_rows = [[_p(label, size=9, color=MUTED, align=TA_RIGHT), _p(_money(v), size=9, align=TA_RIGHT)] for label, v in totals]
    total_rows.append([_p(tr("pdf.total"), size=11, bold=True, align=TA_RIGHT), _p(_money(doc.total_paise), size=11, bold=True, align=TA_RIGHT)])
    if amount_due_paise is not None and doc.kind is DocKind.INVOICE and amount_due_paise != doc.total_paise:
        total_rows.append([_p(tr("pdf.amount_due"), size=9, bold=True, align=TA_RIGHT), _p(_money(amount_due_paise), size=9, bold=True, align=TA_RIGHT)])
    totals_table = Table(total_rows, colWidths=[width - 40 * mm, 40 * mm])
    totals_table.setStyle(TableStyle([("LINEABOVE", (0, len(total_rows) - (2 if len(total_rows) > len(totals) + 1 else 1)), (-1, -1), 0.8, INK)]))
    story += [totals_table, Spacer(1, 2 * mm), _p(tr("pdf.amount_in_words", words=rupees_in_words(doc.total_paise)), size=8.5, color=MUTED), Spacer(1, 4 * mm)]

    # ---- tax breakdown
    if gst:
        by_rate: dict[Decimal, list[int]] = {}
        for line in doc.lines:
            row = by_rate.setdefault(line.gst_rate, [0, 0, 0, 0])
            for i, v in enumerate((line.taxable_paise, line.cgst_paise, line.sgst_paise, line.igst_paise)):
                row[i] += v
        intra = doc.gst_mode is GstMode.INTRA
        head = [tr("pdf.gst_rate"), tr("pdf.taxable_value")] + (["CGST", "SGST"] if intra else ["IGST"]) + [tr("pdf.total_tax")]
        tax_rows = [[_p(h, size=8, bold=True, align=TA_RIGHT if i else 0) for i, h in enumerate(head)]]
        for rate, (taxable, cgst, sgst, igst) in sorted(by_rate.items()):
            amounts = [cgst, sgst] if intra else [igst]
            tax_rows.append([_p(f"{rate.normalize():f}%", size=8)] + [_p(_money(v), size=8, align=TA_RIGHT) for v in [taxable, *amounts, sum(amounts)]])
        tax = Table(tax_rows, colWidths=[width / len(head)] * len(head))
        tax.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.6, INK), ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE)]))
        story += [KeepTogether([_p(tr("pdf.tax_breakdown"), size=9, bold=True), Spacer(1, 1.5 * mm), tax]), Spacer(1, 5 * mm)]

    # ---- payment: bank details and the UPI QR code
    pay_left = []
    if doc.kind is DocKind.INVOICE:
        pay_left.append(_p(tr("pdf.payment"), size=9, bold=True))
        if business.bank_account_number:
            for label, value in ((tr("pdf.account_name"), business.bank_account_name or business.invoice_name), (tr("pdf.account_number"), business.bank_account_number),
                                 ("IFSC", business.bank_ifsc), (tr("pdf.bank"), business.bank_name)):  # fmt: skip
                if value:
                    pay_left.append(_p(f"{label}: {value}", size=8.5))
        pay_left.append(_p(tr("pdf.payment_terms", day=long_date(doc.due_date)) + (tr("pdf.payment_terms_days", days=business.payment_terms_days) if business.payment_terms_days else ""),
                           size=8.5, color=MUTED))  # fmt: skip
    qr_cell = []
    due = doc.total_paise if amount_due_paise is None else amount_due_paise
    if (doc.kind is DocKind.INVOICE and doc.status is DocStatus.ISSUED and business.upi_id and doc.number and due > 0):
        widget = QrCodeWidget(upi_qr_payload(business, doc, due))
        x1, y1, x2, y2 = widget.getBounds()
        size = 32 * mm
        drawing = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
        drawing.add(widget)
        qr_cell = [drawing, _p(tr("pdf.scan_to_pay", amount=_money(due)), size=8, bold=True, align=1), _p(f"UPI ID: {business.upi_id}", size=8, align=1)]
    if pay_left or qr_cell:
        pay = Table([[pay_left, qr_cell]], colWidths=[width - 45 * mm, 45 * mm])
        pay.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story += [KeepTogether([pay]), Spacer(1, 4 * mm)]

    for heading, text in ((tr("pdf.terms"), doc.terms), (tr("pdf.notes"), "\n".join(t for t in (doc.notes, business.invoice_notes if doc.kind is DocKind.INVOICE else "") if t))):
        if text:
            story += [_p(heading, size=9, bold=True), _p(text, size=8.5, color=MUTED), Spacer(1, 3 * mm)]
    pdf.build(story, onFirstPage=brand_footer, onLaterPages=brand_footer)
    return buffer.getvalue()


__all__ = ["render_pdf", "upi_qr_payload"]
