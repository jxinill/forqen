"""Stock by batch and expiry. Pure functions: quantities are Decimal, money is integer paise.

Forqen does not record which batch each sale or use came from, so what is left of each batch is an estimate: every
sale, use (the difference at a count) and write-off is taken from the earliest expiring batch first ("estimated, first
expiry first out"). Stock with no expiry date (from before batches were recorded, or a purchase without one) is taken
first: it is usually the oldest, and otherwise it would hide what is really expiring. An adjustment that names a batch
comes from that batch first. A stock count of one batch replaces the estimate for that batch from that date.

The batches can add up to something other than expected stock, for example after a count of one batch. That
difference is shown, never hidden.
"""

from __future__ import annotations

from forqen.i18n import lt

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .calculations import Movement, MovementKind, expected_stock, value_paise

ZERO = Decimal(0)
DEFAULT_WINDOW_DAYS = 30
ESTIMATE_LABEL = lt("inventory.expiry.estimated_first_expiry_first_out")
NO_BATCH = lt("inventory.expiry.no_batch_recorded")


@dataclass(frozen=True)
class PurchaseLot:
    day: date
    batch_ref: str
    expiry_date: date | None
    quantity: Decimal
    cost_paise: int  # the line total


@dataclass(frozen=True)
class BatchStock:
    batch_ref: str  # "" when none was recorded
    expiry_date: date | None
    bought: Decimal
    remaining: Decimal
    unit_cost_paise: Decimal | None  # this batch's own purchase cost; stock with no batch uses the average cost
    value_paise: int | None
    counted_on: date | None = None  # set when a count of this batch replaced the estimate

    @property
    def label(self) -> str:
        return self.batch_ref or NO_BATCH

    def days_left(self, today: date) -> int | None:
        return None if self.expiry_date is None else (self.expiry_date - today).days

    def is_expired(self, today: date) -> bool:
        """Usable through its expiry date, expired from the day after."""
        return self.remaining > 0 and self.expiry_date is not None and self.expiry_date < today

    def is_expiring(self, today: date, window_days: int) -> bool:
        return (self.remaining > 0 and self.expiry_date is not None
                and today <= self.expiry_date <= today + timedelta(days=window_days))  # fmt: skip


@dataclass(frozen=True)
class ProductBatches:
    product_id: int
    product_name: str
    unit: str
    window_days: int
    window_is_default: bool
    batches: tuple[BatchStock, ...]  # earliest expiry first; those with nothing left are left out
    expected: Decimal | None  # expected stock, as everywhere else
    estimated: Decimal  # what the batches add up to
    today: date = field(default=date.min)

    @property
    def difference(self) -> Decimal:
        """Expected stock − the batches. Shown whenever it is not zero."""
        return (self.expected or ZERO) - self.estimated

    @property
    def expired(self) -> tuple[BatchStock, ...]:
        return tuple(b for b in self.batches if b.is_expired(self.today))

    @property
    def expiring(self) -> tuple[BatchStock, ...]:
        return tuple(b for b in self.batches if b.is_expiring(self.today, self.window_days))

    @property
    def expired_value(self) -> int:
        return sum(b.value_paise or 0 for b in self.expired)

    @property
    def expiring_value(self) -> int:
        return sum(b.value_paise or 0 for b in self.expiring)


@dataclass
class _Lot:
    batch_ref: str
    expiry_date: date | None
    bought: Decimal = ZERO
    cost: int = 0
    remaining: Decimal = ZERO
    counted_on: date | None = None


class _Replay:
    def __init__(self) -> None:
        self.lots: dict[tuple[str, date | None], _Lot] = {}
        self.started = False  # stock records begin with the first purchase or count, as for expected stock

    def lot(self, batch_ref: str, expiry: date | None) -> _Lot:
        return self.lots.setdefault((batch_ref.casefold(), expiry), _Lot(batch_ref, expiry))

    def total(self) -> Decimal:
        return sum((x.remaining for x in self.lots.values()), ZERO)

    def consume(self, quantity: Decimal, batch_ref: str = "") -> None:
        order = sorted(self.lots.values(), key=lambda x: (x.expiry_date is not None, x.expiry_date or date.min))
        if batch_ref:
            order.sort(key=lambda x: x.batch_ref.casefold() != batch_ref.casefold())  # stable: that batch first
        left = quantity
        for lot in order:
            taken = min(lot.remaining, left)
            lot.remaining -= taken
            left -= taken
            if left <= 0:
                return

    def set_total(self, counted: Decimal) -> None:
        current = self.total()
        if counted < current:
            self.consume(current - counted)
        elif counted > current:
            self.lot("", None).remaining += counted - current

    def set_batch(self, batch_ref: str, counted: Decimal, day: date) -> None:
        found = [x for x in self.lots.values() if x.batch_ref.casefold() == batch_ref.casefold()]
        target = next((x for x in sorted(found, key=lambda x: (x.expiry_date is None, x.expiry_date or date.min)) if x.remaining > 0),
                      found[0] if found else self.lot(batch_ref, None))  # fmt: skip
        for other in found:
            other.remaining = ZERO
        target.remaining = counted
        target.counted_on = day


def batches_for(lots: Sequence[PurchaseLot], movements: Iterable[Movement], batch_counts: Iterable[tuple[str, date, Decimal]], as_of: date,
                *, average_cost: Decimal | None) -> tuple[tuple[BatchStock, ...], Decimal]:  # fmt: skip
    """What is estimated to be left of each batch at the end of `as_of`, earliest expiry first, and the estimated total.
    `movements`: sales, adjustments and counts (purchases come from `lots`); `batch_counts`: (batch, date, counted)."""
    events: list[tuple[date, int, int, object]] = [(x.day, MovementKind.PURCHASE, n, x) for n, x in enumerate(lots) if x.day <= as_of]
    events += [(m.when, m.kind, m.seq, m) for m in movements if m.when <= as_of and m.kind is not MovementKind.PURCHASE]
    events += [(day, 4, n, (ref, day, q)) for n, (ref, day, q) in enumerate(batch_counts) if day <= as_of]  # after the day's other records
    replay = _Replay()
    for _, kind, _, item in sorted(events, key=lambda e: e[:3]):
        if kind == MovementKind.PURCHASE:
            lot = replay.lot(item.batch_ref, item.expiry_date)
            lot.bought += item.quantity
            lot.cost += item.cost_paise
            lot.remaining += item.quantity
            replay.started = True
        elif kind == 4:
            replay.started = True
            replay.set_batch(item[0], item[2], item[1])
        elif kind == MovementKind.COUNT:
            replay.started = True
            replay.set_total(item.quantity)
        elif not replay.started:
            continue  # before stock records began: it does not affect expected stock either
        elif kind == MovementKind.SALE:
            replay.consume(item.quantity)
        elif item.quantity < 0:  # an adjustment taking stock away
            replay.consume(-item.quantity, item.batch_ref)
        else:
            replay.lot("", None).remaining += item.quantity
    rows = []
    for x in sorted(replay.lots.values(), key=lambda x: (x.expiry_date is None, x.expiry_date or date.max, x.batch_ref.casefold())):
        if x.remaining <= 0:
            continue
        cost = Decimal(x.cost) / x.bought if x.bought > 0 else average_cost
        rows.append(BatchStock(x.batch_ref, x.expiry_date, x.bought, x.remaining, cost, value_paise(x.remaining, cost), x.counted_on))
    return tuple(rows), replay.total()


def product_batches(product, lots: Sequence[PurchaseLot], movements: Sequence[Movement], batch_counts: Iterable[tuple[str, date, Decimal]],
                    as_of: date, average_cost: Decimal | None) -> ProductBatches:  # fmt: skip
    """`product`: a shared Product. `movements` includes purchases (for expected stock), which `batches_for` skips."""
    batches, estimated = batches_for(lots, movements, batch_counts, as_of, average_cost=average_cost)
    window = product.expiry_window_days
    return ProductBatches(product.id, product.name, product.unit.label, window or DEFAULT_WINDOW_DAYS, window is None, batches,
                          expected_stock(movements, as_of), estimated, as_of)  # fmt: skip


__all__ = ["DEFAULT_WINDOW_DAYS", "ESTIMATE_LABEL", "NO_BATCH", "BatchStock", "ProductBatches", "PurchaseLot", "batches_for", "product_batches"]
