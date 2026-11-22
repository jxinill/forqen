"""The CA pack's files: an XLSX workbook (openpyxl), a one-page PDF cover (ReportLab with the bundled Noto Sans) and the
ZIP that holds both. The figures come from ca_pack.py; nothing is worked out here except column totals.

Workbook rules: money as real numbers in rupees with paise, shown in the Indian number format (lakh and crore
grouping); dates as real dates; frozen header rows; set column widths; every text cell protected against formula
injection (forqen/models/cells.py); every sheet starts with the DISCLAIMER line.
"""

from __future__ import annotations

from forqen.i18n import in_english

import io
import zipfile
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from forqen.models.cells import safe_text
from forqen.models.money import format_inr, round_half_up

from .ca_pack import AGE_BUCKETS, CHECK_SECTIONS, DISCLAIMER, NOT_RECORDED, AgeingRow, CAPack, RegisterRow, TaxSummary
from forqen.models.pdf_brand import brand_footer
from forqen.models.pdf_fonts import BOLD

from .pdf import ACCENT, LINE, MUTED, _fonts, _p

# Indian grouping: 1,23,45,678.90. Excel and LibreOffice allow two conditions, so amounts of a crore or more and of a
# lakh or more get their own sections, and a negative amount gets the mirror format (checked in Excel: -2,99,406.00).
INR_FORMAT = "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00"
INR_NEGATIVE_FORMAT = "[<=-10000000]-##\\,##\\,##\\,##0.00;[<=-100000]-##\\,##\\,##0.00;##,##0.00"
DATE_FORMAT = "dd mmm yyyy"
SALARY_SHEET = "Salary register"
COUNT_FORMAT = "0"
QUANTITY_FORMAT = "#,##0.###"
HEADER_FILL = PatternFill("solid", fgColor="E0E7FF")
BOLD_FONT = Font(bold=True)
SHEETS = ("Summary", "Sales register", "Purchase register", "GST summary", "Transactions", "Receivables ageing",
          "Payables ageing", "Stock summary", "Things to check", "Reconciliation", "Activity")  # fmt: skip


def rupees(paise: int) -> Decimal:
    """Paise as an exact number of rupees with two decimals, for a numeric cell."""
    return Decimal(int(paise)).scaleb(-2)


def inr_format(value: Decimal | int) -> str:
    return INR_NEGATIVE_FORMAT if value < 0 else INR_FORMAT


class _Sheet:
    """Writes one sheet: the disclaimer and title on top, then tables with frozen, bold headers."""

    def __init__(self, ws: Worksheet, pack: CAPack, title: str, widths: Sequence[int]) -> None:
        self.ws, self.row = ws, 1
        for col, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(col)].width = width
        self.text(1, DISCLAIMER, bold=True)
        self.row = 2
        self.text(1, f"{pack.business.invoice_name} · {title} · {pack.period.label}"
                  + (f" (to {pack.as_of:%d %b %Y})" if pack.is_partial else ""))  # fmt: skip
        self.row = 4

    def text(self, col: int, value: str, *, bold: bool = False) -> None:
        cell = self.ws.cell(self.row, col, safe_text(str(value)))
        if bold:
            cell.font = BOLD_FONT

    def money(self, col: int, paise: int | None, *, bold: bool = False) -> None:
        if paise is None:
            return
        cell = self.ws.cell(self.row, col, rupees(paise))
        cell.number_format = inr_format(paise)
        if bold:
            cell.font = BOLD_FONT

    def count(self, col: int, n: int) -> None:
        self.ws.cell(self.row, col, int(n)).number_format = COUNT_FORMAT

    def day(self, col: int, value: date | None) -> None:
        if value is not None:
            self.ws.cell(self.row, col, value).number_format = DATE_FORMAT

    def header(self, labels: Sequence[str], *, freeze: bool = True) -> None:
        for col, label in enumerate(labels, start=1):
            cell = self.ws.cell(self.row, col, safe_text(label))
            cell.font, cell.fill = BOLD_FONT, HEADER_FILL
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        if freeze:
            self.ws.freeze_panes = f"A{self.row + 1}"
        self.row += 1

    def next(self, rows: int = 1) -> None:
        self.row += rows


def _summary(s: _Sheet, pack: CAPack) -> None:
    b = pack.business
    s.header(["Item", "Value", "Notes"])
    lines: list[tuple[str, object, str]] = [
        ("Business", b.invoice_name, ""), ("Address", ", ".join(" ".join(line.split()) for line in (b.address or "").splitlines() if line.strip()) or "Not entered", ""),
        ("State", b.state or "Not entered", ""), ("GSTIN", b.gstin or "Not entered in ForQen", ""),
        ("Period", pack.period.label, ""), ("From", pack.period.start, ""), ("To", pack.period.end, ""),
        ("Figures at period end are as of", pack.as_of, "Today: the period is not over yet." if pack.is_partial else ""),
        ("Prepared on", pack.prepared_on, ""), ("", "", ""),
        ("Revenue received", ("money", pack.revenue_paise), "Income − refunds to customers, transactions dated in the period"),
        ("Expenses", ("money", pack.expenses_paise), "Expenses − refunds from suppliers"),
        ("Net profit", ("money", pack.net_profit_paise), "Revenue − expenses. Invoices and bills are not revenue or expenses."),
        ("", "", ""), ("Expenses by category", "", ""),
        *[(f"  {category}", ("money", amount), "") for category, amount in pack.expenses_by_category],
        *([("  No expenses in the period", "", "")] if not pack.expenses_by_category else []),
        ("", "", ""), ("Not counted in profit", "", "Owner money, loans, asset purchases, tax payments and transfers"),
        *[(f"  {label}", ("money", amount), "") for label, amount in pack.excluded_from_profit],
        *([("  None in the period", "", "")] if not pack.excluded_from_profit else []),
        ("", "", ""),
        ("Opening bank balance", ("money", pack.opening_balance.paise) if pack.opening_balance.paise is not None else "Not available",
         pack.opening_balance.source),
        ("Closing bank balance", ("money", pack.closing_balance.paise) if pack.closing_balance.paise is not None else "Not available",
         pack.closing_balance.source),
        ("Receivables at period end", ("money", pack.receivables_paise), "Receivables ageing sheet"),
        ("Payables at period end", ("money", pack.payables_paise), "Payables ageing sheet (supplier bills)"),
        ("Stock value at cost", ("money", pack.stock.total_value_paise) if pack.stock else "Stock not tracked",
         "Stock summary sheet" if pack.stock else ""),
    ]  # fmt: skip
    for label, value, note in lines:
        s.text(1, label, bold=bool(label) and not label.startswith("  ") and not isinstance(value, tuple) and value == "")
        if isinstance(value, tuple):
            s.money(2, value[1], bold=label in ("Revenue received", "Expenses", "Net profit"))
        elif isinstance(value, date):
            s.day(2, value)
        elif value != "":
            s.text(2, str(value))
        if note:
            s.text(3, note)
        s.next()


def _tax_cells(s: _Sheet, first_col: int, row: RegisterRow) -> None:
    if row.tax is None:
        for col in range(first_col, first_col + 4):
            s.text(col, NOT_RECORDED)
        return
    for offset, value in enumerate((row.tax.taxable_paise, row.tax.cgst_paise, row.tax.sgst_paise, row.tax.igst_paise)):
        s.money(first_col + offset, value)


def _register(s: _Sheet, rows: tuple[RegisterRow, ...], *, number: str, party: str, gstin: str, note: str, empty: str, round_off: bool = False) -> None:
    s.header([number, "Date", party, gstin, "Taxable value (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total (₹)",
              "Paid by period end (₹)", "Outstanding at period end (₹)", note, *(("Round off (₹)",) if round_off else ())])  # fmt: skip
    if not rows:
        s.text(1, empty)
        s.next()
        return
    for r in rows:
        s.text(1, r.number)
        s.day(2, r.day)
        s.text(3, r.party)
        s.text(4, r.gstin)
        _tax_cells(s, 5, r)
        s.money(9, r.total_paise)
        s.money(10, r.paid_paise)
        s.money(11, r.outstanding_paise)
        s.text(12, r.note)
        if round_off:
            s.money(13, r.round_off_paise)
        s.next()
    taxed = [r.tax for r in rows if r.tax is not None]
    s.text(1, "Total", bold=True)
    s.text(3, f"{len(rows)} in the period; tax columns add up the {len(taxed)} with tax recorded")
    for offset, getter in enumerate((lambda t: t.taxable_paise, lambda t: t.cgst_paise, lambda t: t.sgst_paise, lambda t: t.igst_paise)):
        s.money(5 + offset, sum(getter(t) for t in taxed), bold=True)
    s.money(9, sum(r.total_paise for r in rows), bold=True)
    s.money(10, sum(r.paid_paise for r in rows), bold=True)
    s.money(11, sum(r.outstanding_paise for r in rows), bold=True)
    if round_off:
        s.money(13, sum(r.round_off_paise for r in rows), bold=True)
    s.next()


def _gst(s: _Sheet, pack: CAPack) -> None:
    s.header(["Tax as recorded", "Taxable value (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total tax (₹)", "Included", "Left out",
              "Left out because"])  # fmt: skip
    for label, summary, what in (("Output tax (sales invoices)", pack.output_tax, "invoices"),
                                 ("Input tax (supplier bills)", pack.input_tax, "bills")):  # fmt: skip
        _gst_row(s, label, summary, f"{NOT_RECORDED}: {summary.excluded} {what} (see Things to check)")
    s.next()
    for note in ("Output tax comes only from invoices made in ForQen, which record their tax. Added or imported invoices do not "
                 "record tax, so they are left out and counted.",
                 "Input tax comes only from supplier bills with GST entered. Bills without GST entered are left out and counted.",
                 "This sheet does not work out what GST is due or set input tax against output tax: your CA does that from your "
                 "GST returns and the full records."):  # fmt: skip
        s.text(1, note)
        s.next()


def _gst_row(s: _Sheet, label: str, t: TaxSummary, reason: str) -> None:
    s.text(1, label, bold=True)
    for col, value in enumerate((t.taxable_paise, t.cgst_paise, t.sgst_paise, t.igst_paise, t.total_tax_paise), start=2):
        s.money(col, value)
    s.count(7, t.included)
    s.count(8, t.excluded)
    s.text(9, reason if t.excluded else "")
    s.next()


def _transactions(s: _Sheet, pack: CAPack) -> None:
    s.header(["Date", "Type", "Description", "Category", "Amount (₹)", "In or out", "Counterparty", "Linked invoice", "Linked bills",
              "Effect on profit"])  # fmt: skip
    if not pack.transactions:
        s.text(1, "No transactions in the period.")
        s.next()
    for t in pack.transactions:
        s.day(1, t.day)
        for col, value in ((2, t.type_label), (3, t.description), (4, t.category), (6, t.direction), (7, t.counterparty),
                           (8, t.invoice), (9, t.bills), (10, t.profit_effect)):  # fmt: skip
            s.text(col, value)
        s.money(5, t.amount_paise)
        s.next()
    if pack.everyday_by_day:  # beside the list (columns L to N): everyday sales not invoiced, summed by day
        s.row = 3
        s.text(12, "Everyday sales not invoiced, by day (counter, dine-in, cash, UPI, card, delivery platform takings)", bold=True)
        s.row = 4
        for col, label in ((12, "Date"), (13, "Transactions"), (14, "Total (₹)")):
            cell = s.ws.cell(4, col, label)
            cell.font, cell.fill = BOLD_FONT, HEADER_FILL
        for s.row, (day, count, total) in enumerate(pack.everyday_by_day, start=5):
            s.day(12, day)
            s.count(13, count)
            s.money(14, total)
        s.row += 1
        s.text(12, "Total", bold=True)
        s.count(13, sum(c for _, c, _ in pack.everyday_by_day))
        s.money(14, sum(t for _, _, t in pack.everyday_by_day), bold=True)
        for col, width in ((11, 3), (12, 14), (13, 13), (14, 16)):
            s.ws.column_dimensions[get_column_letter(col)].width = width


def _ageing(s: _Sheet, pack: CAPack, rows: tuple[AgeingRow, ...], party: str, number: str) -> None:
    s.text(1, f"At the end of {pack.as_of:%d %b %Y}. Days overdue are counted to that day.")
    s.next(2)
    s.header([party, number, "Date", "Due", "Total (₹)", "Outstanding (₹)", "Days overdue", "Age"])
    if not rows:
        s.text(1, "Nothing outstanding at period end.")
        s.next()
    for r in rows:
        s.text(1, r.party)
        s.text(2, r.number)
        s.day(3, r.day)
        s.day(4, r.due)
        s.money(5, r.total_paise)
        s.money(6, r.outstanding_paise)
        s.count(7, r.days_overdue)
        s.text(8, r.bucket)
        s.next()
    s.next()
    s.text(1, "Age", bold=True)
    s.text(2, "Outstanding (₹)", bold=True)
    s.next()
    for bucket in AGE_BUCKETS:
        s.text(1, bucket)
        s.money(2, sum(r.outstanding_paise for r in rows if r.bucket == bucket))
        s.next()
    s.text(1, "Total", bold=True)
    s.money(2, sum(r.outstanding_paise for r in rows), bold=True)
    s.next()


def _stock(s: _Sheet, pack: CAPack) -> None:
    if pack.stock is None:
        s.text(1, "This business does not track stock in ForQen.")
        return
    s.text(1, f"Stock at the end of {pack.as_of:%d %b %Y}. Costing method: weighted average purchase cost. {pack.stock.costing_method}")
    s.next(2)
    s.header(["Product", "Unit", "Quantity", "Average cost per unit (₹)", "Value at cost (₹)"])
    for line in pack.stock.lines:
        s.text(1, line.product)
        s.text(2, line.unit)
        if line.quantity is not None:
            s.ws.cell(s.row, 3, line.quantity).number_format = QUANTITY_FORMAT
        if line.unit_cost_paise is not None:
            cell = s.ws.cell(s.row, 4, round_half_up(line.unit_cost_paise / 100, 2))  # average cost: exact to the paisa, half up
            cell.number_format = inr_format(cell.value)
        if line.value_paise is None and line.quantity:
            s.text(5, "cost unknown")
        else:
            s.money(5, line.value_paise or 0)
        s.next()
    s.text(1, "Total", bold=True)
    s.money(5, pack.stock.total_value_paise, bold=True)
    s.next()
    if pack.stock.cost_unknown_products:
        s.text(1, f"{pack.stock.cost_unknown_products} product(s) with stock but no purchase cost are left out of the total.")


def _checks(s: _Sheet, pack: CAPack) -> None:
    s.header(["Date", "Reference", "Detail", "Amount (₹)"])
    for section in CHECK_SECTIONS:
        items = pack.checks.get(section, ())
        s.text(1, f"{section} ({len(items)})", bold=True)
        s.next()
        if not items:
            s.text(2, "None")
            s.next()
        for item in items:
            s.day(1, item.day)
            s.text(2, item.reference)
            s.text(3, item.detail)
            s.money(4, item.amount_paise)
            s.next()
        s.next()


def _activity(s: _Sheet, pack: CAPack) -> None:
    """Changes to the records since the period began: what moved a figure, and what came after the period ended."""
    s.header(["Date", "By", "Change", "Details", "After the period ended"])
    if not pack.activity:
        s.text(1, "No changes recorded since the period began.")
        s.next()
    for row in pack.activity:
        s.text(1, row.when)
        s.text(2, row.who)
        s.text(3, row.change)
        s.text(4, row.details)
        s.text(5, "Yes" if row.after_period else "No")
        s.next()


def _salary_register(s: _Sheet, pack: CAPack) -> None:
    s.text(1, "Finalised payroll of the months in this period. ForQen does not calculate PF, ESI, professional tax or TDS.")
    s.next(2)
    s.text(1, "An advance is paid early: gross pay + additions − deductions = advance recovered + net paid, so advances given and net paid together are what Finance shows.")
    s.next(2)
    s.header(["Month", "Staff name", "Paid days", "Gross (₹)", "Additions (₹)", "Deductions (₹)", "Advances recovered (₹)", "Net paid (₹)", "Paid date"])
    for x in pack.salary_register or ():
        s.text(1, x.month)
        s.text(2, x.staff_name)
        s.text(3, format(x.paid_days.normalize(), "f"))
        s.money(4, x.gross_paise)
        s.money(5, x.additions_paise)
        s.money(6, x.deductions_paise)
        s.money(7, x.advance_recovered_paise)
        s.money(8, x.net_paise)
        s.day(9, x.paid_on)
        s.next()
    if not pack.salary_register:
        s.text(1, "No payroll was finalised for the months in this period.")
        s.next()
    s.next()
    s.text(1, "Advances given in the period", bold=True)
    s.next()
    s.header(["Date", "Staff name", "", "Amount (₹)", "In Finance"], freeze=False)
    for a in pack.advances_given:
        s.day(1, a.given_on)
        s.text(2, a.staff_name)
        s.money(4, a.amount_paise)
        s.text(5, "yes" if a.in_finance else "no: its cash is not in Finance")
        s.next()
    if not pack.advances_given:
        s.text(1, "No advances were given in this period.")
        s.next()


def _reconciliation(s: _Sheet, pack: CAPack) -> None:
    s.header(["Figure", "Sheet", "In this pack", "App's Finance figure", "Difference"])
    for r in pack.reconciliation:
        s.text(1, r.figure)
        s.text(2, r.sheet)
        if r.is_count:
            s.count(3, r.pack_value)
            s.count(4, r.app_value)
            s.count(5, r.difference)
        else:
            s.money(3, r.pack_value)
            s.money(4, r.app_value)
            s.money(5, r.difference)
        s.next()
    s.next()
    s.text(1, "Every difference must be zero. The app's figure is worked out separately by ForQen's Finance calculations.")
    if pack.salary_register is not None:
        s.next()
        s.text(1, "Net salaries and advances can differ from Finance salary expenses when a month has no finalised payroll, or a salary was paid in "
                  "another period or recorded in another category. The difference is shown for your CA to check.")  # fmt: skip


@in_english
def workbook_bytes(pack: CAPack) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    writers = {
        "Summary": (lambda s: _summary(s, pack), (34, 26, 70)),
        "Sales register": (lambda s: _register(s, pack.sales, number="Invoice number", party="Customer", gstin="Customer GSTIN",
                                               note="Notes", empty="No invoices dated in the period."),
                           (20, 13, 28, 18, 16, 13, 13, 13, 16, 16, 18, 36)),
        "Purchase register": (lambda s: _register(s, pack.purchases, number="Bill number", party="Supplier", gstin="Supplier GSTIN",
                                                  note="Category", empty="No supplier bills dated in the period.", round_off=True),
                              (20, 13, 28, 18, 16, 13, 13, 13, 16, 16, 18, 18, 14)),
        "GST summary": (lambda s: _gst(s, pack), (32, 18, 15, 15, 15, 16, 10, 10, 50)),
        "Transactions": (lambda s: _transactions(s, pack), (13, 20, 44, 20, 16, 10, 26, 20, 20, 22)),
        "Receivables ageing": (lambda s: _ageing(s, pack, pack.receivables, "Customer", "Invoice"), (30, 20, 13, 13, 16, 16, 12, 22)),
        "Payables ageing": (lambda s: _ageing(s, pack, pack.payables, "Supplier", "Bill"), (30, 20, 13, 13, 16, 16, 12, 22)),
        "Stock summary": (lambda s: _stock(s, pack), (34, 12, 14, 22, 18)),
        "Things to check": (lambda s: _checks(s, pack), (13, 30, 105, 16)),
        "Reconciliation": (lambda s: _reconciliation(s, pack), (34, 20, 18, 22, 14)),
        "Activity": (lambda s: _activity(s, pack), (13, 22, 32, 90, 18)),
    }  # fmt: skip
    names = list(SHEETS)
    if pack.salary_register is not None:  # only for members who may see pay, and only with payroll in use
        names.insert(names.index("Things to check"), SALARY_SHEET)
        writers[SALARY_SHEET] = (lambda s: _salary_register(s, pack), (11, 28, 10, 15, 15, 15, 18, 15, 13))
    for name in names:
        write, widths = writers[name]
        write(_Sheet(wb.create_sheet(name), pack, name, widths))
    wb.properties.title = f"CA pack {pack.period.label}"
    wb.properties.creator = "ForQen"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@in_english
def cover_pdf(pack: CAPack) -> bytes:
    """One page: the business and period, headline figures, the sheets in the workbook and the Things to check counts."""
    _fonts()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=14 * mm,
                            title=f"CA pack {pack.period.label}", author=pack.business.invoice_name)  # fmt: skip
    width = A4[0] - 36 * mm

    def money(paise: int | None) -> str:
        return "Not available" if paise is None else format_inr(paise, decimals=2)

    def table(rows: list[list[str]], widths: list[float]) -> Table:
        t = Table([[_p(label, size=8.5, color=MUTED), _p(value, size=8.5, bold=True, align=TA_RIGHT)] for label, value in rows],
                  colWidths=widths)  # fmt: skip
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]))  # fmt: skip
        return t

    b = pack.business
    story: list = [_p("CA pack", size=20, bold=True, color=ACCENT), Spacer(1, 2 * mm),
                   _p(f"{b.invoice_name}" + (f" · GSTIN {b.gstin}" if b.gstin else ""), size=11, bold=True),
                   _p(f"{pack.period.label} · {pack.period.start:%d %b %Y} to {pack.period.end:%d %b %Y}"
                      + (f" · figures to {pack.as_of:%d %b %Y}" if pack.is_partial else "") + f" · prepared {pack.prepared_on:%d %b %Y}",
                      size=9, color=MUTED),
                   Spacer(1, 3 * mm), Paragraph(DISCLAIMER, _bold_note()), Spacer(1, 5 * mm),
                   _p("Headline figures", size=11, bold=True), Spacer(1, 1.5 * mm)]  # fmt: skip
    figures = [["Revenue received", money(pack.revenue_paise)], ["Expenses", money(pack.expenses_paise)],
               ["Net profit", money(pack.net_profit_paise)], ["Opening bank balance", money(pack.opening_balance.paise)],
               ["Closing bank balance", money(pack.closing_balance.paise)], ["Receivables at period end", money(pack.receivables_paise)],
               ["Payables at period end", money(pack.payables_paise)],
               ["Stock value at cost", money(pack.stock.total_value_paise) if pack.stock else "Stock not tracked"],
               ["Invoices in the period", f"{len(pack.sales)} · {money(sum(r.total_paise for r in pack.sales))}"],
               ["Supplier bills in the period", f"{len(pack.purchases)} · {money(sum(r.total_paise for r in pack.purchases))}"],
               ["Output tax recorded", f"{money(pack.output_tax.total_tax_paise)} ({pack.output_tax.excluded} invoices left out: {NOT_RECORDED})"],
               ["Input tax recorded", f"{money(pack.input_tax.total_tax_paise)} ({pack.input_tax.excluded} bills left out: {NOT_RECORDED})"]]  # fmt: skip
    story.append(table(figures, [width * 0.42, width * 0.58]))
    story += [Spacer(1, 5 * mm), _p("Things to check", size=11, bold=True), Spacer(1, 1.5 * mm),
              table([[section, str(len(pack.checks.get(section, ())))] for section in CHECK_SECTIONS], [width * 0.75, width * 0.25]),
              Spacer(1, 5 * mm), _p("Sheets in the workbook", size=11, bold=True), Spacer(1, 1.5 * mm),
              _p(" · ".join(SHEETS), size=9),
              Spacer(1, 3 * mm),
              _p("Reconciliation: every headline total in the workbook is checked against the app's own Finance figure; "
                 + ("all differences are zero." if all(r.difference == 0 for r in pack.reconciliation)
                    else "SOME DIFFERENCES ARE NOT ZERO: see the Reconciliation sheet."), size=8.5, color=MUTED)]  # fmt: skip
    doc.build(story, onFirstPage=brand_footer, onLaterPages=brand_footer)
    return buffer.getvalue()


def _bold_note() -> ParagraphStyle:
    return ParagraphStyle("note", fontName=BOLD, fontSize=9, leading=12)


@in_english
def pack_zip(pack: CAPack) -> tuple[str, bytes]:
    """(file name, ZIP bytes) holding the workbook and the PDF cover."""
    name = f"CA-pack-{_slug(pack.business.invoice_name)}-{pack.period.file_label}"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{name}.xlsx", workbook_bytes(pack))
        z.writestr(f"{name}.pdf", cover_pdf(pack))
    return f"{name}.zip", out.getvalue()


def _slug(text: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in text).split())[:40] or "business"


__all__ = ["DATE_FORMAT", "INR_FORMAT", "INR_NEGATIVE_FORMAT", "SHEETS", "cover_pdf", "pack_zip", "rupees", "workbook_bytes"]
