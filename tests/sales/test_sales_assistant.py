"""The Sales assistant plugin on fixed demo data (as of 9 Oct 2026). Expected values are computed from the stored
orders in code, never typed in."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import AnswerMode, Assistant, ToolResult
from forqen.assistant.core.periods import resolve_period
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role
from forqen.modules.sales import calculations as calc
from forqen.modules.sales.assistant_plugin import (
    LAPSED_EARLIER_FROM_DAYS,
    LAPSED_MIN_EARLIER_ORDERS,
    LAPSED_QUIET_DAYS,
    sales_manifest,
)

from ..assistant.conftest import ScriptedProvider

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("sales_ai") / "s.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    from forqen.app_factory import build_services, seed_demo_finance

    services = build_services()
    services.finance._clock = lambda: TODAY
    seed_demo_finance(services)
    yield services
    mp.undo()


def ctx(app, business, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def run(app, business, tool, share=False, **args):
    return app.assistant.registry.run(ctx(app, business), f"sales.{tool}", args, share_names=share)


def booked(app, business, period):
    p = resolve_period(period, TODAY)
    return calc.booked(calc.in_period(app.sales.orders(ctx(app, business)), p.start, p.end))


def facts(result):
    return {f.label: f for f in result.facts}


# ------------------------------------------------------------------ each tool


@pytest.mark.slow
def test_summary_matches_the_orders_and_compares_only_with_real_data(app):
    result = run(app, TRADERS, "get_sales_summary", period="last_month")
    orders = booked(app, TRADERS, "last_month")
    f = facts(result)
    assert f["Sales booked"].amount == sum(o.total_paise for o in orders) and f["Sales booked"].headline and f["Sales booked"].unit == "paise"
    assert f["Orders"].amount == len(orders)
    p_start, p_end = calc.previous_period(date(2026, 9, 1), date(2026, 9, 30))  # the 30 days before: 2 Aug – 31 Aug
    before = calc.booked(calc.in_period(app.sales.orders(ctx(app, TRADERS)), p_start, p_end))
    assert f["Change in Sales booked"].amount == f["Sales booked"].amount - sum(o.total_paise for o in before)
    assert (result.period_start, result.period_end) == (date(2026, 9, 1), date(2026, 9, 30))
    assert "Cancelled orders are excluded" in result.calculation
    everything = facts(run(app, TRADERS, "get_sales_summary", period="all"))
    assert "Change in Sales booked" not in everything  # no previous period for "all dates"


@pytest.mark.slow
def test_trend_by_day_week_and_month(app):
    monthly = run(app, KITCHEN, "get_sales_trend", period="all", granularity="month")
    assert len(monthly.rows) == 12 and facts(monthly)["Sales booked"].amount == sum(o.total_paise for o in booked(app, KITCHEN, "all"))
    daily = run(app, KITCHEN, "get_sales_trend", period="last_3_months", granularity="day")
    assert len(daily.rows) == 31 and "latest 31 days" in daily.missing[0]
    weekly = run(app, KITCHEN, "get_sales_trend", period="last_month", granularity="weekly")
    assert all(r["week"].startswith("Week of") for r in weekly.rows)
    assert "Granularity" in run(app, KITCHEN, "get_sales_trend", period="all", granularity="hourly").error


def test_top_products_by_value_and_quantity(app):
    by_value = run(app, TRADERS, "get_top_products", period="all", rank_by="value", limit=3)
    expected = [p.name for p in calc.product_sales(booked(app, TRADERS, "all")) if p.orders][:3]
    assert [r["product"] for r in by_value.rows] == expected
    by_qty = run(app, KITCHEN, "get_top_products", period="last_month", rank_by="quantity", limit=5)
    quantities = [Decimal(r["quantity"].split()[0]) for r in by_qty.rows]
    assert quantities == sorted(quantities, reverse=True) and len(by_qty.rows) == 5


def test_top_customers_ranks_named_customers_or_says_why_not(app):
    traders = run(app, TRADERS, "get_top_customers", period="all", limit=3)
    assert len(traders.rows) == 3 and all(r["customer"].startswith("Customer ") for r in traders.rows)  # redacted
    f = facts(traders)
    assert f["Sales booked"].amount == f["Sales booked from named customers"].amount + f["Sales booked with no named customer"].amount
    kitchen = run(app, KITCHEN, "get_top_customers", period="all")
    assert kitchen.rows == () and "would be misleading" in kitchen.missing[0]
    assert facts(kitchen)["Share from named customers"].amount < Decimal(20)


def test_channels_and_weekdays(app):
    channels = run(app, KITCHEN, "get_sales_by_channel", period="last_month")
    assert {r["channel"] for r in channels.rows} >= {"Counter", "Delivery platform"}
    assert sum(Decimal(r["share"].rstrip("%")) for r in channels.rows) == pytest.approx(Decimal(100), abs=Decimal("0.3"))
    weekdays = run(app, KITCHEN, "get_sales_by_weekday", period="last_3_months")
    f = facts(weekdays)
    assert len(weekdays.rows) == 7 and f["Busiest day on average"].value in ("Saturday", "Sunday")
    assert f["Weekend share (Saturday and Sunday)"].amount > Decimal(100) * 2 / 7


def test_lapsed_customers_follow_the_rule_in_code(app):
    result = run(app, TRADERS, "get_lapsed_customers", share=True)
    assert f"at least {LAPSED_MIN_EARLIER_ORDERS} completed orders" in result.calculation and "last 60 days" in result.calculation
    lapsed = {r["customer"] for r in result.rows}
    assert {"Sahyadri Interiors", "Om Sai Contractors"} <= lapsed
    orders = [o for o in calc.booked(app.sales.orders(ctx(app, TRADERS))) if o.customer_id]
    for name in lapsed:  # check each against the rule independently
        theirs = [o for o in orders if o.customer_name == name]
        earlier = [o for o in theirs if TODAY - timedelta(days=LAPSED_EARLIER_FROM_DAYS) <= o.order_date <= TODAY - timedelta(days=LAPSED_QUIET_DAYS + 1)]
        assert len(earlier) >= LAPSED_MIN_EARLIER_ORDERS and not [o for o in theirs if o.order_date >= TODAY - timedelta(days=LAPSED_QUIET_DAYS)]
    redacted = run(app, TRADERS, "get_lapsed_customers")
    assert all(r["customer"].startswith("Customer ") for r in redacted.rows)


def test_compare_periods_and_product_performance(app):
    result = run(app, TRADERS, "compare_periods", period_a="last_month", period_b="last_3_months")
    f = facts(result)
    a, b = [x for x in result.facts if x.label.startswith("Sales booked ")]
    assert f["Change in Sales booked"].amount == a.amount - b.amount
    assert a.amount == sum(o.total_paise for o in booked(app, TRADERS, "last_month"))
    assert b.amount == sum(o.total_paise for o in booked(app, TRADERS, "last_3_months"))
    assert any("product" in r for r in result.rows) and any("customer" in r for r in result.rows)
    product = run(app, KITCHEN, "get_product_performance", product="  veg THALI ")
    assert product.title == "Product: Veg thali" and facts(product)["Sales booked"].unit == "paise"
    assert any("channel" in r for r in product.rows)
    missing = run(app, KITCHEN, "get_product_performance", product="Veg pizza")
    assert "No product called" in missing.missing[0] and "Veg thali" in missing.missing[0]  # close names, no guessing


# ------------------------------------------------------------------ honest edge cases


def test_totals_only_orders_count_in_sales_booked_but_not_in_products(app):
    from forqen.modules.sales.importer import SalesParseOptions, Shape, build_plan, build_staging, guess_mapping, read_table
    from forqen.modules.sales.importer import validate_sales_rows

    shop = ctx(app, NEW_SHOP)
    table = read_table(b"Bill no,Date,Total\nD1,05/09/2026,1000\nD2,06/09/2026,2500\n", "days.csv")
    report = validate_sales_rows(build_staging(table, guess_mapping(table.columns, Shape.TOTALS)), SalesParseOptions(Shape.TOTALS, today=TODAY))
    app.sales.import_orders(shop, build_plan(report), source_name="days.csv", shape="totals", rows_in_file=2)
    summary = app.assistant.registry.run(shop, "sales.get_sales_summary", {"period": "last_month"}, share_names=False)
    assert facts(summary)["Sales booked"].amount == 3_500_00 and facts(summary)["Orders imported as totals only"].amount == 2
    products = app.assistant.registry.run(shop, "sales.get_top_products", {"period": "last_month"}, share_names=False)
    assert products.rows == () and "totals only" in " ".join(products.missing) and "cannot be ranked" in " ".join(products.missing)
    app.sales.delete_import(shop, app.sales.import_batches(shop)[0].id)


def test_cancelled_orders_are_excluded_and_stated(app):
    result = run(app, TRADERS, "get_sales_summary", period="all")
    all_orders = calc.in_period(app.sales.orders(ctx(app, TRADERS)), None, None)
    cancelled = [o for o in all_orders if not o.is_booked]
    f = facts(result)
    assert cancelled and f["Cancelled orders (not counted)"].amount == len(cancelled)
    assert f["Sales booked"].amount == sum(o.total_paise for o in all_orders if o.is_booked)
    for tool, args in (("get_sales_trend", {"period": "all"}), ("get_top_products", {"period": "all"}), ("get_sales_by_channel", {"period": "all"}),
                       ("get_sales_by_weekday", {"period": "all"}), ("get_lapsed_customers", {})):  # fmt: skip
        assert "Cancelled orders are excluded" in run(app, TRADERS, tool, **args).calculation


def test_an_empty_business_gets_honest_answers(app):
    shop = ctx(app, NEW_SHOP)
    for spec in app.assistant.registry.tools_for(shop):
        if spec.namespace != "sales":
            continue
        args = {"period": "all", "period_a": "last_month", "period_b": "this_month", "product": "Anything"}
        result = app.assistant.registry.run(shop, spec.name, args, share_names=False)
        assert not [f for f in result.facts if f.value.startswith("₹") and f.amount], spec.name
        assert result.missing or result.error, spec.name


# ------------------------------------------------------------------ permissions, redaction, leak check


def test_tools_are_refused_without_sales_view(app, monkeypatch):
    viewer = ctx(app, KITCHEN, "usr_demo_meera")
    assert "sales.get_sales_summary" in [t.name for t in app.assistant.registry.tools_for(viewer)]
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.SALES_VIEW})
    assert not [t for t in app.assistant.registry.tools_for(viewer) if t.namespace == "sales"]
    refused = app.assistant.registry.run(viewer, "sales.get_sales_summary", {"period": "all"}, share_names=False)
    assert refused.facts == () and "does not allow you to view sales data" in refused.error


def test_a_customer_keeps_one_label_across_finance_and_sales_in_one_answer(app):
    plan = AIReply(tool_calls=(ToolCall("finance__get_receivables", {}), ToolCall("sales__get_top_customers", {"period": "all", "limit": 8}),
                               ToolCall("sales__get_lapsed_customers", {})))  # fmt: skip
    redacted = Assistant(ScriptedProvider([plan, AIReply("ok")]), app.assistant.registry, clock=lambda: TODAY, templates=False)
    shared = Assistant(ScriptedProvider([plan, AIReply("ok")]), app.assistant.registry, clock=lambda: TODAY, templates=False)
    a = redacted.answer(ctx(app, TRADERS), "Who owes me and who buys most?")
    b = shared.answer(ctx(app, TRADERS), "Who owes me and who buys most?", share_names=True)
    label_to_name: dict[str, str] = {}
    for ra, rb in zip(a.results, b.results, strict=True):
        for row_a, row_b in zip(ra.rows, rb.rows, strict=True):
            if "customer" in row_a:
                label, name = row_a["customer"], row_b["customer"]
                assert label_to_name.setdefault(label, name) == name  # one label never covers two customers
    assert len(set(label_to_name.values())) == len(label_to_name)  # and one customer never gets two labels
    assert len(label_to_name) >= 5


def test_the_leak_check_catches_a_raw_customer_name_in_sales_output(app):
    from forqen.assistant.core import ToolRegistry
    from forqen.modules.finance.assistant_plugin import finance_manifest

    manifest = sales_manifest(app.sales)

    def leaky(c, args, names):
        return ToolResult("x", "Top customers", rows=({"customer": "Shree Ganesh Electricals"},))

    tools = tuple(replace(t, handler=leaky) if t.name == "sales.get_top_customers" else t for t in manifest.tools)
    registry = ToolRegistry()
    registry.register(finance_manifest(app.finance, app.metrics, app.documents))
    registry.register(replace(manifest, tools=tools))
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("sales__get_top_customers", {"period": "all"}),))])
    answer = Assistant(provider, registry, clock=lambda: TODAY, templates=False).answer(ctx(app, TRADERS), "Top customers?")
    assert answer.mode is AnswerMode.AI_ERROR and "privacy check" in answer.error and len(provider.requests) == 1
