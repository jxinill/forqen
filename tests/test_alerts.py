"""Alerts: every rule fires exactly at its threshold and not below it, no low-stock alert without a reorder level,
stable keys without duplicates, resolving by itself, snooze and dismiss (and coming back on a material change), rules
turned off, edited thresholds, permissions per module, tenant isolation, results kept until the data changes, and
Admin titles never sent to an AI provider."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from forqen.errors import NotFoundError, PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Permission
from forqen.modules.admin.models import TaskDraft
from forqen.modules.finance.bills import BillCategory, BillDraft
from forqen.modules.finance.followups import FollowUpDraft, FollowUpKind
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.models import InvoiceDraft
from forqen.modules.inventory.alert_rules import inventory_alerts
from forqen.modules.sales import calculations as sales_calc
from forqen.services.alerts import Severity

TODAY = date(2026, 10, 31)
CLOCK = [TODAY]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("alerts") / "alerts.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: CLOCK[0]
        services.inventory._clock = lambda: CLOCK[0]
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


@pytest.fixture(autouse=True)
def _today():
    CLOCK[0] = TODAY
    yield
    CLOCK[0] = TODAY


_n = iter(range(1000))


def business(app, rows=()):
    n = next(_n)
    signed = app.accounts.sign_up(f"alerts{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Alerts Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    if rows:
        report = validate_rows([{"row": i + 2, **r} for i, r in enumerate(rows)], ParseOptions(today=TODAY), app.finance.existing_records(ctx))
        app.finance.import_transactions(ctx, build_plan(report, [i + 2 for i in range(len(rows))], source_name="bank.csv"))
    return ctx


def keys(app, ctx, rule=None):
    return [a.key for a in app.alerts.view(ctx).active if rule is None or a.rule_id == rule]


def expense(day: date, rupees: str, category: str, desc: str = "") -> dict:
    return {"date": f"{day:%d/%m/%Y}", "type": "Expense", "amount": rupees, "category": category, "description": desc or category}


def bill(app, ctx, number, due: date, amount=1_000_00, supplier="Om Wholesale"):
    return app.finance.add_bill(ctx, BillDraft(supplier, number, min(due, TODAY) - timedelta(days=5), due, amount, BillCategory.OTHER))


# ---------------------------------------------------------------------------------------------------- thresholds


def test_a_customer_alert_starts_at_30_days_overdue_and_steps_at_60_and_90(app):
    ctx = business(app)
    app.finance.create_invoice(ctx, InvoiceDraft("A-1", "Asha Traders", TODAY - timedelta(days=60), TODAY - timedelta(days=30), 5_000_00))
    app.finance.create_invoice(ctx, InvoiceDraft("B-1", "Bina Stores", TODAY - timedelta(days=60), TODAY - timedelta(days=29), 5_000_00))
    app.finance.create_invoice(ctx, InvoiceDraft("C-1", "Chetan & Co", TODAY - timedelta(days=120), TODAY - timedelta(days=90), 5_000_00))
    alerts = {a.title.split(":")[0]: a for a in app.alerts.view(ctx).active if a.rule_id == "finance.overdue_customer"}
    assert set(alerts) == {"Asha Traders", "Chetan & Co"}  # 30 days: yes; 29 days: not yet
    assert dict(alerts["Asha Traders"].figures)["Threshold crossed"] == "30 days"
    assert dict(alerts["Chetan & Co"].figures)["Threshold crossed"] == "90 days"
    assert alerts["Asha Traders"].severity is Severity.IMPORTANT and alerts["Asha Traders"].link[0] == "finance-collections"


def test_bills_overdue_are_urgent_and_due_soon_means_within_3_days(app):
    ctx = business(app)
    bill(app, ctx, "LATE", TODAY - timedelta(days=1))
    bill(app, ctx, "TODAY", TODAY)
    bill(app, ctx, "IN-3", TODAY + timedelta(days=3))
    bill(app, ctx, "IN-4", TODAY + timedelta(days=4))
    view = {a.rule_id: a for a in app.alerts.view(ctx).active}
    assert view["finance.bills_overdue"].severity is Severity.URGENT and dict(view["finance.bills_overdue"].figures)["Bills"] == "1"
    assert dict(view["finance.bills_due_soon"].figures)["Bills"] == "2"  # due today and in 3 days; not in 4 days


def test_a_broken_promise_is_urgent_once_the_date_has_passed(app):
    ctx = business(app)
    for name in ("Kept Ltd", "Broken Ltd"):
        app.finance.create_invoice(ctx, InvoiceDraft(f"P-{name[:4]}", name, TODAY - timedelta(days=40), TODAY - timedelta(days=10), 2_000_00))
    ids = {c.name: c.id for c in app.parties.customers(ctx)}
    app.finance.record_followup(ctx, FollowUpDraft("Kept Ltd", FollowUpKind.CALL, TODAY - timedelta(days=3), promised_date=TODAY,
                                                   customer_id=ids["Kept Ltd"]))
    app.finance.record_followup(ctx, FollowUpDraft("Broken Ltd", FollowUpKind.CALL, TODAY - timedelta(days=3),
                                                   promised_date=TODAY - timedelta(days=1), customer_id=ids["Broken Ltd"]))
    promises = [a for a in app.alerts.view(ctx).active if a.rule_id == "finance.broken_promise"]
    assert [a.title for a in promises] == ["Broken Ltd missed the promised payment date"] and promises[0].severity is Severity.URGENT


def test_expenses_up_needs_both_50_percent_and_10000_rupees_above_the_average(app):
    rows = []
    for months_ago in (1, 2, 3):
        day = date(2026, 10 - months_ago, 10)
        rows += [expense(day, "10000", "Rent"), expense(day, "10000", "Power"), expense(day, "40000", "Stock")]
    rows += [expense(date(2026, 10, 5), "20000", "Rent"),  # 100% and exactly ₹10,000 above the average: alert
             expense(date(2026, 10, 5), "19999.99", "Power"),  # a paisa short of ₹10,000 above: none
             expense(date(2026, 10, 5), "59999.99", "Stock")]  # ₹19,999.99 above but a paisa short of 50%: none
    ctx = business(app, rows)
    spikes = [a for a in app.alerts.view(ctx).active if a.rule_id == "finance.expense_spike"]
    assert [a.title for a in spikes] == ["Rent expenses are up this month"]
    assert dict(spikes[0].figures) == {"This month so far": "₹20,000", "Average of the 3 months before": "₹10,000",
                                       "Above the average by": "₹10,000"}  # fmt: skip
    app.alerts.save_setting(ctx, "finance.expense_spike", enabled=True, thresholds={"percent": 49, "rupees": 10_000})
    assert {a.title for a in app.alerts.view(ctx).active if a.rule_id == "finance.expense_spike"} == {
        "Rent expenses are up this month", "Stock expenses are up this month"}  # an edited threshold applies


def test_cash_shortfall_below_zero_is_urgent_and_exactly_zero_is_not(app):
    ctx = business(app)
    app.forecast.enter_balance(ctx, bank_paise=1_000_00, cash_paise=0, as_of=TODAY)
    bill(app, ctx, "RENT", TODAY + timedelta(days=10), amount=1_000_00)
    assert keys(app, ctx, "finance.cash_shortfall") == []  # the lowest point is exactly zero
    bill(app, ctx, "ONE-PAISA", TODAY + timedelta(days=12), amount=1)
    [alert] = [a for a in app.alerts.view(ctx).active if a.rule_id == "finance.cash_shortfall"]
    assert alert.severity is Severity.URGENT and dict(alert.figures)["Lowest balance"] == "−₹0.01"
    assert alert.link == ("finance-forecast", "Open the cash forecast")


def test_unusual_transactions_from_the_last_14_days_only(app):
    rows = [expense(TODAY - timedelta(days=d), "1000", "Supplies", f"Supplies {d}") for d in range(20, 80, 6)]
    rows += [expense(TODAY - timedelta(days=13), "9000", "Supplies", "Big recent"), expense(TODAY - timedelta(days=15), "9500", "Supplies", "Big older")]
    ctx = business(app, rows)
    unusual = [a for a in app.alerts.view(ctx).active if a.rule_id == "finance.unusual"]
    assert [a.detail.split(".")[0] for a in unusual] == ["Big recent"] and unusual[0].severity is Severity.INFO


def test_low_stock_needs_a_reorder_level_and_running_out_is_under_7_days():
    def stock(pid, expected, reorder, days_left=None):
        product = SimpleNamespace(id=pid, name=f"P{pid}", reorder_level=None if reorder is None else Decimal(reorder),
                                  unit=SimpleNamespace(label="piece"))  # fmt: skip
        from forqen.modules.inventory.calculations import is_low

        return SimpleNamespace(product=product, expected=Decimal(expected), low=is_low(Decimal(expected), product.reorder_level),
                               days_left=None if days_left is None else Decimal(days_left))  # fmt: skip

    stocks = [stock(1, "10", "10"), stock(2, "11", "10"), stock(3, "0", None), stock(4, "50", None, "6.99"), stock(5, "50", None, "7")]
    manifest = inventory_alerts(SimpleNamespace(overview=lambda ctx: SimpleNamespace(stocks=stocks)))
    low, running = (rule.evaluate(None, {t.key: t.default for t in rule.thresholds}) for rule in manifest.rules
                    if rule.id in ("inventory.low_stock", "inventory.running_out"))
    assert [a.key for a in low] == ["inventory.low_stock:1"]  # at the level: yes; above it, or no level set: never
    assert [a.key for a in running] == ["inventory.running_out:4"]  # 6.99 days: yes; 7 days: no
    assert "(estimate)" in running[0].title


def test_a_customer_lapses_after_60_quiet_days():
    def orders(last_days_ago):
        return [SimpleNamespace(customer_id=1, customer_name="Regular", order_date=TODAY - timedelta(days=d), total_paise=100)
                for d in (last_days_ago, last_days_ago + 20, last_days_ago + 40)]  # fmt: skip

    assert [cid for cid, _ in sales_calc.lapsed_customers(orders(61), TODAY)[0]] == [1]
    assert sales_calc.lapsed_customers(orders(60), TODAY)[0] == []  # an order 60 days ago is within the quiet window


def test_overdue_tasks_and_reminders_due_today(app):
    ctx = business(app)
    app.admin.add_task(ctx, TaskDraft("Call the electrician", due_date=TODAY - timedelta(days=1)))
    app.admin.add_task(ctx, TaskDraft("Due today, not late", due_date=TODAY))
    [late] = [a for a in app.alerts.view(ctx).active if a.rule_id == "admin.overdue_tasks"]
    assert late.private and late.title == "1 task is overdue" and late.figures[0][0] == "Call the electrician"


# ---------------------------------------------------------------------------------------------------- behaviour


def test_samples_show_their_alerts_with_stable_keys_and_no_duplicates(app):
    for business_id in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business_id)
        first, second = app.alerts.view(ctx), app.alerts.view(ctx)
        assert [a.key for a in first.active] == [a.key for a in second.active]
        assert len({a.key for a in first.active}) == len(first.active) > 0
        assert [a.severity for a in first.active] == sorted(a.severity for a in first.active)
        assert all(a.statement and a.figures and a.link[0] for a in first.active)


def test_an_alert_resolves_itself_and_stays_in_the_history(app):
    ctx = business(app)
    bill_id = bill(app, ctx, "SOLVE", TODAY - timedelta(days=2))
    assert keys(app, ctx, "finance.bills_overdue") == ["finance.bills_overdue"]
    app.finance.record_bill_payment(ctx, bill_id, amount_paise=1_000_00, payment_date=TODAY)
    assert keys(app, ctx, "finance.bills_overdue") == []
    assert [h.key for h in app.alerts.history(ctx)] == ["finance.bills_overdue"]


def test_snooze_hides_until_it_runs_out_and_dismiss_until_a_material_change(app):
    ctx = business(app)
    bill(app, ctx, "S-1", TODAY - timedelta(days=1), amount=10_000_00)
    app.alerts.snooze(ctx, "finance.bills_overdue", 1)
    view = app.alerts.view(ctx)
    assert keys(app, ctx, "finance.bills_overdue") == [] and view.snoozed == 1
    CLOCK[0] = TODAY + timedelta(days=1)
    assert keys(app, ctx, "finance.bills_overdue") == ["finance.bills_overdue"]  # the snooze ran out
    CLOCK[0] = TODAY
    app.alerts.dismiss(ctx, "finance.bills_overdue")
    bill(app, ctx, "S-2", TODAY - timedelta(days=1), amount=50_00, supplier="Another")  # a new bill: a material change anyway
    assert keys(app, ctx, "finance.bills_overdue") == ["finance.bills_overdue"]
    app.alerts.dismiss(ctx, "finance.bills_overdue")
    assert app.alerts.view(ctx).dismissed == 1
    actions = [e.action for e in ctx.audit_log().recent(10)]
    assert actions.count("alerts.dismissed") == 2 and "alerts.snoozed" in actions
    with pytest.raises(NotFoundError):
        app.alerts.snooze(ctx, "finance.nothing", 1)


def test_a_dismissed_alert_comes_back_when_the_amount_grows_by_more_than_10_percent(app):
    ctx = business(app)
    app.finance.create_invoice(ctx, InvoiceDraft("G-1", "Grow Ltd", TODAY - timedelta(days=60), TODAY - timedelta(days=40), 10_000_00))
    [key] = keys(app, ctx, "finance.overdue_customer")
    app.alerts.dismiss(ctx, key)
    app.finance.create_invoice(ctx, InvoiceDraft("G-2", "Grow Ltd", TODAY - timedelta(days=20), TODAY - timedelta(days=10), 1_000_00))
    assert keys(app, ctx, "finance.overdue_customer") == []  # 10% more, and G-2 is not 30 days overdue: no material change
    app.finance.create_invoice(ctx, InvoiceDraft("G-3", "Grow Ltd", TODAY - timedelta(days=20), TODAY - timedelta(days=10), 1_00))
    assert keys(app, ctx, "finance.overdue_customer") == [key]  # now more than 10% more


def test_rules_can_be_turned_off_and_thresholds_edited(app):
    ctx = business(app)
    bill(app, ctx, "IN-5", TODAY + timedelta(days=5))
    assert keys(app, ctx, "finance.bills_due_soon") == []
    app.alerts.save_setting(ctx, "finance.bills_due_soon", enabled=True, thresholds={"days": 5})
    assert keys(app, ctx, "finance.bills_due_soon") == ["finance.bills_due_soon"]
    setting = next(s for s in app.alerts.settings(ctx) if s.rule.id == "finance.bills_due_soon")
    assert setting.values == {"days": 5} and setting.edited == {"days"} and "next 5 days" in setting.rule.describe(setting.values)
    app.alerts.save_setting(ctx, "finance.bills_due_soon", enabled=False, thresholds={"days": 5})
    assert keys(app, ctx, "finance.bills_due_soon") == []
    with pytest.raises(Exception, match="between"):
        app.alerts.save_setting(ctx, "finance.bills_due_soon", enabled=True, thresholds={"days": 0})
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        app.alerts.save_setting(viewer, "finance.bills_due_soon", enabled=False, thresholds={})


class _Without:
    """A context whose role lacks one module's view permission (no built-in role lacks one today)."""

    def __init__(self, ctx, missing: Permission) -> None:
        self._ctx, self._missing = ctx, missing

    def __getattr__(self, name):
        return getattr(self._ctx, name)

    def can(self, permission: Permission) -> bool:
        return permission is not self._missing and self._ctx.can(permission)


def test_users_see_only_modules_they_may_view(app):
    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    modules = {a.module for a in app.alerts.view(ctx).active}
    assert {"finance", "inventory", "admin"} <= modules
    for permission, module in ((Permission.INVENTORY_VIEW, "inventory"), (Permission.ADMIN_VIEW, "admin"), (Permission.FINANCE_VIEW, "finance")):
        assert module not in {a.module for a in app.alerts.view(_Without(ctx, permission)).active}


def test_businesses_never_share_alerts_or_their_states(app):
    one, two = business(app), business(app)
    bill(app, one, "ONE", TODAY - timedelta(days=1))
    assert keys(app, one, "finance.bills_overdue") and not keys(app, two, "finance.bills_overdue")
    bill(app, two, "TWO", TODAY - timedelta(days=1))
    app.alerts.dismiss(one, "finance.bills_overdue")
    assert keys(app, one, "finance.bills_overdue") == [] and keys(app, two, "finance.bills_overdue") == ["finance.bills_overdue"]


def test_results_are_kept_until_the_records_change(app, monkeypatch):
    ctx = business(app)
    real, calls = app.finance.bills, []
    monkeypatch.setattr(app.finance, "bills", lambda c: calls.append(1) or real(c))
    assert keys(app, ctx, "finance.bills_due_soon") == []
    worked_out = len(calls)
    assert worked_out > 0
    app.alerts.view(ctx)
    app.alerts.view(ctx)
    assert len(calls) == worked_out  # kept: nothing worked out again while the records did not change
    bill(app, ctx, "SOON", TODAY + timedelta(days=1))
    assert keys(app, ctx, "finance.bills_due_soon") == ["finance.bills_due_soon"]  # a data change shows at once
    assert len(calls) > worked_out


def test_admin_titles_never_reach_an_ai_request(app):
    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    titles = [t.title for t in app.admin.tasks(ctx)] + [r.title for r in app.admin.reminders(ctx)]
    answer = app.assistant.answer(ctx, "What needs my attention?")
    payload = " ".join(str(r.payload()) for r in answer.results)
    assert answer.intent == "alerts.needs_attention" and "task" in payload
    assert not [t for t in titles if t in payload]


def test_names_go_through_the_redactor(app):
    from forqen.assistant.core import Redactor

    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    tool = next(s for m in app.assistant.registry.modules() if m.id == "alerts" for s in m.tools)
    result = tool.handler(ctx, {}, Redactor(share=False))
    text = str(result.payload())
    assert "Patil Construction" not in text and re.search(r"Customer [A-Z]: oldest invoice", text)


def test_alerts_are_written_in_each_readers_language_even_when_kept(app):
    """The kept alerts are per language: a Gujarati reader after an English one gets Gujarati titles, not the English ones."""
    from forqen.i18n import in_language

    ctx = business(app)
    bill(app, ctx, "B-LANG", date(2026, 10, 1))
    with in_language("en"):
        english = [a.title for a in app.alerts.view(ctx).active if a.key.startswith("finance.bills_overdue")]
    with in_language("gu"):
        gujarati = [a.title for a in app.alerts.view(ctx).active if a.key.startswith("finance.bills_overdue")]
    assert english and gujarati and english != gujarati
    assert all(any("઀" <= ch <= "૿" for ch in title) for title in gujarati)  # Gujarati letters
