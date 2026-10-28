"""Deterministic synthetic demo data, one realistic profile per kind of business.

`generate(profile, as_of)` returns 12 months of Finance records (transactions, invoices) and Sales records
(orders with lines, customers, products) ending in `as_of`'s month
(that month only up to `as_of`, never in the future). A fixed random seed per profile means the same
`as_of` always gives exactly the same records. Money is integer paise. Every person, business and
supplier name is fictional.

* Traders: a wholesale electrical and hardware trader. B2B invoices on 30–60 day credit, some
  customers paying late and a few seriously overdue, a Diwali-season spike. Stock purchases are the large
  majority of the costs (gross margin about 15–22% by product type) and come from the inventory simulation in
  `forqen/demo/stock.py`: each purchase there is exactly one Finance "Stock purchases" transaction.
* Kitchen: a small restaurant and cloud kitchen. Daily cash and UPI takings with weekend peaks,
  a monsoon dip, delivery-platform payouts and commissions, occasional catering invoices.

Sales and Finance agree where they should: Traders' B2B invoices are built from their orders (invoice amount
= order total) and counter sales are orders whose totals are the counter takings; Kitchen's catering orders
equal their invoices exactly, while its daily and delivery orders come close to (not exactly) the takings
recorded in Finance. Orders use their own random stream, so adding them never shifts the Finance figures
that are not derived from orders.

Each profile also contains a couple of deliberate, realistic anomalies (a supplier paid twice, one
unusually large repair) so Financial Insights has something real to find.

Inventory (purchases, stock counts, adjustments and stock settings) is generated in `forqen/demo/stock.py`.

`include_sentinels=True` adds one unmistakable marker record per profile. It is off by default and
only used by tenant-isolation tests; the demo app never shows it.
"""

from __future__ import annotations

import calendar
import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache

from forqen.models.business import BusinessType
from forqen.models.parties import CustomerType, ProductDraft, ProductKind, Unit
from forqen.modules.finance.models import InvoiceDraft, PaymentStatus, TransactionDraft, TransactionType
from forqen.modules.inventory.models import AdjustmentReason, PurchaseDraft, PurchaseLineDraft
from forqen.modules.sales.models import Channel, OrderDraft, OrderLineDraft, OrderStatus, line_total

from .stock import DemoAdjustment, DemoCount, DemoPurchase, StockSettings, kitchen_inventory, trader_inventory

MONTHS = 12
LEAD_IN = 2  # months simulated before the window so older invoices are still being paid, as in a running business
T = TransactionType


class DemoProfile(StrEnum):
    TRADERS = "traders"
    KITCHEN = "kitchen"

    @property
    def sentinel(self) -> str:
        return f"SENTINEL-{self.value.upper()}"


_SEEDS = {DemoProfile.TRADERS: 41_2026, DemoProfile.KITCHEN: 73_2026}


def profile_for(business_type: BusinessType | str) -> DemoProfile:
    """The demo profile that suits a business type (food businesses get the kitchen, others the trader)."""
    return DemoProfile.KITCHEN if str(business_type) == BusinessType.FOOD_AND_HOSPITALITY.value else DemoProfile.TRADERS


@dataclass(frozen=True)
class DemoInvoice:
    draft: InvoiceDraft
    paid_paise: int
    paid_on: date


@dataclass(frozen=True)
class DemoCustomer:
    name: str
    customer_type: CustomerType
    phone: str = ""  # always empty: an invented number could belong to a real person
    city: str = ""


@dataclass(frozen=True)
class DemoOrder:
    draft: OrderDraft
    invoice_number: str = ""  # the Finance invoice that bills this order, if any


@dataclass(frozen=True)
class DemoDataset:
    profile: DemoProfile
    as_of: date
    transactions: tuple[TransactionDraft, ...]
    invoices: tuple[DemoInvoice, ...]
    orders: tuple[DemoOrder, ...] = ()
    customers: tuple[DemoCustomer, ...] = ()
    products: tuple[ProductDraft, ...] = ()  # with their stock settings (kind, tracks stock, reorder level)
    purchases: tuple[DemoPurchase, ...] = ()
    counts: tuple[DemoCount, ...] = ()
    adjustments: tuple[DemoAdjustment, ...] = ()

    @property
    def months(self) -> list[date]:
        return sorted({t.date.replace(day=1) for t in self.transactions})


def generate(profile: DemoProfile | str, as_of: date, *, include_sentinels: bool = False, months: int = MONTHS) -> DemoDataset:
    """`months` (1–12) sets how much history to generate; tests that need only a little data use fewer months.
    Results are cached: the dataset is immutable, so the same request is generated once per process."""
    if not 1 <= months <= MONTHS:
        raise ValueError(f"months must be between 1 and {MONTHS}")
    return _generate(DemoProfile(profile), as_of, include_sentinels, months)


@lru_cache(maxsize=16)
def _generate(profile: DemoProfile, as_of: date, include_sentinels: bool, months: int) -> DemoDataset:
    builder = _Builder(profile, as_of, months)
    {DemoProfile.TRADERS: _traders, DemoProfile.KITCHEN: _kitchen}[profile](builder)
    if include_sentinels:
        builder.sentinel()
    txns = tuple(sorted(builder.txns, key=lambda t: (t.date, t.description, t.amount_paise)))
    invoices = tuple(sorted(builder.invoices, key=lambda i: (i.draft.issue_date, i.draft.invoice_number)))
    orders = tuple(sorted(builder.orders, key=lambda o: (o.draft.order_date, o.draft.reference)))
    purchases = tuple(sorted(builder.purchases, key=lambda x: (x.draft.purchase_date, x.draft.reference)))
    counts = tuple(sorted(builder.counts, key=lambda c: (c.count_date, c.product_name)))
    adjustments = tuple(sorted(builder.adjustments, key=lambda a: (a.adjustment_date, a.product_name)))
    used = {line.product_name for o in orders for line in o.draft.lines}
    used |= {line.product_name for x in purchases for line in x.draft.lines} | {c.product_name for c in counts}
    products = tuple(_with_stock_settings(p, builder.stock.get(p.name)) for p in builder.catalog if p.name in used)
    named = {o.draft.customer_name for o in orders} | {i.draft.customer_name for i in invoices}
    customers = tuple(c for name, c in sorted(builder.customers.items()) if name in named)
    return DemoDataset(profile, as_of, txns, invoices, orders, customers, products, purchases, counts, adjustments)


def _with_stock_settings(product: ProductDraft, settings: StockSettings | None) -> ProductDraft:
    if settings is None:
        return product  # a sold item that does not track stock (e.g. a menu item)
    return replace(product, kind=settings.kind, tracks_stock=settings.tracks_stock, reorder_level=settings.reorder_level)


# ---------------------------------------------------------------------------- building blocks


def _month_starts(as_of: date, count: int) -> list[date]:
    months, year, month = [], as_of.year, as_of.month
    for _ in range(count):
        months.append(date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return list(reversed(months))


def _paise(rupees: float, step: int = 1) -> int:
    """Round to `step` rupees and return paise."""
    return int(round(rupees / step)) * step * 100


def _share(paise: int, share: float) -> int:
    """`share` of an amount: exact when paid in full, otherwise whole rupees, never more than the amount."""
    return paise if share >= 1.0 else min(paise, _paise(paise / 100 * share))


class _Builder:
    def __init__(self, profile: DemoProfile, as_of: date, months: int = MONTHS) -> None:
        self.profile = profile
        self.as_of = as_of
        self.rng_seed = _SEEDS[profile]
        self.rng = random.Random(_SEEDS[profile])
        self.all_months = _month_starts(as_of, months + LEAD_IN)
        self.months = self.all_months[LEAD_IN:]  # the 12 months that are kept
        self.start = self.months[0]
        self.txns: list[TransactionDraft] = []
        self.invoices: list[DemoInvoice] = []
        self.orng = random.Random(_SEEDS[profile] + 7)  # orders' own stream: never shifts the Finance figures
        self.orders: list[DemoOrder] = []
        self.customers: dict[str, DemoCustomer] = {}
        self.catalog: list[ProductDraft] = []
        self.purchases: list[DemoPurchase] = []
        self.counts: list[DemoCount] = []
        self.adjustments: list[DemoAdjustment] = []
        self.stock: dict[str, StockSettings] = {}

    def indexed_months(self) -> list[tuple[int, date]]:
        """(index, month) including the lead-in months, which get negative indexes."""
        return [(i - LEAD_IN, m) for i, m in enumerate(self.all_months)]

    def days(self, month: date) -> list[date]:
        """Every day of `month` up to as_of."""
        last = calendar.monthrange(month.year, month.month)[1]
        return [d for d in (month.replace(day=n) for n in range(1, last + 1)) if d <= self.as_of]

    def on(self, month: date, day: int) -> date | None:
        last = calendar.monthrange(month.year, month.month)[1]
        d = month.replace(day=min(day, last))
        return d if d <= self.as_of else None

    def add(self, when: date | None, description: str, category: str, txn_type: TransactionType, paise: int,
            counterparty: str = "", status: PaymentStatus = PaymentStatus.PAID) -> None:  # fmt: skip
        if when is not None and self.start <= when <= self.as_of and paise > 0:
            self.txns.append(TransactionDraft(when, description, category, txn_type, paise, counterparty, status))

    def invoice(self, number: str, customer: str, issued: date, terms_days: int, paise: int, *,
                delay_days: int | None, paid_share: float = 1.0) -> date | None:  # fmt: skip
        """Records an invoice. `delay_days` after the due date the customer pays `paid_share` of it
        (None = not paid yet). Returns the payment date if the payment has happened by as_of."""
        due = issued + timedelta(days=terms_days)
        paid_on = None if delay_days is None else due + timedelta(days=delay_days)
        if paid_on is not None and paid_on > self.as_of:
            paid_on = None
        paid = _share(paise, paid_share) if paid_on else 0
        if paid == paise and paid_on < self.start:
            return paid_on  # settled before the window: not part of the demo records
        self.invoices.append(DemoInvoice(InvoiceDraft(number, customer, issued, due, paise), paid, paid_on or issued))
        return paid_on

    def order(self, when: date | None, lines: list[OrderLineDraft], *, channel: Channel, reference: str, customer: str = "",
              status: OrderStatus = OrderStatus.COMPLETED, invoice: str = "") -> int:  # fmt: skip
        """Records an order (kept only inside the window). Returns its total in paise."""
        total = sum(line.line_total_paise for line in lines)
        if when is not None and self.start <= when <= self.as_of and lines:
            self.orders.append(DemoOrder(OrderDraft(when, total, channel, status, reference, customer, tuple(lines)), invoice))
        return total

    def basket(self, target_paise: int, items: list[tuple[ProductDraft, int]], *, picks: tuple[int, int],
               discount: tuple[float, float] = (1.0, 1.0)) -> list[OrderLineDraft]:  # fmt: skip
        """Order lines worth roughly `target_paise`: a few products, the value split between them by weight,
        quantities rounded to whole units (or 0.5 for kg), prices optionally discounted to whole rupees."""
        r = self.orng
        chosen = r.sample(items, min(r.randint(*picks), len(items)))
        weights = [r.uniform(0.5, 1.5) for _ in chosen]
        lines = []
        for (product, step), weight in zip(chosen, weights, strict=True):
            price = int(round(product.default_price_paise / 100 * r.uniform(*discount))) * 100
            share = target_paise * weight / sum(weights)
            units = max(1, round(share / price / step)) * step
            quantity = Decimal(units) if step >= 1 else Decimal(str(units))
            if product.unit is Unit.KG and step < 1:
                quantity = (Decimal(round(share / price * 2)) / 2) or Decimal("0.5")
            lines.append(OrderLineDraft(product.name, quantity, price, line_total(quantity, price), product.unit))
        return lines

    def sentinel(self) -> None:
        mark = self.profile.sentinel
        when = self.months[-1].replace(day=1)
        self.add(when, f"Isolation marker {mark}", mark, T.EXPENSE, 10_00, f"{mark} Supplies")
        self.invoices.append(DemoInvoice(InvoiceDraft(f"{mark}-INV", f"{mark} Customer", when, when + timedelta(days=30),
                                                      10_00), 0, when))  # fmt: skip
        product = ProductDraft(f"{mark} Product", Unit.PIECE, f"{mark}-SKU", mark, 10_00)
        self.catalog.append(product)
        self.customers[f"{mark} Customer"] = DemoCustomer(f"{mark} Customer", CustomerType.BUSINESS, "", mark)
        self.order(when, [OrderLineDraft(product.name, Decimal(1), 10_00, 10_00)], channel=Channel.B2B, reference=f"{mark}-ORDER",
                   customer=f"{mark} Customer", invoice=f"{mark}-INV")  # fmt: skip
        # Inventory: a purchase from a sentinel supplier, a count and an adjustment of the sentinel product.
        self.stock[product.name] = StockSettings(ProductKind.BOTH, True, Decimal(1))
        line = PurchaseLineDraft(product.name, Decimal(3), 5_00, 15_00, Unit.PIECE)
        self.purchases.append(DemoPurchase(PurchaseDraft(when, 15_00, (line,), f"{mark} Supplies", f"{mark}-PURCHASE").validated()))
        self.counts.append(DemoCount(product.name, when, Decimal(2)))
        self.adjustments.append(DemoAdjustment(product.name, when, Decimal(-1), AdjustmentReason.OTHER, f"{mark} adjustment"))


# ---------------------------------------------------------------------------- Demo Traders

_TRADER_CUSTOMERS = (
    # name, credit terms (days), payment behaviour: (min delay, max delay) after due date, or "overdue"
    ("Shree Ganesh Electricals", 30, (-5, 3)),
    ("Kothrud Hardware Mart", 30, (0, 6)),
    ("Deccan Switchgear Traders", 45, (-3, 5)),
    ("Sahyadri Interiors", 45, (2, 12)),
    ("Sai Builders & Developers", 60, (18, 45)),  # pays late
    ("Moraya Electric Works", 30, (12, 35)),  # pays late
    ("Patil Construction Co.", 60, "overdue"),  # recent invoices unpaid and seriously overdue
    ("Om Sai Contractors", 45, (0, 8)),
)
_TRADER_CITIES = {"Shree Ganesh Electricals": "Pune", "Kothrud Hardware Mart": "Pune", "Deccan Switchgear Traders": "Pimpri-Chinchwad",
                  "Sahyadri Interiors": "Pune", "Sai Builders & Developers": "Hinjawadi", "Moraya Electric Works": "Chakan",
                  "Patil Construction Co.": "Talegaon", "Om Sai Contractors": "Wagholi"}  # fmt: skip
_TRADER_STOPPED = ("Sahyadri Interiors", "Om Sai Contractors")  # used to buy regularly, stopped about six months ago

# name, unit, SKU, category, default price (₹), B2B quantity step
_TRADER_PRODUCTS = (
    ("Copper wire 1.5 sq mm (90 m roll)", Unit.ROLL, "CW-15-90", "Cables & wires", 1_850, 1),
    ("Copper wire 2.5 sq mm (90 m roll)", Unit.ROLL, "CW-25-90", "Cables & wires", 2_950, 1),
    ("Copper wire 4 sq mm (90 m roll)", Unit.ROLL, "CW-40-90", "Cables & wires", 4_600, 1),
    ("Armoured cable 4 core 10 sq mm", Unit.METRE, "AC-4C-10", "Cables & wires", 410, 5),
    ("Binding wire (GI)", Unit.KG, "BW-GI", "Cables & wires", 96, 0.5),
    ("Modular switch 6A", Unit.PIECE, "SW-06", "Switches & sockets", 38, 10),
    ("Modular switch 16A", Unit.PIECE, "SW-16", "Switches & sockets", 72, 10),
    ("Modular socket 6A 3-pin", Unit.PIECE, "SK-06", "Switches & sockets", 64, 10),
    ("Modular plate 8-module", Unit.PIECE, "PL-08", "Switches & sockets", 145, 5),
    ("MCB 16A single pole", Unit.PIECE, "MCB-16SP", "MCBs & protection", 185, 5),
    ("MCB 32A single pole", Unit.PIECE, "MCB-32SP", "MCBs & protection", 240, 5),
    ("MCB 40A double pole", Unit.PIECE, "MCB-40DP", "MCBs & protection", 780, 2),
    ("RCCB 40A 30mA", Unit.PIECE, "RCCB-40", "MCBs & protection", 2_450, 1),
    ("Distribution board 8-way", Unit.PIECE, "DB-08", "MCBs & protection", 1_450, 1),
    ("LED panel 12W", Unit.PIECE, "LP-12", "Lighting", 310, 10),
    ("LED panel 18W", Unit.PIECE, "LP-18", "Lighting", 420, 10),
    ("LED bulb 9W", Unit.BOX, "LB-09-10", "Lighting", 620, 1),
    ("LED batten 20W", Unit.PIECE, "LBT-20", "Lighting", 340, 5),
    ("Ceiling fan 1200 mm", Unit.PIECE, "CF-1200", "Fans", 1_650, 1),
    ("Exhaust fan 150 mm", Unit.PIECE, "EF-150", "Fans", 980, 1),
    ("PVC conduit pipe 20 mm (3 m)", Unit.PIECE, "PVC-20", "Pipes & fittings", 46, 25),
    ("PVC conduit pipe 25 mm (3 m)", Unit.PIECE, "PVC-25", "Pipes & fittings", 64, 25),
    ("CPVC pipe 1 inch (3 m)", Unit.PIECE, "CPVC-1", "Pipes & fittings", 310, 5),
    ("Conduit bend 20 mm", Unit.BOX, "BND-20-50", "Pipes & fittings", 180, 1),
)  # fmt: skip
_COUNTER_ITEMS = ("Modular switch 6A", "Modular socket 6A 3-pin", "MCB 16A single pole", "LED bulb 9W", "LED panel 12W",
                  "Copper wire 1.5 sq mm (90 m roll)", "PVC conduit pipe 20 mm (3 m)", "Binding wire (GI)", "Exhaust fan 150 mm")  # fmt: skip

_TRADER_SUPPLIERS = ("Vidyut Cables Pvt. Ltd.", "Jyoti Switchgear Industries", "Prakash Pipes & Fittings", "Rajhans Lighting Co.")
# Sales factor by calendar month: Diwali season (Oct–Nov) peak, monsoon (Jun–Aug) slowdown in construction.
_TRADER_SEASON = {1: 1.05, 2: 1.0, 3: 1.12, 4: 0.95, 5: 0.92, 6: 0.82, 7: 0.78, 8: 0.85, 9: 1.08, 10: 1.55, 11: 1.4, 12: 1.0}
# Overheads (rupees a month unless noted) for a small trader of this turnover. Net profit is about 8% of revenue in
# mid-October; on a cash basis it moves with the 12-month window (stock bought before it, or still unsold at its end).
TRADER_STAFF, TRADER_SALARIES, TRADER_DIWALI_BONUS, TRADER_RENT = 3, 42_000, 15_000, 18_000
TRADER_TRANSPORT, TRADER_ELECTRICITY, TRADER_UPKEEP, TRADER_GST = 0.7, 0.5, 0.5, 0.7  # scale factors
TRADER_ROOF_REPAIR = 85_000  # the one unusually large repair (still many times a normal month's upkeep)
# Collections. The business has been trading like this for years: the invoices from before the window repeat the
# window's own invoices one window-length earlier (same customers, amounts and payment habits), so the money that
# arrives in the window for earlier invoices matches what is still owed at its end, as in a steady business, instead of
# depending on where the window happens to start.


def _trader_earlier_invoices(b: _Builder, window: list[tuple]) -> None:
    """The invoices from before the window: each window invoice still unpaid at as_of had a counterpart a year earlier
    (same customer, amount and payment habit) whose payment arrives inside the window. A year keeps the seasons right;
    a bill that will be paid in the rest of as_of's month moves back by the window's length instead, so its counterpart
    is also paid inside the window. Earlier invoices settled before the window are not part of the records."""
    year = timedelta(days=365)
    window_length = timedelta(days=(b.as_of - b.start).days + 1)
    for number, (customer, terms, issued, amount, delay, share) in enumerate(window, start=300):
        if delay is None:  # the overdue customer's recent bills: their earlier counterparts were paid about half a year late
            delay = 150 + (number * 7) % 41
        paid = issued + timedelta(days=terms + delay)
        if paid <= b.as_of:
            continue  # its counterpart was paid before the window
        shift = year if paid - year >= b.start else window_length
        if share < 1:  # a part-paid bill's counterpart was settled at what was paid, so it is not still open
            amount, share = _share(amount, share), 1.0
        inv = f"INV-DT-{number}"
        paid_on = b.invoice(inv, customer, issued - shift, terms, amount, delay_days=delay, paid_share=share)
        if paid_on:
            b.add(paid_on, f"Payment received – {inv}", "Wholesale sales", T.INCOME, amount, customer)


def _traders(b: _Builder) -> None:
    rng = b.rng
    number = 400
    b.catalog = [ProductDraft(name, unit, sku, category, price * 100) for name, unit, sku, category, price, _ in _TRADER_PRODUCTS]
    steps = {name: step for name, *_, step in _TRADER_PRODUCTS}
    b2b_items = [(p, steps[p.name]) for p in b.catalog]
    counter_items = [(p, 1 if steps[p.name] >= 1 else 0.5) for p in b.catalog if p.name in _COUNTER_ITEMS]
    for n, (name, *_rest) in enumerate(_TRADER_CUSTOMERS):
        b.customers[name] = DemoCustomer(name, CustomerType.BUSINESS, "", _TRADER_CITIES[name])
    sales_no = 7000
    window_invoices: list[tuple] = []
    for index, month in b.indexed_months():
        season = _TRADER_SEASON[month.month]
        # B2B invoices: revenue is recorded when the customer pays.
        for n in range(8):
            customer, terms, behaviour = _TRADER_CUSTOMERS[(index * 3 + n) % len(_TRADER_CUSTOMERS)]
            if customer in _TRADER_STOPPED and index > 5:  # they stopped ordering: another regular takes the slot
                customer, terms, behaviour = _TRADER_CUSTOMERS[(index + n) % 3]
            issued = b.on(month, rng.randint(1, 26))
            target = _paise(rng.uniform(45_000, 1_55_000) * season, step=10)
            if issued is None:
                continue
            number += 1
            inv = f"INV-DT-{number}"
            # The invoice bills an order: its amount is the order's total, built from realistic lines.
            channel = b.orng.choices((Channel.B2B, Channel.WHATSAPP, Channel.PHONE), weights=(75, 15, 10))[0]
            amount = b.order(issued, b.basket(target, b2b_items, picks=(3, 6), discount=(0.9, 0.97)), channel=channel,
                             reference=f"SO-DT-{number}", customer=customer, invoice=inv)  # fmt: skip
            if behaviour == "overdue":
                months_old = len(b.months) - 1 - index
                delay = rng.randint(5, 20) if months_old > 5 else None  # paid long ago, recent ones unpaid
                share = 1.0
            else:
                delay, share = rng.randint(*behaviour), 1.0
                if customer.startswith("Sai") and n % 2 == 0:
                    share = 0.6  # pays part of the bill
            if index < 0:
                continue  # lead-in months only keep the random streams in step; earlier invoices are added below
            window_invoices.append((customer, terms, issued, amount, delay, share))
            paid_on = b.invoice(inv, customer, issued, terms, amount, delay_days=delay, paid_share=share)
            if paid_on:
                b.add(paid_on, f"Payment received – {inv}", "Wholesale sales", T.INCOME, _share(amount, share), customer)
        # Walk-in electricians and contractors paying at the counter.
        for _ in range(rng.randint(9, 13)):
            when = b.on(month, rng.randint(1, 28))
            target = _paise(rng.uniform(6_000, 24_000) * season, step=10)
            sales_no += 1
            # Each counter sale is an order with no named customer; the takings are its total.
            takings = b.order(when, b.basket(target, counter_items, picks=(1, 4)), channel=Channel.COUNTER,
                              reference=f"CS-DT-{sales_no}")  # fmt: skip
            b.add(when, "Counter sales – cash and UPI", "Counter sales", T.INCOME, takings, "Walk-in customers")
        if index % 4 == 1:  # now and then an order is cancelled before it is billed
            regular = _TRADER_CUSTOMERS[index % 3][0]
            sales_no += 1
            b.order(b.on(month, 15), b.basket(_paise(60_000 * season), b2b_items, picks=(2, 4), discount=(0.9, 0.97)),
                    channel=Channel.PHONE, reference=f"SO-DT-X{sales_no}", customer=regular, status=OrderStatus.CANCELLED)  # fmt: skip

        # Stock purchases come from the inventory simulation after this loop (forqen/demo/stock.py). These draws
        # are kept, unused, so every other figure drawn from this stream stays exactly as it was.
        for _ in range(4):
            rng.uniform(1_00_000, 1_45_000)
        # Overheads of a small trader: a few staff, a modest shop and godown.
        b.add(b.on(month, 5), "Rent – shop and Bhosari godown", "Rent", T.EXPENSE, _paise(TRADER_RENT), "Kulkarni Estates")
        b.add(b.on(month, 30), f"Staff salaries ({TRADER_STAFF} staff)", "Salaries", T.EXPENSE, _paise(TRADER_SALARIES), "Staff payroll")
        for trip in range(rng.randint(5, 8)):
            b.add(b.on(month, 2 + trip * 4), "Tempo hire – customer deliveries", "Transport", T.EXPENSE,
                  _paise(rng.uniform(1_800, 4_200) * season * TRADER_TRANSPORT, step=10), "Shivneri Transport")  # fmt: skip
        summer = 1.35 if month.month in (4, 5) else 1.0
        b.add(b.on(month, 12), "Electricity bill – MSEDCL", "Electricity", T.EXPENSE,
              _paise(rng.uniform(9_500, 13_500) * summer * TRADER_ELECTRICITY, step=10), "State electricity board")  # fmt: skip
        b.add(b.on(month, 8), "Godown repairs and upkeep", "Repairs & maintenance", T.EXPENSE,
              _paise(rng.uniform(3_000, 8_500) * TRADER_UPKEEP, step=10), "Bhosari Fabricators")  # fmt: skip
        b.add(b.on(month, 2), "Billing software and internet", "Software & internet", T.EXPENSE, _paise(3_499), "Cloudbill Systems")
        b.add(b.on(month, 20), "GST paid", "Taxes", T.TAX_PAYMENT, _paise(rng.uniform(38_000, 62_000) * season * TRADER_GST, step=10),
              "GST portal")  # fmt: skip
        b.add(b.on(month, 10), "Business loan EMI – interest", "Finance costs", T.EXPENSE, _paise(9_800), "Sahakari Bank")
        b.add(b.on(month, 10), "Business loan EMI – principal", "Loan", T.LOAN_REPAYMENT, _paise(31_000), "Sahakari Bank")
        if month.month in (10, 11):
            b.add(b.on(month, 25), "Diwali bonus to staff", "Salaries", T.EXPENSE, _paise(TRADER_DIWALI_BONUS), "Staff payroll")
        if month.month == 3:
            b.add(b.on(month, 28), "CA fees – annual accounts", "Professional fees", T.EXPENSE, _paise(35_000), "Joshi & Associates")

        # Deliberate anomalies (the supplier bill paid twice comes from the inventory simulation).
        if month.month == 8 or (index == len(b.months) - 2 and not any(m.month == 8 for m in b.months)):
            b.add(b.on(month, 21), "Godown roof replacement after monsoon leak", "Repairs & maintenance", T.EXPENSE,
                  _paise(TRADER_ROOF_REPAIR), "Bhosari Fabricators")  # fmt: skip
        if index == 4:
            b.add(b.on(month, 14), "Return of damaged MCB boxes", "Wholesale sales", T.REFUND_TO_CUSTOMER, _paise(14_600),
                  "Kothrud Hardware Mart")  # fmt: skip
    b.add(b.on(b.months[0], 2), "Owner capital for Diwali stock", "Capital", T.OWNER_INVESTMENT, _paise(3_00_000), "Owner")
    _trader_earlier_invoices(b, window_invoices)
    trader_inventory(b, steps, _TRADER_SEASON,
                     lambda when, description, supplier, paise: b.add(when, description, "Stock purchases", T.EXPENSE, paise, supplier))


# ---------------------------------------------------------------------------- Demo Spice Kitchen

_KITCHEN_CATERING = ("Nimbus Infotech LLP", "Greenfield Montessori School", "Lakeview Residents Association", "Orbit Coworking")
_KITCHEN_CITY = "Bengaluru"
_KITCHEN_REGULARS = ("Ananya Iyer", "Rahul Menon", "Farah Sheikh", "Vikram Hegde", "Divya Nair")  # phone and WhatsApp regulars
# name, unit, category, price (₹), weight in an order (how often it is chosen)
_MENU = (
    ("Veg thali", Unit.PLATE, "Thalis", 180, 9), ("Special thali", Unit.PLATE, "Thalis", 260, 5),
    ("Chicken biryani", Unit.PLATE, "Biryanis", 240, 8), ("Veg biryani", Unit.PLATE, "Biryanis", 190, 5),
    ("Mutton biryani", Unit.PLATE, "Biryanis", 320, 3), ("Paneer butter masala", Unit.PLATE, "Curries", 220, 5),
    ("Dal tadka", Unit.PLATE, "Curries", 150, 5), ("Chicken curry", Unit.PLATE, "Curries", 250, 4),
    ("Butter naan", Unit.PIECE, "Breads", 45, 8), ("Tandoori roti", Unit.PIECE, "Breads", 25, 6),
    ("Jeera rice", Unit.PLATE, "Rice", 130, 3), ("Masala chaas", Unit.PIECE, "Beverages", 40, 5),
    ("Sweet lassi", Unit.PIECE, "Beverages", 60, 4), ("Filter coffee", Unit.PIECE, "Beverages", 30, 4),
    ("Gulab jamun (2 pcs)", Unit.PLATE, "Desserts", 60, 3),
)  # fmt: skip
_CATERING_ITEMS = (("Catering meal box – veg", 180), ("Catering meal box – non-veg", 240), ("Catering snack box", 90))
_KITCHEN_SEASON = {6: 0.82, 7: 0.76, 8: 0.8, 9: 0.92, 12: 1.12, 1: 1.05}  # monsoon dip in dine-in footfall


def _menu_order(b: _Builder) -> list[OrderLineDraft]:
    """A table or delivery order: one to four dishes, 1–3 of each (breads and drinks in larger numbers)."""
    r = b.orng
    menu = [p for p in b.catalog if p.category not in ("Catering",)]
    weights = [w for *_, w in _MENU]
    chosen: dict[str, ProductDraft] = {}
    for _ in range(r.randint(1, 4)):
        product = r.choices(menu, weights=weights)[0]
        chosen[product.name] = product
    lines = []
    for product in chosen.values():
        quantity = Decimal(r.randint(1, 4 if product.category in ("Breads", "Beverages") else 3))
        lines.append(OrderLineDraft(product.name, quantity, product.default_price_paise,
                                    line_total(quantity, product.default_price_paise), product.unit))  # fmt: skip
    return lines


def _orders_until(b: _Builder, when: date, target_paise: int, *, channel: Channel, prefix: str) -> None:
    """Orders on `when` adding up to roughly `target_paise` (within a few percent, not exactly)."""
    goal = target_paise * b.orng.uniform(0.92, 1.0)  # the last order usually overshoots a little
    total, n = 0, 0
    while total < goal:
        n += 1
        named = channel is Channel.COUNTER and b.orng.random() < 0.04
        lines = _menu_order(b)
        if named:  # a regular phoning or messaging an order in
            customer = b.orng.choice(_KITCHEN_REGULARS)
            total += b.order(when, lines, channel=b.orng.choice((Channel.PHONE, Channel.WHATSAPP)), customer=customer,
                             reference=f"{prefix}-{when:%y%m%d}-{n:03d}")  # fmt: skip
        else:
            total += b.order(when, lines, channel=channel, reference=f"{prefix}-{when:%y%m%d}-{n:03d}")


def _kitchen(b: _Builder) -> None:
    rng = b.rng
    catering_no = 100
    b.catalog = [ProductDraft(name, unit, "", category, price * 100) for name, unit, category, price, _ in _MENU]
    b.catalog += [ProductDraft(name, Unit.BOX, "", "Catering", price * 100) for name, price in _CATERING_ITEMS]
    b.catalog.append(ProductDraft("Catering service and delivery", Unit.SET, "", "Catering", None))
    for name in _KITCHEN_CATERING:
        b.customers[name] = DemoCustomer(name, CustomerType.BUSINESS, "", _KITCHEN_CITY)
    for n, name in enumerate(_KITCHEN_REGULARS):
        b.customers[name] = DemoCustomer(name, CustomerType.INDIVIDUAL, "", _KITCHEN_CITY)
    for index, month in b.indexed_months():
        season = _KITCHEN_SEASON.get(month.month, 1.0)
        monsoon = month.month in (6, 7, 8)
        for day in b.days(month) if month >= b.start else ():
            weekend = 1.65 if day.weekday() >= 5 else 1.0
            upi = _paise(rng.uniform(7_000, 10_500) * weekend * season, 10)
            cash = _paise(rng.uniform(1_800, 3_600) * weekend * season, 10)
            b.add(day, "Daily sales – UPI", "Dine-in sales", T.INCOME, upi, "Walk-in customers")
            b.add(day, "Daily sales – cash", "Dine-in sales", T.INCOME, cash, "Walk-in customers")
            _orders_until(b, day, upi + cash, channel=Channel.COUNTER, prefix="SK")
        # Delivery platforms pay out weekly; commission is billed separately. Delivery rises in the monsoon.
        delivery = 1.25 if monsoon else 1.0
        for week, day in enumerate((7, 14, 21, 28)):
            when = b.on(month, day)
            for platform, base in (("FoodRun", 24_000), ("TiffinGo", 15_000)):
                gross = _paise(rng.uniform(0.85, 1.15) * base * delivery, 10)
                b.add(when, f"{platform} weekly payout – week {week + 1}", "Delivery platform sales", T.INCOME, gross,
                      f"{platform} Technologies")  # fmt: skip
                if when is not None:  # the week's delivery orders on this platform, spread over the seven days before
                    for back in range(7):
                        _orders_until(b, when - timedelta(days=back), gross // 7, channel=Channel.DELIVERY_PLATFORM,
                                      prefix=platform[:2].upper())  # fmt: skip
                b.add(when, f"{platform} commission – week {week + 1}", "Platform commission", T.EXPENSE,
                      _paise(gross / 100 * 0.24, 10), f"{platform} Technologies")  # fmt: skip
        # Ingredients bought several times a week.
        for n, day in enumerate(range(2, 29, 3)):
            vendor, base = (("Krishna Vegetable Suppliers", 14_000), ("Malleshwaram Provisions", 19_000),
                            ("Coastal Fresh Fish & Meat", 16_000))[n % 3]  # fmt: skip
            b.add(b.on(month, day), f"Ingredients – {vendor.split()[0]}", "Ingredients", T.EXPENSE,
                  _paise(rng.uniform(0.85, 1.2) * base * season, 10), vendor)  # fmt: skip
        b.add(b.on(month, 4), "Commercial LPG cylinders", "Gas", T.EXPENSE, _paise(rng.uniform(17_000, 23_000), 10),
              "Sri Lakshmi Gas Agency")  # fmt: skip
        b.add(b.on(month, 1), "Rent – restaurant premises, Indiranagar", "Rent", T.EXPENSE, _paise(92_000), "Reddy Properties")
        b.add(b.on(month, 30), "Staff wages (cooks, servers, cleaners)", "Staff wages", T.EXPENSE, _paise(1_46_000), "Staff payroll")
        b.add(b.on(month, 15), "Electricity and water", "Utilities", T.EXPENSE, _paise(rng.uniform(14_000, 19_000), 10), "BESCOM & BWSSB")
        b.add(b.on(month, 9), "Packaging – boxes and bags", "Packaging", T.EXPENSE, _paise(rng.uniform(6_000, 9_500) * delivery, 10),
              "EcoPack Bengaluru")  # fmt: skip
        b.add(b.on(month, 18), "Kitchen equipment servicing", "Repairs & maintenance", T.EXPENSE,
              _paise(rng.uniform(2_000, 5_000), 10), "CoolTech Services")  # fmt: skip
        b.add(b.on(month, 20), "GST paid", "Taxes", T.TAX_PAYMENT, _paise(rng.uniform(16_000, 24_000) * season, 10), "GST portal")

        # Occasional catering orders on invoice (about every other month).
        if index % 2 == 1:
            catering_no += 1
            customer = _KITCHEN_CATERING[(index // 2) % len(_KITCHEN_CATERING)]
            issued = b.on(month, rng.randint(5, 22))
            if issued:
                amount = _paise(rng.uniform(28_000, 85_000), 100)
                # The catering order equals the invoice: meal boxes plus a service and delivery charge for the rest.
                boxes = []
                for name, price in _CATERING_ITEMS[: b.orng.randint(1, 3)]:
                    quantity = Decimal(max(10, int(amount / 100 * b.orng.uniform(0.2, 0.3) / price)))
                    boxes.append(OrderLineDraft(name, quantity, price * 100, line_total(quantity, price * 100), Unit.BOX))
                remainder = amount - sum(line.line_total_paise for line in boxes)
                while remainder < 0:
                    boxes.pop()
                    remainder = amount - sum(line.line_total_paise for line in boxes)
                boxes.append(OrderLineDraft("Catering service and delivery", Decimal(1), remainder, remainder, Unit.SET))
                b.order(issued, boxes, channel=Channel.PHONE, reference=f"SK-CO-{catering_no}", customer=customer,
                        invoice=f"SK-CAT-{catering_no}")  # fmt: skip
                late = customer.startswith("Lakeview")
                paid_on = b.invoice(f"SK-CAT-{catering_no}", customer, issued, 15, amount,
                                    delay_days=None if late else rng.randint(0, 6))  # fmt: skip
                if paid_on:
                    b.add(paid_on, f"Catering payment – SK-CAT-{catering_no}", "Catering", T.INCOME, amount, customer)

        # Deliberate anomalies.
        if index == 5:  # the same vegetable bill paid twice
            dup = b.on(month, 11)
            for _ in range(2):
                b.add(dup, "Ingredients – Krishna (bill 2231)", "Ingredients", T.EXPENSE, _paise(7_840), "Krishna Vegetable Suppliers")
        if index == 9:
            b.add(b.on(month, 16), "Exhaust hood and chimney replacement", "Repairs & maintenance", T.EXPENSE, _paise(1_85_000),
                  "CoolTech Services")  # fmt: skip
        if index == 3:
            b.add(b.on(month, 12), "Refund – cancelled party booking", "Dine-in sales", T.REFUND_TO_CUSTOMER, _paise(6_500),
                  "Walk-in customers")  # fmt: skip
    b.add(b.on(b.months[0], 3), "Owner funds for new tandoor", "Capital", T.OWNER_INVESTMENT, _paise(1_50_000), "Owner")
    b.add(b.on(b.months[0], 6), "Tandoor and combi oven", "Kitchen equipment", T.ASSET_PURCHASE, _paise(1_38_000), "Hotelware India")
    kitchen_inventory(b)


__all__ = ["DemoCustomer", "DemoDataset", "DemoInvoice", "DemoOrder", "DemoProfile", "generate", "profile_for"]
