"""Phase 8.2: Home for a new business. The Assistant's help questions answer before any data exists (template answers, no
AI, in every language); a business with no records gets the new-business Home, one with records the normal Home."""

from __future__ import annotations

import pytest

from forqen.i18n import LANGUAGES, in_language, tr


@pytest.fixture
def newshop(demo_services):
    return demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_newshop")


@pytest.fixture
def traders(demo_services):
    return demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")


@pytest.mark.parametrize("question", ["How do I import my bank statement?", "how to upload a bank statement"])
def test_the_import_question_is_answered_on_an_empty_business(demo_services, newshop, question):
    answer = demo_services.assistant.answer(newshop, question)
    assert answer.intent == "help.import_bank_statement"
    with in_language("en"):
        assert tr("assistant.help.import_step_open") in answer.text


@pytest.mark.parametrize("question", ["What can ForQen do for my shop?", "what can forqen do for my business", "How can ForQen help my shop?"])
def test_the_what_can_it_do_question_is_answered_on_an_empty_business(demo_services, newshop, question):
    answer = demo_services.assistant.answer(newshop, question)
    assert answer.intent == "help.what_can_forqen_do"
    assert answer.text.count("\n- ") >= 5


@pytest.mark.parametrize("language", list(LANGUAGES))
def test_the_home_chips_match_in_every_language(demo_services, newshop, language):
    for key, intent in (("home.help_import_question", "help.import_bank_statement"), ("home.help_can_do_question", "help.what_can_forqen_do")):
        with in_language(language):
            question = tr(key)
        assert demo_services.assistant.answer(newshop, question).intent == intent, (language, question)


def test_the_help_answers_carry_no_figures(demo_services, newshop):
    for question in ("How do I import my bank statement?", "What can ForQen do for my shop?"):
        answer = demo_services.assistant.answer(newshop, question)
        assert not any(ch.isdigit() for ch in answer.text)
        assert all(not r.facts for r in answer.results)


def test_new_business_home_only_until_records_exist(demo_services, newshop, traders):
    from forqen.frontend.pages.home import is_new_business

    assert is_new_business(demo_services, newshop)
    assert not is_new_business(demo_services, traders)


def test_the_progress_ring_fills_with_the_steps():
    from forqen.frontend.pages.home import progress_ring

    assert "--fq-ring-share:20%" in progress_ring(1, 5)
    assert "--fq-ring-share:0%" in progress_ring(0, 0)
