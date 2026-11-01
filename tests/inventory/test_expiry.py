"""Expiry: first expiry first out across sales, usage and adjustments, a per batch count replacing the estimate, the
difference shown when estimates disagree, nothing shown for products that do not track it, write off through the
adjustment rules, alert thresholds, permissions and tenant isolation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import count
from types import SimpleNamespace

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.data.repositories import MembershipRepository
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.inventory.calculations import Movement, MovementKind
from forqen.modules.inventory.expiry import ESTIMATE_LABEL, PurchaseLot, batches_for, product_batches
from forqen.modules.inventory.importer import InventoryParseOptions, RecordStatus, validate_purchase_rows
from forqen.modules.inventory.models import AdjustmentReason
from forqen.modules.inventory.service import CountEntry
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus
from forqen.modules.sales.models import line_total as sales_line_total
from forqen.modules.sales.repository import PlannedOrder
from forqen.services.alerts import Severity

TODAY = date(2026, 10, 15)
D = Decimal
_n = count(1)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


LOTS = (PurchaseLot(day(-20), "LATE", day(60), D(10), 100_00), PurchaseLot(day(-10), "EARLY", day(10), D(10), 200_00))


def left(movements=(), batch_counts=(), lots=LOTS):
    rows, total = batches_for(lots, movements, batch_counts, TODAY, average_cost=None)
    return {b.batch_ref: b.remaining for b in rows}, total


def test_earliest_expiry_goes_first_whichever_was_bought_first():
    assert left([Movement(MovementKind.SALE, day(-1), D(3))])[0] == {"EARLY": 7, "LATE": 10}


def test_sales_usage_and_adjustments_all_take_from_the_earliest_expiring_batch():
    moves = [Movement(MovementKind.SALE, day(-5), D(4)),
             Movement(MovementKind.ADJUSTMENT, day(-4), D(-2)),
             Movement(MovementKind.COUNT, day(-3), D(12))]  # fmt: skip  # 14 expected at the count: 2 used
    assert left(moves)[0] == {"EARLY": 2, "LATE": 10}
    assert left([*moves, Movement(MovementKind.SALE, day(-2), D(5))])[0] == {"LATE": 7}  # runs over into the next batch


def test_an_adjustment_that_names_a_batch_comes_from_it_first():
    assert left([Movement(MovementKind.ADJUSTMENT, day(-1), D(-3), batch_ref="LATE")])[0] == {"EARLY": 10, "LATE": 7}


def test_stock_with_no_expiry_date_goes_first_and_is_never_expired():
    lots = (*LOTS, PurchaseLot(day(-30), "", None, D(2), 10_00))
    rows, _ = batches_for(lots, [Movement(MovementKind.SALE, day(-1), D(1))], (), TODAY, average_cost=None)
    assert {b.batch_ref: b.remaining for b in rows} == {"EARLY": 10, "LATE": 10, "": 1}
    undated = next(b for b in rows if not b.batch_ref)
    assert not undated.is_expired(day(1000)) and not undated.is_expiring(TODAY, 3650)


def test_a_count_of_one_batch_replaces_the_estimate_from_that_date_and_the_difference_is_shown():
    product = SimpleNamespace(id=1, name="Paneer", unit=Unit.KG, expiry_window_days=None)
    purchases = [Movement(MovementKind.PURCHASE, x.day, x.quantity, seq=n, cost_paise=x.cost_paise) for n, x in enumerate(LOTS)]
    result = product_batches(product, LOTS, purchases, [("EARLY", day(-1), D(4))], TODAY, None)
    assert {b.batch_ref: b.remaining for b in result.batches} == {"EARLY": 4, "LATE": 10}
    assert next(b for b in result.batches if b.batch_ref == "EARLY").counted_on == day(-1)
    assert (result.expected, result.estimated, result.difference) == (D(20), D(14), D(6))
    later = product_batches(product, LOTS, [*purchases, Movement(MovementKind.SALE, TODAY, D(1))], [("EARLY", day(-1), D(4))], TODAY, None)
    assert {b.batch_ref: b.remaining for b in later.batches}["EARLY"] == 3  # sales after the count come off the counted figure


def test_a_batch_is_usable_through_its_expiry_date_and_the_window_is_inclusive():
    batch = batches_for((PurchaseLot(day(-5), "X", day(30), D(1), 1_00),), (), (), TODAY, average_cost=None)[0][0]
    assert batch.is_expiring(TODAY, 30) and not batch.is_expiring(TODAY, 29)
    assert not batch.is_expired(day(30)) and batch.is_expired(day(31))


def test_value_is_at_each_batchs_own_cost():
    rows, _ = batches_for(LOTS, [Movement(MovementKind.SALE, day(-1), D(5))], (), TODAY, average_cost=None)
    assert {b.batch_ref: b.value_paise for b in rows} == {"EARLY": 5 * 20_00, "LATE": 10 * 10_00}


def test_a_default_window_is_labelled_as_a_default():
    product = SimpleNamespace(id=1, name="Milk", unit=Unit.LITRE, expiry_window_days=None)
    assert product_batches(product, LOTS, [], (), TODAY, None).window_is_default
    custom = product_batches(SimpleNamespace(id=1, name="Milk", unit=Unit.LITRE, expiry_window_days=5), LOTS, [], (), TODAY, None)
    assert custom.window_days == 5 and not custom.window_is_default and custom.expiring == ()


# ------------------------------------------------------------------ through the service


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("e") / "e.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"expiry{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Expiry Test {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def tracked(app, ctx, name="Paneer", unit=Unit.KG, tracks=True, window=None):
    draft = ProductDraft(name, unit, kind=ProductKind.STOCK, tracks_stock=True, tracks_expiry=tracks, expiry_window_days=window)
    return app.parties.create_product(ctx, draft)


def rows_of(*lines):
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "batch", "expiry")
    return [{"row": i + 2, **dict(zip(keys, (f"PB-{i}-{ago}", f"{day(-ago):%d/%m/%Y}", "Om Traders", p, q, c, "", b, f"{e:%d/%m/%Y}" if e else ""), strict=True))}
            for i, (ago, p, q, c, b, e) in enumerate(lines)]  # fmt: skip


def buy(app, ctx, *lines):
    """Each line: (days ago, product, quantity, unit cost in rupees, batch, expiry)."""
    report = validate_purchase_rows(rows_of(*lines), InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(ctx),
                                    known_products=app.inventory.known_products(ctx), known_suppliers=app.inventory.supplier_names(ctx))  # fmt: skip
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)


def rules(app, ctx, rule):
    return [a for a in app.alerts.view(ctx).active if a.rule_id == rule]


def test_a_batch_and_expiry_from_an_import_are_stored_and_a_product_not_tracking_is_never_shown(app):
    ctx = business(app)
    tracked(app, ctx)
    plain = tracked(app, ctx, "Cable", Unit.PIECE, tracks=False)
    buy(app, ctx, (5, "Paneer", "4", "300", "PN-1", day(10)), (5, "Cable", "4", "100", "CB-1", day(-1)))
    overview = app.inventory.expiry_overview(ctx)
    assert [p.product_name for p in overview] == ["Paneer"]
    assert overview[0].batches[0].batch_ref == "PN-1" and overview[0].expiring_value == 4 * 300_00
    assert app.inventory.product_batches(ctx, plain) is None
    assert rules(app, ctx, "inventory.expired") == []  # Cable's date means nothing: it does not track expiry


def test_a_new_product_does_not_track_expiry(app):
    ctx = business(app)
    buy(app, ctx, (5, "Rice", "4", "30", "", None))
    assert not next(p for p in app.parties.products(ctx) if p.name == "Rice").tracks_expiry
    assert app.inventory.expiry_overview(ctx) == []


def test_an_expiry_before_the_purchase_date_is_refused():
    report = validate_purchase_rows(rows_of((5, "Rice", "1", "30", "B", day(-6))), InventoryParseOptions(today=TODAY))
    assert report.count(RecordStatus.ERROR) == 1 and "xpiry" in " ".join(report.purchases[0].messages)


def test_writing_off_goes_through_the_adjustment_rules_and_the_activity_log(app):
    ctx = business(app)
    pid = tracked(app, ctx)
    buy(app, ctx, (40, "Paneer", "4", "300", "OLD", day(-2)), (5, "Paneer", "4", "300", "NEW", day(10)))
    before = app.inventory.overview(ctx).summary.stock_value_paise
    assert app.inventory.product_batches(ctx, pid).expired_value == 4 * 300_00
    made_id = app.inventory.write_off_expired(ctx, pid, "OLD", "3")
    made = next(a for a in app.inventory.adjustments(ctx) if a.id == made_id)
    assert made.reason is AdjustmentReason.EXPIRED and made.quantity_change == D(-3) and made.batch_ref == "OLD"
    assert any("adjust" in e.action for e in app.businesses.recent_activity(ctx, limit=20))
    after = app.inventory.product_batches(ctx, pid)
    assert {b.batch_ref: b.remaining for b in after.batches} == {"OLD": 1, "NEW": 4} and after.difference == 0
    assert app.inventory.overview(ctx).summary.stock_value_paise < before
    for bad in ("0", "-1", "lots"):
        with pytest.raises(ValidationError):
            app.inventory.write_off_expired(ctx, pid, "OLD", bad)


def test_a_count_by_batch_keeps_expected_stock_shows_the_difference_and_is_logged(app):
    ctx = business(app)
    pid = tracked(app, ctx)
    buy(app, ctx, (9, "Paneer", "4", "300", "A", day(5)), (5, "Paneer", "4", "300", "B", day(10)))
    expected = app.inventory.product_batches(ctx, pid).expected
    app.inventory.record_batch_count(ctx, pid, [("A", "1")], day(-1))
    result = app.inventory.product_batches(ctx, pid)
    assert result.expected == expected and result.estimated == 5 and result.difference == 3
    assert any(e.action == "inventory.batch_counted" for e in app.businesses.recent_activity(ctx, limit=20))
    with pytest.raises(ValidationError):
        app.inventory.record_batch_count(ctx, pid, [("A", "1")], day(1))  # the future
    with pytest.raises(ValidationError):
        app.inventory.record_batch_count(ctx, pid, [("", "1")])
    plain = tracked(app, ctx, "Cable", Unit.PIECE, tracks=False)
    with pytest.raises(ValidationError):
        app.inventory.record_batch_count(ctx, plain, [("A", "1")])


def test_a_whole_product_count_and_sales_still_land_on_the_earliest_batch(app):
    ctx = business(app)
    pid = tracked(app, ctx)
    buy(app, ctx, (9, "Paneer", "4", "300", "LATE", day(30)), (5, "Paneer", "4", "300", "SOON", day(3)))
    line = OrderLineDraft("Paneer", D(1), 500_00, sales_line_total(D(1), 500_00), Unit.KG)
    draft = OrderDraft(day(-2), line.line_total_paise, Channel.COUNTER, OrderStatus.COMPLETED, "S-1", "", (line,)).validated()
    app.sales._repo(ctx).insert_orders([PlannedOrder(draft, "fp-1")], source_name="t", shape="lines", rows_in_file=1, user_id=None, create_missing=True)
    app.inventory.record_counts(ctx, [CountEntry(pid, "6")], day(-1))
    assert {b.batch_ref: b.remaining for b in app.inventory.product_batches(ctx, pid).batches} == {"SOON": 2, "LATE": 4}


def test_stock_expired_is_urgent_at_1000_rupees_otherwise_important_one_per_product(app):
    ctx = business(app)
    tracked(app, ctx, "Exactly")
    tracked(app, ctx, "Under")
    buy(app, ctx, (40, "Exactly", "10", "60", "A", day(-1)), (40, "Exactly", "10", "40", "A2", day(-2)),
        (40, "Under", "10", "99.90", "B", day(-1)))  # fmt: skip
    alerts = {a.title.split(":")[0]: a for a in rules(app, ctx, "inventory.expired")}
    assert set(alerts) == {"Exactly", "Under"} and len(rules(app, ctx, "inventory.expired")) == 2  # two batches, one alert
    assert alerts["Exactly"].severity is Severity.URGENT  # exactly ₹1,000 across its expired batches
    assert alerts["Under"].severity is Severity.IMPORTANT
    assert ESTIMATE_LABEL in alerts["Under"].detail


def test_stock_expiring_soon_is_important_and_uses_the_products_window(app):
    ctx = business(app)
    tracked(app, ctx, "Thirty")
    tracked(app, ctx, "Later")
    tracked(app, ctx, "Short", window=5)
    buy(app, ctx, (2, "Thirty", "1", "100", "A", day(30)), (2, "Later", "1", "100", "B", day(31)), (2, "Short", "1", "100", "C", day(6)))
    alerts = rules(app, ctx, "inventory.expiring")
    assert [a.title.split(":")[0] for a in alerts] == ["Thirty"] and alerts[0].severity is Severity.IMPORTANT


def test_expiry_settings_can_be_edited(app):
    ctx = business(app)
    pid = tracked(app, ctx, tracks=False)
    assert app.inventory.expiry_overview(ctx) == []
    app.inventory.update_expiry_settings(ctx, pid, True, 7)
    product = next(p for p in app.parties.products(ctx) if p.id == pid)
    assert product.tracks_expiry and product.expiry_window_days == 7
    with pytest.raises(ValidationError):
        app.inventory.update_expiry_settings(ctx, pid, True, 0)
    assert [p.product_name for p in app.inventory.expiry_overview(ctx)] == ["Paneer"]


def test_permissions_and_tenant_isolation(app):
    one, other = business(app), business(app)
    pid = tracked(app, one)
    buy(app, one, (40, "Paneer", "4", "300", "OLD", day(-2)))
    assert app.inventory.expiry_overview(other) == []
    assert rules(app, other, "inventory.expired") == []
    assert app.inventory.product_batches(other, pid) is None  # another business's product finds nothing
    with pytest.raises((NotFoundError, ValidationError)):
        app.inventory.record_batch_count(other, pid, [("OLD", "1")])
    MembershipRepository(app.db).add("usr_demo_neha", "biz_demo_kitchen", Role.ADMIN)
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    admin = app.access.open_business(app.auth.sign_in("usr_demo_neha"), "biz_demo_kitchen")
    for ctx in (viewer, admin):
        assert app.inventory.expiry_overview(ctx) == []  # everyone may view
        for call in (lambda c=ctx: app.inventory.write_off_expired(c, 1, "OLD", "1"),
                     lambda c=ctx: app.inventory.record_batch_count(c, 1, [("OLD", "1")]),
                     lambda c=ctx: app.inventory.update_expiry_settings(c, 1, True, None)):  # fmt: skip
            with pytest.raises(PermissionDeniedError):
                call()
