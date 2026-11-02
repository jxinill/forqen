"""Payroll: proration under all three rules, every attendance status, unmarked days, pay changes mid month, advance recovery,
finalise and reopen, payments without double counting, the cash forecast, the CA pack, payslips, alerts, permissions, tenant
isolation and export and deletion."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from itertools import count

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from forqen import data_control
from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.data.repositories import MembershipRepository
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Permission, Role, role_has_permission
from forqen.models.languages import Language
from forqen.modules.admin.models import StaffDraft
from forqen.modules.admin.payroll import (
    STATUTORY_NOTE,
    Advance,
    AdvanceDraft,
    AdvancePlan,
    Attendance,
    ItemKind,
    PaySetup,
    PaySetupDraft,
    PayType,
    Proration,
    advance_balance,
    calculate_pay,
    month_days,
    parse_rupees,
    planned_recovery,
    recovery_for,
)
from forqen.modules.admin.payslip import payslip_message, payslip_pdf
from forqen.modules.finance.ca_pack import PeriodKind, period_containing
from forqen.modules.finance.ca_pack_files import workbook_bytes
from forqen.modules.finance.forecast import Frequency, ItemKind as ForecastKind, PlannedPaymentDraft

TODAY = date(2026, 10, 15)
D = Decimal
_n = count(1)


def setup(amount=30_000_00, *, kind=PayType.MONTHLY, off=(), start=date(2020, 1, 1), n=1) -> PaySetup:
    return PaySetup(n, 1, kind, amount, start, off, "")


def pay(month, marks=None, *, setups=None, proration=Proration.CALENDAR, joined=None):
    return calculate_pay(setups or [setup()], month, marks or dict.fromkeys(month_days(month), Attendance.PRESENT), joined, proration)


def day_marks(month, **changes):
    marks = dict.fromkeys(month_days(month), Attendance.PRESENT)
    for name, status in changes.items():
        marks[date.fromisoformat(f"{month}-{int(name[1:]):02d}")] = status
    return marks


# ------------------------------------------------------------------ proration


@pytest.mark.parametrize("proration", list(Proration))
@pytest.mark.parametrize("month", ["2026-02", "2024-02", "2026-04", "2026-07"])
def test_a_fully_paid_month_is_exactly_the_salary_under_every_rule(proration, month):
    assert pay(month, proration=proration).gross_paise == 30_000_00


@pytest.mark.parametrize("proration, month, expected, days", [
    (Proration.CALENDAR, "2026-02", 28_928_57, "27"),  # 30,000 x 27/28
    (Proration.CALENDAR, "2024-02", 28_965_52, "28"),  # a leap year: 28/29
    (Proration.CALENDAR, "2026-07", 29_032_26, "30"),  # 30/31
    (Proration.CALENDAR, "2026-04", 29_000_00, "29"),
    (Proration.FIXED_30, "2026-02", 29_000_00, "29"),  # 29/30, even in February
    (Proration.FIXED_30, "2026-07", 29_000_00, "29"),  # and in a 31 day month
    (Proration.FIXED_26, "2026-02", 28_846_15, "25"),  # 25/26
    (Proration.FIXED_26, "2026-07", 28_846_15, "25"),
])  # fmt: skip
def test_one_day_absent_under_each_rule(proration, month, expected, days):
    calc = pay(month, day_marks(month, d10=Attendance.ABSENT), proration=proration, setups=[setup(off=(6,))] if proration is Proration.FIXED_26 else None)
    assert calc.gross_paise == expected and calc.paid_days == D(days)


def test_a_weekly_off_is_worth_nothing_and_not_deducted_under_the_26_day_rule():
    month = "2026-07"  # 5 July 2026 is a Sunday
    marks = day_marks(month, d5=Attendance.ABSENT)
    assert pay(month, marks, setups=[setup(off=(6,))], proration=Proration.FIXED_26).gross_paise == 30_000_00


@pytest.mark.parametrize("status, expected", [
    (Attendance.PRESENT, 30_000_00), (Attendance.ABSENT, 29_000_00), (Attendance.HALF_DAY, 29_500_00), (Attendance.PAID_LEAVE, 30_000_00),
    (Attendance.UNPAID_LEAVE, 29_000_00), (Attendance.HOLIDAY, 30_000_00), (Attendance.WEEKLY_OFF, 30_000_00),
])  # fmt: skip
def test_every_status_on_a_monthly_salary(status, expected):
    assert pay("2026-04", day_marks("2026-04", d10=status)).gross_paise == expected


@pytest.mark.parametrize("status, earned", [
    (Attendance.PRESENT, D(1)), (Attendance.ABSENT, D(0)), (Attendance.HALF_DAY, D("0.5")), (Attendance.PAID_LEAVE, D(1)),
    (Attendance.UNPAID_LEAVE, D(0)), (Attendance.HOLIDAY, D(0)), (Attendance.WEEKLY_OFF, D(0)),
])  # fmt: skip
def test_every_status_on_a_daily_wage(status, earned):
    marks = day_marks("2026-04", d10=status)
    calc = pay("2026-04", marks, setups=[setup(500_00, kind=PayType.DAILY)])
    assert calc.paid_days == 29 + earned and calc.gross_paise == int((29 + earned) * 500_00)


def test_half_days_add_up():
    marks = day_marks("2026-04", d1=Attendance.HALF_DAY, d2=Attendance.HALF_DAY, d3=Attendance.HALF_DAY)
    calc = pay("2026-04", marks)
    assert calc.paid_days == D("28.5") and calc.gross_paise == 28_500_00


def test_money_is_whole_paise_and_rounds_half_up():
    calc = pay("2026-07", day_marks("2026-07", d1=Attendance.ABSENT), setups=[setup(10_000_01)])
    assert isinstance(calc.gross_paise, int) and calc.gross_paise == 9_677_43  # 1000001 x 30/31 = 967742.9


def test_pay_change_mid_month_follows_the_effective_dates():
    setups = [setup(30_000_00, start=date(2020, 1, 1), n=1), setup(36_000_00, start=date(2026, 4, 16), n=2)]
    assert pay("2026-04", setups=setups).gross_paise == 33_000_00  # 15 days at each
    assert pay("2026-04", setups=setups).rate_paise == 36_000_00
    assert pay("2026-03", setups=setups).gross_paise == 30_000_00
    assert pay("2026-05", setups=setups).gross_paise == 36_000_00
    absent = pay("2026-04", day_marks("2026-04", d20=Attendance.ABSENT), setups=setups)
    assert absent.gross_paise == 33_000_00 - 1_200_00  # the day lost is at the pay in force that day


def test_days_before_joining_or_before_pay_starts_are_not_paid_and_not_listed():
    assert pay("2026-04", joined=date(2026, 4, 11)).gross_paise == 20_000_00
    calc = calculate_pay([setup(start=date(2026, 4, 11))], "2026-04", {}, None, Proration.CALENDAR)
    assert calc.gross_paise == 20_000_00 and calc.unmarked[0] == date(2026, 4, 11) and len(calc.unmarked) == 20
    assert calculate_pay([setup(start=date(2026, 5, 1))], "2026-04", {}, None, Proration.CALENDAR) is None
    assert calculate_pay([], "2026-04", {}, None, Proration.CALENDAR) is None


def test_days_not_marked_are_never_present_and_a_set_weekly_off_is_not_listed():
    calc = calculate_pay([setup(off=(6,))], "2026-04", {}, None, Proration.CALENDAR)
    assert date(2026, 4, 5) not in calc.unmarked and date(2026, 4, 6) in calc.unmarked and len(calc.unmarked) == 26


# ------------------------------------------------------------------ advances


def advance(amount=10_000_00, *, plan=AdvancePlan.MONTHLY, monthly=2_000_00, given=date(2026, 1, 5), n=1) -> Advance:
    return Advance(n, 1, given, amount, "private", plan, monthly)


def test_balance_is_given_minus_recovered():
    assert advance_balance([advance(), advance(5_000_00, n=2)], 3_000_00) == 12_000_00


def test_recovery_follows_the_plan_and_never_exceeds_the_balance_or_the_gross():
    assert recovery_for([advance()], 0, "2026-04", 30_000_00) == (2_000_00, 8_000_00)
    assert recovery_for([advance()], 9_000_00, "2026-04", 30_000_00) == (1_000_00, 0)  # only the balance
    assert recovery_for([advance(monthly=50_000_00, amount=90_000_00)], 0, "2026-04", 30_000_00) == (30_000_00, 60_000_00)  # only the gross
    assert recovery_for([advance(plan=AdvancePlan.ONE_TIME, monthly=None)], 0, "2026-04", 30_000_00) == (10_000_00, 0)
    assert recovery_for([advance()], 10_000_00, "2026-04", 30_000_00) == (0, 0)
    assert recovery_for([advance()], 0, "2026-04", 30_000_00, 0, 29_000_00) == (1_000_00, 9_000_00)  # net never below zero


def test_an_advance_given_after_the_month_is_not_recovered_in_it():
    assert recovery_for([advance(given=date(2026, 5, 1))], 0, "2026-04", 30_000_00) == (0, 0)


def test_what_was_recovered_pays_off_the_oldest_advance_first():
    older, newer = advance(4_000_00, monthly=1_000_00, n=1), advance(6_000_00, monthly=500_00, given=date(2026, 2, 1), n=2)
    assert planned_recovery([older, newer], 0, "2026-04") == 1_500_00
    assert planned_recovery([older, newer], 4_000_00, "2026-04") == 500_00


@pytest.mark.parametrize("text, expected", [("15,000", 15_000_00), ("₹15000.50", 15_000_50), ("0.01", 1)])
def test_rupees_as_typed(text, expected):
    assert parse_rupees(text) == expected


@pytest.mark.parametrize("text", ["", "0", "-5", "abc", "1.234", "NaN"])
def test_bad_amounts_are_refused(text):
    with pytest.raises(ValidationError):
        parse_rupees(text)


# ------------------------------------------------------------------ permissions in the role table


def test_only_owner_and_accountant_have_payroll_permissions():
    for permission in (Permission.PAYROLL_VIEW, Permission.PAYROLL_EDIT):
        assert role_has_permission(Role.OWNER, permission) and role_has_permission(Role.ACCOUNTANT, permission)
        assert not role_has_permission(Role.ADMIN, permission) and not role_has_permission(Role.VIEWER, permission)


# ------------------------------------------------------------------ through the service


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("pay") / "p.db", demo_mode=False, sign_ups_per_hour=100000))
    services.finance._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"pay{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Pay Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def member(app, ctx, role: Role):
    n = next(_n)
    signed = app.accounts.sign_up(f"pay{role.value}{n}@example.com", role.label, "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Other {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    MembershipRepository(app.db).add(signed.principal.user.id, ctx.business.id, role)
    return app.access.open_business(signed.principal, ctx.business.id)


def person(app, ctx, name="Asha Patil", amount=30_000_00, *, kind=PayType.MONTHLY, off=(), start=date(2026, 1, 1), details=""):
    staff_id = app.admin.add_staff(ctx, StaffDraft(name, "Helper"))
    app.payroll.save_setup(ctx, PaySetupDraft(staff_id, kind, amount, start, off, details))
    return staff_id


def mark_all(app, ctx, staff_id, month="2026-09", status=Attendance.PRESENT):
    for day in month_days(month):
        app.payroll.mark(ctx, staff_id, day, status)


def finalised(app, ctx, month="2026-09", amount=30_000_00, name="Asha Patil"):
    staff_id = person(app, ctx, name, amount)
    mark_all(app, ctx, staff_id, month)
    app.payroll.finalise(ctx, month)
    return staff_id


def actions(app, ctx):
    return [(e.action, e.details) for e in app.businesses.recent_activity(ctx, limit=200)]


def test_unmarked_days_block_finalising_until_marked(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    view = app.payroll.month(ctx, "2026-09")
    assert len(view.blocking) == 30  # September is all past on 15 October
    with pytest.raises(ValidationError, match="30 days not marked"):
        app.payroll.finalise(ctx, "2026-09")
    mark_all(app, ctx, staff_id)
    assert app.payroll.month(ctx, "2026-09").blocking == ()
    app.payroll.finalise(ctx, "2026-09")
    assert app.payroll.month(ctx, "2026-09").finalised


def test_the_owner_can_accept_unmarked_days_as_a_stated_assumption_shown_on_the_payslip(app):
    ctx = business(app)
    person(app, ctx)
    accountant = member(app, ctx, Role.ACCOUNTANT)
    with pytest.raises(PermissionDeniedError, match="Only the Owner"):
        app.payroll.accept_unmarked(accountant, "2026-09")
    assumption = app.payroll.accept_unmarked(ctx, "2026-09")
    assert "30 days not marked counted as paid" in assumption and "Owner" in assumption
    app.payroll.finalise(ctx, "2026-09")
    view = app.payroll.month(ctx, "2026-09")
    assert view.assumption == assumption and view.net_paise == 30_000_00
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(payslip_pdf(view.lines[0], "2026-09", ctx.business, view.proration, view.assumption))).pages)
    assert "counted as paid" in " ".join(text.split())


def test_new_unmarked_days_after_acceptance_block_again(app):
    ctx = business(app)
    person(app, ctx)
    app.payroll.accept_unmarked(ctx, "2026-09")
    other = person(app, ctx, "Second Person")
    assert {name for name, _ in app.payroll.month(ctx, "2026-09").blocking} == {"Second Person"}
    assert other


def test_a_future_day_cannot_be_marked_and_a_future_month_cannot_be_finalised(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    with pytest.raises(ValidationError):
        app.payroll.mark(ctx, staff_id, TODAY + timedelta(days=1), Attendance.PRESENT)
    with pytest.raises(ValidationError, match="not started"):
        app.payroll.finalise(ctx, "2026-11")


def test_additions_deductions_and_recovery_make_the_net(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 10_000_00, "Medical", AdvancePlan.MONTHLY, 2_000_00))
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.ADDITION, "Overtime", 1_000_00)
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.DEDUCTION, "Uniform", 500_00)
    mark_all(app, ctx, staff_id)
    app.payroll.mark(ctx, staff_id, date(2026, 9, 10), Attendance.ABSENT)
    line = app.payroll.month(ctx, "2026-09").lines[0]
    assert (line.gross_paise, line.additions_paise, line.deductions_paise, line.advance_recovered_paise, line.net_paise, line.advance_balance_paise) == (
        29_000_00, 1_000_00, 500_00, 2_000_00, 27_500_00, 8_000_00)  # fmt: skip
    app.payroll.finalise(ctx, "2026-09")
    assert app.payroll.advance_balances(ctx)[0].balance_paise == 8_000_00
    assert app.payroll.month(ctx, "2026-10").lines[0].advance_recovered_paise == 2_000_00


def test_deductions_above_pay_block_finalising(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    mark_all(app, ctx, staff_id)
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.DEDUCTION, "Damage", 40_000_00)
    with pytest.raises(ValidationError, match="more than the pay"):
        app.payroll.finalise(ctx, "2026-09")


def test_finalising_locks_the_figures_and_reopening_is_explicit_and_logged(app):
    ctx = business(app)
    staff_id = finalised(app, ctx)
    app.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, 99_000_00, date(2026, 10, 1)))
    assert app.payroll.month(ctx, "2026-09").net_paise == 30_000_00  # the snapshot does not move
    for change in (lambda: app.payroll.mark(ctx, staff_id, date(2026, 9, 1), Attendance.ABSENT),
                   lambda: app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.ADDITION, "Bonus", 100),
                   lambda: app.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, 1_00, date(2026, 9, 5))),
                   lambda: app.payroll.finalise(ctx, "2026-09")):  # fmt: skip
        with pytest.raises(ValidationError, match="finalised"):
            change()
    app.payroll.reopen(ctx, "2026-09")
    assert not app.payroll.month(ctx, "2026-09").finalised
    app.payroll.mark(ctx, staff_id, date(2026, 9, 1), Attendance.ABSENT)
    assert app.payroll.month(ctx, "2026-09").net_paise == 29_000_00
    logged = [a for a, _ in actions(app, ctx)]
    assert "payroll.finalised" in logged and "payroll.reopened" in logged


def test_an_earlier_month_cannot_be_reopened_under_a_later_finalised_one(app):
    ctx = business(app)
    staff_id = finalised(app, ctx)
    for day in month_days("2026-08"):
        app.payroll.mark(ctx, staff_id, day, Attendance.PRESENT)
    app.payroll.finalise(ctx, "2026-08")
    with pytest.raises(ValidationError, match="Reopen it first"):
        app.payroll.reopen(ctx, "2026-08")


def test_the_activity_log_never_carries_an_amount_or_a_reason(app):
    ctx = business(app)
    staff_id = person(app, ctx, details="UPI asha@upi")
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 12_345_00, "Very private reason", AdvancePlan.ONE_TIME))
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.ADDITION, "Bonus label", 777_00)
    mark_all(app, ctx, staff_id)
    app.payroll.finalise(ctx, "2026-09")
    app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    text = " ".join(d for a, d in actions(app, ctx) if a.startswith("payroll."))
    for secret in ("12,345", "Very private", "asha@upi", "30,000", "777", "Bonus label"):
        assert secret not in text


# ------------------------------------------------------------------ payments


def salary_txns(app, ctx):
    return [t for t in app.finance.transactions(ctx) if t.category == "Salaries"]


def test_payment_for_everyone_creates_one_expense_that_names_nobody(app):
    ctx = business(app)
    finalised(app, ctx)
    second = person(app, ctx, "Second Person", 20_000_00)
    app.payroll.reopen(ctx, "2026-09")
    mark_all(app, ctx, second)
    app.payroll.finalise(ctx, "2026-09")
    app.payroll.record_payment(ctx, "2026-09", day=TODAY, method="UPI")
    txns = salary_txns(app, ctx)
    assert len(txns) == 1 and txns[0].amount_paise == 50_000_00 and txns[0].date == TODAY
    assert "Asha" not in txns[0].description + txns[0].counterparty and "Second" not in txns[0].description + txns[0].counterparty
    view = app.payroll.month(ctx, "2026-09")
    assert view.unpaid_paise == 0 and {p.method for x in view.lines for p in x.payments} == {"UPI"}
    with pytest.raises(ValidationError, match="Nothing is left"):
        app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    assert len(salary_txns(app, ctx)) == 1


def test_payment_per_person_and_then_the_rest(app):
    ctx = business(app)
    one = finalised(app, ctx)
    second = person(app, ctx, "Second Person", 20_000_00)
    app.payroll.reopen(ctx, "2026-09")
    mark_all(app, ctx, second)
    app.payroll.finalise(ctx, "2026-09")
    app.payroll.record_payment(ctx, "2026-09", staff_ids=[one], day=TODAY)
    assert app.payroll.month(ctx, "2026-09").unpaid_paise == 20_000_00
    app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    assert sorted(t.amount_paise for t in salary_txns(app, ctx)) == [20_000_00, 30_000_00]


def test_payment_needs_a_finalised_month(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    mark_all(app, ctx, staff_id)
    with pytest.raises(ValidationError, match="Finalise"):
        app.payroll.record_payment(ctx, "2026-09", day=TODAY)


def add_expense(app, ctx, amount="30000", day=date(2026, 9, 30), category="Salaries", description="Salary paid"):
    app.finance.add_transaction(ctx, {"date": f"{day:%d/%m/%Y}", "type": "Expense", "amount": amount, "category": category, "description": description,
                                      "counterparty": "Bank"}, save_anyway=True)  # fmt: skip


def test_a_matching_transaction_is_suggested_never_linked_and_blocks_a_second_payment(app):
    ctx = business(app)
    finalised(app, ctx)
    add_expense(app, ctx)
    assert app.payroll.month(ctx, "2026-09").unpaid_paise == 30_000_00  # not linked by itself
    found = app.payroll.suggestions(ctx, "2026-09")
    assert len(found) == 1
    with pytest.raises(ValidationError, match="Link it instead"):
        app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    app.payroll.accept_link(ctx, "2026-09", found[0].transaction.id, found[0].staff_ids)
    assert app.payroll.month(ctx, "2026-09").unpaid_paise == 0
    assert len(salary_txns(app, ctx)) == 1
    assert app.payroll.suggestions(ctx, "2026-09") == []


def test_a_transaction_links_once(app):
    ctx = business(app)
    finalised(app, ctx)
    add_expense(app, ctx)
    t = app.payroll.suggestions(ctx, "2026-09")[0]
    app.payroll.accept_link(ctx, "2026-09", t.transaction.id, t.staff_ids)
    with pytest.raises(ValidationError):
        app.payroll.accept_link(ctx, "2026-09", t.transaction.id, t.staff_ids)  # nothing is left to pay
    assert len({p.txn_id for x in app.payroll.month(ctx, "2026-09").lines for p in x.payments}) == 1


def test_a_rejected_suggestion_stays_away_and_a_wrong_amount_is_refused(app):
    ctx = business(app)
    staff_id = finalised(app, ctx)
    add_expense(app, ctx)
    add_expense(app, ctx, amount="1234", description="Salary part")
    first = app.payroll.suggestions(ctx, "2026-09")[0]
    wrong = next(t for t in salary_txns(app, ctx) if t.amount_paise == 1_234_00)
    with pytest.raises(ValidationError, match="amount"):
        app.payroll.accept_link(ctx, "2026-09", wrong.id, [staff_id])
    app.payroll.reject_link(ctx, "2026-09", first.transaction.id)
    assert app.payroll.suggestions(ctx, "2026-09") == []
    app.payroll.record_payment(ctx, "2026-09", day=TODAY)  # it is something else, so this is no double count


def test_a_separate_payment_can_be_stated(app):
    ctx = business(app)
    finalised(app, ctx)
    add_expense(app, ctx)
    app.payroll.record_payment(ctx, "2026-09", day=TODAY, ignore_matches=True)
    assert app.payroll.month(ctx, "2026-09").unpaid_paise == 0


def test_removing_a_created_payment_deletes_its_expense_and_a_linked_one_stays(app):
    ctx = business(app)
    finalised(app, ctx)
    with pytest.raises(ValidationError):
        app.payroll.record_payment(ctx, "2026-09", day=date(2030, 1, 1))
    txn = app.payroll.record_payment(ctx, "2026-09", day=TODAY)[0]
    with pytest.raises(ValidationError, match="Remove them first"):
        app.payroll.reopen(ctx, "2026-09")
    app.payroll.remove_payment(ctx, "2026-09", txn)
    assert salary_txns(app, ctx) == [] and app.payroll.month(ctx, "2026-09").unpaid_paise == 30_000_00
    add_expense(app, ctx)
    s = app.payroll.suggestions(ctx, "2026-09")[0]
    app.payroll.accept_link(ctx, "2026-09", s.transaction.id, s.staff_ids)
    app.payroll.remove_payment(ctx, "2026-09", s.transaction.id)
    assert len(salary_txns(app, ctx)) == 1


def test_deleting_the_transaction_in_finance_makes_it_unpaid_again(app):
    ctx = business(app)
    finalised(app, ctx)
    txn = app.payroll.record_payment(ctx, "2026-09", day=TODAY)[0]
    batch = next(t.batch_id for t in app.finance.transactions(ctx) if t.id == txn)
    app.finance.delete_import(ctx, batch)
    assert app.payroll.month(ctx, "2026-09").unpaid_paise == 30_000_00


# ------------------------------------------------------------------ cash forecast


def forecast(app, ctx, horizon=60):
    app.forecast.enter_balance(ctx, bank_paise=5_00_000_00, cash_paise=0)
    return app.forecast.forecast(ctx, horizon, include_everyday=True)


def test_planned_salaries_alone_are_counted_when_payroll_is_not_set_up(app):
    ctx = business(app)
    app.forecast.add_planned(ctx, PlannedPaymentDraft("Salaries", 50_000_00, Frequency.MONTHLY, date(2026, 10, 30), "Salaries"))
    f = forecast(app, ctx)
    assert [i.kind for i in f.items if i.amount_paise == 50_000_00] == [ForecastKind.PLANNED, ForecastKind.PLANNED]


@pytest.mark.parametrize("category, name", [("Salaries", "Salaries"), ("Staff wages", "Staff wages"), ("", "Salaries"), ("", "Monthly wages")])
def test_payroll_replaces_a_planned_salary_payment_never_both(app, category, name):
    ctx = business(app)
    person(app, ctx)
    app.forecast.add_planned(ctx, PlannedPaymentDraft(name, 50_000_00, Frequency.MONTHLY, date(2026, 10, 30), category))
    app.forecast.add_planned(ctx, PlannedPaymentDraft("Rent", 9_000_00, Frequency.MONTHLY, date(2026, 10, 20), "Rent"))
    f = forecast(app, ctx)
    assert not [i for i in f.items if i.amount_paise == 50_000_00]
    assert len([i for i in f.items if i.label == "Rent"]) == 2  # other planned payments stay
    pay_items = [i for i in f.items if i.kind is ForecastKind.PAYROLL]
    assert [(i.day, i.amount_paise) for i in pay_items] == [(date(2026, 10, 31), 30_000_00), (date(2026, 11, 30), 30_000_00)]
    assert all("projected from pay setup" in i.label for i in pay_items)


def test_the_forecast_shows_a_finalised_month_as_finalised_and_a_paid_one_not_at_all(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    mark_all(app, ctx, staff_id, "2026-09")
    for day in month_days("2026-10"):
        if day <= TODAY:
            app.payroll.mark(ctx, staff_id, day, Attendance.PRESENT)
    app.payroll.finalise(ctx, "2026-10")
    f = forecast(app, ctx, 30)
    assert [i.label for i in f.items if i.kind is ForecastKind.PAYROLL] == ["Salaries, finalised payroll"]
    txn = app.payroll.record_payment(ctx, "2026-10", day=TODAY)
    assert txn and not [i for i in forecast(app, ctx, 30).items if i.kind is ForecastKind.PAYROLL and i.day.month == 10]


def test_past_salaries_are_not_everyday_spending_once_payroll_is_set_up(app):
    ctx = business(app)
    person(app, ctx)
    add_expense(app, ctx, amount="30000", day=date(2026, 9, 30))
    f = forecast(app, ctx, 30)
    assert f.everyday is None or sum(f.everyday.spending_by_weekday) == 0


def test_the_projection_takes_advance_recovery_off(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 3_000_00, "", AdvancePlan.MONTHLY, 2_000_00))
    due = app.payroll.outlook(ctx, TODAY, date(2026, 12, 31)).due
    assert [d.amount_paise for d in due] == [28_000_00, 29_000_00, 30_000_00]


def test_any_finance_viewer_sees_the_same_forecast_total_but_no_individual_pay(app):
    ctx = business(app)
    person(app, ctx)
    viewer = member(app, ctx, Role.VIEWER)
    app.forecast.enter_balance(ctx, bank_paise=1_00_000_00, cash_paise=0)
    assert app.forecast.forecast(viewer, 30).lowest.closing_paise == app.forecast.forecast(ctx, 30).lowest.closing_paise
    assert app.payroll.outlook(viewer, TODAY, TODAY + timedelta(days=30)).due


# ------------------------------------------------------------------ CA pack


def pack(app, ctx, day=date(2026, 9, 15)):
    return app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, day))


def test_the_ca_pack_has_a_salary_register_reconciled_to_finance(app):
    ctx = business(app)
    finalised(app, ctx)
    add_expense(app, ctx)
    s = app.payroll.suggestions(ctx, "2026-09")[0]
    app.payroll.accept_link(ctx, "2026-09", s.transaction.id, s.staff_ids)
    built = pack(app, ctx)
    assert [(x.staff_name, x.net_paise, x.paid_on) for x in built.salary_register] == [("Asha Patil", 30_000_00, date(2026, 9, 30))]
    row = next(r for r in built.reconciliation if r.sheet == "Salary register")
    assert (row.pack_value, row.app_value, row.difference) == (30_000_00, 30_000_00, 0)
    book = load_workbook(io.BytesIO(workbook_bytes(built)))
    assert "Salary register" in book.sheetnames
    cells = [c.value for r in book["Salary register"].iter_rows() for c in r]
    assert "Asha Patil" in cells


def test_a_difference_in_the_reconciliation_is_shown(app):
    ctx = business(app)
    finalised(app, ctx)
    add_expense(app, ctx, amount="31000", category="Staff wages", description="Wages")
    row = next(r for r in pack(app, ctx).reconciliation if r.sheet == "Salary register")
    assert row.difference == -1_000_00
    cells = [c.value for r in load_workbook(io.BytesIO(workbook_bytes(pack(app, ctx))))["Reconciliation"].iter_rows() for c in r]
    assert "Net salaries and advances given, against Finance salary expenses" in cells


def test_no_salary_register_without_payroll_or_without_the_permission(app, monkeypatch):
    ctx = business(app)
    assert pack(app, ctx).salary_register is None
    assert "Salary register" not in load_workbook(io.BytesIO(workbook_bytes(pack(app, ctx)))).sheetnames
    finalised(app, ctx)
    from forqen.models.identity import ROLE_PERMISSIONS

    monkeypatch.setitem(ROLE_PERMISSIONS, Role.ACCOUNTANT, ROLE_PERMISSIONS[Role.ACCOUNTANT] - {Permission.PAYROLL_VIEW})
    built = pack(app, member(app, ctx, Role.ACCOUNTANT))
    assert built.salary_register is None and not [r for r in built.reconciliation if r.sheet == "Salary register"]


# ------------------------------------------------------------------ payslip


def slip_text(app, ctx, month="2026-09"):
    view = app.payroll.month(ctx, month)
    data = payslip_pdf(view.lines[0], month, ctx.business, view.proration, view.assumption)
    assert data.startswith(b"%PDF")
    return " ".join("".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages).split())


def test_the_payslip_has_every_figure(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 5_000_00, "Do not print this", AdvancePlan.MONTHLY, 1_000_00))
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.ADDITION, "Overtime", 2_000_00)
    app.payroll.add_item(ctx, "2026-09", staff_id, ItemKind.DEDUCTION, "Uniform", 500_00)
    mark_all(app, ctx, staff_id)
    app.payroll.mark(ctx, staff_id, date(2026, 9, 10), Attendance.ABSENT)
    app.payroll.finalise(ctx, "2026-09")
    app.payroll.record_payment(ctx, "2026-09", day=TODAY, method="UPI")
    text = slip_text(app, ctx)
    for expected in (ctx.business.name, "September 2026", "Asha Patil", "Paid days", "29", "calendar days in the month", "₹29,000", "Overtime", "₹2,000", "Uniform",
                     "₹500", "Advance recovered", "₹1,000", "Advance balance remaining: ₹4,000", "Net pay", "₹29,500", "15 Oct 2026", "UPI", STATUTORY_NOTE):  # fmt: skip
        assert expected in text, expected
    assert "Do not print this" not in text


def test_the_payslip_states_the_rule_chosen_by_the_owner(app):
    ctx = business(app)
    app.payroll.save_settings(ctx, Proration.FIXED_26, None)
    finalised(app, ctx)
    assert "fixed 26 day month" in slip_text(app, ctx)
    assert app.payroll.settings(ctx)[:2] == (Proration.FIXED_26, False)


def test_the_default_rule_is_labelled_and_a_finalised_month_keeps_its_rule(app):
    ctx = business(app)
    assert app.payroll.settings(ctx)[:2] == (Proration.CALENDAR, True)
    finalised(app, ctx)
    app.payroll.save_settings(ctx, Proration.FIXED_30, None)
    assert app.payroll.month(ctx, "2026-09").proration is Proration.CALENDAR
    assert app.payroll.month(ctx, "2026-10").proration is Proration.FIXED_30


def test_only_the_owner_chooses_the_rule(app):
    ctx = business(app)
    with pytest.raises(PermissionDeniedError, match="Only the Owner"):
        app.payroll.save_settings(member(app, ctx, Role.ACCOUNTANT), Proration.FIXED_30, None)


@pytest.mark.parametrize("language, word", [(Language.ENGLISH, "payslip"), (Language.HINDI, "सैलरी"), (Language.HINGLISH, "salary slip"), (Language.GUJARATI, "સેલરી")])
def test_the_whatsapp_message_in_each_language(app, language, word):
    ctx = business(app)
    finalised(app, ctx)
    app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    message = payslip_message(language, app.payroll.month(ctx, "2026-09").lines[0], "2026-09", ctx.business.name)
    assert word in message and "Asha Patil" in message and "₹30,000" in message and "15 Oct 2026" in message


# ------------------------------------------------------------------ permissions


@pytest.mark.parametrize("role", [Role.ADMIN, Role.VIEWER])
def test_admin_and_viewer_cannot_see_pay(app, role):
    ctx = business(app)
    staff_id = finalised(app, ctx)
    other = member(app, ctx, role)
    assert [s.name for s in app.admin.staff(other)] == ["Asha Patil"]  # staff stay visible
    for call in (lambda: app.payroll.month(other, "2026-09"), lambda: app.payroll.setups(other), lambda: app.payroll.advance_balances(other),
                 lambda: app.payroll.settings(other), lambda: app.payroll.suggestions(other, "2026-09")):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            call()
    for call in (lambda: app.payroll.save_setup(other, PaySetupDraft(staff_id, PayType.MONTHLY, 1_00, TODAY)), lambda: app.payroll.finalise(other, "2026-08"),
                 lambda: app.payroll.reopen(other, "2026-09"), lambda: app.payroll.record_payment(other, "2026-09", day=TODAY),
                 lambda: app.payroll.add_advance(other, AdvanceDraft(staff_id, TODAY, 1_00, "", AdvancePlan.ONE_TIME))):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            call()
    assert app.payroll.register(other, date(2026, 9, 1), date(2026, 9, 30)) is None
    assert app.payroll.attendance_sheet(other, TODAY)[0].name == "Asha Patil"  # attendance has no amounts


def test_the_accountant_can_run_payroll(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    accountant = member(app, ctx, Role.ACCOUNTANT)
    mark_all(app, accountant, staff_id)
    app.payroll.finalise(accountant, "2026-09")
    app.payroll.record_payment(accountant, "2026-09", day=TODAY)
    assert app.payroll.month(accountant, "2026-09").unpaid_paise == 0


def test_an_admin_marks_attendance_and_a_viewer_cannot(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.mark(member(app, ctx, Role.ADMIN), staff_id, TODAY, Attendance.HALF_DAY)
    assert app.payroll.attendance_sheet(ctx, TODAY)[0].status is Attendance.HALF_DAY
    with pytest.raises(PermissionDeniedError):
        app.payroll.mark(member(app, ctx, Role.VIEWER), staff_id, TODAY, Attendance.PRESENT)


def test_marking_can_be_cleared_back_to_not_marked(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.mark(ctx, staff_id, TODAY, Attendance.PRESENT)
    app.payroll.mark(ctx, staff_id, TODAY, None)
    row = app.payroll.attendance_sheet(ctx, TODAY)[0]
    assert row.status is None and row.label == "Not marked"


def test_a_staff_member_with_payroll_records_cannot_be_deleted(app):
    ctx = business(app)
    staff_id = person(app, ctx)
    with pytest.raises(ValidationError, match="inactive"):
        app.admin.delete_staff(ctx, staff_id)


# ------------------------------------------------------------------ alerts


def rules(app, ctx, rule):
    return [a for a in app.alerts.view(ctx).active if a.rule_id == rule]


def at(app, day):
    app.finance._clock = lambda: day


@pytest.fixture
def clock(app):
    yield lambda day: at(app, day)
    at(app, TODAY)


def test_salaries_due_in_3_days_gives_the_total_only_and_only_to_payroll_viewers(app, clock):
    ctx = business(app)
    person(app, ctx)
    person(app, ctx, "Second Person", 20_000_00)
    clock(date(2026, 10, 27))
    assert rules(app, ctx, "admin.salaries_due") == []
    clock(date(2026, 10, 28))
    alert = rules(app, ctx, "admin.salaries_due")[0]
    assert alert.title == "Salaries due in 3 days" and dict(alert.figures)["Total"] == "₹50,000" and alert.private
    assert "Asha" not in str(alert.figures) and alert.severity.name == "IMPORTANT"
    assert rules(app, member(app, ctx, Role.ADMIN), "admin.salaries_due") == []


def test_attendance_not_marked_for_yesterday_once_per_day_visible_to_admin_view(app, clock):
    ctx = business(app)
    assert rules(app, ctx, "admin.attendance_unmarked") == []  # payroll and attendance not in use
    app.admin.add_staff(ctx, StaffDraft("Unused"))
    assert rules(app, ctx, "admin.attendance_unmarked") == []
    staff_id = person(app, ctx)
    alerts = rules(app, ctx, "admin.attendance_unmarked")
    assert len(alerts) == 1 and alerts[0].severity.name == "INFO" and alerts[0].key.endswith((TODAY - timedelta(days=1)).isoformat())
    assert len(rules(app, member(app, ctx, Role.VIEWER), "admin.attendance_unmarked")) == 1
    clock(TODAY + timedelta(days=1))
    assert rules(app, ctx, "admin.attendance_unmarked")[0].key.endswith(TODAY.isoformat())
    clock(TODAY)
    for sid in (s.id for s in app.admin.staff(ctx)):
        app.payroll.mark(ctx, sid, TODAY - timedelta(days=1), Attendance.PRESENT)
    assert rules(app, ctx, "admin.attendance_unmarked") == []
    assert staff_id


def test_a_set_weekly_off_yesterday_needs_no_mark(app):
    ctx = business(app)
    person(app, ctx, off=((TODAY - timedelta(days=1)).weekday(),))
    assert rules(app, ctx, "admin.attendance_unmarked") == []


def test_advance_unrecovered_for_3_months_for_payroll_viewers_only(app, clock):
    ctx = business(app)
    staff_id = person(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 7, 16), 5_000_00, "x", AdvancePlan.MONTHLY, 1_000_00))
    assert rules(app, ctx, "admin.advances_stale") == []
    clock(date(2026, 10, 16))
    alert = rules(app, ctx, "admin.advances_stale")[0]
    assert alert.severity.name == "INFO" and alert.private and dict(alert.figures)["Asha Patil"] == "₹5,000"
    assert rules(app, member(app, ctx, Role.ADMIN), "admin.advances_stale") == []


# ------------------------------------------------------------------ tenant isolation, export and deletion


def test_one_business_never_sees_anothers_payroll(app):
    one, other = business(app), business(app)
    staff_id = finalised(app, one)
    app.payroll.add_advance(one, AdvanceDraft(staff_id, date(2026, 8, 1), 1_000_00, "x", AdvancePlan.ONE_TIME))
    assert app.payroll.month(other, "2026-09").lines == () and app.payroll.setups(other) == [] and app.payroll.advance_balances(other) == []
    assert app.payroll.attendance_sheet(other, date(2026, 9, 1)) == []
    assert not app.payroll.outlook(other, TODAY, TODAY).set_up
    for call in (lambda: app.payroll.mark(other, staff_id, TODAY, Attendance.PRESENT), lambda: app.payroll.save_setup(other, PaySetupDraft(staff_id, PayType.DAILY, 1_00, TODAY)),
                 lambda: app.payroll.add_advance(other, AdvanceDraft(staff_id, TODAY, 1_00, "", AdvancePlan.ONE_TIME))):  # fmt: skip
        with pytest.raises(NotFoundError):
            call()
    theirs = next(t.id for t in [*app.finance.transactions(one)] or [type("T", (), {"id": 0})])
    with pytest.raises(NotFoundError):
        app.payroll.remove_payment(other, "2026-09", theirs)


def test_export_has_payroll_for_payroll_viewers_only_and_deletion_removes_it(app, monkeypatch):
    from forqen.models.identity import ROLE_PERMISSIONS

    ctx = business(app)
    staff_id = finalised(app, ctx)
    app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 1_000_00, "Export reason", AdvancePlan.ONE_TIME))
    names = zipfile.ZipFile(io.BytesIO(data_control.export_business(app, ctx))).namelist()
    assert {"admin_pay_setups.csv", "admin_attendance.csv", "admin_advances.csv", "admin_payroll_lines.csv"} <= set(names)
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.OWNER, ROLE_PERMISSIONS[Role.OWNER] - {Permission.PAYROLL_VIEW})
    fewer = zipfile.ZipFile(io.BytesIO(data_control.export_business(app, ctx))).namelist()
    assert not [n for n in fewer if n.startswith(("admin_pay", "admin_attendance", "admin_advance"))]
    monkeypatch.undo()
    app.payroll.record_payment(ctx, "2026-09", day=TODAY)
    bid = ctx.business.id
    data_control.delete_business(app, ctx, ctx.business.name)
    with app.db.transaction() as conn:
        for table in ("admin_pay_setups", "admin_attendance", "admin_advances", "admin_payroll_lines", "admin_payroll_payments", "admin_payroll_months",
                      "admin_payroll_items", "admin_payroll_settings", "admin_payroll_dismissed"):  # fmt: skip
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ?", (bid,)).fetchone()[0] == 0  # noqa: S608
