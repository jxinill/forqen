"""Payroll follow ups: staff not paid through payroll, advances in Finance without counting anything twice, days not marked only
up to today, the members page wording and the trader sample's pay and overheads."""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, timedelta
from itertools import count

import pytest
from openpyxl import load_workbook

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.demo.profiles import DemoProfile, generate
from forqen.demo.story import FAMILY_STAFF, sample_story
from forqen.errors import NotFoundError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import ROLE_DESCRIPTIONS, Role
from forqen.modules.admin.models import StaffDraft
from forqen.modules.admin.payroll import ADVANCE_DESCRIPTION, AdvanceDraft, AdvancePlan, Attendance, PaySetup, PaySetupDraft, PayType, Proration, calculate_pay, month_days
from forqen.modules.finance.ca_pack import PeriodKind, period_containing
from forqen.modules.finance.ca_pack_files import workbook_bytes
from forqen.modules.finance.models import TransactionType as T
from forqen.samples import create_sample

TODAY = date(2026, 10, 15)
_n = count(1)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("fu") / "f.db", demo_mode=False, sign_ups_per_hour=100000))
    services.finance._clock = lambda: TODAY
    return services


@pytest.fixture
def clock(app):
    yield lambda day: setattr(app.finance, "_clock", lambda: day)
    app.finance._clock = lambda: TODAY


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"followup{n}@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput(f"Follow Up {n}", "IN", "INR", BusinessType.RETAIL))
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def person(app, ctx, name="Asha Patil", amount=30_000_00):
    staff_id = app.admin.add_staff(ctx, StaffDraft(name, "Helper"))
    app.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, amount, date(2026, 1, 1)))
    return staff_id


def family(app, ctx, name="Kavita Patil"):
    return app.admin.add_staff(ctx, StaffDraft(name, "Accounts", not_on_payroll=True))


def mark_month(app, ctx, staff_id, month):
    for day in month_days(month):
        if day <= app.finance.today():
            app.payroll.mark(ctx, staff_id, day, Attendance.PRESENT)


def salaries(app, ctx):
    return [t for t in app.finance.transactions(ctx) if t.category == "Salaries"]


# ------------------------------------------------------------------ not paid through payroll


def test_family_staff_never_show_no_pay_set_up_and_are_left_out_of_payroll(app):
    ctx = business(app)
    person(app, ctx)
    family(app, ctx)
    other = app.admin.add_staff(ctx, StaffDraft("No Pay Yet"))
    view = app.payroll.month(ctx, "2026-09")
    assert [x.staff_name for x in view.lines] == ["Asha Patil"] and view.not_set_up == ("No Pay Yet",)
    assert [s.name for s in app.payroll.payroll_staff(ctx)] == ["Asha Patil", "No Pay Yet"]
    assert other


def test_family_staff_stay_in_attendance_and_can_have_tasks(app):
    ctx = business(app)
    staff_id = family(app, ctx)
    row = next(r for r in app.payroll.attendance_sheet(ctx, TODAY) if r.staff_id == staff_id)
    assert row.optional and row.status is None
    app.payroll.mark(ctx, staff_id, TODAY, Attendance.PRESENT)
    assert next(r for r in app.payroll.attendance_sheet(ctx, TODAY) if r.staff_id == staff_id).status is Attendance.PRESENT
    assert "Kavita Patil" in app.admin.assignee_names(ctx)[0].values()


def test_family_staff_cannot_get_pay_or_an_advance(app):
    ctx = business(app)
    staff_id = family(app, ctx)
    with pytest.raises(ValidationError, match="not paid through payroll"):
        app.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, 100_00, TODAY))
    with pytest.raises(ValidationError, match="not paid through payroll"):
        app.payroll.add_advance(ctx, AdvanceDraft(staff_id, TODAY, 100_00, "", AdvancePlan.ONE_TIME))


def test_family_staff_are_left_out_of_the_alerts_and_the_forecast(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.mark(ctx, staff_id, TODAY - timedelta(days=1), Attendance.PRESENT)
    family(app, ctx)
    assert [a for a in app.alerts.view(ctx).active if a.rule_id == "admin.attendance_unmarked"] == []
    assert sum(d.amount_paise for d in app.payroll.outlook(ctx, TODAY, date(2026, 10, 31)).due) == 30_000_00


def test_someone_who_was_on_payroll_can_be_taken_off(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.admin.update_staff(ctx, staff_id, StaffDraft("Asha Patil", "Helper", not_on_payroll=True))
    assert app.payroll.month(ctx, "2026-09").lines == ()
    assert not app.payroll.outlook(ctx, TODAY, date(2026, 10, 31)).due


# ------------------------------------------------------------------ days not marked: past days only


def setup_row():
    return [PaySetup(1, 1, PayType.MONTHLY, 30_000_00, date(2020, 1, 1), (), "")]


@pytest.mark.parametrize("today, expected", [
    (date(2026, 10, 15), 15), (date(2026, 10, 31), 31), (date(2026, 11, 1), 31), (date(2026, 9, 30), 0), (date(2026, 10, 1), 1),
])  # fmt: skip
def test_unmarked_days_never_include_days_still_to_come(today, expected):
    calc = calculate_pay(setup_row(), "2026-10", {}, None, Proration.CALENDAR, today=today)
    assert len(calc.unmarked) == expected and all(d <= today for d in calc.unmarked)
    assert calc.gross_paise == 30_000_00  # draft figures count both as paid


@pytest.mark.parametrize("today, month, expected", [
    (date(2028, 2, 28), "2028-02", 28), (date(2028, 2, 29), "2028-02", 29), (date(2028, 3, 1), "2028-02", 29), (date(2026, 2, 28), "2026-02", 28), (date(2026, 12, 31), "2026-12", 31),
    (date(2027, 1, 1), "2026-12", 31), (date(2027, 1, 1), "2027-01", 1),
])  # fmt: skip
def test_across_month_and_year_ends(today, month, expected):
    assert len(calculate_pay(setup_row(), month, {}, None, Proration.CALENDAR, today=today).unmarked) == expected


def test_a_month_in_progress_lists_only_past_days_and_can_be_finalised_with_the_rest_stated(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    assert len(app.payroll.month(ctx, "2026-10").blocking) == 15
    assert app.payroll.month(ctx, "2026-11").blocking == ()
    mark_month(app, ctx, staff_id, "2026-10")
    assert app.payroll.month(ctx, "2026-10").blocking == ()
    app.payroll.finalise(ctx, "2026-10")
    view = app.payroll.month(ctx, "2026-10")
    assert "Finalised on 15 Oct 2026: the days after it count as paid." in view.assumption and view.net_paise == 30_000_00


# ------------------------------------------------------------------ advances in Finance


def test_recording_the_cash_makes_a_salaries_expense_with_no_name(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, TODAY, 5_000_00, "Private reason", AdvancePlan.ONE_TIME), record_in_finance=True)
    [txn] = salaries(app, ctx)
    assert txn.description == ADVANCE_DESCRIPTION and txn.amount_paise == 5_000_00 and txn.date == TODAY and "Asha" not in txn.counterparty
    assert app.payroll._repo(ctx).advances()[0].txn_id == txn.id


def test_not_recording_leaves_finance_alone_and_a_match_is_only_suggested(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    advance = app.payroll.add_advance(ctx, AdvanceDraft(staff_id, TODAY, 5_000_00, "", AdvancePlan.ONE_TIME))
    assert salaries(app, ctx) == [] and app.payroll.advance_suggestions(ctx) == []
    app.finance.add_transaction(ctx, {"date": f"{TODAY:%d/%m/%Y}", "type": "Expense", "amount": "5000", "category": "Salaries", "description": "Paid to Asha", "counterparty": "Bank"})
    [(found, txn)] = app.payroll.advance_suggestions(ctx)
    assert found.id == advance and app.payroll._repo(ctx).advances()[0].txn_id is None  # never by itself
    app.payroll.link_advance(ctx, advance, txn.id)
    assert app.payroll.advance_suggestions(ctx) == [] and len(salaries(app, ctx)) == 1
    with pytest.raises(ValidationError, match="already"):
        app.payroll.record_advance_cash(ctx, advance)


def test_a_rejected_match_stays_away(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    advance = app.payroll.add_advance(ctx, AdvanceDraft(staff_id, TODAY, 5_000_00, "", AdvancePlan.ONE_TIME))
    app.finance.add_transaction(ctx, {"date": f"{TODAY:%d/%m/%Y}", "type": "Expense", "amount": "5000", "category": "Salaries", "description": "Other", "counterparty": "Bank"})
    [(_, txn)] = app.payroll.advance_suggestions(ctx)
    app.payroll.reject_advance_link(ctx, advance, txn.id)
    assert app.payroll.advance_suggestions(ctx) == []


def test_deleting_an_advance_removes_the_expense_it_created(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    advance = app.payroll.add_advance(ctx, AdvanceDraft(staff_id, TODAY, 5_000_00, "", AdvancePlan.ONE_TIME), record_in_finance=True)
    app.payroll.delete_advance(ctx, advance)
    assert salaries(app, ctx) == []


def test_an_advances_expense_is_never_taken_for_a_salary_payment(app):
    ctx = business(app)
    staff_id = person(app, ctx, amount=5_000_00)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 9, 2), 5_000_00, "", AdvancePlan.MONTHLY, 1_000_00), record_in_finance=True)
    mark_month(app, ctx, staff_id, "2026-09")
    app.payroll.finalise(ctx, "2026-09")
    assert app.payroll.suggestions(ctx, "2026-09") == []  # net is 4,000; and the advance's 5,000 is taken


def test_over_time_advance_plus_net_pay_equals_gross_and_nothing_is_counted_twice(app, clock):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 6, 20), 6_000_00, "", AdvancePlan.MONTHLY, 2_000_00), record_in_finance=True)
    months = ["2026-07", "2026-08", "2026-09"]
    gross = 0
    for month in months:
        mark_month(app, ctx, staff_id, month)
        app.payroll.finalise(ctx, month)
        app.payroll.record_payment(ctx, month, day=TODAY)
        gross += app.payroll.month(ctx, month).gross_paise
    assert app.payroll.advance_balances(ctx)[0].balance_paise == 0
    assert [t.amount_paise for t in salaries(app, ctx)].count(28_000_00) == 3
    assert sum(t.amount_paise for t in salaries(app, ctx)) == gross == 90_000_00  # 6,000 + 3 x 28,000 = 3 x 30,000
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.QUARTER, date(2026, 7, 15)))
    assert pack.salary_register


def test_the_salary_register_shows_gross_recovered_net_and_advances_given_and_reconciles(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 9, 3), 6_000_00, "", AdvancePlan.MONTHLY, 2_000_00), record_in_finance=True)
    mark_month(app, ctx, staff_id, "2026-09")
    app.payroll.finalise(ctx, "2026-09")
    app.payroll.record_payment(ctx, "2026-09", day=date(2026, 9, 30))
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, date(2026, 9, 15)))
    assert [(a.staff_name, a.amount_paise, a.in_finance) for a in pack.advances_given] == [("Asha Patil", 6_000_00, True)]
    row = next(r for r in pack.reconciliation if r.sheet == "Salary register")
    assert row.pack_value == 28_000_00 + 6_000_00 == row.app_value and row.difference == 0
    cells = [c.value for r in load_workbook(io.BytesIO(workbook_bytes(pack)))["Salary register"].iter_rows() for c in r]
    for label in ("Gross (₹)", "Advances recovered (₹)", "Net paid (₹)", "Advances given in the period", "Asha Patil"):
        assert label in cells, label


def test_an_advance_outside_finance_is_shown_as_such_and_not_counted(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 9, 3), 6_000_00, "", AdvancePlan.ONE_TIME))
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, date(2026, 9, 15)))
    assert not pack.advances_given[0].in_finance
    assert next(r for r in pack.reconciliation if r.sheet == "Salary register").pack_value == 0


def test_advance_links_stay_in_their_business(app):
    one, other = business(app), business(app)
    staff_id = person(app, one)
    advance = app.payroll.add_advance(one, AdvanceDraft(staff_id, TODAY, 5_000_00, "", AdvancePlan.ONE_TIME))
    with pytest.raises(NotFoundError):
        app.payroll.record_advance_cash(other, advance)


# ------------------------------------------------------------------ members page


@pytest.mark.parametrize("role", list(Role))
def test_every_role_says_finance_access_includes_salary_payments(role):
    assert "Finance access includes all payments, including salary payments" in ROLE_DESCRIPTIONS[role]


def test_roles_say_who_sees_pay():
    assert "Does not see individual pay" in ROLE_DESCRIPTIONS[Role.ADMIN] and "Does not see individual pay" in ROLE_DESCRIPTIONS[Role.VIEWER]
    assert "including individual pay" in ROLE_DESCRIPTIONS[Role.ACCOUNTANT]


# ------------------------------------------------------------------ the trader sample


def _margin(transactions) -> float:
    revenue = sum(t.amount_paise for t in transactions if t.txn_type is T.INCOME) - sum(t.amount_paise for t in transactions if t.txn_type is T.REFUND_TO_CUSTOMER)
    expenses = sum(t.amount_paise for t in transactions if t.txn_type is T.EXPENSE) - sum(t.amount_paise for t in transactions if t.txn_type is T.REFUND_FROM_SUPPLIER)
    return (revenue - expenses) / revenue * 100


@pytest.mark.slow
def test_the_samples_trailing_net_margin_stays_between_5_and_10_percent_for_every_end_date():
    ends = [date(2026, 10, 16) + timedelta(days=k) for k in range(367)]
    outside = [(d, m) for d in ends if not 5 <= (m := _margin(sample_story(generate(DemoProfile.TRADERS, d)).transactions)) <= 10]
    assert outside == []


@pytest.mark.parametrize("as_of", [date(2026, 10, 9), date(2026, 11, 2), date(2027, 10, 16)])
def test_the_samples_september_still_builds_stock_and_shows_a_loss(as_of):
    data = sample_story(generate(DemoProfile.TRADERS, as_of))
    year = as_of.year if as_of.month >= 9 else as_of.year - 1
    net, stock = defaultdict(int), defaultdict(int)
    for t in data.transactions:
        key = (t.date.year, t.date.month)
        net[key] += t.amount_paise if t.txn_type is T.INCOME else -t.amount_paise if t.txn_type is T.EXPENSE else 0
        if t.category == "Stock purchases":
            stock[key] += t.amount_paise
    assert net[(year, 9)] < 0 and stock[(year, 9)] > stock[(year, 8)] * 1.2


def test_only_overheads_and_salaries_move_never_stock_purchases_or_revenue():
    base = generate(DemoProfile.TRADERS, date(2026, 11, 2))
    data = sample_story(base)
    total = lambda d, c: sum(t.amount_paise for t in d.transactions if t.category == c)  # noqa: E731
    assert total(base, "Stock purchases") == total(data, "Stock purchases")
    assert sum(t.amount_paise for t in base.transactions if t.txn_type is T.INCOME) == sum(t.amount_paise for t in data.transactions if t.txn_type is T.INCOME)
    emi = lambda d, m: sum(t.amount_paise for t in d.transactions if "EMI" in t.description and t.date.month == m)  # noqa: E731
    assert emi(base, 9) == emi(data, 9)  # the same EMI, split differently


def test_the_trader_sample_pays_five_people_and_one_family_member_stays_out(app, clock):
    clock(date(2026, 11, 2))
    app.inventory._clock = lambda: date(2026, 11, 2)
    signed = app.accounts.sign_up(f"followup-sample{next(_n)}@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("Own", "IN", "INR", BusinessType.RETAIL))
    ctx = app.access.open_business(signed.principal, create_sample(app, signed.principal, "traders"))
    view = app.payroll.month(ctx, "2026-11")
    assert len(view.lines) == 5 and view.not_set_up == () and view.gross_paise == 72_000_00 and view.net_paise == 70_500_00
    family_row = next(s for s in app.admin.staff(ctx) if s.name in FAMILY_STAFF)
    assert family_row.not_on_payroll and family_row.active
    october = app.payroll.month(ctx, "2026-10")
    own = [t for t in app.finance.transactions(ctx) if t.category == "Salaries" and t.date.month == 10]
    assert october.net_paise == sum(t.amount_paise for t in own) and october.unpaid_paise == 0
    assert all(a.txn_id is not None for a in app.payroll._repo(ctx).advances())
