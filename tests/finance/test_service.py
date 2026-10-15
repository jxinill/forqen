"""Finance service against a real SQLite database: persistence, permissions, isolation, invoices."""

from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, ValidationError
from forqen.modules.finance.calculations import TransactionFilter
from forqen.demo.profiles import generate, profile_for
from forqen.modules.finance.importer import ParseOptions, RowStatus, build_plan, validate_rows
from forqen.modules.finance.models import InvoiceDraft, InvoiceStatus, PaymentDraft

from .conftest import TODAY


def rows(*specs):
    """specs: (row, date, type, amount, extra dict)"""
    out = []
    for n, d, t, amount, *extra in specs:
        r = {"row": n, "date": d, "description": f"Row {n}", "category": "General", "type": t, "amount": amount,
             "counterparty": "Alpha", "status": "Paid", "invoice_number": ""}  # fmt: skip
        if extra:
            r.update(extra[0])
        out.append(r)
    return out


def do_import(finance, ctx, staged, name="file.csv"):
    report = validate_rows(staged, ParseOptions(today=TODAY), finance.existing_records(ctx))
    plan = build_plan(report, [c.row for c in report.checks if c.include_by_default], source_name=name)
    return finance.import_transactions(ctx, plan), report


THREE_MONTHS = rows(
    (2, "10/07/2026", "Income", "1,00,000"),
    (3, "12/07/2026", "Expense", "40,000", {"category": "Rent"}),
    (4, "10/08/2026", "Income", "90,000"),
    (5, "15/08/2026", "Expense", "50,000", {"category": "Rent"}),
    (6, "16/08/2026", "Owner investment", "2,00,000"),
    (7, "10/09/2026", "Income", "1,20,000"),
    (8, "15/09/2026", "Expense", "70,000", {"category": "Salaries"}),
    (9, "20/09/2026", "Refund to customer", "5,000"),
)


def test_imported_records_drive_the_overview(finance, owner_ctx):
    result, _ = do_import(finance, owner_ctx, THREE_MONTHS)
    assert result.imported == 8

    overview = finance.overview(owner_ctx)
    assert overview.totals.revenue_paise == (100_000 + 90_000 + 120_000 - 5_000) * 100
    assert overview.totals.expenses_paise == 160_000 * 100
    assert overview.totals.net_profit_paise == 145_000 * 100
    assert [m.label for m in overview.monthly] == ["Jul 2026", "Aug 2026", "Sep 2026"]
    assert [(c.category, c.amount_paise) for c in overview.categories] == [("Rent", 90_000_00), ("Salaries", 70_000_00)]
    assert overview.date_bounds == (date(2026, 7, 10), date(2026, 9, 20))
    assert {i.rule for i in overview.insights} >= {"expenses_mom", "revenue_mom"}


def test_filters_change_the_overview(finance, owner_ctx):
    do_import(finance, owner_ctx, THREE_MONTHS)
    august = finance.overview(owner_ctx, TransactionFilter(date(2026, 8, 1), date(2026, 8, 31)))
    assert august.totals.revenue_paise == 90_000_00
    assert august.totals.expenses_paise == 50_000_00
    rent_only = finance.overview(owner_ctx, TransactionFilter(categories=frozenset({"Rent"})))
    assert rent_only.totals.expenses_paise == 90_000_00 and rent_only.totals.revenue_paise == 0


def test_reimporting_the_same_file_never_double_counts(finance, owner_ctx):
    do_import(finance, owner_ctx, THREE_MONTHS)
    before = finance.overview(owner_ctx).totals

    report = validate_rows(THREE_MONTHS, ParseOptions(today=TODAY), finance.existing_records(owner_ctx))
    assert report.count(RowStatus.ALREADY_IMPORTED) == 8
    with pytest.raises(ValidationError, match="No valid rows"):
        build_plan(report, [c.row for c in report.checks], source_name="again.csv")

    # Even a stale plan built before the first import cannot insert duplicates.
    stale = build_plan(validate_rows(THREE_MONTHS, ParseOptions(today=TODAY)), range(2, 10), source_name="stale.csv")
    result = finance.import_transactions(owner_ctx, stale)
    assert (result.imported, result.skipped_already_imported) == (0, 8)
    assert finance.overview(owner_ctx).totals == before


def test_deliberately_kept_in_file_duplicate_is_imported_once_each(finance, owner_ctx):
    staged = rows((2, "10/09/2026", "Expense", "250"), (3, "10/09/2026", "Expense", "250"))
    staged[1]["description"] = staged[0]["description"]
    report = validate_rows(staged, ParseOptions(today=TODAY), finance.existing_records(owner_ctx))
    assert report.checks[1].status is RowStatus.POSSIBLE_DUPLICATE
    finance.import_transactions(owner_ctx, build_plan(report, [2, 3], source_name="tea.csv"))
    assert finance.overview(owner_ctx).totals.expenses_paise == 500_00
    # Re-importing the same two rows adds nothing.
    again = validate_rows(staged, ParseOptions(today=TODAY), finance.existing_records(owner_ctx))
    assert again.count(RowStatus.ALREADY_IMPORTED) == 2


def test_deleting_an_import_removes_its_transactions(finance, owner_ctx):
    result, _ = do_import(finance, owner_ctx, THREE_MONTHS)
    assert finance.delete_import(owner_ctx, result.batch_id) == 8
    assert finance.transactions(owner_ctx) == []


def test_finance_data_is_isolated_between_businesses(finance, owner_ctx, auth, access):
    do_import(finance, owner_ctx, THREE_MONTHS)
    kitchen = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    assert finance.transactions(kitchen) == []
    assert finance.overview(kitchen).totals.transaction_count == 0
    # Same file into another business is not a "duplicate" there.
    result, _ = do_import(finance, kitchen, THREE_MONTHS)
    assert result.imported == 8


def test_permissions(finance, owner_ctx, accountant_ctx, viewer_ctx):
    do_import(finance, accountant_ctx, THREE_MONTHS)  # accountants can import
    assert finance.overview(viewer_ctx).totals.transaction_count == 0  # viewers can read their own business
    with pytest.raises(PermissionDeniedError):
        finance.existing_records(viewer_ctx)
    with pytest.raises(PermissionDeniedError):
        finance.create_invoice(viewer_ctx, InvoiceDraft("INV-1", "A", TODAY, TODAY, 100))


# ------------------------------------------------------------------ invoices


def new_invoice(finance, ctx, number="INV-001", amount=10_000_00, due=date(2026, 10, 31), paid=0):
    return finance.create_invoice(ctx, InvoiceDraft(number, "Alpha Retail", date(2026, 9, 1), due, amount), amount_paid_paise=paid)


def test_invoice_lifecycle_partial_then_full_payment(finance, owner_ctx):
    invoice_id = new_invoice(finance, owner_ctx)
    finance.record_payment(owner_ctx, invoice_id, PaymentDraft(4_000_00, date(2026, 9, 20)))
    view = finance.invoices(owner_ctx)[0]
    assert (view.status, view.outstanding_paise, view.is_partially_paid) == (InvoiceStatus.PARTIALLY_PAID, 6_000_00, True)

    finance.record_payment(owner_ctx, invoice_id, PaymentDraft(6_000_00, date(2026, 10, 1)))
    view = finance.invoices(owner_ctx)[0]
    assert (view.status, view.outstanding_paise) == (InvoiceStatus.PAID, 0)
    assert len(finance.payments(owner_ctx, invoice_id)) == 2


def test_overpayment_and_bad_invoices_are_rejected(finance, owner_ctx):
    invoice_id = new_invoice(finance, owner_ctx)
    with pytest.raises(ValidationError, match="more than"):
        finance.record_payment(owner_ctx, invoice_id, PaymentDraft(10_000_01, date(2026, 9, 20)))
    with pytest.raises(ValidationError, match="future"):
        finance.record_payment(owner_ctx, invoice_id, PaymentDraft(100, date(2026, 12, 1)))
    with pytest.raises(ValidationError, match="already exists"):
        new_invoice(finance, owner_ctx, number="inv 001")
    with pytest.raises(ValidationError, match="Due date"):
        new_invoice(finance, owner_ctx, number="INV-2", due=date(2026, 8, 1))
    with pytest.raises(ValidationError, match="between zero"):
        new_invoice(finance, owner_ctx, number="INV-3", paid=20_000_00)
    with pytest.raises(ValidationError, match="already paid"):
        finance.record_payment(owner_ctx, invoice_id, PaymentDraft(5_000_00, date(2026, 9, 20)))
        finance.update_invoice(owner_ctx, invoice_id, InvoiceDraft("INV-001", "Alpha Retail", date(2026, 9, 1), date(2026, 10, 31), 1_000_00))


def test_overdue_invoices_feed_receivables(finance, owner_ctx):
    new_invoice(finance, owner_ctx, "INV-A", 10_000_00, due=date(2026, 9, 30), paid=2_500_00)
    new_invoice(finance, owner_ctx, "INV-B", 5_000_00, due=date(2026, 11, 30))
    receivables = finance.overview(owner_ctx).receivables
    assert receivables.outstanding_paise == 12_500_00
    assert receivables.overdue_paise == 7_500_00
    assert receivables.overdue_count == 1


def test_invoice_amounts_are_not_revenue_unless_payment_is_added_as_income(finance, owner_ctx):
    invoice_id = new_invoice(finance, owner_ctx)
    assert finance.overview(owner_ctx).totals.revenue_paise == 0

    finance.record_payment(owner_ctx, invoice_id, PaymentDraft(3_000_00, date(2026, 9, 10)))
    assert finance.overview(owner_ctx).totals.revenue_paise == 0  # cash receipt only

    payment_id = finance.record_payment(owner_ctx, invoice_id, PaymentDraft(2_000_00, date(2026, 9, 11), add_as_income=True))
    assert finance.overview(owner_ctx).totals.revenue_paise == 2_000_00  # counted once, via the linked transaction
    linked = finance.transactions(owner_ctx)[0]
    assert linked.invoice_number == "INV-001" and linked.source.value == "invoice_payment"

    finance.delete_payment(owner_ctx, payment_id)  # undo removes both the payment and its income
    assert finance.overview(owner_ctx).totals.revenue_paise == 0
    assert finance.invoices(owner_ctx)[0].outstanding_paise == 7_000_00


def test_imported_income_linked_to_invoice_pays_it(finance, owner_ctx):
    new_invoice(finance, owner_ctx)
    staged = rows((2, "15/09/2026", "Income", "4,000", {"invoice_number": "INV-001"}))
    result, report = do_import(finance, owner_ctx, staged)
    assert report.checks[0].invoice_id is not None and result.imported == 1
    assert finance.invoices(owner_ctx)[0].outstanding_paise == 6_000_00
    assert finance.overview(owner_ctx).totals.revenue_paise == 4_000_00


# ------------------------------------------------------------------ demo data


@pytest.mark.slow
def test_demo_data_is_labelled_and_kept_separate(finance, owner_ctx):
    loaded = finance.load_demo_data(owner_ctx)
    expected = generate(profile_for(owner_ctx.business.business_type), finance.today())
    state = finance.data_state(owner_ctx)
    assert loaded == len(expected.transactions) and state.has_demo and not state.has_real
    assert all(t.is_demo for t in finance.transactions(owner_ctx))
    assert len(finance.invoices(owner_ctx)) == len(expected.invoices)
    assert all(v.invoice.is_demo for v in finance.invoices(owner_ctx))
    assert len(finance.overview(owner_ctx).monthly) == len(expected.months) == 12

    with pytest.raises(ValidationError, match="DEMO DATA"):
        do_import(finance, owner_ctx, THREE_MONTHS)
    with pytest.raises(ValidationError, match="DEMO DATA"):
        new_invoice(finance, owner_ctx, "REAL-1")

    finance.remove_demo_data(owner_ctx)
    assert finance.data_state(owner_ctx).is_empty
    do_import(finance, owner_ctx, THREE_MONTHS)
    with pytest.raises(ValidationError, match="no finance records"):
        finance.load_demo_data(owner_ctx)
