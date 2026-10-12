"""Sales import from CSV or Excel, in two shapes, following the Finance import pattern:
read → map columns → validate → review → save.

* ``lines``  — one row per order line: order reference, date, customer, product, quantity, unit price
  (optional line total, channel, status, unit). Rows with the same reference form one order.
* ``totals`` — one row per order with only a total (for businesses that export daily totals). These are
  stored as orders with no lines and are labelled "Totals only". Line items are never invented.

Duplicates are detected by fingerprint (same date, reference, customer, total, channel, status and lines),
both against orders already saved and within the file. New customers and products are listed for review;
nothing is created until the import is confirmed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from forqen.errors import ValidationError
from forqen.models.parties import Unit, clean_name, name_key
from forqen.modules.finance.importer import DateFormat, SourceTable, cell_text, parse_date, read_table  # generic file reading
from forqen.modules.finance.money import parse_amount

from .models import Channel, OrderDraft, OrderLineDraft, OrderStatus, line_total, order_fingerprint, parse_quantity
from .repository import PlannedOrder

MAX_ORDERS = 20_000


class Shape(StrEnum):
    LINES = "lines"
    TOTALS = "totals"

    @property
    def label(self) -> str:
        return {"lines": "One row per order line (product, quantity, price)",
                "totals": "One row per order (total only, no line items)"}[self.value]  # fmt: skip


@dataclass(frozen=True)
class SalesField:
    key: str
    label: str
    synonyms: tuple[str, ...]
    shapes: tuple[Shape, ...]
    required_in: tuple[Shape, ...] = ()


FIELDS: tuple[SalesField, ...] = (
    SalesField("reference", "Order reference", ("order reference", "order ref", "order id", "order no", "order number", "bill no",
                                                "bill number", "invoice no", "reference", "ref", "order"), (Shape.LINES, Shape.TOTALS)),
    SalesField("date", "Order date", ("order date", "date", "bill date", "sale date", "day"), (Shape.LINES, Shape.TOTALS),
               (Shape.LINES, Shape.TOTALS)),
    SalesField("customer", "Customer", ("customer", "customer name", "party", "buyer", "client", "party name"), (Shape.LINES, Shape.TOTALS)),
    SalesField("product", "Product", ("product", "item", "item name", "product name", "sku name", "description", "menu item"),
               (Shape.LINES,), (Shape.LINES,)),
    SalesField("quantity", "Quantity", ("quantity", "qty", "units", "count", "nos"), (Shape.LINES,), (Shape.LINES,)),
    SalesField("unit_price", "Unit price", ("unit price", "price", "rate", "mrp", "price per unit", "selling price"), (Shape.LINES,),
               (Shape.LINES,)),
    SalesField("line_total", "Line total", ("line total", "amount", "line amount", "value", "item total"), (Shape.LINES,)),
    SalesField("unit", "Unit", ("unit", "uom", "unit of measure"), (Shape.LINES,)),
    SalesField("total", "Order total", ("order total", "total", "total amount", "net amount", "bill amount", "grand total",
                                         "sales", "amount"), (Shape.TOTALS,), (Shape.TOTALS,)),
    SalesField("channel", "Channel", ("channel", "source", "order type", "sales channel", "mode"), (Shape.LINES, Shape.TOTALS)),
    SalesField("status", "Status", ("status", "order status", "state"), (Shape.LINES, Shape.TOTALS)),
)  # fmt: skip
FIELD_BY_KEY = {f.key: f for f in FIELDS}


def fields_for(shape: Shape) -> list[SalesField]:
    return [f for f in FIELDS if shape in f.shapes]


def guess_shape(columns: Sequence[str]) -> Shape:
    keys = {name_key(c) for c in columns}
    has = lambda *names: any(name_key(n) in keys for n in names)  # noqa: E731
    return Shape.LINES if has("product", "item", "item name", "product name", "menu item") and has("quantity", "qty") else Shape.TOTALS


def guess_mapping(columns: Sequence[str], shape: Shape) -> dict[str, str | None]:
    normalised = {c: name_key(str(c)) for c in columns}
    used: set[str] = set()
    mapping: dict[str, str | None] = {}
    for exact in (True, False):
        for f in fields_for(shape):
            if f.key in mapping:
                continue
            for synonym in f.synonyms:
                key = name_key(synonym)
                if not exact and len(key) < 4:
                    continue
                match = next((c for c in columns if c not in used and (normalised[c] == key if exact else key in normalised[c])), None)
                if match is not None:
                    mapping[f.key] = match
                    used.add(match)
                    break
    return {f.key: mapping.get(f.key) for f in fields_for(shape)}


def build_staging(table: SourceTable, mapping: dict[str, str | None]) -> list[dict[str, Any]]:
    rows = []
    for index, record in enumerate(table.frame.to_dict("records")):
        row: dict[str, Any] = {"row": index + 2}  # header is row 1
        for key, column in mapping.items():
            row[key] = record.get(column) if column else None
        rows.append(row)
    return rows


@dataclass(frozen=True)
class SalesParseOptions:
    shape: Shape
    date_format: DateFormat = DateFormat.DAY_FIRST
    default_channel: Channel = Channel.COUNTER
    today: date = field(default_factory=date.today)


class OrderStatusInFile(StrEnum):
    READY = "ready"
    DUPLICATE = "duplicate"  # already saved, or repeated in this file
    ERROR = "error"

    @property
    def label(self) -> str:
        return {"ready": "Ready", "duplicate": "Duplicate — skipped", "error": "Error — skipped"}[self.value]


@dataclass(frozen=True)
class OrderCheck:
    rows: tuple[int, ...]
    status: OrderStatusInFile
    draft: OrderDraft | None
    fingerprint: str = ""
    messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class NewProduct:
    name: str
    unit: Unit
    first_price_paise: int


@dataclass(frozen=True)
class SalesValidationReport:
    shape: Shape
    rows_in_file: int
    orders: tuple[OrderCheck, ...]
    new_customers: tuple[str, ...]
    new_products: tuple[NewProduct, ...]

    def count(self, status: OrderStatusInFile) -> int:
        return sum(o.status is status for o in self.orders)

    @property
    def ready(self) -> list[OrderCheck]:
        return [o for o in self.orders if o.status is OrderStatusInFile.READY]


def _text(value: Any) -> str:
    return clean_name(cell_text(value))


def _money(value: Any, label: str) -> int:
    try:
        paise = parse_amount(value)
    except (ValueError, ValidationError) as exc:
        raise ValidationError(f"{label} “{_text(value)}” is not an amount.") from exc
    if paise < 0:
        raise ValidationError(f"{label} cannot be negative.")
    return paise


def _common(row: dict[str, Any], options: SalesParseOptions) -> tuple[date, Channel, OrderStatus, str, str]:
    try:
        when = parse_date(row.get("date"), options.date_format)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if when > options.today:
        raise ValidationError("Order date is in the future.")
    channel_text = _text(row.get("channel"))
    channel = Channel.parse(channel_text) if channel_text else options.default_channel
    if channel is None:
        raise ValidationError(f"Channel “{channel_text}” is not recognised (use Counter, Phone, WhatsApp, Delivery platform, B2B or Other).")
    status = OrderStatus.parse(row.get("status"))
    if status is None:
        raise ValidationError(f"Status “{_text(row.get('status'))}” is not recognised (use Completed or Cancelled).")
    return when, channel, status, _text(row.get("reference")), _text(row.get("customer"))


def _line(row: dict[str, Any]) -> OrderLineDraft:
    product = _text(row.get("product"))
    if not product:
        raise ValidationError("Product is missing.")
    quantity = parse_quantity(cell_text(row.get("quantity")))
    price = _money(row.get("unit_price"), "Unit price")
    expected = line_total(quantity, price)
    if _text(row.get("line_total")):
        given = _money(row.get("line_total"), "Line total")
        if given != expected:
            raise ValidationError(f"Line total {given / 100:.2f} does not equal quantity × unit price ({expected / 100:.2f}).")
    unit_text = _text(row.get("unit"))
    unit = Unit.parse(unit_text) if unit_text else Unit.PIECE
    if unit is None:
        raise ValidationError(f"Unit “{unit_text}” is not recognised.")
    return OrderLineDraft(product, quantity, price, expected, unit)


def validate_sales_rows(
    rows: Sequence[dict[str, Any]],
    options: SalesParseOptions,
    *,
    existing_fingerprints: Iterable[str] = (),
    known_customers: Iterable[str] = (),
    known_products: Iterable[str] = (),
) -> SalesValidationReport:
    if len(rows) > MAX_ORDERS * 10:
        raise ValidationError("The file has too many rows for one import.")
    existing = set(existing_fingerprints)
    known_c = {name_key(n) for n in known_customers}
    known_p = {name_key(n) for n in known_products}

    # 1. Group rows into orders. Lines with the same reference form one order; rows without a reference
    #    (and every row of a totals file) are orders of their own.
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        reference = name_key(_text(row.get("reference")))
        key = f"ref:{reference}" if (options.shape is Shape.LINES and reference) else f"row:{row['row']}"
        groups.setdefault(key, []).append(row)

    checks: list[OrderCheck] = []
    occurrences: dict[str, int] = {}
    new_customers: dict[str, str] = {}
    new_products: dict[str, NewProduct] = {}
    for group in groups.values():
        row_numbers = tuple(r["row"] for r in group)
        try:
            when, channel, status, reference, customer = _common(group[0], options)
            first = (when, channel, status, name_key(customer))
            for other in group[1:]:
                o_when, o_channel, o_status, _, o_customer = _common(other, options)
                if (o_when, o_channel, o_status, name_key(o_customer)) != first:
                    raise ValidationError("Rows of this order disagree on date, customer, channel or status.")
            if options.shape is Shape.LINES:
                lines = tuple(_line(r) for r in group)
                draft = OrderDraft(when, sum(line.line_total_paise for line in lines), channel, status, reference, customer, lines)
            else:
                draft = OrderDraft(when, _money(group[0].get("total"), "Order total"), channel, status, reference, customer)
            draft = draft.validated()
        except ValidationError as exc:
            checks.append(OrderCheck(row_numbers, OrderStatusInFile.ERROR, None, messages=(exc.user_message,)))
            continue
        base = draft.fingerprint_base()
        occurrences[base] = occurrences.get(base, 0) + 1
        fingerprint = order_fingerprint(draft, occurrences[base])
        if fingerprint in existing:
            checks.append(OrderCheck(row_numbers, OrderStatusInFile.DUPLICATE, draft, fingerprint,
                                     ("Already imported: same date, reference, customer, total and lines.",)))  # fmt: skip
            continue
        messages = []
        if occurrences[base] > 1:
            messages.append("Identical to another order in this file; both are kept (e.g. two identical counter sales).")
        if options.shape is Shape.TOTALS:
            messages.append("Totals only: no line items in the file, none are invented.")
        checks.append(OrderCheck(row_numbers, OrderStatusInFile.READY, draft, fingerprint, tuple(messages)))
        if draft.customer_name and name_key(draft.customer_name) not in known_c:
            new_customers.setdefault(name_key(draft.customer_name), draft.customer_name)
        for line in draft.lines:
            if name_key(line.product_name) not in known_p:
                new_products.setdefault(name_key(line.product_name), NewProduct(line.product_name, line.unit, line.unit_price_paise))
    if len(checks) > MAX_ORDERS:
        raise ValidationError(f"The file has more than {MAX_ORDERS:,} orders. Split it into smaller files.")
    checks.sort(key=lambda c: c.rows[0])
    return SalesValidationReport(options.shape, len(rows), tuple(checks), tuple(sorted(new_customers.values(), key=str.lower)),
                                 tuple(sorted(new_products.values(), key=lambda p: p.name.lower())))  # fmt: skip


def build_plan(report: SalesValidationReport) -> list[PlannedOrder]:
    return [PlannedOrder(c.draft, c.fingerprint, c.rows[0]) for c in report.ready]


def template_csv(shape: Shape) -> str:
    if shape is Shape.LINES:
        return ("Order reference,Order date,Customer,Product,Quantity,Unit,Unit price,Line total,Channel,Status\n"
                "SO-1001,05/09/2026,Shree Ganesh Electricals,LED panel 18W,10,piece,450.00,4500.00,B2B,Completed\n"
                "SO-1001,05/09/2026,Shree Ganesh Electricals,Copper wire 1.5 sq mm,2.5,kg,820.00,2050.00,B2B,Completed\n"
                "SO-1002,05/09/2026,,Veg thali,2,plate,180.00,360.00,Counter,Completed\n")  # fmt: skip
    return ("Order reference,Order date,Customer,Order total,Channel,Status\n"
            "DAY-0905,05/09/2026,,18450.00,Counter,Completed\n"
            "DAY-0906,06/09/2026,,21300.00,Counter,Completed\n")  # fmt: skip


__all__ = [
    "FIELDS", "NewProduct", "OrderCheck", "OrderStatusInFile", "SalesParseOptions", "SalesValidationReport", "Shape",
    "build_plan", "build_staging", "fields_for", "guess_mapping", "guess_shape", "read_table", "template_csv",
    "validate_sales_rows",
]  # fmt: skip
