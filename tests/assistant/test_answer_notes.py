"""Tool notes, row labels and period names inside Hindi and Gujarati answers: translated, with figures identical and the figure check still passing."""

from __future__ import annotations

import re

import pytest

from forqen.assistant.core import AnswerMode
from forqen.assistant.core.phrasings import ROWS
from forqen.i18n import in_language
from forqen.i18n.tool_words import column_name, localize

FIGURE = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")
BUSINESSES = ("biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop")


@pytest.mark.parametrize("language, english, translated", [
    ("hi", "Records include DEMO DATA, not real figures.", "इन रिकॉर्ड में DEMO DATA है, असली आंकड़े नहीं।"),
    ("gu", "Records include DEMO DATA, not real figures.", "આ રેકોર્ડમાં DEMO DATA છે, અસલી આંકડા નથી."),
    ("hi", "Showing 12 of 13", "13 में से 12 दिखाए"),
    ("gu", "Showing 12 of 13", "13 માંથી 12 બતાવ્યા"),
    ("hi", "370 pieces", "370 पीस"),
    ("gu", "1 piece", "1 પીસ"),
    ("hi", "As of 05 Nov 2026", "05 Nov 2026 तक"),
    ("gu", "As of 05 Nov 2026", "05 Nov 2026 સુધી"),
    ("hi", "Last month, October 2026", "पिछला महीना, अक्टूबर 2026"),
    ("gu", "Net profit September 2026", "નેટ પ્રોફિટ સપ્ટેમ્બર 2026"),
    ("hi", "Not counted in profit: Tax payment", "मुनाफ़े में नहीं गिना: टैक्स पेमेंट"),
])  # fmt: skip
def test_tool_words_in_the_language(language, english, translated):
    with in_language(language):
        assert localize(english) == translated


@pytest.mark.parametrize("language, heading", [("hi", "अनुमानित स्टॉक"), ("gu", "અંદાજિત સ્ટોક")])
def test_a_row_key_becomes_a_heading_in_the_language(language, heading):
    with in_language(language):
        assert column_name("expected_stock") == heading


def test_english_stays_exactly_as_the_tool_wrote_it():
    assert localize("Records include DEMO DATA, not real figures.") == "Records include DEMO DATA, not real figures."
    assert column_name("expected_stock") == "Expected stock"


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_names_are_left_alone(language):
    with in_language(language):
        assert localize("Sai Builders & Developers") == "Sai Builders & Developers"


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_every_note_keeps_its_figures(language):
    samples = ["Showing 12 of 13", "Only 2.3% of Sales booked comes from 5 named customers; most orders have no customer name (walk-in, counter or delivery-platform orders). A customer ranking would be misleading, so none is given.",
               "Products: the 5 largest of 24 are listed.", "Days of stock left is an estimate: expected stock ÷ average daily quantity sold over the last 30 days.", "₹3,77,455 is past due", "about 6 days (estimate)"]  # fmt: skip
    with in_language(language):
        for text in samples:
            assert sorted(FIGURE.findall(localize(text))) == sorted(FIGURE.findall(text)), text


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("language", ["hi", "gu"])
def test_answers_with_translated_notes_keep_every_figure_and_stay_verified(demo_services, business, language):
    ctx = demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), business)
    for question in sorted({r.english for r in ROWS}):
        with in_language("en"):
            english = demo_services.assistant.answer(ctx, question)
        if english.mode is not AnswerMode.TEMPLATE:
            continue
        with in_language(language):
            answer = demo_services.assistant.answer(ctx, question)
        assert answer.mode is AnswerMode.TEMPLATE, question  # a template that fails the figure check would not be used
        assert sorted(FIGURE.findall(answer.text)) == sorted(FIGURE.findall(english.text)), question


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_the_fixed_notes_no_longer_reach_an_answer_in_english(demo_services, language):
    ctx = demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    with in_language(language):
        answers = [demo_services.assistant.answer(ctx, q).text for q in ("What is running low?", "how much did i buy", "How did my business perform last month?")]
    text = "\n".join(answers)
    for english in ("Records include DEMO DATA", "Forqen does not forecast demand", "Days of stock left is an estimate", "Purchases recorded in Inventory", " pieces"):
        assert english not in text, english


def test_every_tool_has_a_plain_name():
    from forqen.frontend.pages.settings import tool_name
    from forqen.i18n import tr

    names = """finance.get_financial_summary sales.get_top_products inventory.get_low_stock admin.get_overdue_tasks alerts.get_active_alerts insights.explain_booked_vs_received profitstock.explain_loss_with_stock""".split()
    for name in names:
        assert tool_name(name) == tr(f"tool.{name}") and "_" not in tool_name(name)
    assert tool_name("finance.get_something_new") == "Something new"


def test_the_registry_has_no_tool_without_a_name(demo_services):
    from forqen.i18n.review import read_catalog

    english = read_catalog("en")
    names = [t.name for m in demo_services.assistant.registry.modules() for t in m.tools]
    assert names and [n for n in names if f"tool.{n}" not in english] == []
