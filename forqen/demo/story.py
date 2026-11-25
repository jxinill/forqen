"""The sample businesses' supplier price and expiry story, added on top of the generated records (samples only).

It adds what the Supplier prices and Expiry pages need without changing a headline figure: revenue, expenses, profit,
receivables, payables, total purchases and total stock value stay exactly as they were. Finance records are not
touched. Two ways keep the figures exact:

* A price rise is a line split in two on the same day, with the same total quantity and cost: most of it from a second
  supplier at a lower price, the rest from the usual supplier at the higher one. So each product's quantity and average
  cost are unchanged on every date, and the usual supplier's prices rise cleanly. Only who supplied what changes.
* New stock items (milk, curd, a sauce) take their cost out of another line of the same bill, so bills are unchanged, and
  the last counts of a few other ingredients come down by exactly their value at cost, so total stock value is unchanged.

Traders: copper wires up about 8% and one supplier raising LED panels, from two calendar months back. Electrical
products do not track expiry. Kitchen: paneer, milk, curd, packaged spices, a sauce and cooking oil track expiry, with
shelf lives and batch references; one batch of the sauce has expired and a few items expire within 30 days. Cooking
oil rises within the last two months.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.admin.payroll import ADVANCE_DESCRIPTION, month_key
from forqen.modules.inventory.calculations import Movement, MovementKind, average_cost, expected_stock, value_paise
from forqen.modules.inventory.models import PurchaseDraft, PurchaseLineDraft, line_total

from forqen.services.salary_payments import is_salary_category
from .stock import DemoCount, DemoPurchase

# The trader's overheads, once it pays five people properly: a city like Vadodara, where rent and repairs cost less.
TRADER_RENT, TRADER_SOFTWARE, TRADER_CA_FEES, TRADER_ROOF_REPAIR = 12_500, 2_499, 25_000, 30_000
ORIGINAL_EMI_INTEREST, TRADER_EMI_INTEREST = 9_800, 4_800  # the rest of the same EMI repays the loan
TRADER_TRANSPORT, TRADER_UPKEEP, TRADER_ELECTRICITY = Decimal("0.5"), Decimal("0.5"), Decimal("0.7")
FAMILY_STAFF = ("Ramesh Kulkarni",)  # does the accounts, not paid through payroll
RISE = Decimal("1.08")
SECOND_SHARE = Decimal(3) / 4  # after a rise, about three quarters is bought from the cheaper second supplier
TRADER_RISES = (("Copper wire 1.5 sq mm (90 m roll)", "Vidyut Cables Pvt. Ltd.", "Deccan Wire Traders"),
                ("Copper wire 2.5 sq mm (90 m roll)", "Vidyut Cables Pvt. Ltd.", "Deccan Wire Traders"),
                ("LED panel 18W", "Rajhans Lighting Co.", "Pune Lighting Traders"))  # fmt: skip
KITCHEN_RISES = (("Sunflower oil", "Malleshwaram Provisions", "Bengaluru Oil Depot"),)
# Existing ingredients that track expiry: (code, shelf life in days).
KITCHEN_SHELF_LIFE = {"Paneer": ("PN", 15), "Sunflower oil": ("SO", 270), "Spices and masalas": ("SM", 365)}
# New stock items: name, unit, code, cost in rupees, donor vendor and line, lots of (days ago, quantity, shelf life in days).
KITCHEN_NEW = (
    ("Milk (tetra pack, 1 litre)", Unit.PIECE, "MK", 72, "Krishna Vegetable Suppliers", "Mixed vegetables", ((70, 10, 90), (2, 6, 90))),
    ("Curd (1 kg tub)", Unit.PIECE, "CD", 95, "Krishna Vegetable Suppliers", "Mixed vegetables", ((2, 5, 15),)),
    ("Tomato sauce (1 kg bottle)", Unit.PIECE, "TS", 210, "Malleshwaram Provisions", "Basmati rice", ((195, 6, 180), (25, 4, 180))),
)  # fmt: skip
TUNING_STOCK = ("Basmati rice", "Toor dal", "Wheat flour (atta)", "Onions", "Tomatoes")  # the last counts that absorb the new items' value


def _months_back(day: date, n: int) -> date:
    index = day.year * 12 + day.month - 1 - n
    return date(index // 12, index % 12 + 1, 1)


def _split(line: PurchaseLineDraft, high: int) -> tuple[PurchaseLineDraft, PurchaseLineDraft] | None:
    """(the usual supplier's lot at about `high`, the second supplier's lot at the rest), with the same total quantity
    and cost, in exact paise. None when the line cannot be split that way."""
    whole = line.quantity.to_integral_value()
    if line.quantity != whole or whole < 2:
        return None
    total = int(whole)
    wanted = int(whole * SECOND_SHARE)
    for second in sorted(range(1, total), key=lambda q: (abs(q - wanted), q)):
        for rupees in (0, 1, -1, 2, -2, 3, -3):
            price = high + rupees * 100
            rest = line.line_total_paise - (total - second) * price
            if rest > 0 and rest % second == 0 and rest // second < price:
                return (replace(line, quantity=Decimal(total - second), unit_cost_paise=price, line_total_paise=(total - second) * price),
                        replace(line, quantity=Decimal(second), unit_cost_paise=rest // second, line_total_paise=rest))  # fmt: skip
    return None


def _price_rises(purchases: list[DemoPurchase], rises, start: date) -> list[DemoPurchase]:
    """From `start`, each purchase of these products is split between the usual supplier at about 8% above its earlier
    average price and a second supplier for the rest."""
    purchases = list(purchases)
    for product, supplier, second in rises:
        before = [line for p in purchases if p.draft.supplier_name == supplier and start - timedelta(days=120) <= p.draft.purchase_date < start
                  for line in p.draft.lines if line.product_name == product]  # fmt: skip
        quantity = sum((line.quantity for line in before), Decimal(0))
        if quantity <= 0:
            continue
        base = Decimal(sum(line.line_total_paise for line in before)) / quantity
        high = int((base * RISE / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 100  # whole rupees, like a bill
        number = 0
        for index, purchase in enumerate(list(purchases)):
            d = purchase.draft
            if d.supplier_name != supplier or d.purchase_date < start:
                continue
            for n, line in enumerate(d.lines):
                if line.product_name != product:
                    continue
                first, other = _split(line, high) or (None, line)  # too small to split: all from the second supplier, so the rise holds
                number += 1
                lines = (*d.lines[:n], *((first,) if first else ()), *d.lines[n + 1:])
                if not lines:
                    purchases[index] = DemoPurchase(replace(d, supplier_name=second).validated())
                    break
                purchases[index] = DemoPurchase(replace(d, total_paise=sum(x.line_total_paise for x in lines), lines=lines).validated())
                purchases.append(DemoPurchase(PurchaseDraft(d.purchase_date, other.line_total_paise, (other,), second,
                                                            f"{''.join(w[0] for w in second.split())}-{d.purchase_date:%y%m%d}-{number}").validated()))  # fmt: skip
                break
    return purchases


def _expiry_lines(purchases: list[DemoPurchase], as_of: date) -> list[DemoPurchase]:
    out = []
    for purchase in purchases:
        d = purchase.draft
        lines = []
        for line in d.lines:
            if line.product_name in KITCHEN_SHELF_LIFE:
                code, shelf = KITCHEN_SHELF_LIFE[line.product_name]
                expiry = d.purchase_date + timedelta(days=shelf)
                if (as_of - d.purchase_date).days < 30:  # this month's lots are never already past it
                    expiry = max(expiry, as_of + timedelta(days=3))
                line = replace(line, batch_ref=f"{code}-{d.purchase_date:%y%m%d}", expiry_date=expiry)
            lines.append(line)
        out.append(DemoPurchase(replace(d, lines=tuple(lines))))
    return out


def _keep_cost(line: PurchaseLineDraft, about: int, quantity: int) -> tuple[Decimal | None, int]:
    """How much of `line` stays, at its own unit cost, and the rest of its value for the new item: about `about` paise, a
    whole number of paise for each of `quantity` units."""
    tenth = Decimal("0.1")
    kept = ((Decimal(line.line_total_paise - about) / line.unit_cost_paise) / tenth).to_integral_value() * tenth
    for _ in range(40):
        if kept <= 0:
            break
        value = line_total(kept, line.unit_cost_paise)
        left = line.line_total_paise - value
        if left > 0 and left % quantity == 0 and value == kept * line.unit_cost_paise:
            return kept.normalize() if kept != kept.to_integral_value() else kept.quantize(Decimal(1)), left
        kept -= tenth
    return None, 0


def _new_stock_items(purchases: list[DemoPurchase], as_of: date) -> tuple[list[DemoPurchase], list[ProductDraft]]:
    """Each lot takes its cost out of the donor line of the nearest earlier bill from that vendor, so the bill is unchanged."""
    purchases = list(purchases)
    products = []
    for name, unit, code, rupees, vendor, donor, lots in KITCHEN_NEW:
        added = False
        for days_ago, quantity, shelf in lots:
            target = as_of - timedelta(days=days_ago)
            cost = rupees * 100
            total = int(quantity) * cost
            bills = sorted((i for i, p in enumerate(purchases) if p.draft.supplier_name == vendor and p.draft.purchase_date <= target),
                           key=lambda i: purchases[i].draft.purchase_date, reverse=True)  # fmt: skip
            for i in bills:
                d = purchases[i].draft
                spot = next((n for n, line in enumerate(d.lines) if line.product_name == donor and line.line_total_paise >= total * 4), None)
                if spot is None:
                    continue
                line = d.lines[spot]
                kept_quantity, new_total = _keep_cost(line, total, int(quantity))
                if kept_quantity is None:
                    continue
                kept = replace(line, quantity=kept_quantity, line_total_paise=line.line_total_paise - new_total)
                cost = new_total // int(quantity)
                # The batch's expiry is what the shelf life gives, but fresh lots bought for this week are never already past it.
                expiry = max(d.purchase_date + timedelta(days=shelf), as_of + timedelta(days=2)) if days_ago < shelf else d.purchase_date + timedelta(days=shelf)
                new = PurchaseLineDraft(name, Decimal(quantity), cost, new_total, unit, batch_ref=f"{code}-{d.purchase_date:%y%m%d}", expiry_date=expiry)
                lines = (*d.lines[:spot], kept, *d.lines[spot + 1:], new)
                purchases[i] = DemoPurchase(replace(d, lines=lines).validated())
                added = True
                break
        if added:
            products.append(ProductDraft(name, unit, "", "Ingredients", kind=ProductKind.STOCK, tracks_stock=True, tracks_expiry=True))
    return purchases, products


def _stock_values(purchases, counts, adjustments) -> dict[str, tuple[Decimal | None, Decimal | None, int]]:
    """Per stock item (nothing here is sold): expected stock, average cost and value, as the Inventory calculations give them."""
    movements: dict[str, list[Movement]] = defaultdict(list)
    for n, p in enumerate(purchases):
        for line in p.draft.lines:
            movements[line.product_name].append(Movement(MovementKind.PURCHASE, p.draft.purchase_date, line.quantity, n, "", line.line_total_paise))
    for n, c in enumerate(counts):
        movements[c.product_name].append(Movement(MovementKind.COUNT, c.count_date, c.counted, n))
    for n, a in enumerate(adjustments):
        movements[a.product_name].append(Movement(MovementKind.ADJUSTMENT, a.adjustment_date, a.change, n))
    out = {}
    for name, rows in movements.items():
        expected, cost = expected_stock(rows), average_cost(rows)
        out[name] = (expected, cost, value_paise(expected, cost) or 0)
    return out


def _absorb_new_value(data, purchases, counts) -> list[DemoCount]:
    """Bring the last counts of a few ingredients down by exactly the value the new stock added, so total stock value is
    the same to the paisa."""
    before = sum(v[2] for v in _stock_values(data.purchases, data.counts, data.adjustments).values())
    values = _stock_values(purchases, counts, data.adjustments)
    excess = sum(v[2] for v in values.values()) - before
    if excess <= 0:
        return counts
    reduced: dict[str, Decimal] = {}
    names = [n for n in TUNING_STOCK if n in values and values[n][0] and values[n][1]]

    def worth(name: str, less: Decimal) -> int:
        expected, cost, value = values[name]
        return value - value_paise(expected - less, cost)

    # Most of it from the first ingredients, up to half of what each holds.
    for name in names[:-2]:
        if excess <= 200:
            break
        expected, cost, value = values[name]
        target = min(excess - 100, value // 2)
        less = (Decimal(target) / cost).quantize(Decimal("0.001"))
        if less > 0:
            reduced[name] = less
            excess -= worth(name, less)
    # The rest, exactly, from the last two in steps of a gram or millilitre.
    a, b = names[-2], names[-1]
    step = Decimal("0.001")
    for i in range(0, 6000):
        less_a = step * i
        if less_a > values[a][0]:
            break
        left = excess - worth(a, less_a)
        if left < 0:
            break
        guess = int(Decimal(left) / values[b][1] / step)
        for j in range(max(0, guess - 2), guess + 3):
            if step * j <= values[b][0] and worth(b, step * j) == left:
                if i:
                    reduced[a] = less_a
                if j:
                    reduced[b] = step * j
                excess = 0
                break
        if excess == 0:
            break
    out = list(counts)
    for name, less in reduced.items():
        index = max((i for i, c in enumerate(out) if c.product_name == name), key=lambda i: out[i].count_date)
        out[index] = replace(out[index], counted=(out[index].counted - less).normalize())
    return out


def _salary_months(transactions) -> list[str]:
    """Months with a regular salary payment (a month with only a bonus so far, such as the current one, is not a pay month)."""
    return sorted({month_key(t.date) for t in transactions if is_salary_category(t.category) and "bonus" not in t.description.lower()})


def _split_advances(transactions, profile) -> tuple:
    """The sample's advances, as Finance transactions of their own: split out of the salary transaction of the month they were
    given in, so the month's total does not move. Payroll starts the month after."""
    from .payroll import ADVANCES, MONTHS, advance_date

    months = _salary_months(transactions)
    if len(months) <= MONTHS:
        return tuple(transactions)
    day = advance_date(date.fromisoformat(f"{months[-MONTHS]}-01"))
    out, done = [], False
    for t in transactions:
        if not done and is_salary_category(t.category) and month_key(t.date) == month_key(day) and "bonus" not in t.description.lower():
            amounts = [a.rupees * 100 for a in ADVANCES[profile]]
            t, done = replace(t, amount_paise=t.amount_paise - sum(amounts)), True
            out += [replace(t, date=day, description=ADVANCE_DESCRIPTION, amount_paise=amount) for amount in amounts]
        out.append(t)
    return tuple(out)


def _trader_money(transactions) -> tuple:
    """The trader's sample: five people paid at rates realistic for a city like Vadodara, and overheads (never stock purchases)
    brought down to keep the same business: a trailing 12 month net margin between 5% and 10%, and the September loss."""
    from .payroll import ADVANCES, MONTHS, PAY
    from .profiles import DemoProfile

    gross = sum(p.rupees for p in PAY[DemoProfile.TRADERS].values()) * 100
    recovered = sum(a.monthly_rupees for a in ADVANCES[DemoProfile.TRADERS]) * 100
    window = _salary_months(transactions)[-MONTHS:]
    out = []
    for t in transactions:
        if t.category == "Salaries" and "bonus" not in t.description.lower():
            t = replace(t, description=f"Staff salaries ({len(PAY[DemoProfile.TRADERS])} staff)",
                        amount_paise=gross - recovered if month_key(t.date) in window else gross)  # fmt: skip
        elif t.category == "Rent":
            t = replace(t, amount_paise=TRADER_RENT * 100)
        elif t.category == "Finance costs":
            t = replace(t, amount_paise=TRADER_EMI_INTEREST * 100)
        elif t.category == "Loan" and "principal" in t.description.lower():
            t = replace(t, amount_paise=t.amount_paise + (ORIGINAL_EMI_INTEREST - TRADER_EMI_INTEREST) * 100)  # the same EMI, split differently
        elif t.category == "Software & internet":
            t = replace(t, amount_paise=TRADER_SOFTWARE * 100)
        elif t.category == "Professional fees":
            t = replace(t, amount_paise=TRADER_CA_FEES * 100)
        elif t.category == "Repairs & maintenance":
            t = replace(t, amount_paise=TRADER_ROOF_REPAIR * 100 if "roof" in t.description.lower() else _scaled(t.amount_paise, TRADER_UPKEEP))
        elif t.category == "Transport":
            t = replace(t, amount_paise=_scaled(t.amount_paise, TRADER_TRANSPORT))
        elif t.category == "Electricity":
            t = replace(t, amount_paise=_scaled(t.amount_paise, TRADER_ELECTRICITY))
        out.append(t)
    return _split_advances(out, DemoProfile.TRADERS)


def _scaled(paise: int, factor: Decimal) -> int:
    """Whole tens of rupees, as these bills are in the sample."""
    return int((Decimal(paise) * factor / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 1000


def sample_story(data):
    """The dataset with the sample's price and expiry story added."""
    from .profiles import DemoProfile

    as_of = data.as_of
    purchases = list(data.purchases)
    if data.profile is DemoProfile.TRADERS:
        purchases = _price_rises(purchases, TRADER_RISES, _months_back(as_of, 2))
        return replace(data, purchases=tuple(purchases), transactions=_trader_money(data.transactions))
    purchases = _price_rises(purchases, KITCHEN_RISES, as_of - timedelta(days=55))
    purchases = _expiry_lines(purchases, as_of)
    purchases, new_products = _new_stock_items(purchases, as_of)
    counts = _absorb_new_value(data, purchases, list(data.counts))
    products = [replace(p, tracks_expiry=True) if p.name in KITCHEN_SHELF_LIFE else p for p in data.products]
    return replace(data, purchases=tuple(purchases), counts=tuple(counts), products=(*products, *new_products),
                   transactions=_split_advances(data.transactions, DemoProfile.KITCHEN))


__all__ = ["FAMILY_STAFF", "sample_story"]
