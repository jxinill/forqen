"""Counts in answers read as plain English: "1 product has", "3 products have", never "product(s)". Checked on the
helper itself, and on every template answer and every tool note the assistant can show for the demo businesses."""

from __future__ import annotations

import re

import pytest

from forqen.models.wording import agree, count_noun

TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"
PLURAL_HEDGE = re.compile(r"\w\(s\)|\(es\)|\(ies\)")


def test_count_noun_and_agree():
    assert count_noun(1, "product") == "1 product" and count_noun(3, "product") == "3 products"
    assert count_noun(0, "product") == "0 products" and count_noun(2, "supply", "supplies") == "2 supplies"
    assert count_noun(1_200, "order") == "1,200 orders"
    assert (agree(1, "is", "are"), agree(2, "is", "are"), agree(0, "has", "have")) == ("is", "are", "have")


def test_the_check_catches_the_hedge():
    assert PLURAL_HEDGE.search("1 product(s) with stock") and not PLURAL_HEDGE.search("1 product with stock (estimate)")


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)


def _questions():
    from tests.assistant.test_templates import MATCHES as CORE
    from tests.inventory.test_assistant_templates import MATCHES as INVENTORY

    return list(CORE) + list(INVENTORY)


@pytest.mark.parametrize("business", [TRADERS, KITCHEN, NEW_SHOP])
@pytest.mark.slow
def test_no_template_answer_says_product_s(app, business):
    c = ctx(app, business)
    checked = 0
    for question in _questions():
        answer = app.assistant.answer(c, question)
        assert not PLURAL_HEDGE.search(answer.text), (question, PLURAL_HEDGE.search(answer.text).group(0))
        checked += 1
    assert checked >= 40


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
def test_no_tool_note_says_product_s(app, business):
    c = ctx(app, business)
    for spec in app.assistant.registry.tools_for(c):
        args = {"period": "last_3_months"} if spec.takes_period else {}
        if spec.name.endswith("get_product_stock") or spec.name.endswith("get_product_performance"):
            args["product"] = "LED panel 12W" if business == TRADERS else "Veg thali"
        result = app.assistant.registry.run(c, spec.name, args, share_names=True)
        assert not PLURAL_HEDGE.search(result.as_text()), (spec.name, PLURAL_HEDGE.search(result.as_text()).group(0))
