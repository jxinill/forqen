"""Inventory records: purchases (with lines), stock counts and stock adjustments.

Quantities are Decimal (2.5 kg, 0.75 litre), never float. Money is integer paise. A purchase's total must equal the
sum of its lines, and each line total must equal quantity × unit cost (rounded half up to the paisa); both are
checked here, in code, before anything is saved. Counts are only ever added: a recount is a new record.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import hashlib
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum

from forqen.models.money import rupees_text
from forqen.errors import ValidationError
from forqen.models.parties import Unit, clean_name, name_key

MAX_QUANTITY = Decimal("1000000")
MAX_REFERENCE = 60
MAX_NOTE = 200


def parse_quantity(value: object, *, allow_zero: bool = False, allow_negative: bool = False, label: str = lt("inventory.models.quantity")) -> Decimal:
    """A Decimal quantity with at most 3 decimal places. Floats are refused so binary rounding never sneaks in."""
    if isinstance(value, float):
        raise ValidationError(tr("inventory.models.must_be_given_as_text_or", label=label))
    if isinstance(value, bool):
        raise ValidationError(tr("inventory.models.must_be_a_number", label=label))
    try:
        quantity = value if isinstance(value, Decimal) else Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(tr("inventory.models.is_not_a_number", label=label, value=value)) from exc
    if not quantity.is_finite():
        raise ValidationError(tr("inventory.models.must_be_a_number", label=label))
    if quantity < 0 and not allow_negative:
        raise ValidationError(tr("inventory.models.cannot_be_negative", label=label))
    if quantity == 0 and not allow_zero:
        raise ValidationError(tr("inventory.models.must_not_be_zero", label=label) if allow_negative else tr("inventory.models.must_be_more_than_zero", label=label))
    if abs(quantity) > MAX_QUANTITY:
        raise ValidationError(tr("inventory.models.is_unrealistically_large", label=label))
    if quantity.as_tuple().exponent < -3:
        raise ValidationError(tr("inventory.models.can_have_at_most_3_decimal", label=label))
    # Whole numbers without an exponent: Decimal("60").normalize() would give 6E+1.
    return quantity.quantize(Decimal(1)) if quantity == quantity.to_integral_value() else quantity.normalize()


def line_total(quantity: Decimal, unit_cost_paise: int) -> int:
    """quantity × unit cost, rounded half up to the nearest paisa."""
    return int((quantity * unit_cost_paise).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _money_ok(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# ---------------------------------------------------------------------------------------------------- purchases


PAYMENT_METHODS = ("", "cash", "bank")


@dataclass(frozen=True)
class PurchaseLineDraft:
    product_name: str
    quantity: Decimal
    unit_cost_paise: int
    line_total_paise: int
    unit: Unit = Unit.PIECE
    stated_unit: Unit | None = None  # the unit the file or form states for this line (None: the product's own unit)
    batch_ref: str = ""  # optional, for products that track expiry
    expiry_date: date | None = None
    total_is_given: bool = False  # the line's cost was given as a total (GST included), so its unit cost is only that total's nearest paisa

    def validated(self) -> PurchaseLineDraft:
        name = clean_name(self.product_name)
        batch = clean_name(self.batch_ref)
        if len(batch) > MAX_REFERENCE:
            raise ValidationError(tr("inventory.models.batch_reference_must_be_at_most", name=name, MAX_REFERENCE=MAX_REFERENCE))
        if self.expiry_date is not None and not isinstance(self.expiry_date, date):
            raise ValidationError(tr("inventory.models.expiry_date_is_not_a_date", name=name))
        if not name:
            raise ValidationError(tr("inventory.models.each_purchase_line_needs_a_product"))
        quantity = parse_quantity(self.quantity)
        if not (_money_ok(self.unit_cost_paise) and _money_ok(self.line_total_paise)):
            raise ValidationError(tr("inventory.models.costs_must_be_zero_or_more"))
        expected = line_total(quantity, self.unit_cost_paise)
        if self.line_total_paise != expected and not self.total_is_given:
            raise ValidationError(tr("inventory.models.line_total_does_not_equal_quantity", name=name, line_total_paise=rupees_text(self.line_total_paise), expected=rupees_text(expected)))  # fmt: skip
        return replace(self, product_name=name, quantity=quantity, unit=Unit(self.unit), batch_ref=batch)


@dataclass(frozen=True)
class PurchaseDraft:
    purchase_date: date
    total_paise: int
    lines: tuple[PurchaseLineDraft, ...]
    supplier_name: str = ""  # optional
    reference: str = ""
    payment_method: str = ""  # paid now: "cash" or "bank"; "" when not said (and always for a purchase on credit)

    def validated(self) -> PurchaseDraft:
        if self.payment_method not in PAYMENT_METHODS:
            raise ValidationError(tr("inventory.models.say_whether_it_was_paid_in"))
        if not isinstance(self.purchase_date, date):
            raise ValidationError(tr("inventory.models.a_purchase_needs_a_date"))
        if not _money_ok(self.total_paise):
            raise ValidationError(tr("inventory.models.purchase_total_must_be_zero_or"))
        reference = clean_name(self.reference)
        if len(reference) > MAX_REFERENCE:
            raise ValidationError(tr("inventory.models.purchase_reference_must_be_at_most", MAX_REFERENCE=MAX_REFERENCE))
        supplier = clean_name(self.supplier_name)
        if len(supplier) > 120:
            raise ValidationError(tr("inventory.models.supplier_name_must_be_at_most"))
        if not self.lines:
            raise ValidationError(tr("inventory.models.a_purchase_needs_at_least_one"))
        lines = tuple(line.validated() for line in self.lines)
        for line in lines:
            if line.expiry_date is not None and line.expiry_date < self.purchase_date:
                raise ValidationError(tr("inventory.models.the_expiry_date_is_before_the", product_name=line.product_name, expiry_date=line.expiry_date))
        lines_sum = sum(line.line_total_paise for line in lines)
        if lines_sum != self.total_paise:
            raise ValidationError(tr("inventory.models.purchase_total_does_not_equal_the", total_paise=rupees_text(self.total_paise), lines_sum=rupees_text(lines_sum)))  # fmt: skip
        return replace(self, reference=reference, supplier_name=supplier, lines=lines)

    def fingerprint(self) -> str:
        """Same date, supplier, reference and lines = the same purchase (re-importing a file adds nothing)."""
        parts = [self.purchase_date.isoformat(), name_key(self.supplier_name), clean_name(self.reference).casefold(),
                 str(self.total_paise)]  # fmt: skip
        parts += [f"{name_key(line.product_name)}|{line.quantity}|{line.unit_cost_paise}" for line in self.lines]
        # Batches only when given, so purchases without them keep the fingerprint they always had.
        parts += [f"{line.batch_ref.casefold()}|{line.expiry_date}" for line in self.lines if line.batch_ref or line.expiry_date]
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PurchaseLine:
    line_no: int
    product_id: int
    product_name: str
    unit: Unit
    quantity: Decimal
    unit_cost_paise: int
    line_total_paise: int
    batch_ref: str = ""
    expiry_date: date | None = None


@dataclass(frozen=True)
class Purchase:
    id: int
    purchase_date: date
    supplier_id: int | None
    supplier_name: str
    reference: str
    total_paise: int
    is_demo: bool
    batch_id: int | None
    lines: tuple[PurchaseLine, ...]
    on_credit: bool = False  # bought on credit: Finance holds a supplier bill for it (paid now otherwise)
    bill_total_paise: int | None = None  # what the printed bill totalled, tax included, when added from a photo
    payment_method: str = ""
    txn_id: int | None = None  # the Finance transaction that paid it
    created_txn: bool = False  # ForQen created that transaction (a bank line was linked otherwise)

    @property
    def amount_paid_paise(self) -> int:
        return self.total_paise if self.bill_total_paise is None else self.bill_total_paise


# ---------------------------------------------------------------------------------------------------- counts


class CountSource(StrEnum):
    ENTRY = "entry"
    IMPORT = "import"
    DEMO = "demo"


@dataclass(frozen=True)
class CountDraft:
    product_name: str
    counted_quantity: Decimal
    count_date: date
    unit: Unit = Unit.PIECE  # used only if the product is new and the user confirms creating it

    def validated(self) -> CountDraft:
        name = clean_name(self.product_name)
        if not name:
            raise ValidationError(tr("inventory.models.each_count_needs_a_product"))
        if not isinstance(self.count_date, date):
            raise ValidationError(tr("inventory.models.each_count_needs_a_date"))
        quantity = parse_quantity(self.counted_quantity, allow_zero=True, label=tr("inventory.models.counted_quantity"))
        return replace(self, product_name=name, counted_quantity=quantity, unit=Unit(self.unit))

    def fingerprint(self) -> str:
        return hashlib.sha256(f"{self.count_date.isoformat()}\x1f{name_key(self.product_name)}\x1f{self.counted_quantity}"
                              .encode("utf-8")).hexdigest()  # fmt: skip


@dataclass(frozen=True)
class StockCount:
    id: int
    product_id: int
    count_date: date
    counted_quantity: Decimal
    expected_quantity: Decimal | None  # expected stock just before this count (None: nothing to compare with)
    variance: Decimal | None  # counted - expected (None for a first count)
    counted_by_name: str
    source: CountSource
    is_demo: bool
    created_at: str


# ---------------------------------------------------------------------------------------------------- adjustments


class AdjustmentReason(StrEnum):
    DAMAGED = "damaged"
    EXPIRED = "expired"
    LOST_OR_STOLEN = "lost_or_stolen"
    RETURNED_TO_SUPPLIER = "returned_to_supplier"
    CORRECTION = "correction"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {"damaged": tr("inventory.models.damaged"), "expired": tr("inventory.models.expired"), "lost_or_stolen": tr("inventory.models.lost_or_stolen"),
                "returned_to_supplier": tr("inventory.models.returned_to_supplier"), "correction": tr("inventory.models.correction"), "other": tr("inventory.models.other")}[self.value]  # fmt: skip

    @property
    def only_reduces(self) -> bool:
        """These reasons can only take stock away; a correction or "other" may go either way."""
        return self not in (AdjustmentReason.CORRECTION, AdjustmentReason.OTHER)


@dataclass(frozen=True)
class AdjustmentDraft:
    product_id: int
    adjustment_date: date
    quantity_change: Decimal  # negative takes stock away, positive adds it
    reason: AdjustmentReason | None
    note: str = ""
    batch_ref: str = ""  # the batch it came from, when known (a write-off of expired stock)

    def validated(self) -> AdjustmentDraft:
        if self.reason is None or not str(self.reason):
            raise ValidationError(tr("inventory.models.choose_a_reason_for_the_adjustment"))
        try:
            reason = AdjustmentReason(self.reason)
        except ValueError as exc:
            raise ValidationError(tr("inventory.models.choose_a_reason_for_the_adjustment_2")) from exc
        if not isinstance(self.adjustment_date, date):
            raise ValidationError(tr("inventory.models.an_adjustment_needs_a_date"))
        change = parse_quantity(self.quantity_change, allow_negative=True, label=tr("inventory.models.quantity_change"))
        note = " ".join((self.note or "").split())
        if reason is AdjustmentReason.OTHER and not note:
            raise ValidationError(tr("inventory.models.add_a_note_explaining_the_adjustment"))
        if len(note) > MAX_NOTE:
            raise ValidationError(tr("inventory.models.the_note_must_be_at_most", MAX_NOTE=MAX_NOTE))
        if reason.only_reduces and change > 0:
            raise ValidationError(tr("inventory.models.can_only_reduce_stock_enter_a", label=reason.label))
        return replace(self, reason=reason, quantity_change=change, note=note)


@dataclass(frozen=True)
class Adjustment:
    id: int
    product_id: int
    adjustment_date: date
    quantity_change: Decimal
    reason: AdjustmentReason
    note: str
    created_by_name: str
    is_demo: bool
    batch_ref: str = ""


@dataclass(frozen=True)
class BatchCount:
    """A stock count of one batch: it replaces the estimate for that batch from that date."""

    id: int
    product_id: int
    batch_ref: str
    count_date: date
    counted_quantity: Decimal
    counted_by_name: str
    is_demo: bool


# ---------------------------------------------------------------------------------------------------- state


@dataclass(frozen=True)
class InventoryDataState:
    real_records: int
    demo_records: int

    @property
    def is_empty(self) -> bool:
        return self.real_records == 0 and self.demo_records == 0

    @property
    def has_demo(self) -> bool:
        return self.demo_records > 0


@dataclass(frozen=True)
class InventoryImportBatch:
    id: int
    kind: str
    source_name: str
    rows_in_file: int
    records_imported: int
    is_demo: bool
    created_at: str


__all__ = [
    "Adjustment", "AdjustmentDraft", "AdjustmentReason", "BatchCount", "CountDraft", "CountSource", "InventoryDataState",
    "InventoryImportBatch", "Purchase", "PurchaseDraft", "PurchaseLine", "PurchaseLineDraft", "StockCount", "line_total",
    "parse_quantity",
]  # fmt: skip
