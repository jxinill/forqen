"""Inventory as an assistant plugin: every tool on Traders, Kitchen and New Shop, the honest edge cases (no reorder
levels, nothing counted, cost unknown, stock below zero, sold items that do not track stock), stock as it was at a past
date, supplier redaction and the leak check, permissions, and no forecasting."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
from forqen.modules.inventory.service import CountEntry
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus
from forqen.modules.sales.models import line_total as sales_line_total
from forqen.modules.sales.repository import PlannedOrder

DEMO_TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"
TOOLS = ("get_stock_summary", "get_low_stock", "get_slow_moving", "get_count_variances", "get_usage", "get_purchases_summary", "get_price_changes",
         "get_supplier_comparison", "get_expiring_stock")
D = Decimal


@pytest.fixture(scope="module")
def demo(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def run(app, business, tool, args=None, *, share_names=False, user="usr_demo_asha"):
    if args is None:
        args = {"period": "last_3_months"} if tool in ("get_count_variances", "get_usage", "get_purchases_summary") else {}
    return app.assistant.registry.run(ctx(app, business, user), f"inventory.{tool}", args, share_names=share_names)


# ------------------------------------------------------------------ every tool on the demo businesses


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("tool", TOOLS)
def test_every_tool_runs_with_typed_figures_and_its_source(demo, business, tool):
    result = run(demo, business, tool)
    assert not result.error and result.source and result.calculation and result.facts
    for fact in result.facts:
        assert not isinstance(fact.amount, float)
        if fact.unit == "paise":
            assert isinstance(fact.amount, int) and fact.value.lstrip("+−").startswith("₹"), (tool, fact)
    assert "Records include DEMO DATA, not real figures." in result.missing


@pytest.mark.parametrize("tool", TOOLS)
def test_the_new_shop_has_no_inventory_and_every_tool_says_so(demo, tool):
    result = run(demo, NEW_SHOP, tool)
    assert not result.error and result.facts == () and result.rows == ()
    assert result.missing == ("No inventory records yet: no purchases, stock counts or adjustments have been recorded.",)


def test_the_stock_summary_matches_the_inventory_overview(demo):
    overview = demo.inventory.overview(ctx(demo, TRADERS)).summary
    result = run(demo, TRADERS, "get_stock_summary")
    assert result.fact("Stock value at cost").amount == overview.stock_value_paise
    assert result.fact("Costing method").value == "weighted average purchase cost"
    assert result.fact("Products with cost unknown (left out of values)").amount == overview.cost_unknown_products == 1
    assert result.fact("Products low on stock").amount == overview.low_stock_products
    assert result.fact("Stock records begin").value == "2025-11-01"
    assert any("Copper wire 1 sq mm (90 m roll)" in m and "left out of every value" in m for m in result.missing)


def test_low_stock_lists_estimates_and_never_a_reorder_quantity(demo):
    result = run(demo, TRADERS, "get_low_stock")
    low = [s for s in demo.inventory.overview(ctx(demo, TRADERS)).stocks if s.low]
    assert result.fact("Products low on stock").amount == len(low) == len(result.rows) > 0
    assert all(r["days_of_stock_left"].endswith("days (estimate)") for r in result.rows)
    assert set(result.rows[0]) == {"product", "expected_stock", "reorder_level", "days_of_stock_left"}  # no quantity to order
    assert "ForQen does not forecast demand or suggest reorder quantities." in result.missing
    kitchen = run(demo, KITCHEN, "get_low_stock")
    assert all(r["days_of_stock_left"] == "not sold, so no estimate" for r in kitchen.rows)  # ingredients are not sold


def test_slow_moving_is_only_for_sold_and_tracked_products(demo):
    traders = run(demo, TRADERS, "get_slow_moving")
    assert traders.fact("Slow-moving products").amount == len(traders.rows) == 3
    assert traders.fact("Dead stock value").amount == sum(s.value_paise or 0 for s in demo.inventory.overview(ctx(demo, TRADERS)).stocks
                                                          if s.slow_moving)  # fmt: skip
    kitchen = run(demo, KITCHEN, "get_slow_moving")
    assert kitchen.rows == () and any("No product is both sold and tracked" in m for m in kitchen.missing)


def test_count_variances_cover_sold_and_tracked_products_only(demo):
    traders = run(demo, TRADERS, "get_count_variances")
    sold = {p.name for p in demo.inventory.products(ctx(demo, TRADERS)) if p.sales_reduce_stock}
    assert traders.rows and all(r["product"] in sold for r in traders.rows)
    short = traders.fact("Value of shortfalls (less than expected)").amount
    assert short == sum(d.value_paise or 0 for s, d in demo.inventory.count_differences(ctx(demo, TRADERS), date(2026, 7, 1),
                                                                                       date(2026, 9, 30))
                        if s.product.sales_reduce_stock and d.difference < 0)  # fmt: skip
    kitchen = run(demo, KITCHEN, "get_count_variances")
    assert kitchen.rows == () and any("No product is both sold and tracked" in m for m in kitchen.missing)


def test_usage_is_for_stock_items_that_are_not_sold(demo):
    kitchen = run(demo, KITCHEN, "get_usage")
    stock_items = {p.name for p in demo.inventory.products(ctx(demo, KITCHEN)) if p.kind is ProductKind.STOCK}
    assert kitchen.rows and all(r["product"] in stock_items for r in kitchen.rows)
    assert kitchen.fact("Value used at cost").amount > 0
    assert any("cooking or consumption, wastage and any loss" in m for m in kitchen.missing)
    traders = run(demo, TRADERS, "get_usage")
    assert traders.rows == () and any("No stock items that are not sold are tracked" in m for m in traders.missing)


def test_purchases_are_inventory_records_with_suppliers_redacted_and_no_leak(demo):
    c = ctx(demo, TRADERS)
    result = run(demo, TRADERS, "get_purchases_summary", {"period": "last_month"})
    records = demo.inventory.purchases(c, date(2026, 9, 1), date(2026, 9, 30))
    assert result.fact("Stock purchases (Inventory purchase records)").amount == sum(p.total_paise for p in records)
    suppliers = [r["supplier"] for r in result.rows if "supplier" in r]
    assert suppliers and all(s.startswith("Supplier ") for s in suppliers)
    assert not any(p.supplier_name in result.as_text() for p in records)
    assert demo.assistant.registry.leaking_tools(c, [result]) == []
    shared = run(demo, TRADERS, "get_purchases_summary", {"period": "last_month"}, share_names=True)
    assert {p.supplier_name for p in records} <= {r["supplier"] for r in shared.rows if "supplier" in r}
    assert demo.assistant.registry.leaking_tools(c, [shared]) == ["inventory.get_purchases_summary"]  # the check sees them
    assert "can differ from payments recorded in Finance because of credit and timing" in " ".join(result.missing)


def test_product_stock_finds_a_product_by_name_and_says_when_it_cannot(demo):
    result = run(demo, TRADERS, "get_product_stock", {"product": "led panel 12w"})
    assert result.title == "Product stock: LED panel 12W" and result.fact("Expected stock").value.endswith("pieces")
    assert result.rows and set(result.rows[0]) == {"date", "movement", "change", "expected_after"}
    partial = run(demo, TRADERS, "get_product_stock", {"product": "batten"})
    assert partial.title == "Product stock: LED batten 20W"
    several = run(demo, TRADERS, "get_product_stock", {"product": "copper wire"})
    assert several.facts == () and "Products with a similar name" in several.missing[0]
    missing = run(demo, TRADERS, "get_product_stock", {"product": "Garden hose"})
    assert missing.facts == () and missing.missing == ("No tracked product called “Garden hose”.",)


def test_stock_as_of_a_past_date_matches_the_service_and_a_future_date_is_refused(demo):
    c = ctx(demo, TRADERS)
    past = run(demo, TRADERS, "get_stock_summary", {"as_of": "2026-08-31"})
    assert past.fact("Stock value at cost").amount == demo.inventory.overview(c, date(2026, 8, 31)).summary.stock_value_paise
    assert past.period_start == past.period_end == date(2026, 8, 31)
    assert past.missing[0].startswith("Stock as it was at the end of 31 Aug 2026")
    assert "could not" not in past.as_text()
    future = run(demo, TRADERS, "get_stock_summary", {"as_of": "2026-12-31"})
    assert future.facts == () and "up to today" in future.error


def test_inventory_tools_need_inventory_view(demo, monkeypatch):
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.INVENTORY_VIEW})
    viewer = ctx(demo, KITCHEN, "usr_demo_meera")
    assert not [t for t in demo.assistant.registry.tools_for(viewer) if t.namespace == "inventory"]
    result = run(demo, KITCHEN, "get_stock_summary", user="usr_demo_meera")
    assert result.facts == () and "view inventory data" in result.error


def test_every_inventory_tool_is_read_only_and_namespaced(demo):
    specs = [t for t in demo.assistant.registry.tools_for(ctx(demo, TRADERS)) if t.namespace == "inventory"]
    assert {t.name.split(".")[1] for t in specs} == {*TOOLS, "get_product_stock"}
    assert all(t.read_only and t.required_permission is Permission.INVENTORY_VIEW for t in specs)


# ------------------------------------------------------------------ edge cases, on a business built step by step

TODAY = date(2026, 10, 15)


@pytest.fixture
def app(tmp_path):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "inv.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    return services


def buy(app, c, *rows):
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "unit")
    data = [{"row": i + 2, **dict(zip(keys, r, strict=True))} for i, r in enumerate(rows)]
    report = validate_purchase_rows(data, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(c),
                                    known_products=app.inventory.known_products(c), known_suppliers=app.inventory.supplier_names(c))  # fmt: skip
    app.inventory.import_purchases(c, report, source_name="bills.csv", confirmed=True)


def sell(app, c, product, quantity, when, ref):
    q = D(quantity)
    line = OrderLineDraft(product, q, 100_00, sales_line_total(q, 100_00), Unit.PIECE)
    draft = OrderDraft(when, line.line_total_paise, Channel.COUNTER, OrderStatus.COMPLETED, ref, "", (line,)).validated()
    app.sales._repo(c).insert_orders([PlannedOrder(draft, f"fp-{ref}")], source_name="t", shape="lines", rows_in_file=1,
                                     user_id=None, create_missing=True)  # fmt: skip


def product(app, c, name):
    return next(p for p in app.inventory.products(c) if p.name == name)


def test_stock_value_at_a_past_date_replays_movements_and_costs_as_they_were(app):
    """Hand-computed: 10 switches at ₹100 (20 Aug), 10 at ₹130 (10 Sep), 4 sold (15 Sep), 10 at ₹400 (5 Oct)."""
    c = ctx(app, NEW_SHOP)
    buy(app, c, ("PB-1", "20/08/2026", "Jyoti Switchgear", "Switch", "10", "100", "", "piece"))
    buy(app, c, ("PB-2", "10/09/2026", "Jyoti Switchgear", "Switch", "10", "130", "", "piece"))
    app.inventory.update_stock_settings(c, product(app, c, "Switch").id, ProductKind.BOTH, True, None)
    sell(app, c, "Switch", "4", date(2026, 9, 15), "S-1")
    buy(app, c, ("PB-3", "05/10/2026", "Jyoti Switchgear", "Switch", "10", "400", "", "piece"))
    value = {as_of: app.assistant.registry.run(c, "inventory.get_stock_summary", {"as_of": as_of}).fact("Stock value at cost").amount
             for as_of in ("2026-08-19", "2026-08-31", "2026-09-30", "2026-10-15")}  # fmt: skip
    assert value == {
        "2026-08-19": 0,  # before the first purchase
        "2026-08-31": 10 * 100_00,  # 10 at ₹100
        "2026-09-30": 16 * 115_00,  # 16 left at the average of the first two purchases, (₹1,000 + ₹1,300) ÷ 20 = ₹115
        "2026-10-15": 26 * 210_00,  # the October purchase counts only from 5 Oct: (₹1,000 + ₹1,300 + ₹4,000) ÷ 30 = ₹210
    }


def test_the_edge_cases_are_stated_in_the_results(app):
    c = ctx(app, NEW_SHOP)
    buy(app, c, ("PB-1", "01/10/2026", "Vidyut Cables", "Switch", "10", "100", "", "piece"),
        ("PB-1", "01/10/2026", "Vidyut Cables", "Masala", "5", "400", "", "kg"))  # fmt: skip
    switch = product(app, c, "Switch")
    app.inventory.update_stock_settings(c, switch.id, ProductKind.BOTH, True, None)
    sell(app, c, "Switch", "15", date(2026, 10, 10), "S-1")  # more than was bought: expected stock below zero
    oil = app.parties.create_product(c, ProductDraft("Mustard oil", Unit.LITRE))
    app.inventory.update_stock_settings(c, oil, ProductKind.STOCK, True, None)
    app.inventory.record_counts(c, [CountEntry(oil, "8")], date(2026, 10, 12))  # counted, never bought: cost unknown
    app.parties.create_product(c, ProductDraft("Veg thali", Unit.PLATE, default_price_paise=120_00))  # sold, not tracked

    summary = app.assistant.registry.run(c, "inventory.get_stock_summary", {})
    notes = " ".join(summary.missing)
    assert "No reorder levels are set, so no product is marked low on stock." in notes
    assert "2 tracked products have never been counted; their expected stock" in notes  # Switch and Masala
    assert "1 product with stock has no purchase cost and is left out of every value: Mustard oil." in notes
    assert "Expected stock is below zero for Switch: check with a count." in notes
    assert "ForQen has no recipes linking what you sell to what you use." in notes
    assert summary.fact("Stock value at cost").amount == 5 * 400_00  # Masala only: Switch is below zero, oil has no cost
    assert summary.fact("Products with cost unknown (left out of values)").amount == 1
    low = app.assistant.registry.run(c, "inventory.get_low_stock", {})
    assert low.fact("Products low on stock").amount == 0 and "No reorder levels are set" in " ".join(low.missing)
    detail = app.assistant.registry.run(c, "inventory.get_product_stock", {"product": "Switch"})
    assert detail.fact("Expected stock").value == "-5 pieces" and "check with a count" in " ".join(detail.missing)


def test_days_of_stock_left_is_the_only_estimate(app):
    c = ctx(app, NEW_SHOP)
    buy(app, c, ("PB-1", "01/09/2026", "", "Switch", "10", "100", "", "piece"))
    app.inventory.update_stock_settings(c, product(app, c, "Switch").id, ProductKind.BOTH, True, D(50))
    sell(app, c, "Switch", "4", date(2026, 10, 1), "S-1")
    [row] = app.assistant.registry.run(c, "inventory.get_low_stock", {}).rows
    assert row == {"product": "Switch", "expected_stock": "6 pieces", "reorder_level": "50 pieces",
                   "days_of_stock_left": "about 45 days (estimate)"}  # 6 ÷ (4 sold in 30 days ÷ 30)  # fmt: skip
