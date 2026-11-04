"""What suppliers charged over time: each product's cost history by supplier, price rises and supplier comparison.
Pure functions over purchase lines. Costs are compared only for the same product and the same unit: a line in another
unit is listed separately, never converted or mixed.

A price rise: a purchase in the last 90 days whose unit cost is at least the threshold above what the product compares
with: the previous purchase from the same supplier ("last purchase"), or that supplier's weighted average over the 90 days
before it ("90 day average"). Every cost from that supplier since then must still be that far above the old cost. When
several qualify, the earliest is shown: the rise since it began. Each product can choose its comparison and threshold.

"Cheaper" is said only between two prices in the same unit, each at most 180 days old, and always with the dates.

Margin effect: gross margin at the old and the new cost with the selling price unchanged. That is an assumption, and
the wording says so.
"""

from __future__ import annotations

from forqen.i18n import lt, tr


from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from forqen.models.money import change_percent, percent
from forqen.models.parties import Unit, name_key

from .models import Purchase

DEFAULT_RISE_PERCENT = 5
AVERAGE_DAYS = 90
RECENT_RISE_DAYS = 90
COMPARISON_DAYS = 180
MARGIN_ASSUMPTION = lt("inventory.prices.this_assumes_your_selling_price_stays")
COMPARE_LAST, COMPARE_AVERAGE = "last", "average"
COMPARE_LABELS = {COMPARE_LAST: lt("inventory.prices.last_purchase"), COMPARE_AVERAGE: lt("inventory.prices.90_day_average")}


def default_compare(tracks_expiry: bool) -> str:
    """Perishable prices move with every delivery, so products that track expiry compare with their 90 day average."""
    return COMPARE_AVERAGE if tracks_expiry else COMPARE_LAST


@dataclass(frozen=True)
class RiseRule:
    compare: str = COMPARE_LAST
    threshold_percent: int | None = None  # None: the threshold passed to price_rises


@dataclass(frozen=True)
class CostPoint:
    product_id: int
    product_name: str
    day: date
    supplier: str  # "" when the purchase names none
    unit: Unit
    unit_cost_paise: int
    quantity: Decimal
    line_total_paise: int
    reference: str = ""


def cost_history(purchases: Iterable[Purchase], product_id: int | None = None) -> list[CostPoint]:
    """Every purchase line as a dated cost, oldest first."""
    points = [CostPoint(line.product_id, line.product_name, p.purchase_date, p.supplier_name, line.unit, line.unit_cost_paise, line.quantity,
                        line.line_total_paise, p.reference)
              for p in sorted(purchases, key=lambda p: (p.purchase_date, p.id)) for line in p.lines
              if product_id is None or line.product_id == product_id]  # fmt: skip
    return points


def _series(points: Iterable[CostPoint]) -> dict[tuple[int, str, Unit], list[CostPoint]]:
    """One product, one supplier, one unit: the only costs that can be compared. Free lines and purchases with no
    supplier are left out."""
    out: dict[tuple[int, str, Unit], list[CostPoint]] = defaultdict(list)
    for p in points:
        if p.supplier.strip() and p.unit_cost_paise > 0:
            out[(p.product_id, name_key(p.supplier), p.unit)].append(p)
    return out


def weighted_average(points: Sequence[CostPoint]) -> Decimal | None:
    quantity = sum((p.quantity for p in points), Decimal(0))
    return None if quantity <= 0 else Decimal(sum(p.line_total_paise for p in points)) / quantity


@dataclass(frozen=True)
class PriceRise:
    product_id: int
    product_name: str
    supplier: str
    unit: Unit
    risen_on: date  # the purchase at which the price rose
    old_cost_paise: Decimal  # the previous purchase's cost, or the 90-day average when only that shows the rise
    old_basis: str  # "previous purchase" or "90-day average"
    new_cost_paise: int  # the latest cost from this supplier
    new_date: date
    rise_percent: Decimal  # latest against the old cost
    previous_cost_paise: int | None  # the latest purchase's own comparisons, shown beside the rise
    previous_date: date | None
    vs_previous_percent: Decimal | None
    average_paise: Decimal | None
    vs_average_percent: Decimal | None


def _comparisons(series: Sequence[CostPoint], point: CostPoint) -> tuple[CostPoint | None, Decimal | None]:
    """The purchase before `point` from this supplier (an earlier day) and the weighted average of the 90 days before it."""
    earlier = [p for p in series if p.day < point.day]
    window = [p for p in earlier if p.day >= point.day - timedelta(days=AVERAGE_DAYS)]
    return (earlier[-1] if earlier else None), weighted_average(window)


def price_rises(points: Iterable[CostPoint], today: date, threshold_percent: int = DEFAULT_RISE_PERCENT,
                rules: Mapping[int, RiseRule] | None = None) -> list[PriceRise]:  # fmt: skip
    """Recent rises still in force, one per product, supplier and unit, largest first. `rules`: per product id; a product
    without one compares with the last purchase at `threshold_percent`."""
    rises = []
    for series in _series(points).values():
        latest = series[-1]
        rule = (rules or {}).get(latest.product_id, RiseRule())
        threshold = Decimal(threshold_percent if rule.threshold_percent is None else rule.threshold_percent)
        found = None
        lowest_since = latest.unit_cost_paise
        for point in reversed(series):
            if point.day < today - timedelta(days=RECENT_RISE_DAYS):
                break
            lowest_since = min(lowest_since, point.unit_cost_paise)
            previous, average = _comparisons(series, point)
            old, basis = None, ""
            if rule.compare == COMPARE_LAST and previous is not None and change_percent(point.unit_cost_paise, previous.unit_cost_paise) >= threshold:
                old, basis = Decimal(previous.unit_cost_paise), tr("inventory.prices.previous_purchase")
            elif rule.compare == COMPARE_AVERAGE and average is not None and change_percent(point.unit_cost_paise, average) >= threshold:
                old, basis = average, tr("inventory.prices.90_day_average_2")
            if old is None:
                continue
            if change_percent(lowest_since, old) >= threshold:  # otherwise the price has come back down since
                found = (point.day, old, basis, change_percent(latest.unit_cost_paise, old))
        if found is None:
            continue
        risen_on, old, basis, rise = found
        last_previous, last_average = _comparisons(series, latest)
        rises.append(PriceRise(latest.product_id, latest.product_name, latest.supplier, latest.unit, risen_on, old, basis,
                               latest.unit_cost_paise, latest.day, rise,
                               last_previous.unit_cost_paise if last_previous else None, last_previous.day if last_previous else None,
                               change_percent(latest.unit_cost_paise, last_previous.unit_cost_paise) if last_previous else None,
                               last_average, change_percent(latest.unit_cost_paise, last_average) if last_average else None))  # fmt: skip
    return sorted(rises, key=lambda r: (-r.rise_percent, r.product_name.lower(), r.supplier.lower()))


@dataclass(frozen=True)
class SupplierPrice:
    supplier: str
    unit: Unit
    unit_cost_paise: int
    day: date
    days_old: int


@dataclass(frozen=True)
class SupplierComparison:
    product_id: int
    product_name: str
    prices: tuple[SupplierPrice, ...]  # each supplier's latest price per unit, cheapest first within a unit
    cheapest: dict[Unit, SupplierPrice]  # only for a unit with two or more suppliers and one clearly lowest price


def supplier_comparison(points: Iterable[CostPoint], today: date) -> list[SupplierComparison]:
    """Products bought from more than one supplier in the last 180 days, with each supplier's latest price and date."""
    since = today - timedelta(days=COMPARISON_DAYS)
    per_product: dict[int, list[CostPoint]] = defaultdict(list)
    for series in _series(points).values():
        if series[-1].day >= since:
            per_product[series[-1].product_id].append(series[-1])
    out = []
    for product_id, latest in per_product.items():
        if len({name_key(p.supplier) for p in latest}) < 2:
            continue
        prices = [SupplierPrice(p.supplier, p.unit, p.unit_cost_paise, p.day, (today - p.day).days) for p in latest]
        prices.sort(key=lambda x: (x.unit.value, x.unit_cost_paise, x.supplier.lower()))
        cheapest: dict[Unit, SupplierPrice] = {}
        for unit in {x.unit for x in prices}:
            same = [x for x in prices if x.unit is unit]
            if len(same) >= 2 and same[0].unit_cost_paise < same[1].unit_cost_paise:
                cheapest[unit] = same[0]
        out.append(SupplierComparison(product_id, latest[0].product_name, tuple(prices), cheapest))
    return sorted(out, key=lambda c: c.product_name.lower())


@dataclass(frozen=True)
class MarginEffect:
    selling_price_paise: Decimal
    price_source: str  # "default selling price" or "average selling price, last 90 days"
    old_margin_percent: Decimal
    new_margin_percent: Decimal


def margin_effect(selling_price_paise: Decimal | int | None, price_source: str, old_cost_paise: Decimal | int,
                  new_cost_paise: Decimal | int) -> MarginEffect | None:  # fmt: skip
    """Gross margin at the old and the new cost, the selling price unchanged. None without a selling price."""
    if not selling_price_paise or selling_price_paise <= 0:
        return None
    price = Decimal(selling_price_paise)
    return MarginEffect(price, price_source, percent(price - Decimal(old_cost_paise), price), percent(price - Decimal(new_cost_paise), price))


__all__ = ["AVERAGE_DAYS", "COMPARE_AVERAGE", "COMPARE_LABELS", "COMPARE_LAST", "COMPARISON_DAYS", "DEFAULT_RISE_PERCENT", "MARGIN_ASSUMPTION",
           "RECENT_RISE_DAYS", "CostPoint", "MarginEffect", "PriceRise", "RiseRule", "SupplierComparison", "SupplierPrice", "cost_history",
           "default_compare", "margin_effect", "price_rises", "supplier_comparison", "weighted_average"]  # fmt: skip
