"""Suggested payment links (never linked automatically, never more than is due, the same money never counted twice,
"Not this one" remembered), everyday sales recognised and summed per month in the CA pack, and the samples' receipts
linked to the invoices they name."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.modules.finance.bills import BillCategory, BillDraft
from forqen.modules.finance.ca_pack import CHECK_SECTIONS, PeriodKind, period_containing
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.models import InvoiceDraft, Transaction, TransactionSource, TransactionType
from forqen.modules.finance.receipts import is_everyday_sales

TODAY = date(2026, 10, 31)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("links") / "links.db"))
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


_n = iter(range(100))


def business(app, rows):
    n = next(_n)
    signed = app.accounts.sign_up(f"links{n}@example.com", "Owner", "harbour-lantern-82",
                                  business=BusinessProfileInput(f"Links Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    report = validate_rows([{"row": i + 2, **r} for i, r in enumerate(rows)], ParseOptions(today=TODAY), app.finance.existing_records(ctx))
    app.finance.import_transactions(ctx, build_plan(report, [i + 2 for i in range(len(rows))], source_name="bank.csv"))
    return ctx


def receipt(desc, amount, day="20/10/2026", kind="Income", category="Wholesale sales", party=""):
    return {"date": day, "type": kind, "amount": amount, "category": category, "description": desc, "counterparty": party}


def txn_id(app, ctx, description):
    return next(t.id for t in app.finance.transactions(ctx) if t.description == description)


def test_a_receipt_naming_an_invoice_is_suggested_and_linked_only_when_accepted(app):
    ctx = business(app, [receipt("NEFT from Kiran – INV-204", "6000"), receipt("UPI Kiran inv-204 balance", "5000"),
                         receipt("Payment for INV-205", "9000")])  # fmt: skip
    first = app.finance.create_invoice(ctx, InvoiceDraft("INV-204", "Kiran Stores", date(2026, 10, 1), date(2026, 10, 15), 10_000_00))
    app.finance.create_invoice(ctx, InvoiceDraft("INV-205", "Om Traders", date(2026, 10, 1), date(2026, 10, 15), 8_000_00))
    before = app.finance.overview(ctx)
    suggestions = app.finance.link_suggestions(ctx)
    # the 9,000 receipt is more than the 8,000 still due on INV-205: no suggestion
    assert sorted((s.number, s.amount_paise) for s in suggestions) == [("INV-204", 5_000_00), ("INV-204", 6_000_00)]
    assert app.finance.overview(ctx) == before and all(v.outstanding_paise == v.invoice.amount_paise for v in app.finance.invoices(ctx))

    s = next(s for s in suggestions if s.amount_paise == 6_000_00)
    app.finance.accept_link(ctx, "invoice", s.transaction.id, first)
    view = next(v for v in app.finance.invoices(ctx) if v.invoice.id == first)
    assert view.outstanding_paise == 4_000_00
    assert app.finance.overview(ctx).totals == before.totals  # revenue already counted the receipt: unchanged
    # the 5,000 receipt is now more than the 4,000 still due: no longer suggested
    assert [x for x in app.finance.link_suggestions(ctx) if x.number == "INV-204"] == []
    with pytest.raises(ValidationError, match="no longer applies"):  # the same money is never linked twice
        app.finance.accept_link(ctx, "invoice", s.transaction.id, first)
    assert [e for e in ctx.audit_log().recent(5) if e.action == "finance.receipt_linked"]


def test_not_this_one_is_remembered(app):
    ctx = business(app, [receipt("Cheque INV-310", "1000")])
    invoice = app.finance.create_invoice(ctx, InvoiceDraft("INV-310", "Kiran Stores", date(2026, 10, 1), date(2026, 10, 15), 5_000_00))
    [s] = app.finance.link_suggestions(ctx)
    app.finance.dismiss_link(ctx, "invoice", s.transaction.id, invoice)
    assert app.finance.link_suggestions(ctx) == []
    with pytest.raises(ValidationError):
        app.finance.accept_link(ctx, "invoice", s.transaction.id, invoice)


def test_bill_suggestions_respect_what_is_already_linked(app):
    ctx = business(app, [receipt("Paid Om Wholesale bill OW-77", "3000", kind="Expense", category="Stock", party="Om Wholesale"),
                         receipt("Paid OW-78 and OW-79", "5000", kind="Expense", category="Stock")])  # fmt: skip
    bill = app.finance.add_bill(ctx, BillDraft("Om Wholesale", "OW-77", date(2026, 10, 1), date(2026, 10, 30), 3_000_00, BillCategory.STOCK_PURCHASES))
    app.finance.add_bill(ctx, BillDraft("Om Wholesale", "OW-78", date(2026, 10, 1), date(2026, 10, 30), 2_000_00, BillCategory.STOCK_PURCHASES))
    app.finance.add_bill(ctx, BillDraft("Om Wholesale", "OW-79", date(2026, 10, 1), date(2026, 10, 30), 3_000_00, BillCategory.STOCK_PURCHASES))
    suggestions = app.finance.link_suggestions(ctx)
    # "OW-78 and OW-79" names two bills, and 5,000 is more than either: not suggested; OW-77 is exact
    assert [(s.kind, s.number, s.amount_paise) for s in suggestions] == [("bill", "OW-77", 3_000_00)]
    app.finance.accept_link(ctx, "bill", suggestions[0].transaction.id, bill)
    assert next(v for v in app.finance.bills(ctx) if v.bill.id == bill).outstanding_paise == 0
    assert app.finance.link_suggestions(ctx) == []


def test_short_or_numberless_references_are_not_matched(app):
    ctx = business(app, [receipt("Payment 12 received", "100"), receipt("Payment for ABC", "100")])
    app.finance.create_invoice(ctx, InvoiceDraft("12", "A", date(2026, 10, 1), date(2026, 10, 15), 1_000_00))
    app.finance.create_invoice(ctx, InvoiceDraft("ABC", "B", date(2026, 10, 1), date(2026, 10, 15), 1_000_00))
    assert app.finance.link_suggestions(ctx) == []


def test_only_editors_link_or_reject(app):
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    assert app.finance.link_suggestions(viewer) == []  # a viewer may look
    for action in (lambda: app.finance.accept_link(viewer, "invoice", 1, 1), lambda: app.finance.dismiss_link(viewer, "invoice", 1, 1)):
        with pytest.raises(PermissionDeniedError):
            action()


# ---------------------------------------------------------------------------------------------------- everyday sales


def _txn(category, description="", kind=TransactionType.INCOME):
    return Transaction(1, TODAY, description, category, kind, 100, "", None, TransactionSource.IMPORT, False)


@pytest.mark.parametrize(("category", "description", "everyday"), [
    ("Counter sales", "", True), ("Dine-in sales", "", True), ("Delivery platform sales", "", True), ("UPI collections", "", True),
    ("Card sales", "", True), ("Cash sales", "", True), ("Uncategorised", "Daily sales – cash", True),
    ("Wholesale sales", "Payment received – INV-1", False), ("Catering", "", False), ("Interest", "", False), ("", "Transfer in", False),
])  # fmt: skip
def test_everyday_sales_are_recognised_by_category(category, description, everyday):
    assert is_everyday_sales(_txn(category, description)) is everyday
    assert not is_everyday_sales(_txn(category, description, TransactionType.EXPENSE))  # only money earned


def test_the_pack_sums_everyday_sales_per_month_and_lists_only_unexplained_money_in(app):
    for business_id in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business_id)
        period = period_containing(PeriodKind.QUARTER, date(2026, 7, 1))
        pack = app.ca_pack.build(ctx, period)
        assert tuple(pack.checks) == CHECK_SECTIONS
        months = pack.checks["Everyday sales not invoiced"]
        assert [m.reference for m in months] == ["Jul 2026", "Aug 2026", "Sep 2026"]
        assert all("normal for cash businesses" in m.detail and "across" in m.detail for m in months)
        assert sum(m.amount_paise for m in months) == sum(total for _, _, total in pack.everyday_by_day)
        # every receipt that names an invoice is linked in the samples, and everyday takings are summed, not listed
        assert pack.checks["Money in not linked to an invoice"] == ()
        assert pack.checks["Payment link suggestions to review"] == ()
        assert all(r.difference == 0 for r in pack.reconciliation)


def test_sample_receipts_are_linked_to_the_invoices_they_name(app):
    for business_id in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business_id)
        named = [t for t in app.finance.transactions(ctx) if t.txn_type.cash_direction == "in" and ("INV-" in t.description or "SK-CAT-" in t.description)]
        payments = [p for ps in app.finance.payments_by_invoice(ctx).values() for p in ps]
        assert named and all(t.invoice_id is not None for t in named)
        assert {p.transaction_id for p in payments} == {t.id for t in named}  # one payment per receipt, nothing extra
        assert sum(p.amount_paise for p in payments) == sum(t.amount_paise for t in named)
