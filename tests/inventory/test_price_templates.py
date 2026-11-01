"""The template answers about supplier prices and expiry: real figures with dates, the estimate label, an exact product
for "who is cheapest" (anything else takes the normal path), and no template answer when there is nothing to compare."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import count

import pytest

from forqen.app_factory import build_services
from forqen.assistant.core import AnswerMode
from forqen.assistant.core.templates import match_intent
from forqen.config import Environment, Settings
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows

TODAY = date(2026, 10, 15)
WIRE = "Copper wire 1.5 sq mm (90 m roll)"
_n = count(1)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("t") / "t.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"templates{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Template Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def buy(app, ctx, *lines):
    """Each line: (days ago, supplier, product, quantity, unit cost, batch, expiry in days from today or None)."""
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "batch", "expiry")
    rows = []
    for i, (ago, supplier, product, quantity, cost, batch, expiry) in enumerate(lines):
        expires = "" if expiry is None else f"{TODAY + timedelta(days=expiry):%d/%m/%Y}"
        values = (f"PB-{i}-{ago}", f"{TODAY - timedelta(days=ago):%d/%m/%Y}", supplier, product, quantity, cost, "", batch, expires)
        rows.append({"row": i + 2, **dict(zip(keys, values, strict=True))})
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(ctx),
                                    known_products=app.inventory.known_products(ctx), known_suppliers=app.inventory.supplier_names(ctx))  # fmt: skip
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)


@pytest.fixture(scope="module")
def shop(app):
    ctx = business(app)
    buy(app, ctx, (40, "Om Traders", WIRE, "10", "1000", "", None), (5, "Om Traders", WIRE, "10", "1100", "", None),
        (6, "Deccan Traders", WIRE, "10", "950", "", None))  # fmt: skip
    return ctx


def ask(app, ctx, question):
    return app.assistant.answer(ctx, question)


def test_which_prices_went_up_gives_old_new_and_the_rise(app, shop):
    answer = ask(app, shop, "Which supplier prices went up?")
    assert answer.mode is AnswerMode.TEMPLATE and answer.intent == "inventory.price_rises" and answer.unverified == ()
    assert WIRE in answer.text and "Om Traders" in answer.text and "₹1,000" in answer.text and "₹1,100" in answer.text and "10.0%" in answer.text


def test_no_rise_is_said_plainly(app):
    ctx = business(app)
    buy(app, ctx, (5, "Om Traders", "Lamp", "1", "100", "", None))
    answer = ask(app, ctx, "Which supplier prices went up?")
    assert answer.mode is AnswerMode.TEMPLATE and "no supplier has raised a price" in answer.text


@pytest.mark.parametrize("question", [f"Who is cheapest for {WIRE}?", f"who is the cheapest for {WIRE.lower()}", f"Which supplier is cheapest for {WIRE}?"])
def test_who_is_cheapest_answers_for_an_exact_product_with_each_price_and_date(app, shop, question):
    assert match_intent(question, app.assistant.registry.modules()).intent.id == "inventory.cheapest"
    answer = ask(app, shop, question)
    assert answer.mode is AnswerMode.TEMPLATE and answer.intent == "inventory.cheapest" and answer.unverified == ()
    lines = answer.text.splitlines()
    assert "Deccan Traders" in lines[1] and "₹950" in lines[1] and "(cheapest)" in lines[1] and f"{TODAY - timedelta(days=6):%d %b %Y}" in lines[1]
    assert "Om Traders" in lines[2] and "(cheapest)" not in lines[2] and f"{TODAY - timedelta(days=5):%d %b %Y}" in lines[2]


@pytest.mark.parametrize("question", ["Who is cheapest for copper?", "Who is cheapest for Unknown thing?"])
def test_who_is_cheapest_takes_the_normal_path_without_an_exact_match(app, shop, question):
    assert ask(app, shop, question).mode is not AnswerMode.TEMPLATE


def test_who_is_cheapest_takes_the_normal_path_for_a_product_from_one_supplier(app):
    ctx = business(app)
    buy(app, ctx, (5, "Om Traders", "Lamp", "1", "100", "", None))
    assert ask(app, ctx, "Who is cheapest for Lamp?").mode is not AnswerMode.TEMPLATE


def test_expiring_and_expired_answers_use_the_estimate_label(app):
    ctx = business(app)
    for name in ("Paneer", "Sauce"):
        app.parties.create_product(ctx, ProductDraft(name, Unit.KG, kind=ProductKind.STOCK, tracks_stock=True, tracks_expiry=True))
    buy(app, ctx, (5, "Om Traders", "Paneer", "2", "300", "PN-1", 7), (40, "Om Traders", "Sauce", "3", "200", "TS-1", -1))
    soon = ask(app, ctx, "What is expiring soon?")
    assert soon.mode is AnswerMode.TEMPLATE and soon.unverified == () and "PN-1" in soon.text and "₹600" in soon.text and "TS-1" not in soon.text
    assert "first expiry first out" in soon.text
    gone = ask(app, ctx, "Do I have expired stock?")
    assert gone.mode is AnswerMode.TEMPLATE and gone.unverified == () and "TS-1" in gone.text and "₹600" in gone.text and "PN-1" not in gone.text
    assert "first expiry first out" in gone.text


def test_with_nothing_tracking_expiry_the_answers_say_so(app):
    ctx = business(app)
    assert "nothing to show" in ask(app, ctx, "What is expiring soon?").text  # no inventory records at all
    buy(app, ctx, (5, "Om Traders", "Lamp", "1", "100", "", None))
    soon = ask(app, ctx, "What is expiring soon?")
    assert "nothing is expiring soon" in soon.text and "No product tracks expiry." in soon.text
    assert "no stock has expired" in ask(app, ctx, "Do I have expired stock?").text
