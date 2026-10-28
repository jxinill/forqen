"""Supplier bills and payables: statuses, due dates from credit days, payment linking without double counting,
purchases on credit through the port, import with duplicates, permissions, tenant isolation, notes kept from the AI,
demo bills consistent with Finance, unchanged figures, export and deletion."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.modules.finance.bill_importer import BillRowStatus, validate_bill_rows
from forqen.modules.finance.bills import (
    Bill,
    BillCategory,
    BillDraft,
    BillPayment,
    BillStatus,
    bill_view,
    payables_summary,
    suggested_due_date,
)
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.services.supplier_bills import NoSupplierBills

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


def bill(n, amount=1_000_00, due=date(2026, 10, 20), supplier="Om Wholesale"):
    return Bill(n, None, supplier, f"B-{n}", date(2026, 9, 1), due, amount, BillCategory.OTHER, "", None, "manual", False)


def pay(n, amount, when=date(2026, 9, 10)):
    return BillPayment(n, 1, when, amount, "", None)


# ---------------------------------------------------------------------------------------------------- calculations


def test_statuses_follow_payments_and_the_due_date():
    assert bill_view(bill(1), [], TODAY).status is BillStatus.UNPAID
    assert bill_view(bill(1), [pay(1, 400_00)], TODAY).status is BillStatus.PART_PAID
    assert bill_view(bill(1), [pay(1, 600_00), pay(2, 400_00)], TODAY).status is BillStatus.PAID
    late = bill_view(bill(1, due=date(2026, 10, 1)), [pay(1, 400_00)], TODAY)
    assert (late.status, late.days_overdue, late.outstanding_paise) == (BillStatus.OVERDUE, 8, 600_00)
    assert bill_view(bill(1, due=date(2026, 10, 1)), [pay(1, 1_000_00)], TODAY).status is BillStatus.PAID  # paid late: paid


def test_due_dates_are_suggested_from_credit_days():
    assert suggested_due_date(date(2026, 10, 1), 45) == date(2026, 11, 15)
    assert suggested_due_date(date(2026, 10, 1), 0) == date(2026, 10, 1)
    assert suggested_due_date(date(2026, 10, 1), None) == date(2026, 10, 31)  # the usual 30 days


def test_payables_totals_and_grouping():
    views = [bill_view(bill(1, 500_00, date(2026, 10, 1), "A"), [], TODAY), bill_view(bill(2, 300_00, date(2026, 10, 11), "B"), [], TODAY),
             bill_view(bill(3, 200_00, date(2026, 11, 1), "A"), [], TODAY), bill_view(bill(4, 900_00, date(2026, 12, 1), "C"), [], TODAY),
             bill_view(bill(5, 100_00, date(2026, 9, 1), "D"), [pay(1, 100_00)], TODAY)]  # fmt: skip
    p = payables_summary(views, TODAY)
    assert (p.owed_paise, p.overdue_paise, p.due_this_week_paise, p.due_next_30_days_paise) == (1_900_00, 500_00, 300_00, 500_00)
    assert (p.open_bills, p.overdue_bills) == (4, 1)
    assert [s.supplier_name for s in p.by_supplier] == ["A", "B", "C"] and p.by_supplier[0].owed_paise == 700_00


def test_bill_validation():
    with pytest.raises(ValidationError, match="before the bill date"):
        BillDraft("A", "1", date(2026, 10, 5), date(2026, 10, 1), 100).validated(TODAY)
    with pytest.raises(ValidationError, match="future"):
        BillDraft("A", "1", date(2026, 10, 10), date(2026, 10, 20), 100).validated(TODAY)
    with pytest.raises(ValidationError, match="more than zero"):
        BillDraft("A", "1", date(2026, 10, 1), date(2026, 10, 20), 0).validated(TODAY)


def test_import_validation_skips_duplicates_and_suggests_missing_due_dates():
    rows = [{"row": 2, "supplier": "Om Wholesale", "bill_number": "OW-1", "bill_date": "01/10/2026", "due_date": "", "amount": "45,000",
             "category": "Stock purchases"},
            {"row": 3, "supplier": "om  wholesale", "bill_number": "ow-1", "bill_date": "02/10/2026", "due_date": "", "amount": "10"},
            {"row": 4, "supplier": "Shree Properties", "bill_number": "RENT-OCT", "bill_date": "01/10/2026", "due_date": "05/10/2026",
             "amount": "25000", "category": "Rent"},
            {"row": 5, "supplier": "Kiran", "bill_number": "K-9", "bill_date": "01/10/2026", "due_date": "", "amount": "abc"},
            {"row": 6, "supplier": "Kiran", "bill_number": "K-1", "bill_date": "01/10/2026", "due_date": "", "amount": "5", "category": "Toys"}]  # fmt: skip
    report = validate_bill_rows(rows, TODAY, existing={("shree properties", "rent-oct")}, credit_days={"om wholesale": 45})
    by_row = {c.row: c for c in report.checks}
    assert by_row[2].status is BillRowStatus.READY and by_row[2].draft.due_date == date(2026, 11, 15)
    assert by_row[2].draft.amount_paise == 45_000_00 and "45 credit days" in by_row[2].messages[0]
    assert by_row[3].status is BillRowStatus.DUPLICATE and "Repeated" in by_row[3].messages[0]
    assert by_row[4].status is BillRowStatus.DUPLICATE and "Already saved" in by_row[4].messages[0]
    assert by_row[5].status is BillRowStatus.ERROR
    assert by_row[6].draft.category is BillCategory.OTHER and any("Toys" in m for m in by_row[6].messages)


# ---------------------------------------------------------------------------------------------------- with an app


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("payables") / "payables.db"))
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


@pytest.fixture(scope="module")
def own(app):
    """A real (non-demo) business with two expense transactions and one income, for linking."""
    from forqen.models.business import BusinessProfileInput, BusinessType

    profile = BusinessProfileInput("Bills Test Stores", "IN", "INR", BusinessType.RETAIL)
    signed = app.accounts.sign_up("bills.owner@example.com", "Owner", "harbour-lantern-46", business=profile)
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    rows = [{"row": 2, "date": "05/10/2026", "type": "Expense", "amount": "1500", "category": "Stock", "description": "paid Om"},
            {"row": 3, "date": "06/10/2026", "type": "Income", "amount": "9000", "category": "Sales", "description": "sales"},
            {"row": 4, "date": "07/10/2026", "type": "Expense", "amount": "300", "category": "Rent", "description": "rent"}]  # fmt: skip
    report = validate_rows(rows, ParseOptions(today=TODAY), app.finance.existing_records(ctx))
    app.finance.import_transactions(ctx, build_plan(report, [2, 3, 4], source_name="bank.csv"))
    return ctx


def _txn(app, ctx, description):
    return next(t for t in app.finance.transactions(ctx) if t.description == description)


def test_linking_never_counts_the_same_money_twice(app, own):
    a = app.finance.add_bill(own, BillDraft("Om Wholesale", "OW-1", date(2026, 9, 20), date(2026, 10, 20), 1_000_00))
    b = app.finance.add_bill(own, BillDraft("Om Wholesale", "OW-2", date(2026, 9, 25), date(2026, 10, 25), 800_00))
    paid_om = _txn(app, own, "paid Om")  # ₹1,500
    app.finance.link_bill_transaction(own, a, paid_om.id)  # takes ₹1,000
    app.finance.link_bill_transaction(own, b, paid_om.id)  # only ₹500 left
    views = {v.bill.id: v for v in app.finance.bills(own)}
    assert (views[a].status, views[b].status, views[b].outstanding_paise) == (BillStatus.PAID, BillStatus.PART_PAID, 300_00)
    with pytest.raises(ValidationError, match="Nothing is left"):
        app.finance.link_bill_transaction(own, b, paid_om.id)
    with pytest.raises(ValidationError, match="not yet linked"):
        app.finance.link_bill_transaction(own, b, paid_om.id, amount_paise=100_00)
    assert all(t.id != paid_om.id for t, _ in app.finance.linkable_transactions(own, b))
    with pytest.raises(ValidationError, match="Only money paid out"):
        app.finance.link_bill_transaction(own, b, _txn(app, own, "sales").id)
    with pytest.raises(ValidationError, match="still due"):
        app.finance.record_bill_payment(own, b, amount_paise=301_00, payment_date=TODAY)
    app.finance.record_bill_payment(own, b, amount_paise=300_00, payment_date=TODAY, note="cash")
    assert next(v for v in app.finance.bills(own) if v.bill.id == b).status is BillStatus.PAID
    actions = [e.action for e in own.audit_log().recent(10)]
    assert {"finance.bill_added", "finance.bill_linked", "finance.bill_payment"} <= set(actions)


def test_bills_never_change_existing_figures(app, own):
    before = app.finance.overview(own)
    bill_id = app.finance.add_bill(own, BillDraft("Shree Properties", "RENT-OCT", date(2026, 10, 1), date(2026, 10, 7), 300_00,
                                                  BillCategory.RENT))  # fmt: skip
    app.finance.link_bill_transaction(own, bill_id, _txn(app, own, "rent").id)
    after = app.finance.overview(own)
    assert (after.totals, after.monthly, after.categories, after.receivables) == (before.totals, before.monthly, before.categories,
                                                                                  before.receivables)  # fmt: skip


def test_a_duplicate_bill_is_refused_and_a_bill_import_skips_saved_ones(app, own):
    app.finance.add_bill(own, BillDraft("Kiran Traders", "KT-1", date(2026, 10, 1), date(2026, 10, 31), 100_00))
    with pytest.raises(ValidationError, match="already saved"):
        app.finance.add_bill(own, BillDraft("kiran traders", "kt-1", date(2026, 10, 2), date(2026, 10, 31), 200_00))
    existing, credit = app.finance.bill_import_context(own)
    rows = [{"row": 2, "supplier": "Kiran Traders", "bill_number": "KT-1", "bill_date": "01/10/2026", "amount": "100"},
            {"row": 3, "supplier": "Kiran Traders", "bill_number": "KT-2", "bill_date": "03/10/2026", "amount": "250"}]  # fmt: skip
    report = validate_bill_rows(rows, TODAY, existing=existing, credit_days=credit)
    assert app.finance.import_bills(own, report, source_name="bills.csv") == 1
    with pytest.raises(ValidationError, match="no new bills"):
        app.finance.import_bills(own, validate_bill_rows(rows, TODAY, existing=app.finance.bill_import_context(own)[0]), source_name="again.csv")


def _om_on_45_days(app, own):
    """Om Wholesale with 45 credit days (each test sets up what it needs: tests run spread over several processes)."""
    if not any(s.name == "Om Wholesale" for s in app.parties.suppliers(own)):
        app.finance.add_bill(own, BillDraft("Om Wholesale", "OW-SETUP", date(2026, 9, 1), date(2026, 9, 30), 100_00))
    supplier = next(s for s in app.parties.suppliers(own) if s.name == "Om Wholesale")
    app.parties.set_credit_days(own, supplier.id, 45)
    return supplier


def test_supplier_credit_days_suggest_the_due_date(app, own):
    supplier = _om_on_45_days(app, own)
    assert app.finance.suggested_due_date(own, "om wholesale", date(2026, 10, 1)) == date(2026, 11, 15)
    assert app.finance.suggested_due_date(own, "Someone New", date(2026, 10, 1)) == date(2026, 10, 31)
    with pytest.raises(ValidationError):
        app.parties.set_credit_days(own, supplier.id, 400)


LINE = [{"date": date(2026, 10, 2), "supplier": "Om Wholesale", "reference": "OW-77", "product": "Rice", "quantity": "10", "unit_cost": "80"}]


def test_a_purchase_on_credit_creates_its_bill_through_the_port(app, own):
    _om_on_45_days(app, own)
    result = app.inventory.add_purchase(own, LINE, on_credit=True)
    [purchase_id] = result.purchase_ids
    purchase = next(p for p in app.inventory.purchases(own) if p.id == purchase_id)
    bill_view_ = next(v for v in app.finance.bills(own) if v.bill.purchase_id == purchase_id)
    assert purchase.on_credit and bill_view_.bill.bill_number == "OW-77" and bill_view_.bill.amount_paise == 800_00
    assert bill_view_.bill.category is BillCategory.STOCK_PURCHASES and bill_view_.bill.due_date == date(2026, 11, 16)  # 45 credit days
    paid_now = app.inventory.add_purchase(own, [{**LINE[0], "reference": "OW-78"}])
    assert not next(p for p in app.inventory.purchases(own) if p.id == paid_now.purchase_ids[0]).on_credit
    assert all(v.bill.purchase_id != paid_now.purchase_ids[0] for v in app.finance.bills(own))


def test_a_purchase_on_credit_needs_a_supplier_and_is_undone_if_the_bill_cannot_be_saved(app, own):
    with pytest.raises(ValidationError, match="needs a supplier"):
        app.inventory.add_purchase(own, [{**LINE[0], "supplier": "", "reference": "X-1"}], on_credit=True)
    count = len(app.inventory.purchases(own))
    original, app.inventory.supplier_bills = app.inventory.supplier_bills, NoSupplierBills()
    try:
        with pytest.raises(ValidationError, match="not available"):
            app.inventory.add_purchase(own, [{**LINE[0], "reference": "X-2"}], on_credit=True, due_date=date(2026, 11, 1))
    finally:
        app.inventory.supplier_bills = original
    assert len(app.inventory.purchases(own)) == count  # no purchase on credit without its bill


def test_existing_purchases_count_as_paid_now(app):
    assert all(not p.on_credit for p in app.inventory.purchases(ctx_for(app)))


def test_permissions(app):
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    assert app.finance.bills(viewer) and app.finance.payables(viewer).open_bills >= 1  # a Viewer may look
    some_bill = app.finance.bills(viewer)[0].bill.id
    for action in (lambda: app.finance.add_bill(viewer, BillDraft("A", "1", date(2026, 10, 1), date(2026, 10, 9), 100)),
                   lambda: app.finance.record_bill_payment(viewer, some_bill, amount_paise=100, payment_date=TODAY),
                   lambda: app.finance.link_bill_transaction(viewer, some_bill, 1),
                   lambda: app.inventory.add_purchase(viewer, LINE, on_credit=True)):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            action()


def test_businesses_never_see_each_others_bills(app, own):
    traders = ctx_for(app)
    app.finance.add_bill(own, BillDraft("Isolation Supplier", "ISO-1", date(2026, 10, 1), date(2026, 10, 31), 100_00))
    own_ids = {v.bill.id for v in app.finance.bills(own)}
    assert own_ids and not own_ids & {v.bill.id for v in app.finance.bills(traders)}
    with pytest.raises(NotFoundError):
        app.finance.record_bill_payment(traders, next(iter(own_ids)), amount_paise=100, payment_date=TODAY)
    with pytest.raises(NotFoundError):
        app.finance.link_bill_transaction(own, app.finance.bills(traders)[0].bill.id, _txn(app, own, "paid Om").id)


def test_bill_notes_never_reach_the_ai(app):
    ctx = ctx_for(app)
    app.finance.add_bill(ctx, BillDraft("Om Wholesale", "NOTE-1", date(2026, 10, 1), date(2026, 10, 31), 100_00,
                                        notes="SECRET-BILL-NOTE owner's brother runs this supplier"))  # fmt: skip
    registry = app.assistant.registry
    for tool, args in (("finance.get_payables", {}), ("finance.get_bills_due", {"period": "this_month"})):
        result = registry.run(ctx, tool, args, share_names=False)
        assert not result.error and "SECRET-BILL-NOTE" not in result.as_text()
    assert registry.private_leaks(ctx, ["SECRET-BILL-NOTE owner's brother runs this supplier"])


def test_demo_bills_are_linked_to_existing_expenses_without_double_counting(app):
    for business in (TRADERS, KITCHEN):
        ctx = ctx_for(app, business)
        txns = {t.id: t for t in app.finance.transactions(ctx)}
        payments = [p for ps in app.finance.bill_payments(ctx).values() for p in ps]
        assert payments and all(p.transaction_id in txns for p in payments)
        linked: dict[int, int] = {}
        for p in payments:
            linked[p.transaction_id] = linked.get(p.transaction_id, 0) + p.amount_paise
        assert all(amount <= txns[t].amount_paise for t, amount in linked.items())
        summary = app.finance.payables(ctx)
        assert summary.open_bills >= 1 and summary.overdue_bills >= 1  # a few unpaid, some overdue
        assert all(s.credit_days in (None, 7, 30, 45) for s in app.parties.suppliers(ctx))
    assert any(s.credit_days in (30, 45) for s in app.parties.suppliers(ctx_for(app)))
    assert any(s.credit_days == 7 for s in app.parties.suppliers(ctx_for(app, KITCHEN)))


def test_bills_are_exported_and_deleted_with_the_business(app):
    from forqen.data.repositories import BusinessExportReader
    from forqen.data_control import delete_business, export_business
    from forqen.models.business import BusinessProfileInput, BusinessType

    signed = app.accounts.sign_up("bills.delete@example.com", "Owner", "harbour-lantern-47",
                                  business=BusinessProfileInput("Bills Delete Stores", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    bill_id = app.finance.add_bill(ctx, BillDraft("Om Wholesale", "D-1", date(2026, 10, 1), date(2026, 10, 31), 100_00))
    app.finance.record_bill_payment(ctx, bill_id, amount_paise=50_00, payment_date=TODAY)
    with zipfile.ZipFile(io.BytesIO(export_business(app, ctx))) as zf:
        assert "D-1" in zf.read("finance_bills.csv").decode("utf-8-sig") and "finance_bill_payments.csv" in zf.namelist()
    delete_business(app, ctx, "Bills Delete Stores")
    remaining = ctx.repository(BusinessExportReader).remaining_rows()
    assert remaining.get("finance_bills", 0) == 0 and remaining.get("finance_bill_payments", 0) == 0
