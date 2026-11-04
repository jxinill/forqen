"""Stock calculations. Pure functions: quantities are Decimal, money is integer paise, never floats.

Expected stock
    = the latest count + purchases − tracked sales ± adjustments, each dated after that count.
    A count describes stock at the end of its day: purchases, sales and adjustments on the same day are treated as
    already included in it. A product that has never been counted starts from zero on its first purchase; anything
    before that is ignored ("before stock records began"). With neither a count nor a purchase, expected stock is
    unknown (None), never zero.

Count difference (recorded with each count, against expected stock just before it)
    * products that are both sold and tracked: variance = counted − expected (loss, theft, miscounts, errors);
    * stock items that are not sold (e.g. ingredients): "used between counts" = expected − counted, because
      Forqen does not know recipes, so the difference is mostly what was used, not lost.

Stock value uses the weighted average cost of all purchases (total cost ÷ total quantity), rounded to the paisa
per product. Products with stock but no purchase cost are "cost unknown" and left out of totals. Stock below zero
counts as zero value.
"""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import IntEnum

from forqen.models.parties import Product, ProductKind

ZERO = Decimal(0)
SALES_WINDOW_DAYS = 30  # average daily sales for days of stock left
RECENT_COUNT_DAYS = 90  # "largest recent count variances"
USAGE_WINDOW_DAYS = 30  # "used between counts" shown on the overview


class MovementKind(IntEnum):
    """Order within one day: everything that happened that day comes before the end-of-day count."""

    PURCHASE = 0
    SALE = 1
    ADJUSTMENT = 2
    COUNT = 3

    @property
    def label(self) -> str:
        return {0: tr("inventory.calculations.purchase"), 1: tr("inventory.calculations.sale"), 2: tr("inventory.calculations.adjustment"), 3: tr("inventory.calculations.count")}[self.value]


@dataclass(frozen=True)
class Movement:
    kind: MovementKind
    when: date
    quantity: Decimal  # purchases and sales: positive amount; adjustments: signed change; counts: counted quantity
    seq: int = 0  # record id, to order records of the same kind on the same day
    detail: str = ""
    cost_paise: int = 0  # purchases: the line total
    batch_ref: str = ""  # adjustments: the batch it came from, when known


@dataclass(frozen=True)
class TimelineRow:
    movement: Movement
    change: Decimal | None  # effect on expected stock (None for a count, which sets it)
    balance: Decimal | None  # expected stock after this movement (None before stock records began)
    before_records: bool  # happened before stock records began, so it does not affect expected stock
    expected_before: Decimal | None = None  # counts only
    difference: Decimal | None = None  # counts only: counted − expected


def _ordered(movements: Iterable[Movement], as_of: date | None) -> list[Movement]:
    rows = [m for m in movements if as_of is None or m.when <= as_of]
    return sorted(rows, key=lambda m: (m.when, m.kind, m.seq))


def timeline(movements: Iterable[Movement], as_of: date | None = None) -> list[TimelineRow]:
    """Every movement in order with the running expected balance."""
    balance: Decimal | None = None
    rows: list[TimelineRow] = []
    for m in _ordered(movements, as_of):
        if m.kind is MovementKind.COUNT:
            before = balance
            balance = m.quantity
            rows.append(TimelineRow(m, None, balance, False, before, None if before is None else m.quantity - before))
            continue
        if m.kind is MovementKind.PURCHASE:
            change = m.quantity
            if balance is None:
                balance = ZERO  # never counted: stock records begin with the first purchase
        else:
            change = -m.quantity if m.kind is MovementKind.SALE else m.quantity
        if balance is None:
            rows.append(TimelineRow(m, change, None, True))
            continue
        balance += change
        rows.append(TimelineRow(m, change, balance, False))
    return rows


def expected_stock(movements: Iterable[Movement], as_of: date | None = None) -> Decimal | None:
    rows = timeline(movements, as_of)
    balances = [r.balance for r in rows if not r.before_records]
    return balances[-1] if balances else None


def expected_before_count(movements: Iterable[Movement], count_date: date) -> Decimal | None:
    """Expected stock at the end of `count_date`, just before a new count that day is recorded."""
    return expected_stock(movements, count_date)


def average_cost(movements: Iterable[Movement], as_of: date | None = None) -> Decimal | None:
    """Weighted average cost per unit in paise (not rounded): total purchase cost ÷ total quantity purchased."""
    quantity, cost = ZERO, 0
    for m in movements:
        if m.kind is MovementKind.PURCHASE and (as_of is None or m.when <= as_of):
            quantity += m.quantity
            cost += m.cost_paise
    return None if quantity <= 0 else Decimal(cost) / quantity


def value_paise(quantity: Decimal | None, unit_cost: Decimal | None) -> int | None:
    """Stock value in paise; stock below zero is worth nothing. None when the cost is unknown."""
    if quantity is None:
        return 0
    if quantity <= 0:
        return 0
    if unit_cost is None:
        return None
    return int((quantity * unit_cost).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def sold_between(movements: Iterable[Movement], start: date, end: date) -> Decimal:
    return sum((m.quantity for m in movements if m.kind is MovementKind.SALE and start <= m.when <= end), ZERO)


def days_of_stock_left(expected: Decimal | None, sold_in_window: Decimal, window_days: int = SALES_WINDOW_DAYS) -> Decimal | None:
    """An estimate: expected stock ÷ average daily sales over the window. None without sales in the window."""
    if expected is None or sold_in_window <= 0:
        return None
    if expected <= 0:
        return ZERO
    return expected * window_days / sold_in_window


def is_low(expected: Decimal | None, reorder_level: Decimal | None) -> bool:
    """At or below the product's own reorder level. No reorder level means no low-stock status, ever."""
    return reorder_level is not None and expected is not None and expected <= reorder_level


def counts_as_usage(product: Product) -> bool:
    """For stock items that are not sold, a count difference is mostly usage (cooking, consumption), not loss."""
    return product.kind is ProductKind.STOCK


# ---------------------------------------------------------------------------------------------------- per product


class StockStatus(IntEnum):
    LOW = 0
    BELOW_ZERO = 1
    SLOW_MOVING = 2
    NOT_COUNTED = 3
    COST_UNKNOWN = 4
    SALES_UNAVAILABLE = 5

    @property
    def label(self) -> str:
        return {0: tr("inventory.calculations.low_stock"), 1: tr("inventory.calculations.below_zero_count_it"), 2: tr("inventory.calculations.slow_moving"), 3: tr("inventory.calculations.not_counted_yet"), 4: tr("inventory.calculations.cost_unknown"),
                5: tr("inventory.calculations.sales_not_available")}[self.value]  # fmt: skip


@dataclass(frozen=True)
class CountDifference:
    product_id: int
    count_date: date
    counted: Decimal
    expected: Decimal
    difference: Decimal  # counted − expected
    is_usage: bool  # stock item not sold: show as "used between counts" (= expected − counted)
    value_paise: int | None  # |difference| at average cost; None when the cost is unknown

    @property
    def used(self) -> Decimal:
        return -self.difference


@dataclass(frozen=True)
class ProductStock:
    product: Product
    expected: Decimal | None
    records_start: date | None  # first count or purchase (when stock records began)
    last_count_date: date | None
    last_count_quantity: Decimal | None
    average_cost_paise: Decimal | None
    value_paise: int | None  # None = cost unknown (with stock on hand)
    sold_last_30: Decimal
    days_left: Decimal | None  # estimate
    low: bool
    slow_moving: bool
    sales_available: bool
    statuses: tuple[StockStatus, ...] = field(default=())
    differences: tuple[CountDifference, ...] = field(default=())  # every count that had something to compare with

    @property
    def counted(self) -> bool:
        return self.last_count_date is not None

    @property
    def cost_unknown(self) -> bool:
        return self.value_paise is None


def product_stock(product: Product, movements: Sequence[Movement], as_of: date, *, slow_moving_days: int,
                  sales_available: bool = True) -> ProductStock:  # fmt: skip
    rows = timeline(movements, as_of)
    real = [r for r in rows if not r.before_records]
    expected = real[-1].balance if real else None
    sales_unknown = product.sales_reduce_stock and not sales_available
    if sales_unknown:
        expected = None  # without sales the figure would be wrong; never assume nothing was sold
    counts = [r for r in rows if r.movement.kind is MovementKind.COUNT]
    last = counts[-1].movement if counts else None
    avg = average_cost(movements, as_of)
    value = value_paise(expected, avg)
    sold_30 = sold_between(movements, as_of - timedelta(days=SALES_WINDOW_DAYS - 1), as_of)
    days = days_of_stock_left(expected, sold_30) if product.sales_reduce_stock else None
    low = is_low(expected, product.reorder_level)
    start = real[0].movement.when if real else None
    sold_recently = sold_between(movements, as_of - timedelta(days=slow_moving_days - 1), as_of) > 0
    slow = (product.sales_reduce_stock and expected is not None and expected > 0 and not sold_recently
            and start is not None and start <= as_of - timedelta(days=slow_moving_days))  # fmt: skip
    differences = tuple(
        CountDifference(product.id, r.movement.when, r.movement.quantity, r.expected_before, r.difference, counts_as_usage(product),
                        None if avg is None else int((abs(r.difference) * avg).quantize(Decimal(1), rounding=ROUND_HALF_UP)))
        for r in counts if r.expected_before is not None and r.difference is not None
    )  # fmt: skip
    statuses = []
    if low:
        statuses.append(StockStatus.LOW)
    if expected is not None and expected < 0:
        statuses.append(StockStatus.BELOW_ZERO)
    if slow:
        statuses.append(StockStatus.SLOW_MOVING)
    if product.tracks_stock and last is None:
        statuses.append(StockStatus.NOT_COUNTED)
    if value is None:
        statuses.append(StockStatus.COST_UNKNOWN)
    if sales_unknown:
        statuses.append(StockStatus.SALES_UNAVAILABLE)
    return ProductStock(product, expected, start, last.when if last else None, last.quantity if last else None, avg, value,
                        sold_30, days, low, slow, not sales_unknown, tuple(statuses), differences)  # fmt: skip


# ---------------------------------------------------------------------------------------------------- business totals


@dataclass(frozen=True)
class InventorySummary:
    tracked_products: int
    stock_value_paise: int  # products with a known cost only
    valued_products: int
    cost_unknown_products: int  # products with stock on hand but no purchase cost: excluded from the value
    low_stock_products: int
    dead_stock_value_paise: int  # slow-moving products with a known cost
    dead_stock_products: int
    dead_stock_cost_unknown: int
    not_counted_products: int
    largest_variances: tuple[CountDifference, ...]  # sold and tracked products only, recent counts
    recent_usage: tuple[tuple[Product, Decimal, int | None], ...]  # stock items: (product, used, value) in the window
    has_unsold_stock_items: bool  # e.g. ingredients: changes only through purchases, counts and adjustments
    has_untracked_sold_items: bool


def summarise(stocks: Sequence[ProductStock], as_of: date, *, variances: int = 5) -> InventorySummary:
    tracked = [s for s in stocks if s.product.tracks_stock]
    valued = [s for s in tracked if s.value_paise is not None and s.value_paise > 0]
    unknown = [s for s in tracked if s.value_paise is None]
    slow = [s for s in tracked if s.slow_moving]
    recent_from = as_of - timedelta(days=RECENT_COUNT_DAYS)
    variance_rows = [d for s in tracked if s.product.sales_reduce_stock for d in s.differences
                     if d.count_date >= recent_from and d.difference != 0]  # fmt: skip
    variance_rows.sort(key=lambda d: (d.value_paise is None, -(d.value_paise or 0), -abs(d.difference)))
    usage_from = as_of - timedelta(days=USAGE_WINDOW_DAYS - 1)
    usage = []
    for s in tracked:
        if not counts_as_usage(s.product):
            continue
        used = sum((d.used for d in s.differences if d.count_date >= usage_from), ZERO)
        if used != 0:
            value = None if s.average_cost_paise is None else int((used * s.average_cost_paise).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            usage.append((s.product, used, value))
    usage.sort(key=lambda u: (u[2] is None, -(u[2] or 0)))
    return InventorySummary(
        tracked_products=len(tracked),
        stock_value_paise=sum(s.value_paise for s in valued),
        valued_products=len(valued),
        cost_unknown_products=len(unknown),
        low_stock_products=sum(1 for s in tracked if s.low),
        dead_stock_value_paise=sum(s.value_paise or 0 for s in slow),
        dead_stock_products=len(slow),
        dead_stock_cost_unknown=sum(1 for s in slow if s.value_paise is None),
        not_counted_products=sum(1 for s in tracked if not s.counted),
        largest_variances=tuple(variance_rows[:variances]),
        recent_usage=tuple(usage),
        has_unsold_stock_items=any(s.product.kind is ProductKind.STOCK for s in tracked),
        has_untracked_sold_items=any(s.product.kind.is_sold and not s.product.tracks_stock for s in stocks) and bool(tracked),
    )


__all__ = [
    "CountDifference", "InventorySummary", "Movement", "MovementKind", "ProductStock", "StockStatus", "TimelineRow",
    "average_cost", "counts_as_usage", "days_of_stock_left", "expected_before_count", "expected_stock", "is_low",
    "product_stock", "sold_between", "summarise", "timeline", "value_paise",
]  # fmt: skip
