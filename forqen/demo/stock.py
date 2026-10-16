"""Deterministic demo inventory: purchases, stock counts and adjustments, consistent with the demo Finance and Sales
records. Every figure comes from the generator; nothing is typed in by hand.

* Traders: every catalogue product is a tracked stock-and-sold item. Purchases are simulated from the Sales orders
  (each supplier delivers on its own days, weekly or fortnightly, and buys enough for the expected sales until its next
  delivery plus a safety margin; September's deliveries add an extra reserve ahead of the Diwali season, so stock
  builds up then and is drawn down in October), and each purchase becomes the matching
  Finance "Stock purchases" transaction.
  Unit costs give a gross margin of about 15–22% depending on the product type. Opening counts, quarterly counts
  with small realistic shrinkage, three dead-stock items, reorder levels on most products (a few have none).
* Kitchen: ingredients are stock items only (menu items stay sold items that do not track stock; no recipes). Each
  Finance "Ingredients", "Gas" and "Packaging" payment becomes a purchase whose lines add up to exactly that amount
  (a bill paid twice is one purchase). Weekly counts on Sundays show what was used; perishables have occasional
  wastage adjustments.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.finance.models import TransactionType
from forqen.modules.inventory.models import AdjustmentReason, PurchaseDraft, PurchaseLineDraft, line_total
from forqen.modules.sales.models import OrderStatus

if TYPE_CHECKING:
    from .profiles import _Builder

ZERO = Decimal(0)


@dataclass(frozen=True)
class DemoPurchase:
    draft: PurchaseDraft


@dataclass(frozen=True)
class DemoCount:
    product_name: str
    count_date: date
    counted: Decimal


@dataclass(frozen=True)
class DemoAdjustment:
    product_name: str
    adjustment_date: date
    change: Decimal
    reason: AdjustmentReason
    note: str = ""


@dataclass(frozen=True)
class StockSettings:
    kind: ProductKind
    tracks_stock: bool
    reorder_level: Decimal | None


def _round_up(quantity: Decimal, step: Decimal) -> Decimal:
    return (quantity / step).to_integral_value(rounding="ROUND_CEILING") * step


def _round_down(quantity: Decimal, step: Decimal) -> Decimal:
    return (quantity / step).to_integral_value(rounding="ROUND_FLOOR") * step


def _clean(quantity: Decimal) -> Decimal:
    """Whole numbers without trailing zeros or exponent (60, not 60.0 or 6E+1)."""
    return quantity.quantize(Decimal(1)) if quantity == quantity.to_integral_value() else quantity.normalize()


# ---------------------------------------------------------------------------------------------------- Traders

# Gross margin on the list price by product type: cables and wires are competitive, fans and LED lighting earn more.
TRADER_MARGIN = {"Cables & wires": 0.17, "Pipes & fittings": 0.19, "MCBs & protection": 0.20, "Switches & sockets": 0.21,
                 "Lighting": 0.21, "Fans": 0.21}  # fmt: skip
B2B_DISCOUNT = 0.935  # average B2B discount on the list price (see the order baskets): costs are set against it
TRADER_SUPPLIES = {
    "Vidyut Cables Pvt. Ltd.": ("Cables & wires",),
    "Jyoti Switchgear Industries": ("Switches & sockets", "MCBs & protection"),
    "Prakash Pipes & Fittings": ("Pipes & fittings",),
    "Rajhans Lighting Co.": ("Lighting", "Fans"),
}
# The busiest supplier (switches and MCBs, the largest volume) delivers weekly, the others every fortnight, so bills
# are of similar size.
TRADER_DELIVERY_DAYS = {
    "Vidyut Cables Pvt. Ltd.": (3, 17),
    "Jyoti Switchgear Industries": (6, 13, 20, 27),
    "Prakash Pipes & Fittings": (9, 23),
    "Rajhans Lighting Co.": (12, 26),
}
# Stocked but no longer selling (dead stock): name, unit, sku, category, list price, opening count, bought once?
TRADER_DEAD_STOCK = (
    ("Tube light fitting 40W (old model)", Unit.PIECE, "TL-40-OLD", "Lighting", 260, 34, True),
    ("Ceiling fan 1050 mm (discontinued)", Unit.PIECE, "CF-1050-D", "Fans", 1_450, 12, True),
    ("Copper wire 1 sq mm (90 m roll)", Unit.ROLL, "CW-10-90", "Cables & wires", 1_250, 9, False),  # no purchase: cost unknown
)  # fmt: skip
# A few adjustments over the year: (month of the window, day, product, change, reason, note).
TRADER_ADJUSTMENTS = (
    (1, 8, "LED panel 18W", Decimal(-4), AdjustmentReason.DAMAGED, "Cracked in transit from Rajhans Lighting"),
    (4, 15, "MCB 32A single pole", Decimal(-10), AdjustmentReason.RETURNED_TO_SUPPLIER,
     "Faulty batch returned to Jyoti Switchgear; credit note against the next bill"),
    (9, 3, "Conduit bend 20 mm", Decimal(2), AdjustmentReason.CORRECTION, "Two boxes found behind the rack after the last count"),
    (10, 20, "Copper wire 1.5 sq mm (90 m roll)", Decimal(-1), AdjustmentReason.LOST_OR_STOLEN, "Roll missing after a site delivery"),
)  # fmt: skip
TRADER_NO_REORDER_LEVEL = ("Armoured cable 4 core 10 sq mm", "Binding wire (GI)", "Conduit bend 20 mm")
SAFETY_DAYS = 8  # days of average sales kept in reserve
# Reorder level: the larger of 6 days at the year's average pace and 9 days at the last 30 days' pace (in October
# that is the festive pace, so fast movers drawn down by Diwali sales fall below it).
REORDER_DAYS_AVERAGE, REORDER_DAYS_RECENT = 6, 9
PRE_DIWALI_RESERVE_DAYS = 10  # September deliveries add this many days of average sales ahead of the festive season
DUPLICATED_BILL = "Stock purchase – Jyoti Switchgear invoice 7781"  # the Finance anomaly: one bill paid twice


def trader_unit_cost(product: ProductDraft) -> int:
    """Unit cost in paise (whole rupees) that leaves the category's gross margin on the average selling price."""
    cost = product.default_price_paise / 100 * B2B_DISCOUNT * (1 - TRADER_MARGIN[product.category])
    return max(1, round(cost)) * 100


def trader_inventory(b: _Builder, steps: dict[str, float], season: dict[int, float], add_finance) -> None:
    """Purchases, counts and stock settings for Traders, simulated day by day from the generated orders.
    `add_finance(when, description, supplier, paise)` records the matching Finance stock purchase."""
    r = random.Random(b.rng_seed + 13)  # inventory's own stream: never shifts the other figures
    by_name = {p.name: p for p in b.catalog}
    step = {name: Decimal(str(s)) for name, s in steps.items()}
    sold: dict[str, dict[date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for order in b.orders:
        if order.draft.status is OrderStatus.COMPLETED:
            for line in order.draft.lines:
                sold[line.product_name][order.draft.order_date] += line.quantity
    days_in_window = (b.as_of - b.start).days + 1
    mean_season = sum(season.values()) / len(season)
    average = {n: sum(sold[n].values(), ZERO) / days_in_window for n in by_name}

    def demand(name: str, first: date, days: int) -> Decimal:
        """Sales over `days` from `first`: the generated orders, then a seasonal estimate beyond as_of."""
        total = ZERO
        for k in range(days):
            day = first + timedelta(days=k)
            total += sold[name].get(day, ZERO) if day <= b.as_of else average[name] * Decimal(str(season[day.month] / mean_season))
        return total

    schedule: dict[str, list[date]] = defaultdict(list)  # delivery days in each month, per supplier
    month = b.months[0]
    for _ in range(len(b.months) + 3):  # a few months past as_of, so the last deliveries know when the next comes
        for supplier, days in TRADER_DELIVERY_DAYS.items():
            schedule[supplier] += [month.replace(day=d) for d in days]
        month = (month + timedelta(days=32)).replace(day=1)
    deliveries = {day: supplier for supplier, days in schedule.items() for day in days if b.start < day <= b.as_of}

    stock: dict[str, Decimal] = {}
    for name, product in by_name.items():  # opening count: what the deliveries keep on hand (sales until the next one, plus reserve)
        supplier = next(s for s, categories in TRADER_SUPPLIES.items() if product.category in categories)
        first = min(d for d in schedule[supplier] if d > b.start)
        opening = demand(name, b.start + timedelta(days=1), (first - b.start).days) + average[name] * SAFETY_DAYS
        stock[name] = max(step[name], _round_up(opening, step[name]))
        b.counts.append(DemoCount(name, b.start, _clean(stock[name])))
    for name, unit, sku, category, price, opening, bought in TRADER_DEAD_STOCK:
        b.catalog.append(ProductDraft(name, unit, sku, category, price * 100))
        by_name[name], step[name], stock[name] = b.catalog[-1], Decimal(1), Decimal(opening)
        b.counts.append(DemoCount(name, b.start, Decimal(opening)))
        b.stock[name] = StockSettings(ProductKind.BOTH, True, Decimal(2))
    dead_to_buy = [d for d in TRADER_DEAD_STOCK if d[6]]
    adjustments = {b.on(b.months[i], d): (name, change, reason, note)
                   for i, d, name, change, reason, note in TRADER_ADJUSTMENTS if i < len(b.months)}  # fmt: skip
    quarter_ends = {b.on(m, 31) for i, m in enumerate(b.months) if i % 3 == 2 and i < len(b.months) - 1} - {None}
    day, number = b.start + timedelta(days=1), 2200
    while day <= b.as_of:
        supplier = deliveries.get(day)
        if supplier is not None:
            lines = []
            for name, product in by_name.items():
                if product.category not in TRADER_SUPPLIES[supplier] or name in {d[0] for d in TRADER_DEAD_STOCK}:
                    continue
                until_next = (min(d for d in schedule[supplier] if d > day) - day).days  # buy until the next delivery
                reserve = SAFETY_DAYS + (PRE_DIWALI_RESERVE_DAYS if day.month == 9 else 0)  # September: festive reserve
                need = demand(name, day, until_next) + average[name] * reserve - stock[name]
                if need <= 0:
                    continue
                quantity = _clean(_round_up(need, step[name]))
                rupees = trader_unit_cost(product) / 100 * r.uniform(0.98, 1.03)
                # Half-kilo lots are priced in even rupees so every bill is in whole rupees, like the supplier's.
                cost = (round(rupees / 2) * 2 if step[name] != step[name].to_integral_value() else round(rupees)) * 100
                lines.append(PurchaseLineDraft(name, quantity, cost, line_total(quantity, cost), product.unit))
                stock[name] += quantity
            for dead in [d for d in dead_to_buy if d[3] in TRADER_SUPPLIES[supplier]]:  # one early lot, then no sales
                name, unit, _sku, category, price, _opening, _bought = dead
                quantity, cost = Decimal(6), round(price * B2B_DISCOUNT * (1 - TRADER_MARGIN[category])) * 100
                lines.append(PurchaseLineDraft(name, quantity, cost, line_total(quantity, cost), unit))
                stock[name] += quantity
                dead_to_buy.remove(dead)
            if lines:
                number += 1
                total = sum(line.line_total_paise for line in lines)
                reference = f"PB-{number}"
                draft = PurchaseDraft(day, total, tuple(lines), supplier, reference).validated()
                b.purchases.append(DemoPurchase(draft))
                duplicated = supplier.startswith("Jyoti") and b.months.index(day.replace(day=1)) == 7 and day.day < 8
                description = DUPLICATED_BILL if duplicated else f"Stock purchase – {supplier.split()[0]} bill {reference}"
                for _ in range(2 if duplicated else 1):
                    add_finance(day, description, supplier, total)
        for name in by_name:
            stock[name] -= sold[name].get(day, ZERO)
        if day in adjustments:
            name, change, reason, note = adjustments[day]
            if stock[name] + change >= 0:  # never take away more than is on the shelf
                b.adjustments.append(DemoAdjustment(name, day, change, reason, note))
                stock[name] += change
        if day in quarter_ends:  # quarterly count: most match, some show small realistic shrinkage
            for name in by_name:
                counted = stock[name]
                roll = r.random()
                if counted > 0 and roll < 0.3:
                    loss = max(step[name], _round_down(counted * Decimal(str(r.uniform(0.005, 0.02))), step[name]))
                    counted = max(ZERO, counted - loss)
                elif counted > 0 and roll > 0.96:
                    counted += step[name]  # a carton found that had been missed earlier
                stock[name] = counted
                b.counts.append(DemoCount(name, day, _clean(counted)))
        day += timedelta(days=1)

    for name in by_name:
        if name in b.stock:
            continue
        recent = demand(name, b.as_of - timedelta(days=29), 30) / 30
        pace = max(average[name] * REORDER_DAYS_AVERAGE, recent * REORDER_DAYS_RECENT)
        level = None if name in TRADER_NO_REORDER_LEVEL else _clean(max(step[name], _round_up(pace, step[name])))
        b.stock[name] = StockSettings(ProductKind.BOTH, True, level)


# ---------------------------------------------------------------------------------------------------- Kitchen

# Ingredient: (unit, typical cost per unit in rupees, reorder level or None, perishable?)
KITCHEN_INGREDIENTS = {
    "Basmati rice": (Unit.KG, 96, Decimal(25), False),
    "Wheat flour (atta)": (Unit.KG, 42, Decimal(20), False),
    "Sunflower oil": (Unit.LITRE, 145, Decimal(15), False),
    "Toor dal": (Unit.KG, 150, Decimal(8), False),
    "Spices and masalas": (Unit.KG, 420, None, False),
    "Paneer": (Unit.KG, 380, Decimal(4), True),
    "Onions": (Unit.KG, 38, Decimal(15), True),
    "Tomatoes": (Unit.KG, 42, Decimal(10), True),
    "Mixed vegetables": (Unit.KG, 55, None, True),
    "Chicken": (Unit.KG, 230, Decimal(6), True),
    "Mutton": (Unit.KG, 720, None, True),
    "LPG cylinder 19 kg (commercial)": (Unit.PIECE, 1_900, Decimal(3), False),
    "Takeaway packaging (pack of 50)": (Unit.PACK, 350, Decimal(10), False),
}
KITCHEN_VENDORS = {
    "Krishna Vegetable Suppliers": (("Onions", 0.22), ("Tomatoes", 0.2), ("Mixed vegetables", 0.3), ("Paneer", 0.28)),
    "Malleshwaram Provisions": (("Basmati rice", 0.3), ("Wheat flour (atta)", 0.14), ("Sunflower oil", 0.24), ("Toor dal", 0.17),
                                ("Spices and masalas", 0.15)),
    "Coastal Fresh Fish & Meat": (("Chicken", 0.7), ("Mutton", 0.3)),
    "Sri Lakshmi Gas Agency": (("LPG cylinder 19 kg (commercial)", 1.0),),
    "EcoPack Bengaluru": (("Takeaway packaging (pack of 50)", 1.0),),
}  # fmt: skip
KITCHEN_CATEGORIES = ("Ingredients", "Gas", "Packaging")


def _exact_last_line(name: str, unit: Unit, remaining: int, typical_paise: int) -> PurchaseLineDraft:
    """A line worth exactly `remaining` paise: a quantity near remaining ÷ typical cost (to 0.1 for weighed goods,
    whole units otherwise) whose unit cost in paise divides the amount exactly."""
    whole = unit in (Unit.PIECE, Unit.PACK)
    scale = 1 if whole else 10
    target = max(1, round(remaining / typical_paise * scale))
    for spread in range(0, target * 4 // 10 + 2):
        for m in (target - spread, target + spread):
            if m > 0 and (remaining * scale) % m == 0:
                quantity = Decimal(m) / scale
                cost = remaining * scale // m
                return PurchaseLineDraft(name, _clean(quantity), cost, line_total(quantity, cost), unit)
    quantity = Decimal(1)
    return PurchaseLineDraft(name, quantity, remaining, remaining, unit)  # never reached for amounts in whole rupees


def kitchen_purchase(when: date, vendor: str, amount: int, reference: str, r: random.Random) -> PurchaseDraft:
    """Lines for one Finance payment, adding up to exactly `amount` paise."""
    items = KITCHEN_VENDORS[vendor]
    lines, remaining = [], amount
    for name, share in items[:-1]:
        unit, typical, *_ = KITCHEN_INGREDIENTS[name]
        cost = round(typical * r.uniform(0.94, 1.08)) * 100
        quantity = Decimal(max(1, round(amount * share * r.uniform(0.85, 1.15) / cost)))
        if line_total(quantity, cost) >= remaining:
            break
        lines.append(PurchaseLineDraft(name, quantity, cost, line_total(quantity, cost), unit))
        remaining -= lines[-1].line_total_paise
    name = items[len(lines)][0] if len(lines) < len(items) else items[-1][0]
    unit, typical, *_ = KITCHEN_INGREDIENTS[name]
    lines.append(_exact_last_line(name, unit, remaining, typical * 100))
    return PurchaseDraft(when, amount, tuple(lines), vendor, reference).validated()


def kitchen_inventory(b: _Builder) -> None:
    r = random.Random(b.rng_seed + 13)
    for name, (unit, _typical, level, _perishable) in KITCHEN_INGREDIENTS.items():
        b.catalog.append(ProductDraft(name, unit, "", "Ingredients"))
        b.stock[name] = StockSettings(ProductKind.STOCK, True, level)
    seen: set[tuple[date, str, int]] = set()
    number = 500
    bought: dict[str, dict[date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for t in sorted(b.txns, key=lambda t: (t.date, t.description, t.amount_paise)):
        if t.txn_type is not TransactionType.EXPENSE or t.category not in KITCHEN_CATEGORIES:
            continue
        key = (t.date, t.description, t.amount_paise)
        if key in seen:  # the same bill paid twice is still one delivery
            continue
        seen.add(key)
        number += 1
        draft = kitchen_purchase(t.date, t.counterparty, t.amount_paise, f"SK-PB-{number}", r)
        b.purchases.append(DemoPurchase(draft))
        for line in draft.lines:
            bought[line.product_name][t.date] += line.quantity

    days = (b.as_of - b.start).days + 1
    weekly = {name: sum(bought[name].values(), ZERO) * 7 / days for name in KITCHEN_INGREDIENTS}
    stock = {}
    for name, (unit, *_rest) in KITCHEN_INGREDIENTS.items():  # opening count: about a week's use
        step = Decimal(1) if unit in (Unit.PIECE, Unit.PACK) else Decimal("0.1")
        stock[name] = _clean(_round_up(weekly[name], step)) if weekly[name] > 0 else ZERO
        b.counts.append(DemoCount(name, b.start, stock[name]))
    week_bought: dict[str, Decimal] = defaultdict(Decimal)
    day = b.start + timedelta(days=1)
    while day <= b.as_of:
        for name in KITCHEN_INGREDIENTS:
            q = bought[name].get(day, ZERO)
            stock[name] += q
            week_bought[name] += q
        if day.weekday() == 5:  # Saturday: perishables past their best are written off now and then
            for name, (unit, _typical, _level, perishable) in KITCHEN_INGREDIENTS.items():
                if perishable and week_bought[name] > 0 and r.random() < 0.35:
                    waste = max(Decimal("0.5"), _round_down(week_bought[name] * Decimal(str(r.uniform(0.02, 0.06))), Decimal("0.1")))
                    waste = min(waste, stock[name])
                    if waste > 0:
                        reason = AdjustmentReason.EXPIRED if r.random() < 0.7 else AdjustmentReason.DAMAGED
                        note = {"Paneer": "Paneer turned sour", "Chicken": "Not stored cold enough"}.get(name, "Spoiled in storage")
                        b.adjustments.append(DemoAdjustment(name, day, _clean(-waste), reason, note))
                        stock[name] -= waste
        if day.weekday() == 6:  # Sunday: weekly count. What went into the week's cooking is the difference.
            for name, (unit, *_rest) in KITCHEN_INGREDIENTS.items():
                step = Decimal(1) if unit in (Unit.PIECE, Unit.PACK) else Decimal("0.1")
                target = weekly[name] * Decimal(str(r.uniform(0.6, 1.0)))  # about a week's stock is kept
                used = max(ZERO, stock[name] - target)
                counted = max(ZERO, _round_down(stock[name] - used, step))
                stock[name] = _clean(counted)
                b.counts.append(DemoCount(name, day, stock[name]))
            week_bought.clear()
        day += timedelta(days=1)


__all__ = ["DemoAdjustment", "DemoCount", "DemoPurchase", "StockSettings", "kitchen_inventory", "trader_inventory", "trader_unit_cost"]
