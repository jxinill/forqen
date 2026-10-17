"""The Finance and Inventory bridge: contracts with the tools it reads, its arithmetic recomputed independently (stock
value at past dates included), the remainder that is always computed and shown, honest refusals, permissions, its
template answer and the management-view wording."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta

import pytest

from forqen.assistant.bridges.finance_inventory import (
    MANAGEMENT_VIEW,
    REQUIRED_DATES,
    REQUIRED_FACTS,
    TIMING,
    TOOL,
    finance_inventory_bridge,
)
from forqen.assistant.core import AnswerMode, ToolRegistry
from forqen.assistant.core.router import route
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role
from forqen.modules.finance.calculations import TransactionFilter

TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"
SEPTEMBER = {"period": "last_month"}
CHANGE = "Change in stock value at cost (spending still held as stock)"
REMAINDER = "Not explained by the change in stock value"


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def explain(app, business, args=None, registry=None, user="usr_demo_asha"):
    return (registry or app.assistant.registry).run(ctx(app, business, user), TOOL, args or SEPTEMBER, share_names=False)


def shown(value: str) -> int:
    """A displayed amount back in paise, exactly as shown ('−₹2,51,082.00' -> -25108200)."""
    m = re.fullmatch(r"([+−-]?)₹([\d,]+)(?:\.(\d{2}))?", value)
    assert m, value
    paise = int(m.group(2).replace(",", "")) * 100 + int(m.group(3) or 0)
    return -paise if m.group(1) in ("−", "-") else paise


def starting(result, label):
    return next(f for f in result.facts if f.label.startswith(label))


# ------------------------------------------------------------------ contracts with the tools the bridge reads


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("tool", sorted(REQUIRED_FACTS))
def test_each_dependency_returns_the_figures_the_bridge_reads(app, tool, business):
    args = {"as_of": "2026-08-31"} if tool == "inventory.get_stock_summary" else SEPTEMBER
    result = app.assistant.registry.run(ctx(app, business), tool, args, share_names=False)
    assert not result.error
    for label in REQUIRED_FACTS[tool]:
        fact = result.fact(label)
        assert fact is not None, f"{tool} no longer returns “{label}”"
        assert fact.unit in ("paise", "count") and isinstance(fact.amount, int) and not isinstance(fact.amount, bool), (tool, label)
    for label in REQUIRED_DATES.get(tool, ()):
        date.fromisoformat(result.fact(label).value)  # an ISO date, or this fails


# ------------------------------------------------------------------ the arithmetic


def test_traders_september_is_recomputed_independently_from_finance_and_inventory(app):
    c = ctx(app, TRADERS)
    result = explain(app, TRADERS)
    assert not result.error and (result.period_start, result.period_end) == (date(2026, 9, 1), date(2026, 9, 30))
    net = app.finance.overview(c, TransactionFilter(date(2026, 9, 1), date(2026, 9, 30))).totals.net_profit_paise
    bought = sum(p.total_paise for p in app.inventory.purchases(c, date(2026, 9, 1), date(2026, 9, 30)))
    start = app.inventory.overview(c, date(2026, 8, 31)).summary.stock_value_paise  # stock as it was on 31 August
    end = app.inventory.overview(c, date(2026, 9, 30)).summary.stock_value_paise
    assert net < 0 and start != app.inventory.overview(c).summary.stock_value_paise  # a past value, not today's
    assert result.fact("Net loss").amount == net
    assert result.fact("Loss to explain").amount == -net
    assert result.fact("Stock purchases (Inventory purchase records)").amount == bought
    assert starting(result, "Stock value at cost at the start (end of 31 Aug 2026)").amount == start
    assert starting(result, "Stock value at cost at the end (end of 30 Sep 2026)").amount == end
    assert result.fact(CHANGE).amount == end - start > 0
    assert result.fact(REMAINDER).amount == -net - (end - start)
    assert result.fact("Products with cost unknown (left out of values)").amount == 1


@pytest.mark.parametrize("args", [SEPTEMBER, {"period": "custom", "start_date": "2026-07-01", "end_date": "2026-09-30"},
                                  {"period": "custom", "start_date": "2026-08-01", "end_date": "2026-08-31"}])  # fmt: skip
def test_the_figures_add_up_exactly_as_displayed(app, args):
    result = explain(app, TRADERS, args)
    assert not result.error, result.error
    loss, change, remainder = (shown(result.fact(label).value) for label in ("Loss to explain", CHANGE, REMAINDER))
    start = shown(starting(result, "Stock value at cost at the start").value)
    end = shown(starting(result, "Stock value at cost at the end").value)
    assert change == end - start and remainder == loss - change  # computed, never set
    assert all(shown(f.value) == f.amount for f in result.facts if f.unit == "paise")  # nothing rounded


def test_the_result_is_a_management_view_and_never_an_adjusted_profit(app):
    result = explain(app, TRADERS)
    assert MANAGEMENT_VIEW in result.missing and TIMING in result.missing
    text = result.as_text().lower()
    assert "adjusted profit" not in text and "real profit" not in text and "true profit" not in text


# ------------------------------------------------------------------ honest refusals


def test_no_loss_means_nothing_to_explain(app):
    result = explain(app, KITCHEN)  # Kitchen made a profit in September
    assert result.facts == () and "there was no loss in this period (net profit ₹1,17,580)" in result.error


def test_all_dates_are_refused(app):
    result = explain(app, TRADERS, {"period": "all"})
    assert result.facts == () and "all recorded dates have no start to value stock at" in result.error


def test_a_period_starting_before_the_stock_records_is_refused(app):
    result = explain(app, TRADERS, {"period": "custom", "start_date": "2025-10-20", "end_date": "2025-11-30"})
    assert result.facts == ()
    assert "stock records begin on 2025-11-01, after the period starts, so the stock value at the start is not known" in result.error
    later = explain(app, TRADERS, {"period": "custom", "start_date": "2025-11-01", "end_date": "2025-11-30"})
    assert "stock records begin" not in (later.error or "")  # the day records begin is covered (nothing before it)


def test_the_new_shop_is_refused(app):
    result = explain(app, NEW_SHOP)
    assert result.facts == () and "no finance transactions are recorded" in result.error


def test_a_missing_dependency_is_refused(app):
    from forqen.modules.finance.assistant_plugin import finance_manifest
    from forqen.modules.inventory.assistant_plugin import inventory_manifest

    registry = ToolRegistry()
    registry.register(finance_manifest(app.finance, app.metrics, app.documents))
    full = inventory_manifest(app.inventory)
    gone = "inventory.get_purchases_summary"
    registry.register(replace(full, tools=tuple(t for t in full.tools if t.name != gone),
                              routes=tuple(r for r in full.routes if gone not in r.tools)))  # fmt: skip
    registry.register(finance_inventory_bridge())
    result = explain(app, TRADERS, registry=registry)
    assert result.facts == () and "inventory.get_purchases_summary is not available" in result.error


def test_without_inventory_view_the_bridge_is_not_offered_and_refuses(app, monkeypatch):
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.INVENTORY_VIEW})
    viewer = ctx(app, KITCHEN, "usr_demo_meera")
    assert TOOL not in [t.name for t in app.assistant.registry.tools_for(viewer)]
    result = explain(app, KITCHEN, user="usr_demo_meera")
    assert result.facts == () and "view inventory data" in result.error


def test_the_stock_value_at_the_start_is_the_end_of_the_day_before(app):
    result = explain(app, TRADERS, {"period": "custom", "start_date": "2026-09-05", "end_date": "2026-09-30"})
    c = ctx(app, TRADERS)
    assert starting(result, "Stock value at cost at the start (end of 04 Sep 2026)").amount ==         app.inventory.overview(c, date(2026, 9, 5) - timedelta(days=1)).summary.stock_value_paise  # fmt: skip


# ------------------------------------------------------------------ the template answer and routing


def test_the_september_loss_template_leads_with_the_conclusion_then_the_figures_then_one_note(app):
    answer = app.assistant.answer(ctx(app, TRADERS), "Why did I make a loss in September?")
    assert answer.mode is AnswerMode.TEMPLATE and answer.intent == "profitstock.loss_with_stock" and answer.unverified == ()
    r = answer.results[0]
    loss, held = r.fact("Loss to explain").value, r.fact(CHANGE).value.removeprefix("+")
    bought, rest = r.fact("Stock purchases (Inventory purchase records)").value, r.fact(REMAINDER).value.removeprefix("+")
    assert answer.text == (
        f"In September 2026 your records show a loss of {loss}, but most of it is stock you are still holding: your stock "
        f"value rose by {held} because you bought {bought} of stock. The remaining {rest} is not explained by the stock "
        "build-up.\n"
        "This is a management view, not an accounting adjustment: your recorded loss stays the same. Purchases recorded in "
        "Inventory can differ from payments in Finance because of credit and timing, and 1 product with no purchase cost "
        "is left out of the stock values.")  # fmt: skip
    note = answer.text.split("\n")[1]
    assert note.count(". ") + 1 <= 2  # the note is at most two sentences
    assert "adjusted profit" not in answer.text.lower()


@pytest.mark.parametrize(("change", "loss", "remainder", "expected"), [
    (60_00, 100_00, 40_00, "but most of it is stock you are still holding: your stock value rose by ₹60.00"),
    (30_00, 100_00, 70_00, "but part of it is stock you are still holding"),
    (130_00, 100_00, -30_00, "but all of it is stock you are still holding"),
])  # fmt: skip
def test_the_conclusion_says_most_part_or_all_from_the_figures(change, loss, remainder, expected):
    from forqen.assistant.bridges.finance_inventory import PURCHASES_LABEL, UNKNOWN_LABEL, loss_with_stock
    from forqen.assistant.core.contracts import Fact, TemplateInput, ToolResult
    from forqen.models.money import format_money, money_view

    with money_view((change, loss, remainder), minimum=2):
        facts = (Fact("Loss to explain", format_money(loss), amount=loss, unit="paise"),
                 Fact(PURCHASES_LABEL, format_money(500_00), amount=500_00, unit="paise"),
                 Fact(CHANGE, format_money(change, signed=True), amount=change, unit="paise"),
                 Fact(REMAINDER, format_money(remainder, signed=True), amount=remainder, unit="paise"),
                 Fact(UNKNOWN_LABEL, "0", amount=0, unit="count"))  # fmt: skip
    text = loss_with_stock(TemplateInput({TOOL: ToolResult(TOOL, "t", facts=facts)}, "In August 2026"))
    assert expected in text and "−" not in text and "+₹" not in text  # figures inside sentences carry no sign
    if remainder < 0:
        assert "The stock build-up is larger than the loss by ₹30.00." in text
    assert text.endswith("because of credit and timing.")  # no products left out: no clause about them


def test_the_template_declines_when_there_was_no_loss_or_stock_did_not_rise(app):
    kitchen = ctx(app, KITCHEN)
    profit = app.assistant.answer(kitchen, "Why did I make a loss in September?")  # a profit: the bridge refuses
    fell = app.assistant.answer(kitchen, "Why did I make a loss in August?")  # a loss, but stock value fell
    assert profit.mode is not AnswerMode.TEMPLATE and fell.mode is not AnswerMode.TEMPLATE
    august = explain(app, KITCHEN, {"period": "custom", "start_date": "2026-08-01", "end_date": "2026-08-31"})
    assert august.fact(CHANGE).amount <= 0 < august.fact("Loss to explain").amount  # the reason it declined


def test_the_question_routes_to_the_bridge_without_ai(app):
    calls = route("Did the stock build-up cause my loss?", app.assistant.registry, ctx(app, TRADERS))
    assert TOOL in [c.name for c in calls]
