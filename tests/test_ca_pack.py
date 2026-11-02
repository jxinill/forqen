"""CA pack: every sheet's totals equal the app's own Finance figures (both samples; a month, a quarter, a financial year
and a period with no data), the Reconciliation sheet's differences are all zero, "tax not recorded" instead of zero, no
GST payable figure anywhere, formula injection neutralised, money in the Indian number format and real date cells,
the disclaimer on every sheet and the cover, permissions, tenant isolation, the audit entry, periods, and the
assistant's link."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from forqen.errors import PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType, InvoiceProfile
from forqen.models.identity import Permission, Role, role_has_permission
from forqen.modules.finance.billing import DocDraft, DocKind, LineDraft
from forqen.modules.finance.bills import BillCategory, BillDraft
from forqen.modules.finance.ca_pack import (
    CHECK_SECTIONS,
    DISCLAIMER,
    NOT_RECORDED,
    PackPeriod,
    PeriodKind,
    period_containing,
    period_from,
    period_matching,
    recent_periods,
)
from forqen.modules.finance.ca_pack_files import DATE_FORMAT, INR_FORMAT, INR_NEGATIVE_FORMAT, SHEETS, cover_pdf, workbook_bytes
from forqen.modules.finance.calculations import TransactionFilter
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows

TODAY = date(2026, 10, 31)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"
GSTIN = "27AAPFU0939F1ZV"  # the sample GSTIN published in GST documentation
PERIODS = {
    "month": period_containing(PeriodKind.MONTH, date(2026, 9, 1)),
    "quarter": period_containing(PeriodKind.QUARTER, date(2026, 7, 1)),
    "financial year": period_containing(PeriodKind.YEAR, date(2026, 4, 1)),  # still in progress: figures to today
    "no data": period_containing(PeriodKind.MONTH, date(2023, 5, 1)),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("capack") / "capack.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        services.inventory._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def ctx_for(app, business=TRADERS, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def own_business(app, email: str, *, gstin: str = "", rows: list[dict] | None = None):
    signed = app.accounts.sign_up(email, "Owner", "harbour-lantern-73",
                                  business=BusinessProfileInput(f"Pack Test {email.split('@')[0]}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    bid = app.access.accessible_businesses(signed.principal)[0][0].id
    ctx = app.access.open_business(signed.principal, bid)
    app.businesses.set_invoice_profile(ctx, InvoiceProfile("Pack Test Pvt Ltd", "Shop 1, Sample Road\nPune", "Maharashtra", gstin,
                                                           invoice_prefix="PT", quotation_prefix="PTQ"))  # fmt: skip
    if rows:
        report = validate_rows(rows, ParseOptions(today=TODAY), app.finance.existing_records(ctx))
        app.finance.import_transactions(ctx, build_plan(report, [r["row"] for r in rows], source_name="bank.csv"))
    return app.access.open_business(signed.principal, bid)


def workbook(pack):
    return load_workbook(io.BytesIO(workbook_bytes(pack)))


def rupees_to_paise(value) -> int:
    return int(Decimal(str(value)) * 100)


def total_row(ws, column: int) -> int:
    """The value in `column` on the register's Total row."""
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Total")
    return rupees_to_paise(ws.cell(row, column).value)


def labelled(ws, label: str, column: int = 2):
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == label)
    return ws.cell(row, column).value


def money_column_sum(ws, column: int, first_row: int = 5, until_blank_in: int = 1) -> int:
    total = 0
    for r in range(first_row, ws.max_row + 1):
        if ws.cell(r, until_blank_in).value in (None, "") or ws.cell(r, 1).value == "Total":
            break
        value = ws.cell(r, column).value
        if isinstance(value, int | float | Decimal):
            total += rupees_to_paise(value)
    return total


# ---------------------------------------------------------------------------------------------------- the figures


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("which", list(PERIODS))
def test_every_sheet_matches_the_apps_figures(app, business, which):
    ctx = ctx_for(app, business)
    period = PERIODS[which]
    pack = app.ca_pack.build(ctx, period)
    wb = workbook(pack)
    as_of = min(period.end, TODAY)
    totals = app.finance.overview(ctx, TransactionFilter(period.start, period.end)).totals

    summary = wb["Summary"]
    assert rupees_to_paise(labelled(summary, "Revenue received")) == totals.revenue_paise
    assert rupees_to_paise(labelled(summary, "Expenses")) == totals.expenses_paise
    assert rupees_to_paise(labelled(summary, "Net profit")) == totals.net_profit_paise
    category_rows = [r for r in range(1, summary.max_row + 1) if str(summary.cell(r, 1).value or "").startswith("  ")
                     and isinstance(summary.cell(r, 2).value, Decimal | int | float)
                     and r < next(x for x in range(1, summary.max_row + 1) if summary.cell(x, 1).value == "Not counted in profit")]  # fmt: skip
    assert sum(rupees_to_paise(summary.cell(r, 2).value) for r in category_rows) == totals.expenses_paise

    in_period = [v for v in app.finance.invoices(ctx) if period.start <= v.invoice.issue_date <= as_of]
    bills = [v.bill for v in app.finance.bills(ctx) if period.start <= v.bill.bill_date <= as_of]
    if in_period:
        assert total_row(wb["Sales register"], 9) == sum(v.invoice.amount_paise for v in in_period)
    if bills:
        assert total_row(wb["Purchase register"], 9) == sum(b.amount_paise for b in bills)
        taxed = [b for b in bills if b.tax_recorded]
        assert total_row(wb["Purchase register"], 5) == sum(b.taxable_paise for b in taxed)
    assert len(pack.sales) == len(in_period) and len(pack.purchases) == len(bills)

    txns = wb["Transactions"]
    rows = [r for r in range(5, txns.max_row + 1) if isinstance(txns.cell(r, 1).value, datetime)]
    assert len(rows) == totals.transaction_count
    assert sum(rupees_to_paise(txns.cell(r, 5).value) for r in rows) == sum(
        t.amount_paise for t in app.finance.transactions(ctx) if period.start <= t.date <= period.end)

    assert rupees_to_paise(labelled(wb["Receivables ageing"], "Total")) == app.finance.receivables_at(ctx, as_of).outstanding_paise
    assert rupees_to_paise(labelled(wb["Payables ageing"], "Total")) == app.finance.payables_at(ctx, as_of).owed_paise
    assert rupees_to_paise(labelled(summary, "Receivables at period end")) == app.finance.receivables_at(ctx, as_of).outstanding_paise

    gst = wb["GST summary"]
    taxed_bills = [b for b in bills if b.tax_recorded]
    assert rupees_to_paise(labelled(gst, "Input tax (supplier bills)", 6)) == sum(b.cgst_paise + b.sgst_paise + b.igst_paise for b in taxed_bills)
    assert labelled(gst, "Input tax (supplier bills)", 8) == len(bills) - len(taxed_bills)
    assert labelled(gst, "Output tax (sales invoices)", 8) == len(in_period)  # sample invoices are imported: no tax recorded

    stock = app.inventory.overview(ctx, as_of)
    if stock.stocks:
        assert rupees_to_paise(labelled(wb["Stock summary"], "Total", 5)) == stock.summary.stock_value_paise
    else:
        assert "does not track stock" in wb["Stock summary"]["A4"].value

    recon = wb["Reconciliation"]
    differences = [recon.cell(r, 5).value for r in range(5, recon.max_row + 1) if recon.cell(r, 2).value]
    assert len(differences) == len(pack.reconciliation) >= 10 and all(d == 0 for d in differences)
    assert all(r.difference == 0 for r in pack.reconciliation)


def test_a_period_with_no_data_is_a_complete_empty_pack(app):
    pack = app.ca_pack.build(ctx_for(app), PERIODS["no data"])
    assert (pack.revenue_paise, pack.expenses_paise, pack.sales, pack.purchases, pack.transactions) == (0, 0, (), (), ())
    wb = workbook(pack)
    assert wb.sheetnames == list(SHEETS)
    assert wb["Sales register"]["A5"].value == "No invoices dated in the period."
    assert wb["Transactions"]["A5"].value == "No transactions in the period."
    assert pack.checks["Gaps in bank statement coverage"][0].reference == "01 May 2023 to 31 May 2023"


# ---------------------------------------------------------------------------------------------------- tax


def test_tax_not_recorded_is_never_shown_as_zero(app):
    ctx = own_business(app, "tax.pack@example.com", gstin=GSTIN)
    made = app.billing.save_draft(ctx, DocDraft(DocKind.INVOICE, "Kiran Stores", date(2026, 10, 5), date(2026, 10, 20),
                                                (LineDraft("LED panel", Decimal(10), 450_00, 0, Decimal(18), "9405", "pcs"),)))  # fmt: skip
    app.billing.issue_invoice(ctx, made)
    from forqen.modules.finance.models import InvoiceDraft

    app.finance.create_invoice(ctx, InvoiceDraft("OLD-7", "Sharma Traders", date(2026, 10, 6), date(2026, 10, 30), 1_000_00))
    app.finance.add_bill(ctx, BillDraft("Om Wholesale", "OW-1", date(2026, 10, 2), date(2026, 10, 31), 11_800_00,
                                        BillCategory.STOCK_PURCHASES, supplier_gstin=GSTIN, taxable_paise=10_000_00,
                                        cgst_paise=900_00, sgst_paise=900_00))  # fmt: skip
    app.finance.add_bill(ctx, BillDraft("Shree Properties", "RENT", date(2026, 10, 1), date(2026, 10, 5), 25_000_00, BillCategory.RENT))
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, TODAY))
    wb = workbook(pack)

    sales = wb["Sales register"]
    by_number = {sales.cell(r, 1).value: r for r in range(5, sales.max_row + 1)}
    made_row, old_row = by_number["PT/2026-27/0001"], by_number["OLD-7"]
    assert [sales.cell(made_row, c).value for c in range(5, 10)] == [Decimal("4500.00"), Decimal("405.00"), Decimal("405.00"),
                                                                       Decimal("0.00"), Decimal("5310.00")]  # fmt: skip
    assert [sales.cell(old_row, c).value for c in range(5, 9)] == [NOT_RECORDED] * 4 and sales.cell(old_row, 9).value == Decimal("1000.00")
    purchases = wb["Purchase register"]
    rows = {purchases.cell(r, 1).value: r for r in range(5, purchases.max_row + 1)}
    assert purchases.cell(rows["OW-1"], 4).value == GSTIN and purchases.cell(rows["OW-1"], 6).value == Decimal("900.00")
    assert [purchases.cell(rows["RENT"], c).value for c in range(5, 9)] == [NOT_RECORDED] * 4

    assert (pack.output_tax.total_tax_paise, pack.output_tax.included, pack.output_tax.excluded) == (810_00, 1, 1)
    assert (pack.input_tax.total_tax_paise, pack.input_tax.included, pack.input_tax.excluded) == (1_800_00, 1, 1)
    assert [i.reference for i in pack.checks["Invoices without tax data"]] == ["OLD-7"]
    assert [i.reference for i in pack.checks["Bills without tax data"]] == ["RENT"]
    assert all(r.difference == 0 for r in pack.reconciliation)


def test_no_gst_payable_figure_anywhere(app):
    pack = app.ca_pack.build(ctx_for(app), PERIODS["quarter"])
    wb = workbook(pack)
    payable = re.compile(r"net (?:gst|tax)|gst (?:payable|due)|(?:payable|due|owed) (?:as )?gst|tax payable|input tax credit", re.I)
    texts = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert not [t for t in texts if payable.search(t)]
    assert not payable.search(_pdf_text(cover_pdf(pack)))
    assert [ws.cell(4, 1).value for ws in [wb["GST summary"]]] == ["Tax as recorded"]


# ---------------------------------------------------------------------------------------------------- formatting


def test_money_dates_headers_widths_and_the_disclaimer(app):
    pack = app.ca_pack.build(ctx_for(app), PERIODS["month"])
    wb = workbook(pack)
    for ws in wb:
        assert ws["A1"].value == DISCLAIMER and pack.period.label in ws["A2"].value
        assert all(ws.column_dimensions[col].width for col in ("A", "B"))
    for name in ("Sales register", "Purchase register", "Transactions", "Reconciliation", "Things to check"):
        assert wb[name].freeze_panes == "A5" and wb[name]["A4"].font.bold
    sales = wb["Sales register"]
    assert isinstance(sales["B5"].value, datetime) and sales["B5"].number_format == DATE_FORMAT
    assert isinstance(sales["I5"].value, int | float | Decimal) and sales["I5"].number_format == INR_FORMAT
    summary = wb["Summary"]
    revenue = next(c for row in summary.iter_rows() for c in row if c.column == 2 and summary.cell(c.row, 1).value == "Revenue received")
    assert revenue.data_type == "n" and revenue.number_format == INR_FORMAT
    loss = next(c for row in summary.iter_rows() for c in row if c.column == 2 and summary.cell(c.row, 1).value == "Net profit")
    assert loss.value < 0 and loss.number_format == INR_NEGATIVE_FORMAT  # the trader made a loss in September
    # The Indian format groups lakhs and crores. Checked in Excel: 2,99,406.00, -2,99,406.00, 1,23,45,678.90, -999.50.
    assert INR_FORMAT == "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00"
    assert INR_NEGATIVE_FORMAT == "[<=-10000000]-##\\,##\\,##\\,##0.00;[<=-100000]-##\\,##\\,##0.00;##,##0.00"
    address = next(c.value for row in summary.iter_rows() for c in row if c.column == 2 and summary.cell(c.row, 1).value == "Address")
    assert address == "Unit 7, Sample Trade Centre, Example Industrial Road, Bhosari, Pune"
    text = _pdf_text(cover_pdf(pack))
    assert " ".join(DISCLAIMER.split()) in " ".join(text.split())
    for section in CHECK_SECTIONS:
        assert section in text
    assert len(PdfReader(io.BytesIO(cover_pdf(pack))).pages) == 1


def test_text_cells_cannot_run_as_formulas(app):
    rows = [{"row": 2, "date": "05/10/2026", "type": "Income", "amount": "900", "category": "+Sales", "description": "=HYPERLINK(\"x\")",
             "counterparty": "@evil"},
            {"row": 3, "date": "06/10/2026", "type": "Expense", "amount": "250", "category": "Rent", "description": "-2+3"}]  # fmt: skip
    ctx = own_business(app, "inject.pack@example.com", rows=rows)
    wb = workbook(app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, TODAY)))
    cells = [c for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    assert not [c for c in cells if c.data_type == "f"]  # nothing is a formula
    texts = {c.value for c in cells if isinstance(c.value, str)}
    assert {"'=HYPERLINK(\"x\")", "'+Sales", "'@evil", "'-2+3"} <= texts
    amounts = [c.value for c in cells if c.column == 5 and c.parent.title == "Transactions" and c.data_type == "n" and c.row > 4]
    assert sorted(amounts) == [250, 900]  # numbers stay numbers


# ---------------------------------------------------------------------------------------------------- access


def test_only_owners_and_accountants_may_download(app):
    assert role_has_permission(Role.OWNER, Permission.FINANCE_PACK) and role_has_permission(Role.ACCOUNTANT, Permission.FINANCE_PACK)
    assert not role_has_permission(Role.ADMIN, Permission.FINANCE_PACK) and not role_has_permission(Role.VIEWER, Permission.FINANCE_PACK)
    accountant = ctx_for(app, TRADERS, "usr_demo_ravi")
    assert app.ca_pack.build(accountant, PERIODS["month"]).sales
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    for action in (lambda: app.ca_pack.build(viewer, PERIODS["month"]), lambda: app.ca_pack.download(viewer, PERIODS["month"])):
        with pytest.raises(PermissionDeniedError):
            action()


def test_a_pack_holds_only_its_own_business(app):
    one = own_business(app, "iso.one@example.com", rows=[{"row": 2, "date": "05/10/2026", "type": "Income", "amount": "100",
                                                          "category": "Sales", "description": "MARKER-ONE"}])  # fmt: skip
    two = own_business(app, "iso.two@example.com", rows=[{"row": 2, "date": "05/10/2026", "type": "Income", "amount": "100",
                                                          "category": "Sales", "description": "MARKER-TWO"}])  # fmt: skip
    period = period_containing(PeriodKind.MONTH, TODAY)
    for ctx, mine, other in ((one, "MARKER-ONE", "MARKER-TWO"), (two, "MARKER-TWO", "MARKER-ONE")):
        texts = {str(c.value) for ws in workbook(app.ca_pack.build(ctx, period)) for row in ws.iter_rows() for c in row}
        assert mine in texts and other not in texts
        assert not any("Demo Traders" in t for t in texts)


def test_each_download_is_in_the_activity_log(app):
    ctx = own_business(app, "audit.pack@example.com")
    period = period_containing(PeriodKind.MONTH, TODAY)
    app.ca_pack.build(ctx, period)
    assert not [e for e in ctx.audit_log().recent(20) if e.action == "finance.ca_pack_downloaded"]  # looking is not downloading
    name, data = app.ca_pack.download(ctx, period)
    assert name == "CA-pack-Pack-Test-Pvt-Ltd-2026-10.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sorted(z.namelist()) == ["CA-pack-Pack-Test-Pvt-Ltd-2026-10.pdf", "CA-pack-Pack-Test-Pvt-Ltd-2026-10.xlsx"]
    [entry] = [e for e in ctx.audit_log().recent(20) if e.action == "finance.ca_pack_downloaded"]
    assert "October 2026" in entry.details and entry.user_id == ctx.principal.user.id


# ---------------------------------------------------------------------------------------------------- periods


def test_periods():
    assert recent_periods(PeriodKind.MONTH, TODAY)[:2] == [PackPeriod(PeriodKind.MONTH, date(2026, 10, 1), date(2026, 10, 31)),
                                                           PackPeriod(PeriodKind.MONTH, date(2026, 9, 1), date(2026, 9, 30))]  # fmt: skip
    q = period_containing(PeriodKind.QUARTER, TODAY)
    assert (q.start, q.end, q.label) == (date(2026, 10, 1), date(2026, 12, 31), "Q3 2026-27 (Oct–Dec 2026)")
    fy = period_containing(PeriodKind.YEAR, date(2027, 2, 1))
    assert (fy.start, fy.end, fy.file_label) == (date(2026, 4, 1), date(2027, 3, 31), "FY2026-27")
    january = period_containing(PeriodKind.QUARTER, TODAY, fy_start_month=1)
    assert (january.start, january.quarter, january.financial_year) == (date(2026, 10, 1), 4, "2026")
    assert len(recent_periods(PeriodKind.QUARTER, TODAY)) == 12
    assert period_from("month", "2026-09-01") == PERIODS["month"]
    assert period_from("month", "2026-09-02") is None and period_from("week", "2026-09-01") is None and period_from("month", "x") is None
    assert period_matching(date(2026, 7, 1), date(2026, 9, 30)) == PERIODS["quarter"]
    assert period_matching(date(2026, 7, 1), date(2026, 9, 29)) is None


# ---------------------------------------------------------------------------------------------------- assistant


def test_the_assistant_links_to_the_page_without_building_anything(app):
    ctx = ctx_for(app)
    answer = app.assistant.answer(ctx, "Prepare my CA pack for last month")
    assert answer.intent == "finance.ca_pack" and answer.text.startswith("In September 2026, your records can go into a CA pack")
    [result] = answer.results
    assert result.link == ("finance-ca-pack", "Open the CA pack for September 2026", (("kind", "month"), ("start", "2026-09-01")))
    assert "link" not in result.payload()
    assert not re.search(r"₹|\d", answer.text.replace("September 2026", ""))  # no figures: the pack is built on the page
    assert not [e for e in ctx.audit_log().recent(20) if e.action == "finance.ca_pack_downloaded"]
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    refused = app.assistant.answer(viewer, "Prepare my CA pack for last month")
    assert "only the Owner and Accountants can download" in refused.text and not refused.results[0].link


def _pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def test_the_purchase_register_shows_round_off_and_the_sales_register_does_not(app):
    ctx = own_business(app, "round.pack@example.com", gstin=GSTIN)
    app.finance.add_bill(ctx, BillDraft("Om Wholesale", "RO-1", date(2026, 10, 2), date(2026, 10, 31), 11_800_00, BillCategory.STOCK_PURCHASES,
                                        supplier_gstin=GSTIN, taxable_paise=10_000_34, cgst_paise=900_00, sgst_paise=900_00, round_off_paise=-34))  # fmt: skip
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, TODAY))
    wb = workbook(pack)
    purchases = wb["Purchase register"]
    heads = [c.value for c in purchases[4]]
    rows = {purchases.cell(r, 1).value: r for r in range(5, purchases.max_row + 1)}
    assert purchases.cell(rows["RO-1"], heads.index("Round off (₹)") + 1).value == pytest.approx(-0.34)
    assert purchases.cell(rows["RO-1"], 5).value == pytest.approx(10000.34) and purchases.cell(rows["RO-1"], 9).value == pytest.approx(11800)
    assert "Round off (₹)" not in [c.value for c in wb["Sales register"][4]]
