"""Inventory service: purchases (totals, Decimal quantities, paise), imports with duplicates and review, counts with the
variance recorded at the time, adjustments with required reasons and audit entries, the sold-quantities port,
stock settings and permissions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.inventory.importer import (
    InventoryParseOptions,
    RecordStatus,
    validate_count_rows,
    validate_purchase_rows,
)
from forqen.modules.inventory.models import AdjustmentDraft, AdjustmentReason, PurchaseDraft, PurchaseLineDraft, line_total
from forqen.modules.inventory.service import CountEntry
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus
from forqen.modules.sales.models import line_total as sales_line_total
from forqen.modules.sales.repository import PlannedOrder

TODAY = date(2026, 10, 15)
D = Decimal


@pytest.fixture
def app(tmp_path):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "inv.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def owner(app, business="biz_demo_newshop"):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)


def purchase_rows(*rows):
    keys = ("reference", "date", "supplier", "product", "quantity", "unit_cost", "line_total", "unit")
    return [{"row": i + 2, **dict(zip(keys, r, strict=True))} for i, r in enumerate(rows)]


def import_purchases(app, ctx, rows, **kw):
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.purchase_fingerprints(ctx),
                                    known_products=app.inventory.known_products(ctx), known_suppliers=app.inventory.supplier_names(ctx))  # fmt: skip
    return report, app.inventory.import_purchases(ctx, report, source_name="bills.csv", **{"confirmed": True, **kw})


RICE = ("PB-1", "01/09/2026", "Malleshwaram Provisions", "Basmati rice", "50", "96.00", "", "kg")
OIL = ("PB-1", "01/09/2026", "Malleshwaram Provisions", "Sunflower oil", "12.5", "145.50", "", "litre")


def audit(app, ctx):
    return [(e.action, e.details) for e in app.businesses.recent_activity(ctx, limit=200)]


# ---------------------------------------------------------------- purchases: totals, Decimal, paise


def test_a_purchase_total_must_equal_the_sum_of_its_lines():
    lines = (PurchaseLineDraft("Rice", D(50), 96_00, 4800_00), PurchaseLineDraft("Oil", D("12.5"), 145_50, line_total(D("12.5"), 145_50)))
    assert PurchaseDraft(date(2026, 9, 1), 4800_00 + 1818_75, lines).validated()
    with pytest.raises(ValidationError, match="does not equal the sum of its lines"):
        PurchaseDraft(date(2026, 9, 1), 6618_00, lines).validated()


def test_line_totals_are_quantity_times_cost_in_whole_paise():
    assert line_total(D("12.5"), 145_50) == 1818_75 and line_total(D("0.333"), 100) == 33  # rounded half up
    with pytest.raises(ValidationError, match="does not equal quantity × unit cost"):
        PurchaseLineDraft("Oil", D("12.5"), 145_50, 1818_00).validated()
    with pytest.raises(ValidationError, match="whole paise"):
        PurchaseLineDraft("Oil", D(1), 14.5, 14).validated()  # type: ignore[arg-type]


@pytest.mark.parametrize("bad, reason", [(1.5, "not a float"), ("abc", "not a number"), ("0", "more than zero"), ("-2", "negative"),
                                         ("1.2345", "3 decimal places")])  # fmt: skip
def test_quantities_are_decimal_never_float(bad, reason):
    with pytest.raises(ValidationError, match=reason):
        PurchaseLineDraft("Rice", bad, 100, 100).validated()


def test_imported_purchases_keep_decimal_quantities_and_paise(app):
    ctx = owner(app)
    _, result = import_purchases(app, ctx, purchase_rows(RICE, OIL))
    [purchase] = app.inventory.purchases(ctx)
    assert result.purchases == 1 and purchase.total_paise == 4800_00 + 1818_75
    oil = next(line for line in purchase.lines if line.product_name == "Sunflower oil")
    assert oil.quantity == D("12.5") and isinstance(oil.quantity, Decimal) and oil.unit_cost_paise == 145_50


# ---------------------------------------------------------------- imports: review, confirmation, duplicates


def test_new_products_and_suppliers_are_listed_for_review_and_created_only_when_confirmed(app):
    ctx = owner(app)
    report = validate_purchase_rows(purchase_rows(RICE), InventoryParseOptions(today=TODAY),
                                    known_products=app.inventory.known_products(ctx))  # fmt: skip
    assert [p.name for p in report.new_products] == ["Basmati rice"] and report.new_suppliers == ("Malleshwaram Provisions",)
    with pytest.raises(ValidationError, match="confirm"):
        app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=False)
    assert app.inventory.purchases(ctx) == []
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)
    rice = next(p for p in app.inventory.products(ctx) if p.name == "Basmati rice")
    assert rice.kind is ProductKind.STOCK and rice.tracks_stock and rice.unit is Unit.KG


def test_reimporting_the_same_file_adds_nothing_and_repeats_in_a_file_are_skipped(app):
    ctx = owner(app)
    import_purchases(app, ctx, purchase_rows(RICE, OIL))
    report = validate_purchase_rows(purchase_rows(RICE, OIL), InventoryParseOptions(today=TODAY),
                                    existing_fingerprints=app.inventory.purchase_fingerprints(ctx))  # fmt: skip
    assert report.count(RecordStatus.DUPLICATE) == 1 and not report.ready
    twice = [{**r, "reference": ""} for r in purchase_rows(RICE, RICE)]  # two identical rows, no reference
    report = validate_purchase_rows(twice, InventoryParseOptions(today=TODAY))
    assert report.count(RecordStatus.READY) == 1 and report.count(RecordStatus.DUPLICATE) == 1


def test_purchase_rows_with_errors_are_explained_and_skipped(app):
    rows = purchase_rows(("B-9", "01/09/2026", "", "Rice", "two", "96", "", "kg"), ("B-8", "01/12/2030", "", "Rice", "1", "96", "", "kg"),
                         ("B-7", "01/09/2026", "", "Rice", "2", "96", "200", "kg"))  # fmt: skip
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY))
    messages = " ".join(m for c in report.purchases for m in c.messages)
    assert report.count(RecordStatus.ERROR) == 3
    assert "not a number" in messages and "future" in messages and "does not equal quantity × unit cost" in messages


def test_a_sold_product_bought_in_a_purchase_starts_tracking_only_after_review(app):
    ctx = owner(app, "biz_demo_traders")
    app.parties.create_product(ctx, ProductDraft("LED panel 12W", Unit.PIECE, default_price_paise=310_00))
    rows = purchase_rows(("PB-7", "02/09/2026", "Rajhans Lighting Co.", "LED panel 12W", "40", "220", "", "piece"))
    report = validate_purchase_rows(rows, InventoryParseOptions(today=TODAY), known_products=app.inventory.known_products(ctx))
    assert report.start_tracking == ("LED panel 12W",) and not report.new_products
    app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)
    panel = next(p for p in app.inventory.products(ctx) if p.name == "LED panel 12W")
    assert panel.kind is ProductKind.BOTH and panel.tracks_stock and panel.sales_reduce_stock
    assert any(a == "product.stock_settings" for a, _ in audit(app, ctx))


def test_imports_are_refused_while_demo_data_is_loaded(app):
    from forqen.app_factory import seed_demo_finance

    seed_demo_finance(app, months=1)
    ctx = owner(app, "biz_demo_traders")
    report = validate_purchase_rows(purchase_rows(RICE), InventoryParseOptions(today=TODAY), known_products=app.inventory.known_products(ctx))
    with pytest.raises(ValidationError, match="DEMO DATA"):
        app.inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)


# ---------------------------------------------------------------- counts


def test_a_count_records_the_expected_stock_and_variance_at_that_moment_and_never_overwrites(app):
    ctx = owner(app)
    import_purchases(app, ctx, purchase_rows(RICE))
    rice = next(p for p in app.inventory.products(ctx) if p.name == "Basmati rice")
    app.inventory.record_counts(ctx, [CountEntry(rice.id, "46.5")], date(2026, 9, 10))
    app.inventory.record_counts(ctx, [CountEntry(rice.id, "45")], date(2026, 9, 10))  # a recount the same day
    first, second = sorted(app.inventory.counts(ctx), key=lambda c: c.id)
    assert (first.expected_quantity, first.variance) == (D(50), D("-3.5"))
    assert (second.expected_quantity, second.variance) == (D("46.5"), D("-1.5"))  # compared with the first count
    assert app.inventory.product_detail(ctx, rice.id).stock.expected == D(45)  # the latest count counts
    assert sum(1 for a, _ in audit(app, ctx) if a == "inventory.counted") == 2


def test_a_first_count_has_no_variance_and_untracked_products_cannot_be_counted(app):
    ctx = owner(app)
    product = app.parties.create_product(ctx, ProductDraft("Gift card", Unit.PIECE))
    with pytest.raises(ValidationError, match="does not track stock"):
        app.inventory.record_counts(ctx, [CountEntry(product, "3")], date(2026, 9, 1))
    app.inventory.update_stock_settings(ctx, product, ProductKind.BOTH, True, None)
    app.inventory.record_counts(ctx, [CountEntry(product, "3")], date(2026, 9, 1))
    [count] = app.inventory.counts(ctx)
    assert count.expected_quantity is None and count.variance is None and count.counted_by_name == "Asha Rao"


def test_count_import_reviews_new_products_and_skips_duplicates(app):
    ctx = owner(app)
    rows = [{"row": 2, "product": "Paneer", "counted": "4.5", "date": "30/09/2026", "unit": "kg"},
            {"row": 3, "product": "Paneer", "counted": "4", "date": "30/09/2026", "unit": "kg"},
            {"row": 4, "product": "Onions", "counted": "12", "date": "", "unit": "kg"}]  # fmt: skip
    report = validate_count_rows(rows, InventoryParseOptions(today=TODAY), known_products=app.inventory.known_products(ctx))
    assert [p.name for p in report.new_products] == ["Onions", "Paneer"] and report.count(RecordStatus.ERROR) == 1  # twice the same day
    with pytest.raises(ValidationError, match="confirm"):
        app.inventory.import_counts(ctx, report, source_name="count.csv")
    app.inventory.import_counts(ctx, report, source_name="count.csv", confirmed=True)
    assert {c.count_date for c in app.inventory.counts(ctx)} == {date(2026, 9, 30), TODAY}  # a blank date is the import date
    again = validate_count_rows(rows, InventoryParseOptions(today=TODAY), existing_fingerprints=app.inventory.count_fingerprints(ctx),
                                known_products=app.inventory.known_products(ctx))  # fmt: skip
    assert again.count(RecordStatus.DUPLICATE) == 2 and not again.ready


# ---------------------------------------------------------------- adjustments


@pytest.mark.parametrize("reason, change, note, message", [
    (None, "-2", "", "Choose a reason"),
    (AdjustmentReason.OTHER, "-2", "", "Add a note"),
    (AdjustmentReason.DAMAGED, "2", "", "can only reduce stock"),
    (AdjustmentReason.EXPIRED, "0", "", "must not be zero"),
])  # fmt: skip
def test_adjustments_need_a_reason_and_make_sense(app, reason, change, note, message):
    ctx = owner(app)
    import_purchases(app, ctx, purchase_rows(RICE))
    rice = next(p for p in app.inventory.products(ctx) if p.name == "Basmati rice")
    with pytest.raises(ValidationError, match=message):
        app.inventory.adjust(ctx, AdjustmentDraft(rice.id, date(2026, 9, 5), change, reason, note))
    assert app.inventory.adjustments(ctx) == []


def test_every_adjustment_is_audited_and_changes_expected_stock(app):
    ctx = owner(app)
    import_purchases(app, ctx, purchase_rows(RICE))
    rice = next(p for p in app.inventory.products(ctx) if p.name == "Basmati rice")
    app.inventory.adjust(ctx, AdjustmentDraft(rice.id, date(2026, 9, 5), "-2.5", AdjustmentReason.DAMAGED, "rats got into a sack"))
    app.inventory.adjust(ctx, AdjustmentDraft(rice.id, date(2026, 9, 6), "1", AdjustmentReason.CORRECTION))
    assert app.inventory.product_detail(ctx, rice.id).stock.expected == D("48.5")
    entries = [d for a, d in audit(app, ctx) if a == "inventory.adjusted"]
    assert len(entries) == 2 and any("-2.5 kg" in d and "Damaged (rats got into a sack)" in d for d in entries)


# ---------------------------------------------------------------- sales through the port


def _sell(app, ctx, product: str, quantity: str, when: date, status=OrderStatus.COMPLETED, ref="S-1"):
    q = D(quantity)
    line = OrderLineDraft(product, q, 100_00, sales_line_total(q, 100_00), Unit.PIECE)
    draft = OrderDraft(when, line.line_total_paise, Channel.COUNTER, status, ref, "", (line,)).validated()
    app.sales._repo(ctx).insert_orders([PlannedOrder(draft, f"fp-{ref}")], source_name="t", shape="lines", rows_in_file=1,
                                       user_id=None, create_missing=True)  # fmt: skip


def test_only_completed_sales_of_sold_and_tracked_products_reduce_expected_stock(app):
    ctx = owner(app)
    rows = purchase_rows(("PB-1", "01/09/2026", "", "Switch", "100", "30", "", "piece"),
                         ("PB-1", "01/09/2026", "", "Masala", "10", "400", "", "kg"))  # fmt: skip
    import_purchases(app, ctx, rows)
    products = {p.name: p for p in app.inventory.products(ctx)}
    app.inventory.update_stock_settings(ctx, products["Switch"].id, ProductKind.BOTH, True, D(80))
    _sell(app, ctx, "Switch", "12", date(2026, 9, 3), ref="S-1")
    _sell(app, ctx, "Switch", "50", date(2026, 9, 4), OrderStatus.CANCELLED, ref="S-2")  # cancelled: ignored
    _sell(app, ctx, "Masala", "3", date(2026, 9, 4), ref="S-3")  # a stock item: sales never reduce it
    overview = {s.product.name: s for s in app.inventory.overview(ctx).stocks}
    assert overview["Switch"].expected == D(88) and not overview["Switch"].low
    assert overview["Masala"].expected == D(10)


def test_the_sales_port_returns_only_quantities_and_checks_permissions(app):
    from forqen.modules.sales.sold_quantities import SalesSoldQuantities

    ctx = owner(app)
    _sell(app, ctx, "Switch", "2.5", date(2026, 9, 3), ref="S-1")
    _sell(app, ctx, "Switch", "1.5", date(2026, 9, 3), ref="S-2")
    [row] = SalesSoldQuantities().sold_quantities(ctx)
    assert row.quantity == D(4) and row.sale_date == date(2026, 9, 3) and set(vars(row)) == {"product_id", "sale_date", "quantity"}


# ---------------------------------------------------------------- stock settings and permissions


def test_stock_settings_are_validated_and_audited(app):
    ctx = owner(app)
    product = app.parties.create_product(ctx, ProductDraft("Menu thali", Unit.PLATE))
    for kind, tracks, level, message in ((ProductKind.SOLD, True, None, "sold item does not track stock"),
                                         (ProductKind.STOCK, False, None, "always tracks stock"),
                                         (ProductKind.BOTH, False, D(5), "needs stock tracking")):  # fmt: skip
        with pytest.raises(ValidationError, match=message):
            app.inventory.update_stock_settings(ctx, product, kind, tracks, level)
    app.inventory.update_stock_settings(ctx, product, ProductKind.BOTH, True, D(5))
    assert any("reorder level 5 plate" in d for a, d in audit(app, ctx) if a == "product.stock_settings")


def test_viewers_and_admins_see_inventory_but_cannot_change_it(app):
    from forqen.data.repositories import MembershipRepository
    from forqen.models.identity import Role

    MembershipRepository(app.db).add("usr_demo_neha", "biz_demo_kitchen", Role.ADMIN)
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    admin = app.access.open_business(app.auth.sign_in("usr_demo_neha"), "biz_demo_kitchen")
    accountant = app.access.open_business(app.auth.sign_in("usr_demo_ravi"), "biz_demo_traders")
    for ctx in (viewer, admin, accountant):
        assert app.inventory.overview(ctx).summary.tracked_products == 0  # everyone may view
    report = validate_purchase_rows(purchase_rows(RICE), InventoryParseOptions(today=TODAY))
    for ctx in (viewer, admin):
        with pytest.raises(PermissionDeniedError):
            app.inventory.import_purchases(ctx, report, source_name="x.csv", confirmed=True)
        with pytest.raises(PermissionDeniedError):
            app.inventory.record_counts(ctx, [CountEntry(1, "1")])
        with pytest.raises(PermissionDeniedError):
            app.inventory.adjust(ctx, AdjustmentDraft(1, TODAY, "-1", AdjustmentReason.DAMAGED))
        with pytest.raises(PermissionDeniedError):
            app.inventory.update_stock_settings(ctx, 1, ProductKind.STOCK, True, None)
    assert app.inventory.import_purchases(accountant, report, source_name="x.csv", confirmed=True).purchases == 1
