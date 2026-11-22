"""Payslip PDF (ReportLab, Noto Sans) and the WhatsApp message that goes with it. ForQen never sends anything: the owner
downloads or shares the file, and a wa.me link opens WhatsApp with the text filled in."""

from __future__ import annotations

from forqen.i18n import from_english, in_language, tr

import io

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from forqen.models.business import BusinessProfile
from forqen.models.languages import Language
from forqen.models.money import format_inr
from forqen.models.dates import long_date, long_month
from forqen.models.pdf_brand import brand_footer
from forqen.models.pdf_fonts import pdf_language, pdf_paragraph, register_fonts

from .payroll import STATUTORY_NOTE, ItemKind, PayLine, PayType, Proration, days_text, month_label, month_start

INK, MUTED, LINE = colors.HexColor("#111827"), colors.HexColor("#4B5563"), colors.HexColor("#D1D5DB")


def _p(text: str, size: float = 9, *, bold: bool = False, color=INK, align: int = 0) -> Paragraph:
    return pdf_paragraph(text, size=size, bold=bold, color=color, align=align)


def _money(paise: int, decimals: int) -> str:
    return format_inr(paise, decimals=decimals)


def _decimals(line: PayLine) -> int:
    values = [line.rate_paise, line.gross_paise, line.net_paise, line.advance_recovered_paise, line.advance_balance_paise, *(i.amount_paise for i in line.items)]
    return 2 if any(v % 100 for v in values) else 0


def rule_text(line: PayLine, proration: Proration) -> str:
    if line.pay_type is PayType.DAILY:
        return tr("payslip.rule_daily")
    return tr("payslip.rule_monthly", proration=proration.label.lower())


def payment_text(line: PayLine) -> tuple[str, str]:
    """(date, method) of the payment, as the WhatsApp message says it."""
    if not line.payments:
        return "Not paid yet", ""
    days = sorted({p.paid_on for p in line.payments})
    return ", ".join(f"{d:%d %b %Y}" for d in days), ", ".join(sorted({p.method for p in line.payments if p.method}))


def payslip_pdf(line: PayLine, month: str, business: BusinessProfile, proration: Proration, assumption: str = "", *, language: str = "") -> bytes:
    """In this person's language: their own choice, else the business's."""
    register_fonts()
    with in_language(pdf_language(language or business.default_language)):
        return _build(line, month, business, proration, assumption)


def _build(line: PayLine, month: str, business: BusinessProfile, proration: Proration, assumption: str) -> bytes:
    d = _decimals(line)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=16 * mm,
                            title=f"Payslip {line.staff_name} {month_label(month)}", author="ForQen")  # fmt: skip
    width = A4[0] - 36 * mm
    month_words = long_month(month_start(month))
    story = [_p(business.name, 15, bold=True), _p(tr("payslip.for_month", month=month_words), 11, color=MUTED), Spacer(1, 6 * mm)]
    paid_on = ", ".join(long_date(day) for day in sorted({p.paid_on for p in line.payments})) or tr("payslip.not_paid_yet")
    method = payment_text(line)[1]
    details = [[tr("payslip.name"), line.staff_name], [tr("payslip.job_title"), line.job_title or tr("payslip.not_recorded")],
               [tr("payslip.pay"), f"{line.pay_type.label}, {_money(line.rate_paise, d)}"],
               [tr("payslip.paid_days"), days_text(line.paid_days)], [tr("payslip.how_days_are_counted"), rule_text(line, proration)],
               [tr("payslip.payment_date"), paid_on], [tr("payslip.payment_method"), method or tr("payslip.not_recorded")]]  # fmt: skip
    table = Table([[_p(a, color=MUTED), _p(b)] for a, b in details], colWidths=[width * 0.3, width * 0.7])
    table.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [table, Spacer(1, 6 * mm)]
    rows = [(tr("payslip.gross_pay"), line.gross_paise, False)]
    rows += [(tr("payslip.addition", label=i.label), i.amount_paise, False) for i in line.items if i.kind is ItemKind.ADDITION]
    rows += [(tr("payslip.deduction", label=i.label), -i.amount_paise, False) for i in line.items if i.kind is ItemKind.DEDUCTION]
    rows += [(tr("payslip.advance_recovered"), -line.advance_recovered_paise, False), (tr("payslip.net_pay"), line.net_paise, True)]
    figures = Table([[_p(label, bold=strong), _p(("−" if v < 0 else "") + _money(abs(v), d), bold=strong, align=TA_RIGHT)] for label, v, strong in rows],
                    colWidths=[width * 0.7, width * 0.3])  # fmt: skip
    figures.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LINEABOVE", (0, -1), (-1, -1), 1, INK), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [figures, Spacer(1, 3 * mm), _p(tr("payslip.advance_balance", amount=_money(line.advance_balance_paise, d))), Spacer(1, 6 * mm)]
    if assumption:
        story += [_p(from_english(assumption), 8.5, color=MUTED), Spacer(1, 2 * mm)]
    story += [_p(str(STATUTORY_NOTE), 8.5, color=MUTED), Spacer(1, 2 * mm), _p(tr("payslip.prepared_by"), 8, color=MUTED)]
    doc.build(story, onFirstPage=brand_footer, onLaterPages=brand_footer)
    return buffer.getvalue()


def file_name(line: PayLine, month: str) -> str:
    safe = "".join(c if c.isalnum() else "-" for c in line.staff_name).strip("-")
    return f"payslip-{safe}-{month}.pdf"


def payslip_message(language: Language, line: PayLine, month: str, business: str) -> str:
    return tr("whatsapp.payslip", lang=Language(language).value).format(name=line.staff_name, business=business, month=month_label(month),
                                                net=format_inr(line.net_paise, decimals=_decimals(line)), paid=payment_text(line)[0])  # fmt: skip


__all__ = ["file_name", "payslip_message", "payslip_pdf", "rule_text"]
