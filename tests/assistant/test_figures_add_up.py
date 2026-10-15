"""Figures shown together add up exactly as displayed (not only in exact paise), for every bridge, derived-figure and
module tool output on the demo data, and within one assistant answer. Rounding each figure to rupees separately once showed ₹1,02,48,900 − ₹1,06,13,345 as a gap
of −₹3,64,446 (Traders, 12 months); sets with paise are now shown with paise."""

import json
import re
from datetime import date
from decimal import Decimal
from itertools import combinations

import pytest

from forqen.ai.providers import ToolCall
from forqen.assistant.bridges.sales_finance import TOOL as BRIDGE
from forqen.assistant.core import DERIVED_TOOL, FigureRef, derive
from forqen.assistant.core.grounding import unverified_figures
from forqen.models.money import format_inr, shared_decimals
from forqen.services.read_cache import read_cache

TODAY = date(2026, 10, 9)
BUSINESSES = ("biz_demo_traders", "biz_demo_kitchen")
TWELVE_MONTHS = {"period": "custom", "start_date": "2025-10-01", "end_date": "2026-09-30"}
PERIODS = [{"period": "last_month"}, {"period": "last_3_months"}, {"period": "this_financial_year"}, TWELVE_MONTHS, {"period": "all"}]
PERIOD_IDS = ["last-month", "last-3-months", "this-fy", "last-12-months", "all"]


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


_CONTEXTS: dict = {}


def ctx(app, business):
    """The owner's context, opened once per business (the demo data is read-only)."""
    if business not in _CONTEXTS:
        _CONTEXTS[business] = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)
    return _CONTEXTS[business]


def shown(value: str) -> Decimal:
    """The rupee amount exactly as displayed: '−₹3,64,445.50' -> Decimal('-364445.50')."""
    text = value.replace("₹", "").replace(",", "").replace("+", "").replace("−", "-").strip()
    return Decimal(text)


# ------------------------------------------------------------------ the shared precision rule


def test_a_set_with_paise_is_shown_with_paise_and_a_whole_rupee_set_without():
    assert shared_decimals([1_00, 2_50]) == 2 and shared_decimals([1_00, -3_00, 0]) == 0
    assert format_inr(-36_444_550, decimals=2) == "−₹3,64,445.50"


# ------------------------------------------------------------------ the bridge


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", PERIODS, ids=PERIOD_IDS)
@pytest.mark.slow
def test_the_bridge_explanation_adds_up_as_displayed(app, business, period_args):
    result = app.assistant.registry.run(ctx(app, business), BRIDGE, period_args, share_names=False)
    v = {f.label: f.value for f in result.facts}
    booked, received = shown(v["Sales booked"]), shown(v["Revenue received"])
    gap = shown(v["Gap (Sales booked minus revenue received)"])
    parts = [shown(v[label]) for label in ("Booked but still unpaid on invoices issued in the period",
                                           "Refunds to customers (reduce revenue, not orders)",
                                           "Received for invoices issued earlier (received now, booked before)")]  # fmt: skip
    explained, remainder = shown(v["Explained by these"]), shown(v["Not explained by these"])
    assert gap == booked - received
    assert explained == sum(parts)
    assert remainder == gap - explained
    for f in result.facts:  # displayed value is exact: no figure in the set is rounded
        assert shown(f.value) * 100 == f.amount, (f.label, f.value, f.amount)


def test_traders_twelve_months_is_shown_with_paise(app):
    result = app.assistant.registry.run(ctx(app, "biz_demo_traders"), BRIDGE, TWELVE_MONTHS, share_names=False)
    gap = result.fact("Gap (Sales booked minus revenue received)")
    assert gap.value == format_inr(gap.amount, decimals=2) and "." in gap.value
    assert all("." in f.value for f in result.facts)  # the whole set, not just the figures that have paise


# ------------------------------------------------------------------ derived figures


def _paise_figures(app, business, period_args):
    """Every paise figure every Finance and Sales tool returns for the period (outputs for other periods are left out)."""
    results = [r for r in module_outputs(app, business, period_args) if r.period_start is not None]
    refs = [(r, FigureRef(r.tool, f.label)) for r in results for f in r.facts if f.unit == "paise" and isinstance(f.amount, int)]
    return results, refs


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", PERIODS[:4], ids=PERIOD_IDS[:4])
@pytest.mark.slow
def test_every_derived_difference_adds_up_as_displayed(app, business, period_args):
    results, refs = _paise_figures(app, business, period_args)
    pairs = [(a, b) for (ra, a), (rb, b) in combinations(refs, 2) if ra.tool.split(".")[0] != rb.tool.split(".")[0]]
    assert len(pairs) > 20  # Sales and Finance both returned figures for this period
    out = derive(results, pairs)
    assert out.tool == DERIVED_TOOL and not [m for m in out.missing if m.startswith("Cannot compare")]
    facts = list(out.facts)
    checked = 0
    for i, f in enumerate(facts):
        if f.unit == "paise" and " minus " in f.label:
            a, b = facts[i - 2], facts[i - 1]  # each difference follows its two sides
            assert f.source == f"{a.source} and {b.source}"
            assert shown(f.value) == shown(a.value) - shown(b.value), (a.value, b.value, f.value)
            for x in (a, b, f):
                assert shown(x.value) * 100 == x.amount, (x.label, x.value)
            checked += 1
    assert checked == len(pairs)


def test_some_demo_comparisons_need_paise(app):
    """Guards the tests above: the demo data really has figures with paise, so the rule is exercised."""
    results, refs = _paise_figures(app, "biz_demo_traders", TWELVE_MONTHS)
    assert any(r.fact(ref.label).amount % 100 for r, ref in refs)


# ------------------------------------------------------------------ grounding accepts the displayed form


def test_grounding_accepts_figures_as_displayed_with_paise_and_their_usual_roundings(app):
    result = app.assistant.registry.run(ctx(app, "biz_demo_traders"), BRIDGE, TWELVE_MONTHS, share_names=False)
    verified = [result.as_text()]
    gap = result.fact("Gap (Sales booked minus revenue received)").value
    assert gap == "−₹3,64,445.50"
    for answer in (f"The gap is {gap}.", "The gap is −₹3,64,445.50.", "The gap is ₹3,64,445.50.",
                   "The gap is about ₹3,64,446.", "About ₹3.64 lakh more was received than booked.",
                   "Sales booked was ₹1,02,48,899.50 and revenue received ₹1,06,13,345.00."):  # fmt: skip
        assert unverified_figures(answer, verified) == [], answer
    assert unverified_figures("The gap is ₹4,10,000.", verified) == ["₹4,10,000"]


# ------------------------------------------------------------------ every module tool output (the app-wide display rule)

MONEY_TOKEN = re.compile(r"[−-]?\+?₹\d{1,3}(?:,\d{2,3})*(?:\.\d{2})?")
TOOL_PERIODS = [{"period": "last_month"}, {"period": "last_3_months"}, TWELVE_MONTHS, {"period": "all"}]


def first_money(text: str) -> Decimal:
    return shown(MONEY_TOKEN.search(text).group(0))


_OUTPUTS: dict[tuple[str, str], list] = {}


def module_outputs(app, business, period_args) -> list:
    """Every Finance and Sales tool's output for this business, each called with the arguments it declares: the period
    for period tools, period_a for compare tools (their default for all dates), nothing for as-of-today tools.

    Computed once per (business, period) and shared by the tests in this file (the demo data is read-only)."""
    key = (business, json.dumps(period_args, sort_keys=True))
    if key not in _OUTPUTS:
        with read_cache():  # as within one answer: each set of records is read once for all the tools
            _OUTPUTS[key] = _run_all(app, business, period_args)
    return _OUTPUTS[key]


def _run_all(app, business, period_args) -> list:
    registry, c = app.assistant.registry, ctx(app, business)
    outputs = []
    for tool in registry.tools_for(c):
        if tool.name.split(".", 1)[0] not in ("finance", "sales"):
            continue
        declared = tool.parameters.get("properties", {})
        if "period" in declared:
            args = dict(period_args)
        elif "period_a" in declared and period_args["period"] != "all":
            args = {"period_a": period_args["period"], **{k: v for k, v in period_args.items() if k != "period"}}
        else:
            args = {}
        result = registry.run(c, tool.name, args, share_names=False)
        if not result.error:
            outputs.append(result)
    return outputs


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", TOOL_PERIODS, ids=["last-month", "last-3-months", "last-12-months", "all"])
def test_each_tool_output_uses_one_precision_and_never_rounds_a_figure(app, business, period_args):
    for result in module_outputs(app, business, period_args):
        tokens = MONEY_TOKEN.findall(result.as_text())
        with_paise = {"." in t for t in tokens}
        assert len(with_paise) <= 1, (result.tool, tokens)  # all with paise, or all whole rupees
        assert (result.money_decimals == 2) == (with_paise == {True}) or not tokens, result.tool
        for f in result.facts:
            if f.unit == "paise" and isinstance(f.amount, int):
                assert first_money(f.value) * 100 == f.amount, (result.tool, f.label, f.value)  # exact as displayed


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", TOOL_PERIODS, ids=["last-month", "last-3-months", "last-12-months", "all"])
def test_totals_in_each_tool_output_add_up_as_displayed(app, business, period_args):
    checked = set()
    for r in module_outputs(app, business, period_args):
        v = {f.label: f.value for f in r.facts}
        rows = list(r.rows)
        if r.tool == "finance.get_financial_summary":
            profit = v.get("Net profit") or v["Net loss"]
            assert shown(v["Revenue"]) - shown(v["Expenses"]) == shown(profit)
        elif r.tool == "finance.get_monthly_trend":
            for row in rows:
                assert shown(row["revenue"]) - shown(row["expenses"]) == shown(row["net_profit"]), row
        elif r.tool == "finance.compare_periods" and r.facts:  # no facts when the earlier period has no records
            for name in ("Revenue", "Expenses", "Net profit"):
                a, b = [x for x in r.facts if x.label.startswith(f"{name} ") and not x.label.endswith("change")]
                assert first_money(v[f"{name} change"]) == shown(a.value) - shown(b.value)
            for row in rows:
                latest, before = (row[k] for k in row if k not in ("category", "change"))
                assert first_money(row["change"]) == shown(latest) - shown(before), row
        elif r.tool == "finance.get_expense_breakdown" and len(rows) < 12:
            assert sum(shown(row["amount"]) for row in rows) == shown(v["Total expenses"])
        elif r.tool == "finance.get_revenue_breakdown":
            assert sum(shown(row["revenue"]) for row in rows if "category" in row) == shown(v["Total revenue"])
        elif r.tool == "finance.get_billing_status":
            assert shown(v["Paid within the period"]) + shown(v["Still unpaid at the end of the period"]) == shown(v["Invoiced"])
        elif r.tool == "sales.get_sales_summary" and "Change in Sales booked" in v:
            assert first_money(v["Change in Sales booked"]) == shown(v["Sales booked"]) - shown(v["Sales booked in the previous period"])
        elif r.tool == "sales.get_top_customers":
            assert shown(v["Sales booked from named customers"]) + shown(v["Sales booked with no named customer"]) == shown(v["Sales booked"])
        elif r.tool in ("sales.get_sales_trend", "sales.get_sales_by_channel", "sales.get_sales_by_weekday") and len(rows) < 12:
            assert sum(shown(row["sales_booked"]) for row in rows) == shown(v["Sales booked"]), r.tool
        else:
            continue
        checked.add(r.tool)
    assert {"finance.get_financial_summary", "finance.get_monthly_trend", "finance.get_billing_status",
            "sales.get_top_customers", "sales.get_sales_by_channel"} <= checked  # fmt: skip


def test_one_answer_is_one_view_every_output_follows_the_one_with_paise(app):
    """Traders' last-3-month billing figures have paise and its expense breakdown has none: in one answer, both show paise."""
    c, period = ctx(app, "biz_demo_traders"), {"period": "last_3_months"}
    alone = app.assistant.registry.run(c, "finance.get_expense_breakdown", period, share_names=False)
    assert alone.money_decimals == 0 and "." not in alone.fact("Total expenses").value
    calls = [ToolCall("finance.get_expense_breakdown", period), ToolCall("finance.get_billing_status", period)]
    results = app.assistant._run(c, calls, share_names=False)
    assert [r.money_decimals for r in results] == [2, 2]
    tokens = MONEY_TOKEN.findall(" ".join(r.as_text() for r in results))
    assert tokens and all("." in t for t in tokens)
    assert results[0].fact("Total expenses").value == format_inr(alone.fact("Total expenses").amount, decimals=2)


# ------------------------------------------------------------------ Finance Overview cards on the full demo data


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("dates", [(date(2026, 9, 1), date(2026, 9, 30)), (date(2026, 7, 1), date(2026, 9, 30)),
                                   (date(2025, 10, 1), date(2026, 9, 30)), (None, None)],
                         ids=["last-month", "last-3-months", "last-12-months", "all"])  # fmt: skip
def test_finance_overview_cards_add_up_as_displayed(app, business, dates):
    from forqen.frontend.pages.finance.overview import pnl_cards
    from forqen.modules.finance.calculations import TransactionFilter

    totals = app.finance.overview(ctx(app, business), TransactionFilter(*dates)).totals
    (_, revenue, revenue_help), (_, expenses, expenses_help), (_, profit, _), _ = pnl_cards(totals)
    assert shown(revenue) - shown(expenses) == shown(profit)
    income, refunds = (shown(t) for t in MONEY_TOKEN.findall(revenue_help))
    spent, supplier_refunds = (shown(t) for t in MONEY_TOKEN.findall(expenses_help))
    assert income - refunds == shown(revenue) and spent - supplier_refunds == shown(expenses)
    assert len({"." in t for t in [revenue, expenses, profit, *MONEY_TOKEN.findall(revenue_help + expenses_help)]}) == 1
