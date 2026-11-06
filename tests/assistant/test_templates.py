"""Template answers (common questions answered by ForQen without AI), module scoring and tool preselection.

Uses the shared read-only demo app (Traders, Kitchen, empty New Shop; today = 9 Oct 2026)."""

from __future__ import annotations

import re
from datetime import date

import pytest

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import AnswerMode, Assistant
from forqen.assistant.core.assistant import PRIVACY_BLOCK
from forqen.assistant.core.scoring import select_modules
from forqen.assistant.core.templates import match_intent, opening
from forqen.services.read_cache import read_cache

from .conftest import ScriptedProvider

TODAY = date(2026, 10, 9)
BUSINESSES = ("biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop")
MONEY = re.compile(r"[−-]?\+?₹\d{1,3}(?:,\d{2,3})*(?:\.\d{2})?")
PERIODS = ("last_month", "this_month", "last_3_months", "this_financial_year", "all")


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business="biz_demo_traders"):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)


def modules(app):
    return app.assistant.registry.modules()


# ------------------------------------------------------------------ what matches

MATCHES = {
    # supplier prices and expiry
    "Which supplier prices went up?": ("inventory.price_rises", None),
    "What is expiring soon?": ("inventory.expiring", None),
    "Do I have expired stock?": ("inventory.expired", None),
    # every Home suggested prompt
    "Analyse my financial performance.": ("finance.performance", None),
    "Explain my revenue and expenses.": ("finance.revenue_and_expenses", None),
    "Review my outstanding invoices.": ("finance.receivables", None),
    "Identify unusual transactions.": ("finance.unusual", None),
    "Which products sold best last month?": ("sales.best_products", "last_month"),
    "Which customers stopped buying?": ("sales.lapsed_customers", None),
    "Which days are busiest?": ("sales.busiest_days", None),
    "Why are my sales higher than revenue received?": ("insights.booked_vs_received", None),
    # other phrasings
    "How did my business perform last month?": ("finance.performance", "last_month"),
    "how is my business doing this financial year": ("finance.performance", "this_financial_year"),
    "What was my profit this month?": ("finance.profit", "this_month"),
    "Did we make a profit in the last 3 months?": ("finance.profit", "last_3_months"),
    "What are my top expenses in the last 3 months?": ("finance.top_expenses", "last_3_months"),
    "Where is my money going?": ("finance.top_expenses", None),
    "Why did my expenses go up?": ("finance.expense_increase", None),
    "Why did expenses increase last month?": ("finance.expense_increase", "last_month"),
    "Who owes me money?": ("finance.receivables", None),
    "Can you please show me my overdue invoices?": ("finance.receivables", None),
    "Show my monthly trend this financial year": ("finance.monthly_trend", "this_financial_year"),
    "What data do you have about my business?": ("finance.data_coverage", None),
    "How were sales last month?": ("sales.summary", "last_month"),
    "What's my average order value?": ("sales.summary", None),
    "What are my top selling products?": ("sales.best_products", None),
    "Who are my biggest customers?": ("sales.top_customers", None),
    "Which channel brings most of our orders?": ("sales.channels", None),
    "Why is sales booked different from money received last month?": ("insights.booked_vs_received", "last_month"),
    "How much cash do I have?": ("finance.cash", None),
    "What is my cash position?": ("finance.cash", None),
    "What's my bank balance?": ("finance.cash", None),
    "What was my cash position last month?": ("finance.cash", "last_month"),
    "Who should I call?": ("finance.call_today", None),
    "Show my collections list": ("finance.call_today", None),
    "Who owes me the most?": ("finance.owes_most", None),
    "Which customer owes us the most money?": ("finance.owes_most", None),
    "Who pays late?": ("finance.pays_late", None),
    "Who are my slow payers?": ("finance.pays_late", None),
    "What do I owe?": ("finance.what_i_owe", None),
    "How much do we owe our suppliers?": ("finance.what_i_owe", None),
    "Show my bills to pay": ("finance.what_i_owe", None),
    "Which supplier bills are overdue?": ("finance.overdue_bills", None),
    "Show my overdue bills": ("finance.overdue_bills", None),
    "Will I run short of cash?": ("finance.run_short", None),
    "Do we have enough money?": ("finance.run_short", None),
    "What's my lowest balance next month?": ("finance.lowest_balance", None),
    "What will be my lowest balance?": ("finance.lowest_balance", None),
    "Which quotations are pending?": ("finance.pending_quotations", None),
    "Show my open quotations": ("finance.pending_quotations", None),
    "How much did I invoice last month?": ("finance.invoiced", "last_month"),
    "How much have we billed this financial year?": ("finance.invoiced", "this_financial_year"),
    "Prepare my CA pack for last month": ("finance.ca_pack", "last_month"),
    "Download the accountant's pack for last financial year": ("finance.ca_pack", "last_financial_year"),
    "Where can I get my CA pack?": ("finance.ca_pack", None),
    "What needs my attention?": ("alerts.needs_attention", None),
    "Show me my alerts": ("alerts.needs_attention", None),
    "Anything urgent?": ("alerts.urgent", None),
    "Is there anything urgent?": ("alerts.urgent", None),
}

# Questions a template cannot answer faithfully: none may match (they go to the AI, or to the router without AI).
NEAR_MISSES = [
    "Which supplier prices went up last month?",  # a period: this is as of today
    "Which supplier prices went up the most?",  # a ranking the template does not state
    "Why did supplier prices go up?",  # a cause
    "Did Rajhans raise prices?",  # a name
    "Who is cheapest?",  # for what
    "Who is cheapest for cables except copper?",  # an exclusion
    "Who is cheapest for cables last month?",  # a period
    "What is expiring next year?",  # another time
    "What is expiring at the Pune branch?",  # a condition
    "Do I have expired stock in the godown?",  # a condition
    "Is this milk expired?",  # one thing
    "Should I write off the expired stock?",  # advice
    "What needed my attention last month?",  # a period: alerts are as of now
    "Anything urgent about Sharma Traders?",  # a name
    "Anything urgent except the bills?",  # an exclusion
    "Why is this alert urgent?",  # a question about one alert
    "What needs my attention in stock only?",  # a condition
    "Turn off the low stock alerts",  # a request to change settings
    "Send me an SMS when something is urgent",  # ForQen does not send alerts anywhere
    "Prepare my CA pack for Q2",  # a number
    "Prepare my CA pack for August",  # a month name
    "Prepare my CA pack and email it to my accountant",  # a second request ForQen does not do
    "What is a CA pack?",  # a question about the feature, not a request for it
    "Why does my CA pack say tax not recorded?",
    "Prepare my CA pack without the transactions",  # an exclusion
    "Which products sold best on weekends?",  # a condition
    "Which products sold best in August?",  # a month name
    "Which products sold best in 2026?",  # a year
    "Which products sold best this quarter?",  # a period the templates do not take
    "Which products sold best this week?",
    "Which products sold best yesterday?",
    "Which products sold best last month compared with the month before?",  # a comparison
    "Who owes me money last month?",  # an as-of-today answer cannot honour a period
    "Who owes me money except Sharma Traders?",  # an exclusion and a name
    "Which customers stopped buying last month?",
    "How did my business perform last month vs the month before?",
    "How did my business perform last month and this month?",  # two periods
    "Why is my profit so low?",  # "why" for an intent that does not explain causes
    "Why did revenue fall last month?",
    "Why did my sales drop?",
    "What are my top expenses only in rent?",
    "What are my top expenses excluding salaries?",
    "What are my top expenses for the shop in Pune?",  # a place
    "How is the chicken biryani selling?",  # a product name
    "How much did Sai Builders & Developers buy?",  # a customer name
    "Who are my top customers by orders?",  # an ordering the template does not use
    "Who are my top 3 customers?",  # a number
    "Which days are busiest for delivery orders?",
    "Which channel brings most of our orders on weekends?",
    "What was my profit if I ignore the loan?",
    "And what about last month?",  # a follow-up
    "Show me that again",
    "Explain it in more detail",
    "How did my business perform during Diwali?",
    'Which products sold "best"?',  # quotes
    "Are we selling more than we are collecting this quarter?",
    "Compare sales booked with revenue for last month",
    "What would my profit be if I raised prices by 10%?",
    "How were sales between 1 and 15 September?",
    "Which products sold best in the last 2 months?",
    "How do I improve my profit?",
    "How much cash will I have next month?",  # "next month" is not a forecast window: the AI uses the forecast tools
    "Who owes me money and which products sold best?",  # two questions in one
    "Why are my sales higher than revenue received in August?",
    "Show my monthly trend for the last 12 months",
    "What did we sell most of last month?",  # not a declared phrasing: the AI handles it
    "Who should I call about the delivery?",  # another subject
    "Who owes me the most in Pune?",  # a condition
    "Who pays late on rent?",  # the business's own payments, not customers'
    "Who pays late and who owes me the most?",  # two questions in one
    "Who owes me the most last month?",  # as of today only
    "Did anyone promise to pay?",  # needs this week or last week
    "Who should I chase first?",  # usually about the tasks just listed: the AI has the conversation
    "What do I owe Om Wholesale?",  # one supplier
    "Which bills are due?",  # needs this week or last week
    "What did I owe last month?",  # as of today only
    "Which supplier bills are overdue by more than 30 days?",  # a condition
    "Which bills are due this week and who owes me money?",  # two questions in one
    "Can I pay salaries on the 5th?",  # a specific date: the AI uses the projected balance tool
    "Will I run short of cash if I buy a new van?",  # a condition
    "What was my lowest balance last month?",  # the past, not the forecast
    "How much cash will I have in 60 days?",  # only 30 days has a template
    "Can I afford ₹2,00,000 for new stock?",  # an amount
    "Which quotations are pending for Kiran Stores?",  # one customer
    "How much did I invoice Kiran Stores last month?",  # one customer
    "Which quotations were accepted last month?",  # another status and a period
]


def test_there_are_enough_near_misses():
    assert len(NEAR_MISSES) >= 30


@pytest.mark.parametrize("question", list(MATCHES))
def test_common_questions_match_their_intent_and_period(app, question):
    found = match_intent(question, modules(app))
    intent, period = MATCHES[question]
    assert found is not None and found.intent.id == intent, question
    assert found.stated_period is (period is not None)
    if period:
        assert found.period_name == period


@pytest.mark.parametrize("question", NEAR_MISSES)
def test_near_misses_do_not_match(app, question):
    assert match_intent(question, modules(app)) is None, question


def test_without_a_stated_period_the_default_is_used_and_specific_intents_never_use_all_dates(app):
    assert match_intent("Analyse my financial performance.", modules(app)).period_name == "last_month"
    assert match_intent("Analyse my financial performance.", modules(app), "last_6_months").period_name == "last_6_months"
    assert match_intent("Why did my expenses go up?", modules(app), "all").period_name == "last_month"  # nothing to compare all with
    assert match_intent("Who owes me money?", modules(app), "last_6_months").period_name is None  # as of today


def test_the_opening_names_the_period(app):
    assert opening("last_month", TODAY) == "In September 2026"
    assert opening("this_month", TODAY) == "So far this month (1 to 9 October 2026)"
    assert opening("last_3_months", TODAY) == "In the last 3 complete months (July 2026 to September 2026)"
    assert opening("this_financial_year", TODAY) == "In the financial year 2026–27 so far (1 April 2026 to 9 October 2026)"
    assert opening(None, TODAY) == "As of 9 October 2026"


# ------------------------------------------------------------------ the answers


def _displayed(results) -> set[str]:
    """Every money figure exactly as the tools display it."""
    texts = [f.value for r in results for f in r.facts] + [str(v) for r in results for row in r.rows for v in row.values()]
    texts += list(m for r in results for m in r.missing)
    return {token for text in texts for token in MONEY.findall(text)}


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period", PERIODS)
@pytest.mark.slow
def test_every_template_on_every_business_and_period(app, business, period):
    c = ctx(app, business)
    seen = 0
    with read_cache():  # the demo data is read-only: each set of records is read once for the ~26 answers
        answers = {q: app.assistant.answer(c, q, default_period=period) for q in MATCHES}
    for question, (intent, stated) in MATCHES.items():
        answer = answers[question]
        if answer.mode is not AnswerMode.TEMPLATE:
            # only the bridge may decline (New Shop has nothing to explain); it then shows verified figures, no AI
            assert intent == "insights.booked_vs_received" and business == "biz_demo_newshop", (question, answer.mode)
            assert answer.mode is AnswerMode.OFFLINE
            continue
        seen += 1
        assert answer.intent == intent and not answer.is_ai_written and answer.unverified == ()
        found = match_intent(question, modules(app), period)
        assert answer.text.startswith(opening(found.period_name, TODAY) + ","), (question, answer.text[:80])
        assert set(MONEY.findall(answer.text)) <= _displayed(answer.results), question  # figures exactly as displayed
    bridge = sum(intent == "insights.booked_vs_received" for intent, _ in MATCHES.values())
    assert seen == len(MATCHES) - (bridge if business == "biz_demo_newshop" else 0)


def test_templates_handle_empty_data_and_too_few_named_customers_honestly(app):
    shop = ctx(app, "biz_demo_newshop")
    assert app.assistant.answer(shop, "How did my business perform last month?").text == (
        "In September 2026, your records have no transactions, so there is nothing to show yet.")
    assert "No sales orders are recorded yet." in app.assistant.answer(shop, "How were sales last month?").text
    kitchen = app.assistant.answer(ctx(app, "biz_demo_kitchen"), "Who are my top customers?")
    assert "there is no customer ranking to give" in kitchen.text and "A customer ranking would be misleading" in kitchen.text
    partial = app.assistant.answer(ctx(app), "What was my profit this month?")
    assert partial.text.startswith("So far this month (1 to 9 October 2026),")


def test_the_expense_template_says_what_changed_never_why(app):
    answer = app.assistant.answer(ctx(app, "biz_demo_kitchen"), "Why did my expenses go up?")
    assert answer.intent == "finance.expense_increase"
    assert "did not go up" in answer.text and "A few categories still went up:" in answer.text  # Kitchen: −₹1,74,460 in September
    assert "your records don't show the reasons behind them" in answer.text and "because" not in answer.text.lower()
    assert "+₹0 " not in answer.text  # an unchanged category is never listed as having gone up
    traders = app.assistant.answer(ctx(app), "Why did my expenses go up?")  # Traders: pre-Diwali stock purchases in September
    assert "your expenses went up" in traders.text and "These categories went up the most:" in traders.text
    assert "because" not in traders.text.lower()
    kitchen_3m = app.assistant.answer(ctx(app, "biz_demo_kitchen"), "Why did expenses increase in the last 3 months?")
    assert kitchen_3m.text.startswith("In the last 3 complete months (July 2026 to September 2026), your expenses")


def test_template_answers_use_real_names_and_are_labelled_as_forqens(app):
    answer = app.assistant.answer(ctx(app), "Review my outstanding invoices.")
    assert answer.mode is AnswerMode.TEMPLATE and "Sai Builders & Developers" in answer.text  # nothing left the computer
    assert not answer.is_ai_written and answer.models_contacted == ()


def test_a_template_that_fails_the_grounding_check_is_not_shown(app):
    intent = next(i for m in modules(app) for i in m.intents if i.id == "finance.profit")
    real = intent.render
    object.__setattr__(intent, "render", lambda inp: f"{inp.when}, you made ₹9,99,999.")  # Intent is frozen
    try:
        answer = app.assistant.answer(ctx(app), "What was my profit last month?")
    finally:
        object.__setattr__(intent, "render", real)
    assert answer.mode is not AnswerMode.TEMPLATE and "₹9,99,999" not in answer.text  # the normal path answered


# ------------------------------------------------------------------ history sent to an AI provider


def test_names_from_a_template_answer_are_replaced_in_the_history_sent_to_the_ai(app):
    from forqen.ai.providers import ChatMessage

    c = ctx(app)
    template = app.assistant.answer(c, "Review my outstanding invoices.")
    raw = "Sai Builders & Developers"
    assert raw in template.text
    plan = AIReply(tool_calls=(ToolCall("finance__get_receivables", {}),))
    provider = ScriptedProvider([plan, AIReply("They have 5 invoices overdue.")])
    history = [ChatMessage("user", "Review my outstanding invoices."), ChatMessage("assistant", template.text)]
    Assistant(provider, app.assistant.registry, clock=app.finance.today).answer(c, "Why is that customer so late?", history)
    sent = str(provider.requests)
    assert raw not in sent and "Party A" in sent
    names = app.assistant.registry._party_names(c)
    assert not [n for n in names if n in sent]  # no raw customer or supplier name anywhere in either request


def test_history_that_cannot_be_checked_is_withheld(app, monkeypatch):
    from forqen.ai.providers import ChatMessage

    c = ctx(app)
    monkeypatch.setattr(type(app.assistant.registry), "_party_names", lambda self, ctx: (_ for _ in ()).throw(RuntimeError("down")))
    provider = ScriptedProvider([])
    answer = Assistant(provider, app.assistant.registry, clock=app.finance.today).answer(
        c, "Why is that customer so late?", [ChatMessage("assistant", "Sai Builders & Developers owes ₹56,864.00")])
    assert answer.error == PRIVACY_BLOCK and provider.requests == []  # nothing was sent


def test_names_are_left_alone_when_the_user_shares_names(app):
    from forqen.ai.providers import ChatMessage

    provider = ScriptedProvider([AIReply("Hello, nothing to look up.")])
    Assistant(provider, app.assistant.registry, clock=app.finance.today).answer(
        ctx(app), "Thanks!", [ChatMessage("assistant", "Sai Builders & Developers owes you money.")], share_names=True)
    assert "Sai Builders & Developers" in str(provider.requests)


# ------------------------------------------------------------------ module scoring and tool preselection


@pytest.mark.parametrize("question, expected", [
    ("Which customers stopped buying?", {"sales"}),
    ("Show sales by channel last month", {"sales"}),
    ("What did we sell most of last month?", {"sales"}),
    ("How much revenue did I make last month?", {"finance"}),
    ("Which customers brought the most revenue last month?", {"finance"}),
    ("Who owes me money?", {"finance"}),
    ("Why are sales and revenue different last month?", {"finance", "sales", "insights"}),  # both modules and their bridge, not Inventory
    ("Compare sales booked with revenue for last month", {"finance", "sales", "insights"}),
    ("Are we selling more than we are collecting this quarter?", {"finance", "sales", "insights"}),
    ("Who are my top customers?", None),  # only a shared word: unsure, every module
    ("Tell me something useful", None),
    ("Which customers pay late?", {"finance"}),
    ("Did anyone promise to pay this week?", {"finance"}),
    ("Show my payables", {"finance"}),
    ("Will I run short of cash?", {"finance"}),
    ("Which quotations are pending?", {"finance"}),
])  # fmt: skip
def test_module_scoring(app, question, expected):
    assert select_modules(question, modules(app)) == expected


def test_the_planner_gets_only_the_relevant_tools_and_every_tool_when_unsure(app):
    c = ctx(app)
    all_tools = {t.name for t in app.assistant.provider_tools(c)}
    sales_only = {t.name for t in app.assistant.provider_tools(c, "Which customers stopped buying?")}
    unsure = {t.name for t in app.assistant.provider_tools(c, "Tell me something useful")}
    both = {t.name for t in app.assistant.provider_tools(c, "Why are sales and revenue different last month?")}
    assert sales_only and all(n.startswith("sales__") for n in sales_only) and sales_only < all_tools
    assert unsure == all_tools and "insights__explain_booked_vs_received" in both
    assert both == {n for n in all_tools if n.split("__")[0] in ("finance", "sales", "insights", "core")}  # no Inventory
    assert "core__compare_figures" not in sales_only  # comparing across modules needs two modules


def test_a_module_that_declares_no_topics_is_never_left_out(app):
    from dataclasses import replace

    plain = [m for m in modules(app) if m.id in ("finance", "sales")]
    silent = [replace(plain[1], topics=())]
    assert select_modules("Who owes me money?", [plain[0], *silent]) is None  # Sales cannot be ruled out


def test_the_no_ai_router_no_longer_adds_finance_tools_to_sales_questions(app):
    from forqen.assistant.core.router import route

    calls = [c.name for c in route("Which customers stopped buying?", app.assistant.registry, ctx(app))]
    assert calls == ["sales.get_lapsed_customers"]


def test_a_customer_in_the_history_and_in_the_tool_results_gets_exactly_the_same_label(app):
    """One redactor per request: a name keeps the label it first got (history is redacted first, with the neutral
    "Party"), so the tool results of the same request use that exact label for the same customer."""
    import json

    from forqen.ai.providers import ChatMessage

    c = ctx(app)
    template = app.assistant.answer(c, "Review my outstanding invoices.")  # real names, e.g. Sai Builders & Developers
    plan = AIReply(tool_calls=(ToolCall("finance__get_receivables", {}),))  # its results name the same customers
    provider = ScriptedProvider([plan, AIReply("They have several invoices overdue.")])
    history = [ChatMessage("user", "Review my outstanding invoices."), ChatMessage("assistant", template.text)]
    Assistant(provider, app.assistant.registry, clock=app.finance.today).answer(c, "Why is that customer so late?", history)
    answer_request = provider.requests[1]
    in_history = re.search(r"INV-DT-421 from ([A-Z][a-z]+ [A-Z]\d*)", answer_request["messages"][1].content).group(1)
    data = json.loads(answer_request["system"].split("VERIFIED DATA (JSON from ForQen's calculations):\n", 1)[1])
    in_results = next(row["customer"] for r in data for row in r.get("rows", []) if row.get("invoice") == "INV-DT-421")
    assert in_history == in_results == "Party A"
    assert "Sai Builders" not in str(provider.requests)


def test_the_cash_position_answer_uses_only_verified_figures(app):
    with read_cache():
        answer = app.assistant.answer(ctx(app), "How much cash do I have?")
    assert answer.mode is AnswerMode.TEMPLATE and answer.intent == "finance.cash"
    cash = next(r for r in answer.results if r.tool == "finance.get_cash_position")
    money_in, money_out = cash.fact("Money in"), cash.fact("Money out")
    assert money_in is not None and money_in.value in answer.text and money_out.value in answer.text
    assert cash.fact("Net cash flow").amount == money_in.amount - money_out.amount
    assert cash.fact("Owed by customers (today)") is not None
    # without an uploaded statement, the answer says the bank balance is unknown instead of inventing one
    if cash.fact("Bank balance (latest statement)") is None:
        assert "doesn't know your bank balance" in answer.text


@pytest.mark.parametrize("question", ["How much cash will I have in 30 days?", "How much money will we have in the next 30 days?",
                                      "What will my bank balance be 30 days from now?"])  # fmt: skip
def test_the_30_day_forecast_question_matches_with_its_own_period(app, question):
    found = match_intent(question, modules(app), None, TODAY)
    assert found is not None and found.intent.id == "finance.cash_in_30_days"
    assert (found.dates.start, (found.dates.end - found.dates.start).days) == (TODAY, 29)
    assert match_intent("How much cash will I have?", modules(app), None, TODAY) is None  # the 30 days are required


def test_forecast_answers_say_estimate_and_the_overdue_not_counted(app):
    for business in ("biz_demo_traders", "biz_demo_kitchen"):
        for question in ("Will I run short of cash?", "What's my lowest balance next month?", "How much cash will I have in 30 days?"):
            answer = app.assistant.answer(ctx(app, business), question)
            assert answer.mode is AnswerMode.TEMPLATE and answer.unverified == (), (business, question)
            assert "estimate, not a guarantee" in answer.text and "Overdue invoices not counted" in answer.text
    empty = app.assistant.answer(ctx(app, "biz_demo_newshop"), "Will I run short of cash?")
    assert "no cash forecast yet" in empty.text and "balance" in empty.text

