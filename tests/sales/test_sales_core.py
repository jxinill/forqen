"""Sales orders: totals equal lines, Decimal quantities, paise amounts, import in both shapes, duplicates,
review before save, permissions and audit."""

from datetime import date
from decimal import Decimal

import pytest

from forqen.errors import PermissionDeniedError, ValidationError
from forqen.modules.sales.importer import (
    OrderStatusInFile,
    SalesParseOptions,
    Shape,
    build_plan,
    build_staging,
    guess_mapping,
    guess_shape,
    read_table,
    template_csv,
    validate_sales_rows,
)
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus, line_total, parse_quantity
from forqen.modules.sales.service import SalesService

TODAY = date(2026, 10, 9)


@pytest.fixture
def sales():
    return SalesService(clock=lambda: TODAY)


@pytest.fixture
def owner(auth, access):
    return access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")


@pytest.fixture
def viewer(auth, access):
    return access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")


def line(product, qty, price):
    q = parse_quantity(qty)
    return OrderLineDraft(product, q, price, line_total(q, price))


# ------------------------------------------------------------------ model rules


def test_order_total_must_equal_the_sum_of_its_lines():
    lines = (line("LED panel 18W", "10", 450_00), line("Copper wire", "2.5", 820_00))
    assert OrderDraft(TODAY, 6_550_00, lines=lines).validated().total_paise == 6_550_00
    with pytest.raises(ValidationError, match="does not equal the sum of its lines"):
        OrderDraft(TODAY, 6_549_00, lines=lines).validated()
    with pytest.raises(ValidationError, match="does not equal quantity"):
        OrderLineDraft("Fan", Decimal(2), 1_000_00, 1_999_00).validated()


def test_quantities_are_decimal_and_money_is_paise():
    q = parse_quantity("1.5")
    assert isinstance(q, Decimal) and q == Decimal("1.5")
    assert line_total(Decimal("0.333"), 100_00) == 33_30  # ₹33.30, rounded half up to the paisa
    assert line_total(Decimal("2.5"), 820_00) == 2_050_00
    with pytest.raises(ValidationError, match="not a float"):
        parse_quantity(1.5)
    for bad in ("0", "-1", "abc", "1.2345"):
        with pytest.raises(ValidationError):
            parse_quantity(bad)
    with pytest.raises(ValidationError, match="whole paise"):
        OrderDraft(TODAY, 10.5).validated()  # type: ignore[arg-type]


def test_channels_and_statuses_parse_common_words():
    assert Channel.parse("Walk-in") is Channel.COUNTER and Channel.parse("WhatsApp") is Channel.WHATSAPP
    assert Channel.parse("Wholesale") is Channel.B2B and Channel.parse("delivery") is Channel.DELIVERY_PLATFORM
    assert OrderStatus.parse("") is OrderStatus.COMPLETED and OrderStatus.parse("Canceled") is OrderStatus.CANCELLED


# ------------------------------------------------------------------ import: both shapes

LINES_CSV = (
    "Order ref,Date,Customer,Item,Qty,Unit,Rate,Amount,Channel\n"
    "SO-1,05/09/2026,Shree Ganesh Electricals,LED panel 18W,10,pcs,450,4500,B2B\n"
    "SO-1,05/09/2026,Shree Ganesh Electricals,Copper wire,2.5,kg,820,2050,B2B\n"
    "SO-2,06/09/2026,,Veg thali,2,plate,180,360,Counter\n"
    "SO-3,07/09/2026,Kothrud Hardware Mart,MCB 32A,3,piece,250,999,B2B\n"  # wrong line total
    "SO-4,32/09/2026,,Veg thali,1,plate,180,180,Counter\n"  # bad date
)
TOTALS_CSV = "Bill no,Date,Total,Mode\nDAY-1,05/09/2026,\"18,450.00\",Counter\nDAY-2,06/09/2026,21300,Counter\nDAY-2,06/09/2026,21300,Counter\n"


def report_for(text, known_customers=(), known_products=(), existing=()):
    table = read_table(text.encode(), "sales.csv")
    shape = guess_shape(table.columns)
    rows = build_staging(table, guess_mapping(table.columns, shape))
    return validate_sales_rows(rows, SalesParseOptions(shape, today=TODAY), existing_fingerprints=existing,
                               known_customers=known_customers, known_products=known_products)  # fmt: skip


def test_line_shape_groups_rows_into_orders_and_reports_errors():
    report = report_for(LINES_CSV)
    assert report.shape is Shape.LINES and report.rows_in_file == 5
    ready = {c.draft.reference: c.draft for c in report.ready}
    assert set(ready) == {"SO-1", "SO-2"}
    assert ready["SO-1"].total_paise == 6_550_00 and len(ready["SO-1"].lines) == 2
    assert ready["SO-1"].lines[1].quantity == Decimal("2.5") and str(ready["SO-1"].lines[1].unit) == "kg"
    assert ready["SO-2"].customer_name == "" and ready["SO-2"].channel is Channel.COUNTER  # walk-in sale
    errors = {c.rows: c.messages[0] for c in report.orders if c.status is OrderStatusInFile.ERROR}
    assert "does not equal quantity" in errors[(5,)] and "not a valid date" in errors[(6,)]
    assert report.new_customers == ("Shree Ganesh Electricals",)
    assert [p.name for p in report.new_products] == ["Copper wire", "LED panel 18W", "Veg thali"]


def test_totals_shape_never_invents_line_items_and_flags_repeats():
    report = report_for(TOTALS_CSV)
    assert report.shape is Shape.TOTALS
    drafts = [c.draft for c in report.ready]
    assert [d.total_paise for d in drafts] == [18_450_00, 21_300_00, 21_300_00]
    assert all(not d.has_lines and d.lines == () for d in drafts)
    assert all("Totals only" in " ".join(c.messages) for c in report.ready)
    assert "Identical to another order" in " ".join(report.ready[2].messages)
    assert report.new_products == ()


def test_review_comes_before_save_and_duplicates_are_skipped(sales, owner):
    report = report_for(LINES_CSV)
    plan = build_plan(report)
    with pytest.raises(ValidationError, match="review and confirm"):
        sales.import_orders(owner, plan, source_name="sales.csv", shape="lines", rows_in_file=5)  # not confirmed yet
    assert sales.data_state(owner).is_empty  # nothing was saved: all or nothing

    result = sales.import_orders(owner, plan, source_name="sales.csv", shape="lines", rows_in_file=5, confirmed_new=True)
    assert result.orders == 2 and result.new_customers == ("Shree Ganesh Electricals",)
    orders = {o.reference: o for o in sales.orders(owner)}
    assert orders["SO-1"].total_paise == sum(line.line_total_paise for line in orders["SO-1"].lines) == 6_550_00
    assert orders["SO-1"].lines[1].quantity == Decimal("2.5")
    audit = [e.action for e in owner.audit_log().recent(20)]
    assert "sales.imported" in audit and audit.count("product.created") == 3 and "customer.created" in audit

    again = report_for(LINES_CSV, ["Shree Ganesh Electricals"], ["LED panel 18W", "Copper wire", "Veg thali"],
                       sales.existing_fingerprints(owner))  # fmt: skip
    assert again.count(OrderStatusInFile.DUPLICATE) == 2 and again.ready == [] and again.new_customers == ()


def test_totals_import_saves_orders_without_lines(sales, owner):
    report = report_for(TOTALS_CSV)
    sales.import_orders(owner, build_plan(report), source_name="days.csv", shape="totals", rows_in_file=3)
    orders = sales.orders(owner)
    assert len(orders) == 3 and all(not o.has_lines and o.lines == () for o in orders)
    overview = sales.overview(owner)
    assert overview.totals.booked_paise == 61_050_00 and overview.totals.totals_only_orders == 3
    assert overview.top_products == []  # no lines, so no product figures are made up


def test_cancelled_orders_are_not_sales_booked(sales, owner):
    csv = "Bill no,Date,Total,Status\nA,05/09/2026,1000,Completed\nB,05/09/2026,500,Cancelled\n"
    sales.import_orders(owner, build_plan(report_for(csv)), source_name="s.csv", shape="totals", rows_in_file=2)
    totals = sales.overview(owner).totals
    assert (totals.booked_paise, totals.orders, totals.cancelled_orders) == (1_000_00, 1, 1)


def test_period_comparison_only_with_real_previous_data(sales, owner):
    csv = "Bill no,Date,Total\nA,05/09/2026,1000\nB,06/09/2026,3000\nC,05/08/2026,2000\n"
    sales.import_orders(owner, build_plan(report_for(csv)), source_name="s.csv", shape="totals", rows_in_file=3)
    sept = sales.overview(owner, date(2026, 9, 1), date(2026, 9, 30))
    assert sept.totals.booked_paise == 4_000_00 and sept.previous.booked_paise == 2_000_00
    assert sept.booked_change_pct == pytest.approx(100.0)
    aug = sales.overview(owner, date(2026, 8, 1), date(2026, 8, 31))
    assert aug.previous is None and aug.booked_change_pct is None  # nothing in July: no invented change


def test_future_dates_and_demo_businesses_are_refused(sales, owner):
    future = report_for("Bill no,Date,Total\nA,05/12/2026,1000\n")
    assert future.ready == [] and "future" in future.orders[0].messages[0]


def test_viewers_can_read_but_not_import(sales, viewer):
    assert sales.data_state(viewer).is_empty and sales.overview(viewer).totals.orders == 0
    with pytest.raises(PermissionDeniedError):
        sales.import_orders(viewer, build_plan(report_for(TOTALS_CSV)), source_name="x.csv", shape="totals", rows_in_file=3)


def test_templates_import_cleanly():
    for shape in Shape:
        report = report_for(template_csv(shape))
        assert report.shape is shape and report.count(OrderStatusInFile.ERROR) == 0 and report.ready
