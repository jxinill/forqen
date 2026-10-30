"""Cash forecast: starting balance rules, invoices with and without payment history, overdue invoices only with a
promise, overdue bills on day one, planned payment schedules (month ends), suggestions that never count until
confirmed, everyday estimates without double counting, lowest point and buffer days, permissions, tenant isolation,
the pages and the demo forecasts."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.modules.finance.bills import Bill, BillCategory, bill_view
from forqen.modules.finance.calculations import invoice_view
from forqen.modules.finance.documents.models import DocumentType
from forqen.modules.finance.documents.repository import StoredDocument
from forqen.modules.finance.followups import FollowUp, FollowUpKind, PaymentBehaviour, customer_key
from forqen.modules.finance.forecast import (
    Frequency,
    ItemKind,
    PlannedPayment,
    PlannedPaymentDraft,
    StartingBalance,
    build_forecast,
    everyday_estimate,
    occurrences,
    suggest_planned,
)
from forqen.modules.finance.forecast_repository import ForecastSettings
from forqen.modules.finance.forecast_service import ForecastService
from forqen.modules.finance.models import Invoice, PaymentStatus, Transaction, TransactionSource, TransactionType

TODAY = date(2026, 10, 9)  # a Friday
START = StartingBalance(1_00_000_00, TODAY, "entered", "test")
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


def invoice(n, due, amount, customer="Asha Stores", paid=0, cid=1):
    return invoice_view(Invoice(n, f"INV-{n}", customer, date(2026, 8, 1), due, amount, paid, False, cid), TODAY)


def bill(n, due, amount, paid=False):
    b = Bill(n, None, "Om Wholesale", f"B-{n}", date(2026, 9, 1), due, amount, BillCategory.STOCK_PURCHASES, "", None, "manual", False)
    from forqen.modules.finance.bills import BillPayment

    return bill_view(b, [BillPayment(1, n, TODAY, amount, "", None)] if paid else [], TODAY)


def txn(n, day, amount, kind=TransactionType.INCOME, category="Counter sales", counterparty="", invoice_id=None):
    return Transaction(n, day, "t", category, kind, amount, counterparty, PaymentStatus.PAID, TransactionSource.IMPORT, False,
                       invoice_id=invoice_id)  # fmt: skip


# ---------------------------------------------------------------------------------------------------- money in


def test_unpaid_invoices_count_on_their_due_date_and_late_payers_are_moved():
    views = [invoice(1, date(2026, 10, 12), 10_000_00), invoice(2, date(2026, 10, 15), 5_000_00, customer="Late Payer", cid=2)]
    behaviour = {customer_key(2, "Late Payer"): PaymentBehaviour("Late Payer", 2, 4, Decimal("6.4"), Decimal(0)),
                 customer_key(1, "Asha Stores"): PaymentBehaviour("Asha Stores", 1, 2, None, None)}  # not enough history: not moved
    fc = build_forecast(START, TODAY, 30, invoices=views, behaviour=behaviour)
    by_ref = {i.ref: i for i in fc.items}
    assert by_ref["invoice:1"].day == date(2026, 10, 12) and by_ref["invoice:1"].note == ""
    assert by_ref["invoice:2"].day == date(2026, 10, 21) and "6 days late" in by_ref["invoice:2"].note
    unshifted = build_forecast(START, TODAY, 30, invoices=views, behaviour=behaviour, shift_by_history=False)
    assert {i.ref: i.day for i in unshifted.items}["invoice:2"] == date(2026, 10, 15)


def test_overdue_invoices_count_only_on_a_promised_date():
    views = [invoice(1, date(2026, 9, 1), 8_000_00, "Promised", cid=1), invoice(2, date(2026, 9, 5), 3_000_00, "Silent", cid=2),
             invoice(3, date(2026, 9, 10), 2_000_00, "Broke promise", cid=3)]  # fmt: skip
    promises = {customer_key(1, "Promised"): FollowUp(1, "Promised", 1, 1, date(2026, 10, 2), FollowUpKind.CALL, False, "", date(2026, 10, 14), ""),
                customer_key(3, "Broke promise"): FollowUp(2, "Broke promise", 3, 3, date(2026, 9, 20), FollowUpKind.CALL, False, "",
                                                           date(2026, 10, 1), "")}  # fmt: skip
    fc = build_forecast(START, TODAY, 30, invoices=views, promises=promises)
    [promise] = [i for i in fc.items if i.kind is ItemKind.PROMISE]
    assert (promise.day, promise.amount_paise, promise.party) == (date(2026, 10, 14), 8_000_00, "Promised")
    assert fc.overdue_not_counted_paise == 5_000_00
    assert {n.customer: n.reason for n in fc.not_counted} == {"Silent": "no promised date", "Broke promise": "the promised date has passed"}
    assert "₹5,000" in fc.summary_line and "estimate, not a guarantee" in fc.summary_line


# ---------------------------------------------------------------------------------------------------- money out


def test_overdue_bills_count_on_day_one_and_others_on_their_due_date():
    fc = build_forecast(START, TODAY, 30, bills=[bill(1, date(2026, 9, 30), 20_000_00), bill(2, date(2026, 10, 20), 30_000_00),
                                                 bill(3, date(2026, 12, 20), 9_000_00), bill(4, date(2026, 10, 10), 1_000_00, paid=True)])
    by_ref = {i.ref: i for i in fc.items}
    assert by_ref["bill:1"].day == TODAY and "overdue since" in by_ref["bill:1"].note
    assert by_ref["bill:2"].day == date(2026, 10, 20) and "bill:3" not in by_ref and "bill:4" not in by_ref
    assert fc.days[0].closing_paise == 80_000_00


def test_planned_payment_schedules_keep_month_ends():
    monthly = PlannedPayment(1, "Rent", "Rent", 100, Frequency.MONTHLY, date(2026, 1, 31))
    assert occurrences(monthly, date(2026, 1, 1), date(2026, 4, 30)) == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    leap = PlannedPayment(2, "Rent", "Rent", 100, Frequency.MONTHLY, date(2028, 1, 30))
    assert occurrences(leap, date(2028, 2, 1), date(2028, 2, 29)) == [date(2028, 2, 29)]
    weekly = PlannedPayment(3, "Wages", "", 100, Frequency.WEEKLY, date(2026, 10, 3))
    assert occurrences(weekly, TODAY, date(2026, 10, 31)) == [date(2026, 10, 10), date(2026, 10, 17), date(2026, 10, 24), date(2026, 10, 31)]
    quarterly = PlannedPayment(4, "GST", "", 100, Frequency.QUARTERLY, date(2026, 8, 31))
    assert occurrences(quarterly, TODAY, date(2027, 6, 1)) == [date(2026, 11, 30), date(2027, 2, 28), date(2027, 5, 31)]
    yearly = PlannedPayment(5, "Insurance", "", 100, Frequency.YEARLY, date(2026, 12, 15))
    assert occurrences(yearly, TODAY, date(2028, 1, 1)) == [date(2026, 12, 15), date(2027, 12, 15)]
    assert occurrences(PlannedPayment(6, "Old", "", 100, Frequency.MONTHLY, TODAY, active=False), TODAY, date(2026, 12, 1)) == []


def test_planned_payment_validation():
    with pytest.raises(ValidationError, match="name"):
        PlannedPaymentDraft("  ", 100, Frequency.MONTHLY, TODAY).validated()
    with pytest.raises(ValidationError, match="more than zero"):
        PlannedPaymentDraft("Rent", 0, Frequency.MONTHLY, TODAY).validated()


# ---------------------------------------------------------------------------------------------------- everyday estimate


def test_everyday_estimate_leaves_out_linked_and_planned_transactions_so_nothing_counts_twice():
    days = [TODAY - timedelta(days=d) for d in range(1, 57)]
    txns = [txn(n, d, 1_000_00) for n, d in enumerate(days, start=1)]  # counter sales every day: ₹1,000
    txns += [txn(100, days[0], 50_000_00, invoice_id=7),  # names an invoice
             txn(101, days[1], 40_000_00),  # linked to a bill payment by id below
             txn(102, days[2], 30_000_00),  # same date and amount as a recorded invoice payment
             txn(103, days[3], 25_000_00, TransactionType.EXPENSE, "Rent"),  # a planned payment's category
             txn(104, days[4], 26_000_00, TransactionType.EXPENSE, "Rent"),  # a different amount: still the planned rent
             txn(105, days[5], 5_000_00, TransactionType.EXPENSE, "Packaging"),  # everyday spending
             txn(106, days[6], 9_000_00, TransactionType.OWNER_INVESTMENT, "Capital")]  # not everyday money  # fmt: skip
    planned = [PlannedPayment(1, "Shop rent", "Rent", 25_000_00, Frequency.MONTHLY, date(2026, 11, 1))]
    e = everyday_estimate(txns, TODAY, linked_ids={101}, invoice_payments={(days[2], 30_000_00)}, bill_payments=set(), planned=planned)
    assert e.weeks == 8 and e.sales_by_weekday == (1_000_00,) * 7
    assert sum(e.spending_by_weekday) * 8 == 5_000_00 and (e.excluded_linked, e.excluded_planned) == (3, 2)
    assert not {100, 101, 102, 103, 104, 106} & e.used_ids
    fc = build_forecast(START, TODAY, 30, planned=planned, everyday=e)
    assert fc.total(ItemKind.EVERYDAY_IN) == 29 * 1_000_00  # from tomorrow
    assert [i.day for i in fc.items if i.kind is ItemKind.PLANNED] == [date(2026, 11, 1)]
    off = build_forecast(START, TODAY, 30, planned=planned, everyday=e, include_everyday=False)
    assert not [i for i in off.items if i.ref == "everyday"] and "everyday sales and spending" in off.summary_line.split("Not included")[1]


def test_no_everyday_history_means_no_estimate():
    assert everyday_estimate([], TODAY, linked_ids=set(), invoice_payments=set(), bill_payments=set(), planned=[]) is None


def test_suggestions_need_three_of_four_months_and_never_count_until_confirmed():
    txns = [txn(n, date(2026, m, 3), 18_000_00 + n * 100, TransactionType.EXPENSE, "Rent", "Kulkarni Estates")
            for n, m in enumerate((6, 7, 8, 9), start=1)]  # fmt: skip
    txns += [txn(20, date(2026, 8, 9), 5_000_00, TransactionType.EXPENSE, "Repairs", "Fixit"),
             txn(21, date(2026, 9, 9), 5_000_00, TransactionType.EXPENSE, "Repairs", "Fixit")]  # only 2 months
    [s] = suggest_planned(txns, TODAY, linked_ids=set(), existing=[], dismissed=set())
    assert (s.name, s.category, s.amount_paise, s.next_date, s.months_seen) == ("Kulkarni Estates", "Rent", 18_004_00, date(2026, 11, 3), 4)
    assert suggest_planned(txns, TODAY, linked_ids=set(), existing=[], dismissed={s.key}) == []
    existing = [PlannedPayment(1, "Shop rent", "Rent", 18_000_00, Frequency.MONTHLY, date(2026, 11, 3))]
    assert suggest_planned(txns, TODAY, linked_ids=set(), existing=existing, dismissed=set()) == []


# ---------------------------------------------------------------------------------------------------- results


def test_lowest_point_zero_and_buffer_days_and_what_drives_the_dip():
    planned = [PlannedPayment(1, "Salaries", "Salaries", 70_000_00, Frequency.MONTHLY, date(2026, 10, 15))]
    views = [invoice(1, date(2026, 10, 20), 60_000_00)]
    bills = [bill(1, date(2026, 10, 14), 45_000_00)]
    fc = build_forecast(START, TODAY, 30, invoices=views, bills=bills, planned=planned, safety_buffer_paise=20_000_00)
    assert (fc.lowest.day, fc.lowest.closing_paise) == (date(2026, 10, 15), -15_000_00)
    assert fc.below_zero == tuple(date(2026, 10, d) for d in range(15, 20))
    assert fc.below_buffer[0] == date(2026, 10, 15) and len(fc.below_buffer) == 5
    assert [d.label for d in fc.dips[0].drivers] == ["Salaries", "Bill B-1"]
    assert fc.biggest_payments[0].amount_paise == 70_000_00 and fc.closing_paise == 45_000_00
    week = fc.weeks[0]
    assert (week.in_paise, week.out_paise) == (0, 1_15_000_00) and fc.weeks[1].in_paise == 60_000_00
    assert sum(i.signed for i in fc.items) == fc.closing_paise - START.amount_paise  # every figure from its rows


def test_horizons_and_the_starting_balance_age():
    assert len(build_forecast(START, TODAY, 90).days) == 90
    with pytest.raises(ValidationError):
        build_forecast(START, TODAY, 45)
    old = StartingBalance(1, TODAY - timedelta(days=8), "entered", "")
    assert old.stale(TODAY) and not StartingBalance(1, TODAY - timedelta(days=7), "entered", "").stale(TODAY)


# ---------------------------------------------------------------------------------------------------- with an app


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("forecast") / "forecast.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def ctx_for(app, business=TRADERS, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def _own(app, email):
    from forqen.models.business import BusinessProfileInput, BusinessType

    signed = app.accounts.sign_up(email, "Owner", "harbour-lantern-48",
                                  business=BusinessProfileInput("Forecast Test Stores", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def test_no_starting_balance_means_no_forecast_never_zero(app):
    ctx = _own(app, "forecast.none@example.com")
    assert app.forecast.starting_balance(ctx) is None and app.forecast.forecast(ctx, 30) is None
    app.forecast.enter_balance(ctx, bank_paise=-5_000_00, cash_paise=2_000_00, as_of=TODAY - timedelta(days=10))
    start = app.forecast.starting_balance(ctx)
    assert (start.amount_paise, start.source, start.stale(TODAY)) == (-3_000_00, "entered", True)
    with pytest.raises(ValidationError, match="future"):
        app.forecast.enter_balance(ctx, bank_paise=1, cash_paise=0, as_of=TODAY + timedelta(days=1))
    assert ctx.audit_log().recent(1)[0].action == "finance.balance_entered"


class _Docs:
    def __init__(self, docs):
        self._docs = docs

    def documents(self, ctx):
        return self._docs


def _statement(n, end, closing, reconciliation="matched"):
    return StoredDocument(n, f"bank-{n}.pdf", DocumentType.BANK_STATEMENT, "INR", end - timedelta(days=30), end, reconciliation, {}, 10, "",
                          None, closing)  # fmt: skip


def test_the_latest_reconciled_statement_or_the_newer_entered_balance_is_used(app):
    ctx = _own(app, "forecast.statement@example.com")
    docs = _Docs([_statement(1, date(2026, 10, 5), 7_00_000_00), _statement(2, date(2026, 10, 8), 9_00_000_00, "mismatch")])
    service = ForecastService(app.finance, docs)
    start = service.starting_balance(ctx)
    assert (start.amount_paise, start.as_of, start.source) == (7_00_000_00, date(2026, 10, 5), "statement")  # not the unreconciled one
    service.enter_balance(ctx, bank_paise=6_00_000_00, cash_paise=0, as_of=date(2026, 10, 7))
    assert service.starting_balance(ctx).source == "entered"  # newer
    assert ForecastService(app.finance, _Docs([_statement(3, TODAY, 1_00_00)])).starting_balance(ctx).source == "statement"


def test_suggestions_count_only_once_confirmed(app):
    ctx = ctx_for(app)
    planned_before = {p.name for p in app.forecast.planned(ctx)}
    suggestions = app.forecast.suggestions(ctx)
    assert suggestions and all(s.name not in planned_before for s in suggestions)
    fc = app.forecast.forecast(ctx, 90)
    assert not any(i.kind is ItemKind.PLANNED and i.label == suggestions[0].name for i in fc.items)
    app.forecast.confirm_suggestion(ctx, suggestions[0].key)
    assert any(i.kind is ItemKind.PLANNED and i.label == suggestions[0].name for i in app.forecast.forecast(ctx, 90).items)


def test_permissions(app):
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    assert app.forecast.forecast(viewer, 30) is not None  # a Viewer may look
    draft = PlannedPaymentDraft("Rent", 100, Frequency.MONTHLY, TODAY)
    for action in (lambda: app.forecast.enter_balance(viewer, bank_paise=1, cash_paise=0),
                   lambda: app.forecast.add_planned(viewer, draft),
                   lambda: app.forecast.save_settings(viewer, ForecastSettings(1)),
                   lambda: app.forecast.dismiss_suggestion(viewer, "x")):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            action()
    accountant = ctx_for(app, TRADERS, "usr_demo_ravi")
    planned_id = app.forecast.add_planned(accountant, PlannedPaymentDraft("EMI", 12_000_00, Frequency.MONTHLY, date(2026, 10, 25), "Loan EMI"))
    app.forecast.delete_planned(accountant, planned_id)


def test_businesses_never_see_each_others_forecast_inputs(app):
    traders, kitchen = ctx_for(app), ctx_for(app, KITCHEN)
    planned_id = app.forecast.add_planned(traders, PlannedPaymentDraft("Traders only", 1_000_00, Frequency.WEEKLY, TODAY))
    assert all(p.name != "Traders only" for p in app.forecast.planned(kitchen))
    with pytest.raises(NotFoundError):
        app.forecast.delete_planned(kitchen, planned_id)
    with pytest.raises(NotFoundError):
        app.forecast.update_planned(kitchen, planned_id, PlannedPaymentDraft("x", 1, Frequency.WEEKLY, TODAY))
    app.forecast.delete_planned(traders, planned_id)


def test_demo_forecasts(app):
    traders = app.forecast.forecast(ctx_for(app), 30)
    assert traders.everyday_included and traders.planned_count >= 3 and traders.overdue_not_counted_paise > 0
    assert traders.lowest.closing_paise < traders.safety_buffer_paise and traders.below_buffer  # the Diwali stock bills
    assert any(d.kind is ItemKind.BILL for d in traders.dips[0].drivers)
    kitchen = app.forecast.forecast(ctx_for(app, KITCHEN), 30)
    assert not kitchen.below_zero and kitchen.closing_paise > kitchen.start.amount_paise  # everyday sales cover the costs
    for fc in (traders, kitchen):
        assert sum(i.signed for i in fc.items) == fc.closing_paise - fc.start.amount_paise


# ---------------------------------------------------------------------------------------------------- the pages


def _page(module: str, user_id: str, business_id: str) -> None:
    import importlib

    from forqen.frontend.state import get_services

    from datetime import date  # AppTest runs this function as its own script: no module globals

    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    importlib.import_module(f"forqen.frontend.pages.{module}").render(services, ctx)


def run_page(app, monkeypatch, module, user="usr_demo_asha", business=TRADERS) -> AppTest:
    for key, value in (("FORQEN_ENV_FILE", ""), ("FORQEN_ENV", "test"), ("FORQEN_DATABASE_PATH", str(app.settings.database_path)),
                       ("FORQEN_AI_PROVIDER", "none")):  # fmt: skip
        monkeypatch.setenv(key, value)
    st.cache_resource.clear()
    at = AppTest.from_function(_page, args=(module, user, business), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _text(at) -> str:
    return " ".join([m.value for m in at.markdown] + [str(getattr(h, "proto", "")) for h in at.get("html")] + [c.value for c in at.caption])


def test_the_forecast_page_for_a_demo_business_and_the_overview_card(app, monkeypatch):
    at = run_page(app, monkeypatch, "finance.forecast")
    labels = [m.label for m in at.metric]
    assert {"Starting balance", "Lowest in 30 days", "Overdue, not counted"} <= set(labels)
    text = _text(at)
    assert "estimate, not a guarantee" in text.lower() and "What drives the dips" in text and "Estimated everyday sales" in at.dataframe[0].value.columns
    overview = run_page(app, monkeypatch, "finance.overview")
    assert "Lowest projected balance" in [m.label for m in overview.metric]
    viewer = run_page(app, monkeypatch, "finance.forecast", "usr_demo_meera", KITCHEN)
    assert not [b for b in viewer.button if b.label in ("Save balance", "Save planned payment", "Save settings")]
    st.cache_resource.clear()


def test_the_forecast_page_without_a_balance_explains_what_is_missing(app, monkeypatch):
    at = run_page(app, monkeypatch, "finance.forecast", "usr_demo_asha", "biz_demo_newshop")  # the empty demo shop
    assert "Add your current bank balance to see a forecast" in _text(at) and any(b.label == "Save balance" for b in at.button)
    st.cache_resource.clear()
