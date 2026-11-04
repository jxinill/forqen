"""Inventory imports from CSV or Excel, following the Sales and Finance pattern: read → map columns → validate →
review → save.

* Purchases — one row per purchase line: purchase reference, date, supplier, product, quantity, unit cost (optional
  line total and unit). Rows with the same reference form one purchase; a row without a reference is a purchase
  of its own. The purchase total is the sum of its lines.
* Stock counts — one row per product: product, counted quantity, optional count date (the import date if blank)
  and optional unit.

Duplicates are found by fingerprint, against records already saved and within the file. New products and
suppliers, and existing products that do not track stock yet, are listed for review; nothing is created or
changed until the import is confirmed.
"""

from __future__ import annotations

from forqen.i18n import in_english, lt, tr

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from forqen.models.money import round_half_up, rupees_text
from forqen.errors import ValidationError
from forqen.models.parties import Unit, clean_name, name_key
from forqen.services.importing import DateFormat, SourceTable, cell_text, parse_amount, parse_date, read_table

from .models import CountDraft, PurchaseDraft, PurchaseLineDraft, line_total, parse_quantity
from .repository import PlannedPurchase

MAX_RECORDS = 20_000


class ImportKind(StrEnum):
    PURCHASES = "purchases"
    COUNTS = "counts"

    @property
    def label(self) -> str:
        return {"purchases": tr("inventory.importer.purchases"), "counts": tr("inventory.importer.stock_counts")}[self.value]


@dataclass(frozen=True)
class InventoryField:
    key: str
    label: str
    synonyms: tuple[str, ...]
    required: bool = False


PURCHASE_FIELDS: tuple[InventoryField, ...] = (
    InventoryField("reference", lt("inventory.importer.purchase_reference"), ("purchase reference", "bill no", "bill number", "invoice no", "invoice number",
                                                       "purchase no", "grn", "grn no", "reference", "ref")),
    InventoryField("date", lt("inventory.importer.purchase_date"), ("purchase date", "bill date", "invoice date", "date"), True),
    InventoryField("supplier", lt("inventory.importer.supplier"), ("supplier", "supplier name", "vendor", "vendor name", "party", "seller")),
    InventoryField("product", lt("inventory.importer.product"), ("product", "item", "item name", "product name", "description", "material"), True),
    InventoryField("quantity", lt("inventory.importer.quantity"), ("quantity", "qty", "units", "nos"), True),
    InventoryField("unit_cost", lt("inventory.importer.unit_cost"), ("unit cost", "cost", "rate", "purchase price", "price", "cost per unit"), True),
    InventoryField("line_total", lt("inventory.importer.line_total"), ("line total", "amount", "line amount", "value", "item total")),
    InventoryField("unit", lt("inventory.importer.unit"), ("unit", "uom", "unit of measure")),
    InventoryField("batch", lt("inventory.importer.batch_reference"), ("batch", "batch reference", "batch no", "batch number", "lot", "lot no")),
    InventoryField("expiry", lt("inventory.importer.expiry_date"), ("expiry", "expiry date", "exp date", "best before", "use by")),
    InventoryField("payment", lt("inventory.importer.paid_in_cash_or_by_bank"), ("payment", "paid by", "paid in", "payment mode", "mode of payment")),
)  # fmt: skip

COUNT_FIELDS: tuple[InventoryField, ...] = (
    InventoryField("product", lt("inventory.importer.product"), ("product", "item", "item name", "product name", "description", "material"), True),
    InventoryField("counted", lt("inventory.importer.counted_quantity"), ("counted quantity", "counted", "count", "quantity", "qty", "stock", "closing stock",
                                                   "physical stock", "on hand"), True),
    InventoryField("date", lt("inventory.importer.count_date"), ("count date", "date", "stock date", "as of")),
    InventoryField("unit", lt("inventory.importer.unit"), ("unit", "uom", "unit of measure")),
)  # fmt: skip


def fields_for(kind: ImportKind) -> tuple[InventoryField, ...]:
    return PURCHASE_FIELDS if kind is ImportKind.PURCHASES else COUNT_FIELDS


def guess_mapping(columns: Sequence[str], kind: ImportKind) -> dict[str, str | None]:
    normalised = {c: name_key(str(c)) for c in columns}
    used: set[str] = set()
    mapping: dict[str, str | None] = {}
    for exact in (True, False):
        for f in fields_for(kind):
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
    return {f.key: mapping.get(f.key) for f in fields_for(kind)}


def missing_required(mapping: Mapping[str, str | None], kind: ImportKind) -> list[str]:
    return [f.label for f in fields_for(kind) if f.required and not mapping.get(f.key)]


def build_staging(table: SourceTable, mapping: Mapping[str, str | None]) -> list[dict[str, Any]]:
    rows = []
    for index, record in enumerate(table.frame.to_dict("records")):
        row: dict[str, Any] = {"row": index + 2}  # header is row 1
        for key, column in mapping.items():
            row[key] = record.get(column) if column else None
        rows.append(row)
    return rows


@dataclass(frozen=True)
class InventoryParseOptions:
    date_format: DateFormat = DateFormat.DAY_FIRST
    today: date = field(default_factory=date.today)


class RecordStatus(StrEnum):
    READY = "ready"
    DUPLICATE = "duplicate"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {"ready": tr("inventory.importer.ready"), "duplicate": tr("inventory.importer.duplicate_skipped"), "error": tr("inventory.importer.error_skipped")}[self.value]


@dataclass(frozen=True)
class NewProduct:
    name: str
    unit: Unit


@dataclass(frozen=True)
class PurchaseCheck:
    rows: tuple[int, ...]
    status: RecordStatus
    draft: PurchaseDraft | None
    fingerprint: str = ""
    messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class PurchaseValidationReport:
    rows_in_file: int
    purchases: tuple[PurchaseCheck, ...]
    new_products: tuple[NewProduct, ...]
    new_suppliers: tuple[str, ...]
    start_tracking: tuple[str, ...]  # existing products that do not track stock yet

    def count(self, status: RecordStatus) -> int:
        return sum(p.status is status for p in self.purchases)

    @property
    def ready(self) -> list[PurchaseCheck]:
        return [p for p in self.purchases if p.status is RecordStatus.READY]

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.new_products or self.new_suppliers or self.start_tracking)


@dataclass(frozen=True)
class CountCheck:
    row: int
    status: RecordStatus
    draft: CountDraft | None
    fingerprint: str = ""
    messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class CountValidationReport:
    rows_in_file: int
    counts: tuple[CountCheck, ...]
    new_products: tuple[NewProduct, ...]

    def count(self, status: RecordStatus) -> int:
        return sum(c.status is status for c in self.counts)

    @property
    def ready(self) -> list[CountCheck]:
        return [c for c in self.counts if c.status is RecordStatus.READY]


def _text(value: Any) -> str:
    return clean_name(cell_text(value))


def _money(value: Any, label: str) -> int:
    try:
        paise = parse_amount(value)
    except (ValueError, ValidationError) as exc:
        raise ValidationError(tr("inventory.importer.is_not_an_amount", label=label, value=_text(value))) from exc
    if paise < 0:
        raise ValidationError(tr("inventory.importer.cannot_be_negative", label=label))
    return paise


def _date(value: Any, options: InventoryParseOptions, label: str) -> date:
    try:
        when = parse_date(value, options.date_format)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if when > options.today:
        raise ValidationError(tr("inventory.importer.is_in_the_future", label=label))
    return when


def _unit(row: dict[str, Any]) -> Unit:
    text = _text(row.get("unit"))
    unit = Unit.parse(text) if text else Unit.PIECE
    if unit is None:
        raise ValidationError(tr("inventory.importer.unit_is_not_recognised", text=text))
    return unit


def _purchase_line(row: dict[str, Any], date_format: DateFormat = DateFormat.DAY_FIRST) -> PurchaseLineDraft:
    product = _text(row.get("product"))
    if not product:
        raise ValidationError(tr("inventory.importer.product_is_missing"))
    quantity = parse_quantity(cell_text(row.get("quantity")))
    given_total = row.get("cost_total")  # never from a file: a photo's line with its GST in the cost
    cost = int(round_half_up(Decimal(given_total) / quantity)) if given_total is not None else _money(row.get("unit_cost"), tr("inventory.importer.unit_cost"))
    expected = given_total if given_total is not None else line_total(quantity, cost)
    if _text(row.get("line_total")):
        given = _money(row.get("line_total"), tr("inventory.importer.line_total"))
        if given != expected:
            raise ValidationError(tr("inventory.importer.line_total_does_not_equal_quantity", given=rupees_text(given), expected=rupees_text(expected)))
    expiry = None
    if _text(row.get("expiry")):
        try:
            expiry = parse_date(row.get("expiry"), date_format)
        except ValueError as exc:
            raise ValidationError(tr("inventory.importer.expiry_date_2", exc=exc)) from exc
    unit = _unit(row)
    return PurchaseLineDraft(product, quantity, cost, expected, unit, unit if _text(row.get("unit")) else None, _text(row.get("batch")), expiry, given_total is not None)


def _payment(value: Any) -> str:
    text = name_key(_text(value))
    if not text:
        return ""
    if text in ("cash", "paid in cash", "in cash"):
        return "cash"
    if text in ("bank", "by bank", "paid by bank", "upi", "neft", "rtgs", "imps", "cheque", "card"):
        return "bank"
    raise ValidationError(tr("inventory.importer.payment_is_not_cash_or_bank", value=_text(value)))


def validate_purchase_rows(
    rows: Sequence[dict[str, Any]],
    options: InventoryParseOptions,
    *,
    existing_fingerprints: Iterable[str] = (),
    known_products: Mapping[str, bool] = {},  # noqa: B006 - read only: product name -> tracks stock?
    known_suppliers: Iterable[str] = (),
) -> PurchaseValidationReport:
    if len(rows) > MAX_RECORDS * 10:
        raise ValidationError(tr("inventory.importer.the_file_has_too_many_rows"))
    existing = set(existing_fingerprints)
    tracks = {name_key(n): t for n, t in known_products.items()}
    suppliers = {name_key(n) for n in known_suppliers}
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        reference = name_key(_text(row.get("reference")))
        groups.setdefault(f"ref:{reference}" if reference else f"row:{row['row']}", []).append(row)

    checks: list[PurchaseCheck] = []
    seen: set[str] = set()
    new_products: dict[str, NewProduct] = {}
    new_suppliers: dict[str, str] = {}
    start: dict[str, str] = {}
    for group in groups.values():
        numbers = tuple(r["row"] for r in group)
        try:
            when = _date(group[0].get("date"), options, tr("inventory.importer.purchase_date"))
            supplier = _text(group[0].get("supplier"))
            for other in group[1:]:
                if _date(other.get("date"), options, "Purchase date") != when or name_key(_text(other.get("supplier"))) != name_key(supplier):
                    raise ValidationError(tr("inventory.importer.rows_of_this_purchase_disagree_on"))
            lines = tuple(_purchase_line(r, options.date_format) for r in group)
            draft = PurchaseDraft(when, sum(line.line_total_paise for line in lines), lines, supplier,
                                  _text(group[0].get("reference")), _payment(group[0].get("payment"))).validated()  # fmt: skip
        except ValidationError as exc:
            checks.append(PurchaseCheck(numbers, RecordStatus.ERROR, None, messages=(exc.user_message,)))
            continue
        fingerprint = draft.fingerprint()
        if fingerprint in existing:
            checks.append(PurchaseCheck(numbers, RecordStatus.DUPLICATE, draft, fingerprint,
                                        (tr("inventory.importer.already_imported_same_date_supplier_referenc"),)))  # fmt: skip
            continue
        if fingerprint in seen:
            checks.append(PurchaseCheck(numbers, RecordStatus.DUPLICATE, draft, fingerprint, (tr("inventory.importer.repeated_in_this_file"),)))
            continue
        seen.add(fingerprint)
        checks.append(PurchaseCheck(numbers, RecordStatus.READY, draft, fingerprint))
        if draft.supplier_name and name_key(draft.supplier_name) not in suppliers:
            new_suppliers.setdefault(name_key(draft.supplier_name), draft.supplier_name)
        for line in draft.lines:
            key = name_key(line.product_name)
            if key not in tracks:
                new_products.setdefault(key, NewProduct(line.product_name, line.unit))
            elif not tracks[key]:
                start.setdefault(key, line.product_name)
    if len(checks) > MAX_RECORDS:
        raise ValidationError(tr("inventory.importer.the_file_has_more_than_purchases", MAX_RECORDS=MAX_RECORDS))
    checks.sort(key=lambda c: c.rows[0])
    return PurchaseValidationReport(len(rows), tuple(checks), tuple(sorted(new_products.values(), key=lambda p: p.name.lower())),
                                    tuple(sorted(new_suppliers.values(), key=str.lower)), tuple(sorted(start.values(), key=str.lower)))  # fmt: skip


def validate_count_rows(
    rows: Sequence[dict[str, Any]],
    options: InventoryParseOptions,
    *,
    existing_fingerprints: Iterable[str] = (),
    known_products: Mapping[str, bool] = {},  # noqa: B006 - read only: product name -> tracks stock?
) -> CountValidationReport:
    if len(rows) > MAX_RECORDS:
        raise ValidationError(tr("inventory.importer.the_file_has_more_than_rows", MAX_RECORDS=MAX_RECORDS))
    existing = set(existing_fingerprints)
    tracks = {name_key(n): t for n, t in known_products.items()}
    checks: list[CountCheck] = []
    seen: set[tuple[str, date]] = set()
    new_products: dict[str, NewProduct] = {}
    for row in rows:
        try:
            product = _text(row.get("product"))
            if not product:
                raise ValidationError(tr("inventory.importer.product_is_missing"))
            when = _date(row.get("date"), options, tr("inventory.importer.count_date")) if _text(row.get("date")) else options.today
            draft = CountDraft(product, cell_text(row.get("counted")), when, _unit(row)).validated()
            key = name_key(product)
            if key in tracks and not tracks[key]:
                raise ValidationError(tr("inventory.importer.does_not_track_stock_turn_on", product=product))
            if (key, when) in seen:
                raise ValidationError(tr("inventory.importer.is_counted_more_than_once_for", product=product, when=when))
        except ValidationError as exc:
            checks.append(CountCheck(row["row"], RecordStatus.ERROR, None, messages=(exc.user_message,)))
            continue
        seen.add((key, when))
        fingerprint = draft.fingerprint()
        if fingerprint in existing:
            checks.append(CountCheck(row["row"], RecordStatus.DUPLICATE, draft, fingerprint,
                                     (tr("inventory.importer.already_imported_same_product_date_and"),)))  # fmt: skip
            continue
        checks.append(CountCheck(row["row"], RecordStatus.READY, draft, fingerprint))
        if key not in tracks:
            new_products.setdefault(key, NewProduct(draft.product_name, draft.unit))
    return CountValidationReport(len(rows), tuple(checks), tuple(sorted(new_products.values(), key=lambda p: p.name.lower())))


def build_purchase_plan(report: PurchaseValidationReport) -> list[PlannedPurchase]:
    return [PlannedPurchase(c.draft, c.fingerprint, c.rows[0]) for c in report.ready]


@in_english
def template_csv(kind: ImportKind) -> str:
    if kind is ImportKind.PURCHASES:
        return ("Purchase reference,Purchase date,Supplier,Product,Quantity,Unit,Unit cost,Line total\n"
                "EXAMPLE-PB-1,03/09/2026,Example Supplier,Example product A,40,roll,1540.00,61600.00\n"
                "EXAMPLE-PB-1,03/09/2026,Example Supplier,Example product B,25.5,kg,82.00,2091.00\n"
                "EXAMPLE-PB-2,05/09/2026,Example Supplier,Example product C,50,kg,96.00,4800.00\n")  # fmt: skip
    return ("Product,Counted quantity,Count date,Unit\n"
            "Example product A,42,30/09/2026,roll\n"
            "Example product C,18.5,30/09/2026,kg\n")  # fmt: skip


__all__ = [
    "COUNT_FIELDS", "PURCHASE_FIELDS", "CountCheck", "CountValidationReport", "ImportKind", "InventoryParseOptions", "NewProduct",
    "PurchaseCheck", "PurchaseValidationReport", "RecordStatus", "build_purchase_plan", "build_staging", "fields_for",
    "guess_mapping", "missing_required", "read_table", "template_csv", "validate_count_rows", "validate_purchase_rows",
]  # fmt: skip
