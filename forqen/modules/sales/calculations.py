"""Pure Sales calculations. "Sales booked" = the totals of completed orders placed in the period (cancelled orders are
excluded). This counts orders placed; Finance counts money received, so the two can differ.
"""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from forqen.models.money import change_percent, divide_paise, percent
from forqen.models.parties import Customer, Product, Unit

from .models import Channel, Order


@dataclass(frozen=True)
class SalesTotals:
    booked_paise: int
    orders: int
    cancelled_orders: int
    totals_only_orders: int  # orders imported as totals with no line items

    @property
    def average_order_paise(self) -> int | None:
        return divide_paise(self.booked_paise, self.orders) if self.orders else None


@dataclass(frozen=True)
class MonthlySales:
    month: date
    booked_paise: int
    orders: int

    @property
    def label(self) -> str:
        return f"{self.month:%b %Y}"


@dataclass(frozen=True)
class ChannelSales:
    channel: Channel
    booked_paise: int
    orders: int
    share_pct: Decimal  # exact


@dataclass(frozen=True)
class CustomerSales:
    customer_id: int | None
    name: str
    booked_paise: int
    orders: int
    last_order: date | None


@dataclass(frozen=True)
class ProductSales:
    product_id: int
    name: str
    unit: Unit
    quantity: Decimal
    booked_paise: int
    orders: int


def booked(orders: Iterable[Order]) -> list[Order]:
    return [o for o in orders if o.is_booked]


def in_period(orders: Iterable[Order], start: date | None, end: date | None) -> list[Order]:
    return [o for o in orders if (start is None or o.order_date >= start) and (end is None or o.order_date <= end)]


def totals(orders: Sequence[Order]) -> SalesTotals:
    done = booked(orders)
    return SalesTotals(sum(o.total_paise for o in done), len(done), len(orders) - len(done), sum(not o.has_lines for o in done))


def monthly(orders: Sequence[Order]) -> list[MonthlySales]:
    months: dict[date, list[int]] = {}
    for o in booked(orders):
        bucket = months.setdefault(o.order_date.replace(day=1), [0, 0])
        bucket[0] += o.total_paise
        bucket[1] += 1
    return [MonthlySales(m, v[0], v[1]) for m, v in sorted(months.items())]


def by_channel(orders: Sequence[Order]) -> list[ChannelSales]:
    done = booked(orders)
    total = sum(o.total_paise for o in done)
    groups: dict[Channel, list[int]] = {}
    for o in done:
        bucket = groups.setdefault(o.channel, [0, 0])
        bucket[0] += o.total_paise
        bucket[1] += 1
    rows = [ChannelSales(c, v[0], v[1], percent(v[0], total) if total else Decimal(0)) for c, v in groups.items()]
    return sorted(rows, key=lambda r: (-r.booked_paise, r.channel.value))


def customer_sales(orders: Sequence[Order], customers: Sequence[Customer] = ()) -> list[CustomerSales]:
    """Every known customer (including those with no orders yet), plus walk-in orders as one row, largest first."""
    stats: dict[int | None, list] = {c.id: [c.name, 0, 0, None] for c in customers}
    for o in booked(orders):
        row = stats.setdefault(o.customer_id, [o.customer_name or tr("sales.orders.walk_in_no_customer"), 0, 0, None])
        row[1] += o.total_paise
        row[2] += 1
        row[3] = o.order_date if row[3] is None or o.order_date > row[3] else row[3]
    out = [CustomerSales(cid, v[0], v[1], v[2], v[3]) for cid, v in stats.items()]
    return sorted(out, key=lambda r: (-r.booked_paise, r.name.lower()))


def product_sales(orders: Sequence[Order], products: Sequence[Product] = ()) -> list[ProductSales]:
    """Quantities and Sales booked from order lines (totals-only orders have no lines, so they are not included)."""
    stats: dict[int, list] = {p.id: [p.name, p.unit, Decimal(0), 0, 0] for p in products}
    for o in booked(orders):
        for line in o.lines:
            row = stats.setdefault(line.product_id, [line.product_name, line.unit, Decimal(0), 0, 0])
            row[2] += line.quantity
            row[3] += line.line_total_paise
            row[4] += 1
    out = [ProductSales(pid, v[0], v[1], v[2], v[3], v[4]) for pid, v in stats.items()]
    return sorted(out, key=lambda r: (-r.booked_paise, r.name.lower()))


def previous_period(start: date, end: date) -> tuple[date, date]:
    """The period of the same length immediately before [start, end]."""
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def change_pct(current: int, previous: int) -> Decimal | None:
    """Percentage change, exact, only when there is a non-zero previous figure to compare with."""
    return change_percent(current, previous)


__all__ = [
    "ChannelSales", "CustomerSales", "MonthlySales", "ProductSales", "SalesTotals", "booked", "by_channel", "change_pct",
    "customer_sales", "in_period", "monthly", "previous_period", "product_sales", "totals",
]  # fmt: skip


def lapsed_customers(orders, as_of: date, *, min_orders: int = 3, earlier_from_days: int = 365,
                     quiet_days: int = 60) -> tuple[list[tuple[int, list]], int]:  # fmt: skip
    """Lapsed customers: at least `min_orders` booked orders between `earlier_from_days` and `quiet_days` + 1 days before
    `as_of`, and none in the last `quiet_days` days. Returns ([(customer id, their earlier orders)], how many regular
    customers there were in the earlier window), largest earlier sales first. `orders`: booked, named, up to as_of."""
    earlier_from, earlier_to = as_of - timedelta(days=earlier_from_days), as_of - timedelta(days=quiet_days + 1)
    quiet_from = as_of - timedelta(days=quiet_days)
    earlier: dict[int, list] = {}
    recent: set[int] = set()
    for o in orders:
        if earlier_from <= o.order_date <= earlier_to:
            earlier.setdefault(o.customer_id, []).append(o)
        elif quiet_from <= o.order_date <= as_of:
            recent.add(o.customer_id)
    lapsed = sorted(((cid, os_) for cid, os_ in earlier.items() if len(os_) >= min_orders and cid not in recent),
                    key=lambda item: -sum(o.total_paise for o in item[1]))  # fmt: skip
    return lapsed, sum(1 for os_ in earlier.values() if len(os_) >= min_orders)
