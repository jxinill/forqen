"""The same answer in three languages: template answers keep exactly the figures of the English one, Home's suggested
questions reach the same intent in every language, and names are hidden from the AI in every script."""

from __future__ import annotations

import re
import unicodedata

import pytest

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import AnswerMode
from forqen.assistant.core.phrasings import ROWS
from forqen.assistant.core.templates import match_intent
from forqen.frontend.pages import home
from forqen.i18n import in_language, tr

from .conftest import TODAY, ScriptedProvider

FIGURE = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")
INDIAN_DIGIT = re.compile(r"[०-९૦-૯]")
SCRIPT = {"hi": re.compile(r"[ऀ-ॿ]"), "gu": re.compile(r"[઀-૿]")}
PROMPTS = (*home.SUGGESTED_PROMPTS, *home.SALES_PROMPTS, *home.INVENTORY_PROMPTS, home.STOCK_LOSS_PROMPT, *home.ADMIN_PROMPTS)


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services


def _figures(text: str) -> list[str]:
    return sorted(FIGURE.findall(text))


def _answers(app, business: str):
    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)
    for question in sorted({r.english for r in ROWS}):
        with in_language("en"):
            english = app.assistant.answer(ctx, question)
        if english.mode is not AnswerMode.TEMPLATE:
            continue
        yield question, english, {lang: _in(app, ctx, question, lang) for lang in ("hi", "gu")}


def _in(app, ctx, question, language):
    with in_language(language):
        return app.assistant.answer(ctx, question)


@pytest.mark.parametrize("business", ["biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"])
def test_templates_give_exactly_the_same_figures_in_three_languages(app, business):
    seen = 0
    for question, english, others in _answers(app, business):
        seen += 1
        for language, answer in others.items():
            assert answer.mode is AnswerMode.TEMPLATE, (question, language)
            assert _figures(answer.text) == _figures(english.text), (question, language, english.text, answer.text)
            assert not INDIAN_DIGIT.search(answer.text), (question, language)
    assert seen >= 20


def test_template_answers_are_written_in_the_language(app):
    for question, _english, others in _answers(app, "biz_demo_traders"):
        for language, answer in others.items():
            assert SCRIPT[language].search(answer.text), (question, language, answer.text)


@pytest.mark.parametrize("language", ["hi", "gu"])
@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda p: p.key)
def test_homes_suggested_questions_reach_the_same_intent(app, prompt, language):
    modules = app.assistant.registry.modules()
    english = match_intent(tr(prompt.key, lang="en"), modules, None, TODAY)
    assert english is not None
    found = match_intent(tr(prompt.key, lang=language), modules, None, TODAY)
    assert found is not None and found.intent.id == english.intent.id, tr(prompt.key, lang=language)


# ------------------------------------------------------------------ names across scripts


CUSTOMERS = {"hi": "राम ट्रेडर्स", "gu": "રામ ટ્રેડર્સ"}
QUESTIONS = {"hi": "{name} से पिछले महीने कितनी कमाई हुई, ज़रा बताइए", "gu": "{name} થી ગયા મહિને કેટલી આવક થઈ, જરા કહો"}


def _sent(provider: ScriptedProvider) -> str:
    return "\n".join(m.content for r in provider.requests for m in r["messages"]) + "\n".join(r["system"] for r in provider.requests)


def _with_customer(finance, ctx, name):
    from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows

    rows = [{"row": 2, "date": "2026-09-10", "type": "Income", "amount": "80000", "category": "Sales", "counterparty": name, "description": "sale"}]
    report = validate_rows(rows, ParseOptions(today=TODAY), finance.existing_records(ctx))
    finance.import_transactions(ctx, build_plan(report, [2], source_name="names.csv"))
    return ctx


@pytest.mark.parametrize("language", ["hi", "gu"])
@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_a_name_in_any_script_is_hidden_from_the_ai_and_given_back_in_the_answer(assistant, finance, ctx, language, form):
    name = CUSTOMERS[language]
    _with_customer(finance, ctx, name)
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "last_month"}),)),
        AIReply(text="Party A: ₹80,000"),
    ])  # fmt: skip
    with in_language(language):
        answer = assistant(provider).answer(ctx, unicodedata.normalize(form, QUESTIONS[language].format(name=name)))
    sent = unicodedata.normalize("NFC", _sent(provider))
    assert name not in sent
    assert answer.mode is AnswerMode.AI and name in answer.text


@pytest.mark.parametrize("language, invented", [("hi", "पिछले महीने कमाई ₹9,99,999 रही।"), ("gu", "ગયા મહિને આવક ₹9,99,999 રહી."),
                                                ("hi", "कमाई 45 लाख रही।"), ("gu", "આવક 45 લાખ રહી.")])  # fmt: skip
def test_an_invented_figure_from_the_ai_is_rejected_in_the_language(assistant, finance, ctx, language, invented):
    _with_customer(finance, ctx, "Asha Stores")
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "last_month"}),)), AIReply(text=invented)])
    with in_language(language):
        answer = assistant(provider).answer(ctx, "How much revenue last month, broken down?")
    assert answer.mode is not AnswerMode.AI  # the verified figures are shown instead, and the refusal says why


def test_the_answer_is_asked_for_in_the_persons_language(assistant, finance, ctx):
    _with_customer(finance, ctx, "Asha Stores")
    for language, word in (("hi", "Hindi"), ("gu", "Gujarati")):
        provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "last_month"}),)), AIReply(text="₹80,000")])
        with in_language(language):
            assistant(provider).answer(ctx, "How much revenue last month, broken down?")
        assert word in provider.requests[-1]["system"]
