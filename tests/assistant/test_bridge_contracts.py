"""The Sales–Finance bridge: contracts with the tools it reads, its arithmetic, and honest failure."""

from dataclasses import replace
from datetime import date

import pytest

from forqen.assistant.bridges.sales_finance import REQUIRED_DATES, REQUIRED_FACTS, TOOL, sales_finance_bridge
from forqen.assistant.core import ToolRegistry
from forqen.assistant.core.router import route
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("bridge") / "b.db"))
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


def explain(app, business, period="last_month", registry=None, user="usr_demo_asha"):
    return (registry or app.assistant.registry).run(ctx(app, business, user), TOOL, {"period": period}, share_names=False)


# ------------------------------------------------------------------ contracts with the tools the bridge reads


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("tool", sorted(REQUIRED_FACTS))
def test_each_dependency_returns_the_figures_the_bridge_reads(app, tool, business):
    result = app.assistant.registry.run(ctx(app, business), tool, {"period": "last_month"}, share_names=False)
    assert not result.error
    assert result.period_start == date(2026, 9, 1) and result.period_end == date(2026, 9, 30)
    for label in REQUIRED_FACTS[tool]:
        fact = result.fact(label)
        assert fact is not None, f"{tool} no longer returns “{label}”"
        assert fact.unit == "paise" and isinstance(fact.amount, int) and not isinstance(fact.amount, bool), (tool, label)


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
def test_the_sales_summary_returns_the_dates_the_bridge_reads(app, business):
    result = app.assistant.registry.run(ctx(app, business), "sales.get_sales_summary", {"period": "all"}, share_names=False)
    for tool, labels in REQUIRED_DATES.items():
        for label in labels:
            date.fromisoformat(result.fact(label).value)  # an ISO date, or this fails


def test_all_dates_are_explained_over_the_period_the_sales_records_cover(app):
    result = explain(app, TRADERS, "all")
    summary = app.assistant.registry.run(ctx(app, TRADERS), "sales.get_sales_summary", {"period": "all"}, share_names=False)
    assert (result.period_start, result.period_end) == (date.fromisoformat(summary.fact("First order date").value),
                                                        date.fromisoformat(summary.fact("Last order date").value))
    assert result.fact("Not explained by these").amount == 0  # Traders: invoices come from orders, so nothing is left over


def test_the_bridge_declares_exactly_what_it_reads():
    manifest = sales_finance_bridge()
    assert set(manifest.depends_on) == set(REQUIRED_FACTS) | set(REQUIRED_DATES)
    assert manifest.tools[0].permissions == (Permission.FINANCE_VIEW, Permission.SALES_VIEW)


# ------------------------------------------------------------------ the explanation


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("period", ["last_month", "last_3_months", "all"])
def test_the_gap_is_fully_accounted_for_and_the_remainder_is_always_shown(app, business, period):
    result = explain(app, business, period)
    f = {x.label: x.amount for x in result.facts}
    gap = f["Gap (Sales booked minus revenue received)"]
    assert gap == f["Sales booked"] - f["Revenue received"]
    explained = (f["Booked but still unpaid on invoices issued in the period"] + f["Refunds to customers (reduce revenue, not orders)"]
                 + f["Received for invoices issued earlier (received now, booked before)"])  # fmt: skip
    assert f["Explained by these"] == explained
    assert f["Not explained by these"] == gap - explained  # exact paise, never rounded away
    assert "Not explained by these" in [x.label for x in result.facts]
    sales_booked = app.assistant.registry.run(ctx(app, business), "sales.get_sales_summary", {"period": period}, share_names=False)
    assert f["Sales booked"] == sales_booked.fact("Sales booked").amount


def test_traders_is_fully_explained_and_still_shows_a_zero_remainder(app):
    result = explain(app, TRADERS, "last_month")
    remainder = result.fact("Not explained by these")
    assert remainder.amount == 0 and remainder.value in ("₹0", "₹0.00")  # with paise when the other figures have paise


def test_kitchen_shows_its_unexplained_part(app):
    remainder = explain(app, KITCHEN, "last_month").fact("Not explained by these")
    assert remainder.amount != 0  # daily and platform orders are close to, not equal to, the takings


# ------------------------------------------------------------------ honest failure


def test_no_data_means_no_figures(app):
    result = explain(app, NEW_SHOP, "last_month")
    assert result.facts == () and result.error.startswith("Can't explain the difference")


def test_a_missing_dependency_means_no_figures(app):
    finance = app.assistant.registry.resolve("finance.get_financial_summary")
    registry = ToolRegistry()
    from forqen.modules.finance.assistant_plugin import finance_manifest
    from forqen.modules.sales.assistant_plugin import sales_manifest

    full = finance_manifest(app.finance, app.metrics, app.documents)
    registry.register(replace(full, tools=tuple(t for t in full.tools if t.name != "finance.get_billing_status")))
    registry.register(sales_manifest(app.sales))
    registry.register(sales_finance_bridge())
    result = explain(app, TRADERS, registry=registry)
    assert finance is not None and result.facts == () and "finance.get_billing_status is not available" in result.error


def test_without_sales_view_the_bridge_is_not_offered_and_refuses(app, monkeypatch):
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.SALES_VIEW})
    viewer = ctx(app, KITCHEN, "usr_demo_meera")
    assert TOOL not in [t.name for t in app.assistant.registry.tools_for(viewer)]
    result = explain(app, KITCHEN, user="usr_demo_meera")
    assert result.facts == () and "does not allow you to view sales data" in result.error


def test_the_question_routes_to_the_bridge_without_ai(app):
    calls = route("Why are my sales higher than revenue received?", app.assistant.registry, ctx(app, TRADERS))
    assert TOOL in [c.name for c in calls]


TWELVE_MONTHS = {"period": "custom", "start_date": "2025-10-01", "end_date": "2026-09-30"}


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("period_args", [TWELVE_MONTHS, {"period": "last_month"}], ids=["last-12-months", "last-month"])
def test_the_remainder_is_recomputed_independently_from_the_underlying_tools(app, business, period_args):
    """Not explained = gap − (unpaid + refunds − received for earlier invoices), using each tool's own figures for the
    period the bridge explained (it narrows a requested period to the dates the sales records cover, and says so)."""
    bridge = app.assistant.registry.run(ctx(app, business), TOOL, period_args, share_names=False)
    explained = {"period": "custom", "start_date": bridge.period_start.isoformat(), "end_date": bridge.period_end.isoformat()}
    run = lambda tool: app.assistant.registry.run(ctx(app, business), tool, explained, share_names=False)  # noqa: E731
    sales, finance, billing = run("sales.get_sales_summary"), run("finance.get_financial_summary"), run("finance.get_billing_status")
    gap = sales.fact("Sales booked").amount - finance.fact("Revenue").amount
    parts = (billing.fact("Still unpaid at the end of the period").amount + billing.fact("Refunds to customers").amount
             - billing.fact("Received in the period for invoices issued earlier").amount)  # fmt: skip
    assert bridge.fact("Gap (Sales booked minus revenue received)").amount == gap
    assert bridge.fact("Not explained by these").amount == gap - parts
    narrowed = period_args is TWELVE_MONTHS  # 1 Oct 2025 is before the first recorded order (1 Nov 2025)
    assert (bridge.period_start == date(2025, 11, 1)) is narrowed
    assert bool(bridge.missing and "sales records cover" in bridge.missing[0]) is narrowed


def test_kitchen_has_a_non_zero_remainder_over_twelve_months(app):
    remainder = app.assistant.registry.run(ctx(app, KITCHEN), TOOL, TWELVE_MONTHS, share_names=False).fact("Not explained by these")
    assert remainder.amount != 0 and remainder.value.startswith(("+₹", "−₹"))
