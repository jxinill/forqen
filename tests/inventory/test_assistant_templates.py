"""Inventory's template answers and module scoring: which questions they answer, the near misses that must go to the
normal path instead (including questions mixing Finance words), the answers on Traders, Kitchen and New Shop, and that
Finance and Sales questions do not start pulling in Inventory tools."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.assistant.core import AnswerMode
from forqen.assistant.core.scoring import select_modules
from forqen.assistant.core.templates import match_intent

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business=TRADERS):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)


def modules(app):
    return app.assistant.registry.modules()


MATCHES = {
    "What is running low?": "inventory.low_stock",
    "What's getting low on stock?": "inventory.low_stock",
    "What should I reorder?": "inventory.low_stock",
    "Which items need reordering?": "inventory.low_stock",
    "Is anything running low?": "inventory.low_stock",
    "Show me my low stock items": "inventory.low_stock",
    "What isn't selling?": "inventory.slow_moving",
    "Which products are not moving?": "inventory.slow_moving",
    "Do I have dead stock?": "inventory.slow_moving",
    "Is there any dead stock?": "inventory.slow_moving",
    "Show our slow-moving stock": "inventory.slow_moving",
    "How much stock do I have?": "inventory.stock_value",
    "What is my stock worth?": "inventory.stock_value",
    "What's the total value of our stock?": "inventory.stock_value",
    "Stock value": "inventory.stock_value",
    "How much did I buy last month?": "inventory.purchases",
    "How much stock did we purchase this financial year?": "inventory.purchases",
    "What did I buy?": "inventory.purchases",
    "What did we use most this week?": "inventory.usage",
    "What ingredients did we use last month?": "inventory.usage",
    "Show my stock usage": "inventory.usage",
    "Is any stock missing?": "inventory.variances",
    "Was anything missing from our stock last month?": "inventory.variances",
    "Any stock count differences?": "inventory.variances",
    "Why did I make a loss in September?": "profitstock.loss_with_stock",
    "Why did we lose money last month?": "profitstock.loss_with_stock",
    "Why was there a loss?": "profitstock.loss_with_stock",
}


@pytest.mark.parametrize(("question", "intent"), MATCHES.items())
def test_inventory_questions_match_their_template(app, question, intent):
    found = match_intent(question, modules(app), None, TODAY)
    assert found is not None and found.intent.id == intent, question


NEAR_MISSES = [
    # Finance words: spending is Finance's; these go through module scoring to the planner, not to a template
    "How much did I spend on stock purchases?",
    "How much did we spend on stock last month?",
    "What are my stock purchases by month?",
    "Show my stock purchases expenses",
    "Is stock my biggest expense?",
    "How much do I owe my suppliers?",
    "Did stock purchases make me lose money?",
    # conditions, comparisons and follow-ups
    "What did I buy from Rajhans Lighting?",
    "What should I reorder if sales double?",
    "What should I reorder before Diwali?",
    "How much should I reorder?",
    "Is my stock worth more than last month?",
    "Compare my stock value with last month",
    "What is running low except cables?",
    "What is running low in the godown only?",
    "Is that stock missing?",
    "What did we use most this week and last week?",
    "What did we use most in September?",  # usage takes weeks, not named months
    "How much did I buy in September 2026?",
    "How much did I buy this quarter?",
    "How much stock will I need next month?",
    "When will I run out of LED panels?",
    "How much is LED panel 12W worth?",
    "What is the stock of copper wire?",
    # other modules' questions that share words
    "Which products sold best last month?",
    "What are my top selling items?",
    "Which customers bought the most?",
    "How many items did we sell last month?",
    # the loss template
    "Why did I make a profit in September?",
    "Why did I make a loss in September 2026?",
    "Why did I make a loss in September last year?",
    "Why did I make a loss before Diwali?",
    "Did I make a loss in September?",  # not a why question: the normal path
    "Why did I make a loss this week?",
]


@pytest.mark.parametrize("question", NEAR_MISSES)
def test_near_misses_go_to_the_normal_path(app, question):
    found = match_intent(question, modules(app), None, TODAY)
    assert found is None or not found.intent.id.startswith(("inventory.", "profitstock.")), (question, found.intent.id)


def test_there_are_enough_near_misses():
    assert len(NEAR_MISSES) >= 30


# ------------------------------------------------------------------ the answers


ASKED = ["What is running low?", "Do I have dead stock?", "What is my stock worth?", "How much did I buy last month?",
         "What did we use most last week?", "Is any stock missing?"]  # fmt: skip


@pytest.mark.parametrize("business", [TRADERS, KITCHEN, NEW_SHOP])
@pytest.mark.parametrize("question", ASKED)
def test_template_answers_are_verified_name_their_period_and_use_displayed_figures(app, business, question):
    answer = app.assistant.answer(ctx(app, business), question)
    assert answer.mode is AnswerMode.TEMPLATE and answer.unverified == () and not answer.is_ai_written, question
    found = match_intent(question, modules(app), None, TODAY)
    expected_start = {None: "As of 9 October 2026", "last_month": "In September 2026"}.get(found.period_name)
    if found.dates is not None:
        expected_start = "Last week (28 September to 4 October 2026)"
    assert answer.text.startswith(expected_start + ","), answer.text[:80]
    assert "reorder quantit" not in answer.text.replace("does not forecast demand or suggest reorder quantities", "")


def test_the_low_stock_answer_lists_items_with_estimates_and_no_quantities(app):
    text = app.assistant.answer(ctx(app), "What should I reorder?").text
    assert text.startswith("As of 9 October 2026, 4 products are at or below the reorder level you set:")
    assert "days of stock left: about" in text and "(estimate)" in text
    assert "ForQen does not forecast demand or suggest reorder quantities." in text


def test_the_kitchen_answers_explain_dishes_and_ingredients(app):
    c = ctx(app, KITCHEN)
    slow = app.assistant.answer(c, "Do I have dead stock?").text
    assert "No product is both sold and tracked" in slow and "no recipes" in slow
    usage = app.assistant.answer(c, "What did we use most last week?").text
    assert usage.startswith("Last week (28 September to 4 October 2026), stock items worth ₹")
    assert "\n- " in usage


def test_the_new_shop_answers_say_there_are_no_records(app):
    answer = app.assistant.answer(ctx(app, NEW_SHOP), "What is my stock worth?")
    assert answer.text == ("As of 9 October 2026, there is nothing to show: No inventory records yet: no purchases, stock "
                           "counts or adjustments have been recorded.")  # fmt: skip


def test_purchases_answer_uses_inventory_records_and_says_they_can_differ_from_finance(app):
    text = app.assistant.answer(ctx(app), "How much did I buy last month?").text
    assert text.startswith("In September 2026, your Inventory purchase records show ₹8,86,316 of stock bought in 10 purchases")
    assert "Purchases recorded in Inventory can differ from payments recorded in Finance because of credit and timing." in text


# ------------------------------------------------------------------ module scoring


@pytest.mark.parametrize(("question", "expected"), [
    ("What is running low?", {"inventory"}),
    ("Is any stock missing?", {"inventory"}),
    ("What ingredients did we use most?", {"inventory"}),
    ("How much did I spend on stock purchases?", {"finance", "inventory", "profitstock"}),  # spend (Finance) + stock
    ("Did the stock build-up cause my loss?", {"finance", "inventory", "profitstock"}),
    ("Which products are low on stock?", {"sales", "inventory"}),  # products (Sales) + low on stock
])  # fmt: skip
def test_inventory_questions_select_inventory(app, question, expected):
    selected = select_modules(question, modules(app))
    assert selected is not None and {m for m in selected if m != "core"} == expected, question


FINANCE_AND_SALES = [
    "What was my revenue last month?", "Who owes me money?", "Why did my expenses go up?",
    "What are my top expenses in the last 3 months?", "Show me any unusual transactions",
    "Which customers brought the most revenue last month?", "Show my monthly trend this financial year",
    "What was my profit margin last month?", "How much did I spend on advertising?", "Did I make a loss last month?",
    "Which products sold best last month?", "Which customers stopped buying?", "Which days are busiest?",
    "What is my average order value?", "How many orders did we get on WhatsApp?", "Which items sell best on weekends?",
    "How much did we sell last month?", "Who are my top customers by sales booked?", "How many products did we sell?",
    "Why are my sales higher than revenue received?",
]  # fmt: skip


@pytest.mark.parametrize("question", FINANCE_AND_SALES)
def test_finance_and_sales_questions_do_not_pull_in_inventory(app, question):
    selected = select_modules(question, modules(app))
    assert selected is not None and "inventory" not in selected and "profitstock" not in selected, (question, selected)


def test_a_question_with_only_shared_words_still_offers_every_module(app):
    """By design (scoring.py): when no module is clearly meant, nothing is ruled out, Inventory included."""
    assert select_modules("How did my business perform last month?", modules(app)) is None
