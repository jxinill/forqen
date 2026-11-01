"""Supplier prices: cost history by supplier and unit, no comparison across units, the rise threshold at exactly 5%, the
margin effect with and without a selling price, "cheaper" only within 180 days and in the same unit, the alert, permissions
and tenant isolation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import count

import pytest

from forqen.app_factory import build_services
from forqen.assistant.core import Redactor
from forqen.config import Environment, Settings
from forqen.errors import PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role
from forqen.models.parties import Unit
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
from forqen.modules.inventory.prices import COMPARE_AVERAGE, CostPoint, RiseRule, cost_history, margin_effect, price_rises, supplier_comparison, weighted_average
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus
from forqen.modules.sales.models import line_total as sales_line_total
from forqen.modules.sales.repository import PlannedOrder
from forqen.services.alerts import Severity

TODAY = date(2026, 10, 15)
D = Decimal
_n = count(1)


def point(days_ago: int, cost: int, supplier="Om Traders", unit=Unit.PIECE, quantity="10", product=1) -> CostPoint:
    q = D(quantity)
    return CostPoint(product, f"P{product}", TODAY - timedelta(days=days_ago), supplier, unit, cost, q, int(q * cost))


# ------------------------------------------------------------------ pure


def test_a_rise_of_exactly_5_percent_counts_and_just_under_does_not():
    assert price_rises([point(30, 100_00), point(5, 105_00)], TODAY)[0].rise_percent == D(5)
    assert price_rises([point(30, 100_00), point(5, 104_99)], TODAY) == []


def test_the_threshold_can_be_changed():
    points = [point(30, 100_00), point(5, 105_00)]
    assert price_rises(points, TODAY, 6) == []
    assert len(price_rises(points, TODAY, 5)) == 1


def test_costs_in_different_units_are_never_compared():
    points = [point(20, 100_00, unit=Unit.PIECE), point(5, 900_00, unit=Unit.BOX)]
    assert price_rises(points, TODAY) == []
    assert supplier_comparison(points, TODAY) == []  # one supplier, two units


def test_a_rise_is_only_against_the_same_supplier():
    assert price_rises([point(20, 100_00, supplier="Om Traders"), point(5, 150_00, supplier="Deccan Traders")], TODAY) == []


def test_the_90_day_weighted_average_shows_a_rise_the_previous_purchase_does_not():
    points = [point(80, 100_00, quantity="90"), point(30, 110_00, quantity="10"), point(5, 112_00, quantity="10")]
    rise = price_rises(points, TODAY, rules={1: RiseRule(COMPARE_AVERAGE)})[0]
    assert rise.vs_previous_percent < 5 and rise.vs_average_percent >= 5
    assert weighted_average(points[:2]) == D(101_00)


def test_a_price_that_came_back_down_or_an_old_rise_is_not_recent():
    assert price_rises([point(40, 100_00), point(30, 120_00), point(5, 101_00)], TODAY) == []
    assert price_rises([point(200, 100_00), point(120, 120_00)], TODAY) == []


def test_the_rise_is_shown_from_where_it_began():
    rise = price_rises([point(60, 100_00), point(30, 106_00), point(5, 111_00)], TODAY)[0]
    assert rise.old_cost_paise == 100_00 and rise.new_cost_paise == 111_00 and rise.risen_on == TODAY - timedelta(days=30)
    assert rise.old_basis == "previous purchase"


def test_a_dip_after_a_rise_starts_the_rise_again():
    rise = price_rises([point(80, 143_00), point(70, 155_00), point(60, 139_00), point(30, 148_00), point(5, 157_00)], TODAY)[0]
    assert rise.risen_on == TODAY - timedelta(days=30) and rise.old_cost_paise == 139_00


def test_a_free_line_or_a_purchase_with_no_supplier_is_left_out():
    assert price_rises([point(30, 0), point(5, 100_00)], TODAY) == []
    assert price_rises([point(30, 100_00, supplier=""), point(5, 200_00, supplier="")], TODAY) == []


def test_margin_effect_with_and_without_a_selling_price():
    effect = margin_effect(200_00, "default selling price", 100_00, 120_00)
    assert (effect.old_margin_percent, effect.new_margin_percent) == (D(50), D(40))
    assert margin_effect(None, "", 100_00, 120_00) is None
    assert margin_effect(0, "", 100_00, 120_00) is None


def test_cheaper_is_said_only_in_the_same_unit_and_within_180_days():
    within = supplier_comparison([point(180, 90_00, supplier="Deccan"), point(5, 100_00)], TODAY)[0]
    assert within.cheapest[Unit.PIECE].supplier == "Deccan"
    assert [x.day for x in within.prices] == [TODAY - timedelta(days=180), TODAY - timedelta(days=5)]  # always with the dates
    assert supplier_comparison([point(181, 90_00, supplier="Deccan"), point(5, 100_00)], TODAY) == []  # too old to compare
    units = supplier_comparison([point(10, 90_00, supplier="Deccan", unit=Unit.BOX), point(5, 100_00)], TODAY)[0]
    assert units.cheapest == {} and len(units.prices) == 2  # listed, no winner
    same = supplier_comparison([point(10, 100_00, supplier="Deccan"), point(5, 100_00)], TODAY)[0]
    assert same.cheapest == {}  # the same price: neither is cheaper


# ------------------------------------------------------------------ through the service


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("p") / "p.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"prices{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Prices Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def buy(app, ctx, *lines):
    """Each line: (days ago, supplier, product, quantity, unit cost in rupees, unit)."""
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "unit")
    rows = [{"row": i + 2, **dict(zip(keys, (f"PB-{i}-{ago}", f"{TODAY - timedelta(days=ago):%d/%m/%Y}", s, p, q, c, "", u), strict=True))}
            for i, (ago, s, p, q, c, u) in enumerate(lines)]  # fmt: skip
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(ctx),
                                    known_products=app.inventory.known_products(ctx), known_suppliers=app.inventory.supplier_names(ctx))  # fmt: skip
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)


def sell(app, ctx, product, quantity, rupees, ago=3):
    q = D(quantity)
    line = OrderLineDraft(product, q, rupees * 100, sales_line_total(q, rupees * 100), Unit.PIECE)
    draft = OrderDraft(TODAY - timedelta(days=ago), line.line_total_paise, Channel.COUNTER, OrderStatus.COMPLETED, f"S-{product}-{ago}", "", (line,)).validated()
    app.sales._repo(ctx).insert_orders([PlannedOrder(draft, f"fp-{product}-{ago}")], source_name="t", shape="lines", rows_in_file=1,
                                       user_id=None, create_missing=True)  # fmt: skip


def test_cost_history_is_by_date_supplier_and_unit_and_a_different_unit_is_kept_apart(app):
    ctx = business(app)
    buy(app, ctx, (40, "Om Traders", "Cable", "10", "100", "roll"), (20, "Deccan Traders", "Cable", "5", "95", "roll"), (10, "Om Traders", "Cable", "1", "900", "box"))
    product = next(p for p in app.parties.products(ctx) if p.name == "Cable")
    history = app.inventory.cost_history(ctx, product.id)
    assert [(p.supplier, p.unit, p.unit_cost_paise) for p in history] == [("Om Traders", Unit.ROLL, 100_00), ("Deccan Traders", Unit.ROLL, 95_00), ("Om Traders", Unit.BOX, 900_00)]
    assert [p.day for p in history] == sorted(p.day for p in history)
    assert app.inventory.price_rises(ctx) == []  # 900 per box is not a rise on 100 per roll
    assert len(cost_history(app.inventory.purchases(ctx))) == 3


def test_margin_effect_uses_recent_sales_and_says_it_assumes_the_price_stays(app):
    ctx = business(app)
    buy(app, ctx, (40, "Om Traders", "Lamp", "10", "100", "piece"), (5, "Om Traders", "Lamp", "10", "120", "piece"))
    rise = app.inventory.price_rises(ctx)[0]
    assert app.inventory.margin_effect(ctx, rise) is None  # no selling price yet
    alert = next(a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.price_up")
    assert "selling price" not in alert.detail and "Gross margin" not in dict(alert.figures)
    sell(app, ctx, "Lamp", "2", 200)
    effect = app.inventory.margin_effect(ctx, rise)
    assert (effect.old_margin_percent, effect.new_margin_percent) == (D(50), D(40))
    alert = next(a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.price_up")
    assert "This assumes your selling price stays the same." in alert.detail
    figures = dict(alert.figures)
    assert "20" in figures["Rise"] and "Old cost" in figures and "New cost" in figures and "50" in figures["Gross margin"]


def test_one_price_alert_per_product_is_important_with_an_editable_default(app):
    ctx = business(app)
    buy(app, ctx, (40, "Om Traders", "Lamp", "10", "100", "piece"), (40, "Deccan Traders", "Lamp", "10", "100", "piece"),
        (5, "Om Traders", "Lamp", "10", "106", "piece"), (5, "Deccan Traders", "Lamp", "10", "120", "piece"))  # fmt: skip
    alerts = [a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.price_up"]
    assert len(alerts) == 1 and alerts[0].severity is Severity.IMPORTANT and "Deccan Traders" in alerts[0].title  # the largest


def test_supplier_prices_need_inventory_view_and_stay_in_their_business(app, monkeypatch):
    one, other = business(app), business(app)
    buy(app, one, (40, "Om Traders", "Lamp", "10", "100", "piece"), (5, "Om Traders", "Lamp", "10", "120", "piece"), (6, "Deccan Traders", "Lamp", "10", "90", "piece"))
    assert len(app.inventory.price_rises(one)) == 1 and len(app.inventory.supplier_comparison(one)) == 1
    assert app.inventory.price_rises(other) == [] and app.inventory.supplier_comparison(other) == [] and app.inventory.cost_history(other) == []
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.INVENTORY_VIEW})
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    for call in (app.inventory.price_rises, app.inventory.supplier_comparison, app.inventory.cost_history):
        with pytest.raises(PermissionDeniedError):
            call(viewer)


def test_the_tools_and_the_alert_send_supplier_names_through_the_redactor(app):
    ctx = business(app)
    buy(app, ctx, (40, "Om Traders", "Lamp", "10", "100", "piece"), (5, "Om Traders", "Lamp", "10", "120", "piece"), (6, "Deccan Traders", "Lamp", "10", "90", "piece"))
    tools = {t.name: t for t in app.assistant.registry.tools_for(ctx)}
    for name in ("inventory.get_price_changes", "inventory.get_supplier_comparison"):
        result = tools[name].handler(ctx, {}, Redactor(share=False))
        text = str(result.payload())
        assert result.rows and "Om Traders" not in text and "Deccan Traders" not in text and "Supplier A" in text
        assert app.assistant.registry.leaking_tools(ctx, [result]) == []
        shared = tools[name].handler(ctx, {}, Redactor(share=True))
        assert "Om Traders" in str(shared.payload())
        assert app.assistant.registry.leaking_tools(ctx, [shared]) == [name]
    alert = next(a for a in app.alerts.view(ctx).active if a.rule_id == "inventory.price_up")
    assert alert.parties == (("Om Traders", "Supplier"),)
    tool = next(s for m in app.assistant.registry.modules() if m.id == "alerts" for s in m.tools)
    assert "Om Traders" not in str(tool.handler(ctx, {}, Redactor(share=False)).payload())


def test_the_comparison_tool_can_ask_for_an_exact_product_only(app):
    ctx = business(app)
    buy(app, ctx, (9, "Om Traders", "Copper wire 1.5", "10", "100", "piece"), (6, "Deccan Traders", "Copper wire 1.5", "10", "90", "piece"))
    tool = {t.name: t for t in app.assistant.registry.tools_for(ctx)}["inventory.get_supplier_comparison"]
    assert tool.handler(ctx, {"subject": "copper wire 1.5"}, Redactor(share=True)).rows
    assert not tool.handler(ctx, {"subject": "copper"}, Redactor(share=True)).rows
    assert tool.handler(ctx, {"product": "copper"}, Redactor(share=True)).rows  # for the AI, one partial match is enough
