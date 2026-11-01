"""Phase 6.4 fixes to Phase 6.3: a per product comparison, threshold and mute for supplier price alerts, a confirmation
before writing off more than the expected stock, and quantities with proper singular and plural units."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import count

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.models.wording import quantity_noun
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
from forqen.modules.inventory.prices import COMPARE_AVERAGE, COMPARE_LAST, CostPoint, RiseRule, default_compare, price_rises

TODAY = date(2026, 10, 15)
D = Decimal
_n = count(1)
# Jumps about on every delivery, but its average barely moves: a rise against the last purchase, not against the average.
JITTER = ((80, "100"), (60, "96"), (40, "104"), (20, "96"), (5, "101"))


def point(days_ago: int, cost: int) -> CostPoint:
    return CostPoint(1, "P", TODAY - timedelta(days=days_ago), "Om", Unit.PIECE, cost, D(10), cost * 10)


def test_defaults_depend_on_tracking_expiry():
    assert default_compare(True) == COMPARE_AVERAGE and default_compare(False) == COMPARE_LAST


def test_a_rule_compares_with_the_chosen_basis_only():
    points = [point(40, 100_00), point(30, 100_00), point(5, 106_00)]
    assert price_rises(points, TODAY, rules={1: RiseRule(COMPARE_LAST)})[0].old_basis == "previous purchase"
    assert price_rises(points, TODAY, rules={1: RiseRule(COMPARE_AVERAGE)})[0].old_basis == "90-day average"
    jitter = [point(days, int(cost) * 100) for days, cost in JITTER]
    assert price_rises(jitter, TODAY, rules={1: RiseRule(COMPARE_LAST)})
    assert not price_rises(jitter, TODAY, rules={1: RiseRule(COMPARE_AVERAGE)})


def test_a_products_threshold_replaces_the_rules():
    points = [point(30, 100_00), point(5, 106_00)]
    assert price_rises(points, TODAY, 5, {1: RiseRule(COMPARE_LAST, 7)}) == []
    assert price_rises(points, TODAY, 50, {1: RiseRule(COMPARE_LAST, 6)})


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("a") / "a.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"pricealert{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Price Alert {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def product(app, ctx, name, *, tracks=False):
    return app.parties.create_product(ctx, ProductDraft(name, Unit.PIECE, kind=ProductKind.STOCK, tracks_stock=True, tracks_expiry=tracks))


def buy(app, ctx, name, lines, batch="", expiry=None):
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "batch", "expiry")
    rows = []
    for i, (ago, cost) in enumerate(lines):
        values = (f"{name}-{i}", f"{TODAY - timedelta(days=ago):%d/%m/%Y}", "Om Traders", name, "10", cost, "", batch, f"{expiry:%d/%m/%Y}" if expiry else "")
        rows.append({"row": i + 2, **dict(zip(keys, values, strict=True))})
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(ctx),
                                    known_products=app.inventory.known_products(ctx), known_suppliers=app.inventory.supplier_names(ctx))  # fmt: skip
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)


def price_alerts(app, ctx):
    return [a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.price_up"]


def test_the_default_comparison_follows_tracks_expiry_and_a_choice_replaces_it(app):
    ctx = business(app)
    fresh = product(app, ctx, "Paneer", tracks=True)
    product(app, ctx, "Cable")
    buy(app, ctx, "Paneer", JITTER)
    buy(app, ctx, "Cable", JITTER)
    assert [a.title.split(":")[0] for a in price_alerts(app, ctx)] == ["Cable"]
    app.inventory.update_price_alert_settings(ctx, fresh, compare=COMPARE_LAST, threshold=None, muted=False)
    assert sorted(a.title.split(":")[0] for a in price_alerts(app, ctx)) == ["Cable", "Paneer"]


def test_a_product_can_set_its_threshold_or_mute_its_alert(app):
    ctx = business(app)
    pid = product(app, ctx, "Lamp")
    buy(app, ctx, "Lamp", ((30, "100"), (5, "106")))
    assert price_alerts(app, ctx)
    app.inventory.update_price_alert_settings(ctx, pid, compare=None, threshold=7, muted=False)
    assert not price_alerts(app, ctx)
    app.inventory.update_price_alert_settings(ctx, pid, compare=None, threshold=6, muted=False)
    assert price_alerts(app, ctx)
    app.inventory.update_price_alert_settings(ctx, pid, compare=None, threshold=None, muted=True)
    assert not price_alerts(app, ctx)
    assert app.inventory.price_rises(ctx)  # muting hides the alert, not the facts on the Supplier prices page
    assert any(e.action == "product.price_alert_settings" for e in app.businesses.recent_activity(ctx, limit=10))
    for bad in ({"compare": "other", "threshold": None}, {"compare": None, "threshold": 0}, {"compare": None, "threshold": 101}):
        with pytest.raises(ValidationError):
            app.inventory.update_price_alert_settings(ctx, pid, muted=False, **bad)


def test_viewers_cannot_change_price_alert_settings(app):
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        app.inventory.update_price_alert_settings(viewer, 1, compare=None, threshold=None, muted=True)


def test_writing_off_more_than_expected_stock_needs_the_confirmation(app):
    ctx = business(app)
    pid = product(app, ctx, "Sauce", tracks=True)
    buy(app, ctx, "Sauce", ((40, "100"),), "OLD", TODAY - timedelta(days=1))
    assert app.inventory.write_off_excess(ctx, pid, "10") is None  # exactly the expected stock
    assert app.inventory.write_off_excess(ctx, pid, "12") == (D(12), D(10))
    with pytest.raises(ValidationError, match="more than the total expected stock of 10"):
        app.inventory.write_off_expired(ctx, pid, "OLD", "12")
    assert app.inventory.adjustments(ctx) == []
    app.inventory.write_off_expired(ctx, pid, "OLD", "12", over_expected_confirmed=True)
    assert [a.quantity_change for a in app.inventory.adjustments(ctx)] == [D(-12)]


@pytest.mark.parametrize("quantity, unit, expected", [("1", "piece", "1 piece"), ("5", "piece", "5 pieces"), ("2.5", "litre", "2.5 litres"),
                                                      ("6.2", "kg", "6.2 kg"), ("2", "box", "2 boxes"), ("3", "dozen", "3 dozen"), ("1", "box", "1 box")])  # fmt: skip
def test_quantities_agree_with_their_unit(quantity, unit, expected):
    assert quantity_noun(quantity, unit) == expected


def test_the_expiry_tool_and_alert_use_plural_units(app):
    ctx = business(app)
    product(app, ctx, "Sauce", tracks=True)
    buy(app, ctx, "Sauce", ((40, "100"),), "OLD", TODAY - timedelta(days=1))
    assert "10 pieces past the expiry date" in next(a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.expired").detail
