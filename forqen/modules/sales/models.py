"""Sales orders. Money is integer paise; quantities are Decimal (1.5 kg, 0.25 litre), never float.

An order either has lines (each line: product, quantity, unit price, line total) or, for businesses that only
export daily totals, no lines at all ("totals only"). An order's total must equal the sum of its lines; that
is checked here, in code, before anything is saved. Line items are never invented for totals-only orders.
"""

from __future__ import annotations

from forqen.i18n import reads_any_language, tr

import hashlib
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum

from forqen.models.money import rupees_text
from forqen.errors import ValidationError
from forqen.models.parties import Unit, clean_name, name_key

MAX_REFERENCE = 60
MAX_QUANTITY = Decimal("1000000")


class Channel(StrEnum):
    COUNTER = "counter"
    PHONE = "phone"
    WHATSAPP = "whatsapp"
    DELIVERY_PLATFORM = "delivery_platform"
    B2B = "b2b"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {"counter": tr("sales.models.counter"), "phone": tr("sales.models.phone"), "whatsapp": tr("sales.models.whatsapp"), "delivery_platform": tr("sales.models.delivery_platform"),
                "b2b": "B2B", "other": tr("sales.models.other")}[self.value]  # fmt: skip

    @classmethod
    @reads_any_language
    def parse(cls, value: object) -> Channel | None:
        text = " ".join(str(value or "").lower().replace("-", " ").replace("_", " ").split())
        synonyms = {
            "counter": ("counter", "walk in", "walkin", "shop", "store", "pos", "dine in", "dine", "takeaway", "cash"),
            "phone": ("phone", "call", "telephone"),
            "whatsapp": ("whatsapp", "wa", "whats app"),
            "delivery_platform": ("delivery platform", "delivery", "online delivery", "aggregator", "app", "platform"),
            "b2b": ("b2b", "wholesale", "trade", "business", "distributor", "dealer"),
            "other": ("other",),
        }
        for member in cls:
            if text in synonyms[member.value] or text == member.label.lower():
                return member
        return None


class OrderStatus(StrEnum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"

    @property
    def label(self) -> str:
        return self.value.title()

    @classmethod
    @reads_any_language
    def parse(cls, value: object) -> OrderStatus | None:
        text = str(value or "").strip().lower()
        if text in ("", "completed", "complete", "done", "delivered", "paid", "closed", "fulfilled"):
            return cls.COMPLETED
        if text in ("cancelled", "canceled", "void", "voided", "rejected", "returned"):
            return cls.CANCELLED
        return None


def parse_quantity(value: object) -> Decimal:
    """A positive Decimal quantity. Floats are refused so binary rounding never sneaks in."""
    if isinstance(value, float):
        raise ValidationError(tr("sales.models.quantity_must_be_given_as_text"))
    try:
        quantity = Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(tr("sales.models.quantity_is_not_a_number", value=value)) from exc
    if not quantity.is_finite() or quantity <= 0:
        raise ValidationError(tr("sales.models.quantity_must_be_more_than_zero"))
    if quantity > MAX_QUANTITY:
        raise ValidationError(tr("sales.models.quantity_is_unrealistically_large"))
    if quantity.as_tuple().exponent < -3:
        raise ValidationError(tr("sales.models.quantity_can_have_at_most_3"))
    return quantity.normalize() if quantity == quantity.to_integral_value() else quantity


def line_total(quantity: Decimal, unit_price_paise: int) -> int:
    """quantity × unit price, rounded half-up to the nearest paisa."""
    return int((quantity * unit_price_paise).quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class OrderLineDraft:
    product_name: str
    quantity: Decimal
    unit_price_paise: int
    line_total_paise: int
    unit: Unit = Unit.PIECE

    def validated(self) -> OrderLineDraft:
        name = clean_name(self.product_name)
        if not name:
            raise ValidationError(tr("sales.models.each_order_line_needs_a_product"))
        quantity = parse_quantity(self.quantity) if not isinstance(self.quantity, Decimal) else self.quantity
        if not isinstance(quantity, Decimal) or quantity <= 0:
            raise ValidationError(tr("sales.models.quantity_must_be_more_than_zero"))
        for amount in (self.unit_price_paise, self.line_total_paise):
            if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
                raise ValidationError(tr("sales.models.prices_must_be_zero_or_more"))
        expected = line_total(quantity, self.unit_price_paise)
        if self.line_total_paise != expected:
            raise ValidationError(tr("sales.models.line_total_does_not_equal_quantity", name=name, line_total_paise=rupees_text(self.line_total_paise), expected=rupees_text(expected)))  # fmt: skip
        return replace(self, product_name=name, quantity=quantity)


@dataclass(frozen=True)
class OrderDraft:
    order_date: date
    total_paise: int
    channel: Channel = Channel.COUNTER
    status: OrderStatus = OrderStatus.COMPLETED
    reference: str = ""
    customer_name: str = ""  # empty for walk-in and counter sales
    lines: tuple[OrderLineDraft, ...] = ()

    @property
    def has_lines(self) -> bool:
        return bool(self.lines)

    def validated(self) -> OrderDraft:
        if not isinstance(self.total_paise, int) or isinstance(self.total_paise, bool) or self.total_paise < 0:
            raise ValidationError(tr("sales.models.order_total_must_be_zero_or"))
        reference = clean_name(self.reference)
        if len(reference) > MAX_REFERENCE:
            raise ValidationError(tr("sales.models.order_reference_must_be_at_most", MAX_REFERENCE=MAX_REFERENCE))
        lines = tuple(line.validated() for line in self.lines)
        if lines and sum(line.line_total_paise for line in lines) != self.total_paise:
            raise ValidationError(
                tr("sales.models.order_the_total_does_not_equal", value=reference or self.order_date.isoformat(), total_paise=rupees_text(self.total_paise), value2=rupees_text(sum(line.line_total_paise for line in lines)))
            )
        return replace(self, reference=reference, customer_name=clean_name(self.customer_name), lines=lines,
                       channel=Channel(self.channel), status=OrderStatus(self.status))  # fmt: skip

    def fingerprint_base(self) -> str:
        parts = [self.order_date.isoformat(), name_key(self.reference), name_key(self.customer_name), str(self.total_paise),
                 self.channel.value, self.status.value]  # fmt: skip
        parts += [f"{name_key(line.product_name)}:{line.quantity}:{line.unit_price_paise}" for line in self.lines]
        return "|".join(parts)


def order_fingerprint(draft: OrderDraft, occurrence: int = 1) -> str:
    """Same order (date, reference, customer, total, channel, status, lines) → same fingerprint. `occurrence`
    distinguishes genuinely repeated identical orders within one file (e.g. two identical counter sales)."""
    return hashlib.sha256(f"{draft.fingerprint_base()}#{occurrence}".encode()).hexdigest()


@dataclass(frozen=True)
class OrderLine:
    line_no: int
    product_id: int
    product_name: str
    unit: Unit
    quantity: Decimal
    unit_price_paise: int
    line_total_paise: int


@dataclass(frozen=True)
class Order:
    id: int
    order_date: date
    channel: Channel
    status: OrderStatus
    reference: str
    customer_id: int | None
    customer_name: str
    total_paise: int
    has_lines: bool
    is_demo: bool
    batch_id: int | None = None
    lines: tuple[OrderLine, ...] = field(default=())

    @property
    def is_booked(self) -> bool:
        """Counts towards Sales booked (completed, not cancelled)."""
        return self.status is OrderStatus.COMPLETED


@dataclass(frozen=True)
class SalesDataState:
    real_orders: int
    demo_orders: int

    @property
    def is_empty(self) -> bool:
        return self.real_orders + self.demo_orders == 0

    @property
    def has_demo(self) -> bool:
        return self.demo_orders > 0


@dataclass(frozen=True)
class SalesImportBatch:
    id: int
    source_name: str
    shape: str
    rows_in_file: int
    orders_imported: int
    is_demo: bool
    created_at: str


__all__ = [
    "Channel", "Order", "OrderDraft", "OrderLine", "OrderLineDraft", "OrderStatus", "SalesDataState", "SalesImportBatch",
    "line_total", "order_fingerprint", "parse_quantity",
]  # fmt: skip
