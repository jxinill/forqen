"""Sample payroll: three finalised months that come to exactly the sample's salary transactions, linked to them, with no
headline figure changed and no phone or bank numbers."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.demo import loader
from forqen.errors import ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.modules.admin.payroll import Attendance, month_key
from forqen.modules.finance.ca_pack import PeriodKind, period_containing
from forqen.samples import create_sample
from forqen.services.salary_payments import is_salary_category

DATES = (date(2026, 11, 1), date(2027, 3, 18))
KINDS = ("traders", "restaurant")
PEOPLE = {"traders": 3, "restaurant": 8}


@pytest.fixture(scope="module", params=DATES, ids=str)
def world(request, tmp_path_factory):
    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("sp") / "s.db", demo_mode=False))
    app.finance._clock = lambda: request.param
    app.inventory._clock = lambda: request.param
    signed = app.accounts.sign_up("samples@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("Own", "IN", "INR", BusinessType.RETAIL))
    with_payroll = {k: app.access.open_business(signed.principal, create_sample(app, signed.principal, k)) for k in KINDS}
    mp = pytest.MonkeyPatch()
    mp.setattr(loader, "payroll_demo", lambda *a: None)
    without = {k: app.access.open_business(signed.principal, create_sample(app, signed.principal, k)) for k in KINDS}
    mp.undo()
    return app, with_payroll, without, request.param


def _headlines(app, ctx):
    totals = app.finance.overview(ctx).totals
    f = app.forecast.forecast(ctx, 30)
    return {"revenue": totals.revenue_paise, "expenses": totals.expenses_paise, "profit": totals.net_profit_paise, "stock": app.inventory.overview(ctx).summary.stock_value_paise,
            "transactions": totals.transaction_count, "forecast_low": f.lowest.closing_paise, "forecast_day": f.lowest.day,
            "forecast_end": f.days[-1].closing_paise, "receivables": app.finance.receivables_at(ctx, app.finance.today()).outstanding_paise}  # fmt: skip


@pytest.mark.parametrize("kind", KINDS)
def test_no_headline_figure_changes(world, kind):
    app, samples, without, _ = world
    assert _headlines(app, samples[kind]) == _headlines(app, without[kind])


@pytest.mark.parametrize("kind", KINDS)
def test_three_finalised_months_match_the_salary_transactions_exactly_and_are_linked(world, kind):
    app, samples, _, _ = world
    ctx = samples[kind]
    months = [r["month"] for r in app.payroll._repo(ctx).month_rows() if r["status"] == "finalised"]
    assert len(months) == 3
    txns = [t for t in app.finance.transactions(ctx) if is_salary_category(t.category)]
    for month in months:
        view = app.payroll.month(ctx, month)
        own = [t for t in txns if month_key(t.date) == month]
        assert view.net_paise == sum(t.amount_paise for t in own) and own, month
        assert view.unpaid_paise == 0 and len(view.lines) == PEOPLE[kind]
        assert {p.txn_id for x in view.lines for p in x.payments} == {t.id for t in own}


@pytest.mark.parametrize("kind", KINDS)
def test_recovery_runs_and_two_advances_are_being_recovered(world, kind):
    app, samples, _, _ = world
    balances = app.payroll.advance_balances(samples[kind])
    assert len(balances) == 2 and all(0 < b.balance_paise < b.given_paise for b in balances)
    assert all(b.recovered_paise == 3 * b.advances[0].monthly_paise for b in balances)


@pytest.mark.parametrize("kind", KINDS)
def test_attendance_has_occasional_absences_and_half_days_and_nothing_after_yesterday(world, kind):
    app, samples, _, today = world
    repo = app.payroll._repo(samples[kind])
    marks = repo.attendance(date(2020, 1, 1), date(2030, 1, 1))
    statuses = [a for days in marks.values() for a in days.values()]
    assert Attendance.ABSENT in statuses and Attendance.HALF_DAY in statuses
    assert statuses.count(Attendance.PRESENT) > 10 * (statuses.count(Attendance.ABSENT) + statuses.count(Attendance.HALF_DAY))
    assert max(d for days in marks.values() for d in days) < today


@pytest.mark.parametrize("kind", KINDS)
def test_no_phone_or_bank_numbers(world, kind):
    app, samples, _, _ = world
    ctx = samples[kind]
    assert not [s.phone for s in app.admin.staff(ctx) if s.phone]
    assert not [s.payment_details for s in app.payroll.setups(ctx) if s.payment_details]


def test_the_forecast_uses_payroll_not_the_planned_salaries(world):
    app, samples, _, _ = world
    for ctx in samples.values():
        items = app.forecast.forecast(ctx, 60).items
        assert [i for i in items if i.kind.value == "payroll"]
        assert not [i for i in items if i.kind.value == "planned" and i.label in ("Salaries", "Staff wages")]


def test_the_ca_pack_salary_register_reconciles_for_a_payroll_month(world):
    app, samples, _, _ = world
    for ctx in samples.values():
        month = app.payroll._repo(ctx).month_rows()[-1]["month"]
        built = app.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, date.fromisoformat(f"{month}-15")))
        row = next(r for r in built.reconciliation if r.sheet == "Salary register")
        assert row.difference == 0 and row.pack_value > 0


def test_a_sample_refuses_payroll_changes(world):
    app, samples, _, today = world
    ctx = samples["traders"]
    staff = app.admin.staff(ctx)[0]
    with pytest.raises(ValidationError, match="sample"):
        app.payroll.mark(ctx, staff.id, today, Attendance.ABSENT)
