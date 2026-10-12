"""Deterministic synthetic demo data, one realistic profile per kind of business.

`generate(profile, as_of)` returns 12 months of transactions and invoices ending in `as_of`'s month
(that month only up to `as_of`, never in the future). A fixed random seed per profile means the same
`as_of` always gives exactly the same records. Money is integer paise. Every person, business and
supplier name is fictional.

* Traders: a wholesale electrical and hardware trader. B2B invoices on 30–60 day credit, some
  customers paying late and a few seriously overdue, a Diwali-season spike, stock purchases.
* Kitchen: a small restaurant and cloud kitchen. Daily cash and UPI takings with weekend peaks,
  a monsoon dip, delivery-platform payouts and commissions, occasional catering invoices.

Each profile also contains a couple of deliberate, realistic anomalies (a supplier paid twice, one
unusually large repair) so Financial Insights has something real to find.

`include_sentinels=True` adds one unmistakable marker record per profile. It is off by default and
only used by tenant-isolation tests; the demo app never shows it.
"""

from __future__ import annotations

import calendar
import random
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from forqen.models.business import BusinessType

from .models import InvoiceDraft, PaymentStatus, TransactionDraft, TransactionType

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
class DemoDataset:
    profile: DemoProfile
    as_of: date
    transactions: tuple[TransactionDraft, ...]
    invoices: tuple[DemoInvoice, ...]

    @property
    def months(self) -> list[date]:
        return sorted({t.date.replace(day=1) for t in self.transactions})


def generate(profile: DemoProfile | str, as_of: date, *, include_sentinels: bool = False) -> DemoDataset:
    profile = DemoProfile(profile)
    builder = _Builder(profile, as_of)
    {DemoProfile.TRADERS: _traders, DemoProfile.KITCHEN: _kitchen}[profile](builder)
    if include_sentinels:
        builder.sentinel()
    txns = tuple(sorted(builder.txns, key=lambda t: (t.date, t.description, t.amount_paise)))
    invoices = tuple(sorted(builder.invoices, key=lambda i: (i.draft.issue_date, i.draft.invoice_number)))
    return DemoDataset(profile, as_of, txns, invoices)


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


class _Builder:
    def __init__(self, profile: DemoProfile, as_of: date) -> None:
        self.profile = profile
        self.as_of = as_of
        self.rng = random.Random(_SEEDS[profile])
        self.all_months = _month_starts(as_of, MONTHS + LEAD_IN)
        self.months = self.all_months[LEAD_IN:]  # the 12 months that are kept
        self.start = self.months[0]
        self.txns: list[TransactionDraft] = []
        self.invoices: list[DemoInvoice] = []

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
        paid = _paise(paise / 100 * paid_share) if paid_on else 0
        if paid == paise and paid_on < self.start:
            return paid_on  # settled before the window: not part of the demo records
        self.invoices.append(DemoInvoice(InvoiceDraft(number, customer, issued, due, paise), paid, paid_on or issued))
        return paid_on

    def sentinel(self) -> None:
        mark = self.profile.sentinel
        when = self.months[-1].replace(day=1)
        self.add(when, f"Isolation marker {mark}", mark, T.EXPENSE, 10_00, f"{mark} Supplies")
        self.invoices.append(DemoInvoice(InvoiceDraft(f"{mark}-INV", f"{mark} Customer", when, when + timedelta(days=30),
                                                      10_00), 0, when))  # fmt: skip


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
_TRADER_SUPPLIERS = ("Vidyut Cables Pvt. Ltd.", "Jyoti Switchgear Industries", "Prakash Pipes & Fittings", "Rajhans Lighting Co.")
# Sales factor by calendar month: Diwali season (Oct–Nov) peak, monsoon (Jun–Aug) slowdown in construction.
_TRADER_SEASON = {1: 1.05, 2: 1.0, 3: 1.12, 4: 0.95, 5: 0.92, 6: 0.82, 7: 0.78, 8: 0.85, 9: 1.08, 10: 1.55, 11: 1.4, 12: 1.0}


def _traders(b: _Builder) -> None:
    rng = b.rng
    number = 400
    for index, month in b.indexed_months():
        season = _TRADER_SEASON[month.month]
        # B2B invoices: revenue is recorded when the customer pays.
        for n in range(8):
            customer, terms, behaviour = _TRADER_CUSTOMERS[(index * 3 + n) % len(_TRADER_CUSTOMERS)]
            issued = b.on(month, rng.randint(1, 26))
            amount = _paise(rng.uniform(45_000, 1_55_000) * season, step=10)
            if issued is None:
                continue
            number += 1
            inv = f"INV-DT-{number}"
            if behaviour == "overdue":
                months_old = len(b.months) - 1 - index
                delay = rng.randint(5, 20) if months_old > 5 else None  # paid long ago, recent ones unpaid
                share = 1.0
            else:
                delay, share = rng.randint(*behaviour), 1.0
                if customer.startswith("Sai") and n % 2 == 0:
                    share = 0.6  # pays part of the bill
            paid_on = b.invoice(inv, customer, issued, terms, amount, delay_days=delay, paid_share=share)
            if paid_on:
                b.add(paid_on, f"Payment received – {inv}", "Wholesale sales", T.INCOME,
                      _paise(amount / 100 * share), customer)  # fmt: skip
        # Walk-in electricians and contractors paying at the counter.
        for _ in range(rng.randint(9, 13)):
            b.add(b.on(month, rng.randint(1, 28)), "Counter sales – cash and UPI", "Counter sales", T.INCOME,
                  _paise(rng.uniform(6_000, 24_000) * season, step=10), "Walk-in customers")  # fmt: skip

        # Stock purchases track sales (roughly 60% of sales value).
        for n in range(4):
            supplier = _TRADER_SUPPLIERS[(index + n) % len(_TRADER_SUPPLIERS)]
            b.add(b.on(month, 3 + n * 7), f"Stock purchase – {supplier.split()[0]} lot {index + 1}{'ABCD'[n]}", "Stock purchases",
                  T.EXPENSE, _paise(rng.uniform(1_00_000, 1_45_000) * season, step=10), supplier)  # fmt: skip
        b.add(b.on(month, 5), "Rent – shop and Bhosari godown", "Rent", T.EXPENSE, _paise(68_000), "Kulkarni Estates")
        b.add(b.on(month, 30), "Staff salaries (9 staff)", "Salaries", T.EXPENSE, _paise(1_92_000), "Staff payroll")
        for trip in range(rng.randint(5, 8)):
            b.add(b.on(month, 2 + trip * 4), "Tempo hire – customer deliveries", "Transport", T.EXPENSE,
                  _paise(rng.uniform(1_800, 4_200) * season, step=10), "Shivneri Transport")  # fmt: skip
        summer = 1.35 if month.month in (4, 5) else 1.0
        b.add(b.on(month, 12), "Electricity bill – MSEDCL", "Electricity", T.EXPENSE,
              _paise(rng.uniform(9_500, 13_500) * summer, step=10), "State electricity board")  # fmt: skip
        b.add(b.on(month, 8), "Godown repairs and upkeep", "Repairs & maintenance", T.EXPENSE,
              _paise(rng.uniform(3_000, 8_500), step=10), "Bhosari Fabricators")  # fmt: skip
        b.add(b.on(month, 2), "Billing software and internet", "Software & internet", T.EXPENSE, _paise(3_499), "Cloudbill Systems")
        b.add(b.on(month, 20), "GST paid", "Taxes", T.TAX_PAYMENT, _paise(rng.uniform(38_000, 62_000) * season, step=10),
              "GST portal")  # fmt: skip
        b.add(b.on(month, 10), "Business loan EMI – interest", "Finance costs", T.EXPENSE, _paise(9_800), "Sahakari Bank")
        b.add(b.on(month, 10), "Business loan EMI – principal", "Loan", T.LOAN_REPAYMENT, _paise(31_000), "Sahakari Bank")
        if month.month in (10, 11):
            b.add(b.on(month, 25), "Diwali bonus to staff", "Salaries", T.EXPENSE, _paise(48_000), "Staff payroll")
        if month.month == 3:
            b.add(b.on(month, 28), "CA fees – annual accounts", "Professional fees", T.EXPENSE, _paise(35_000), "Joshi & Associates")

        # Deliberate anomalies.
        if index == 7:  # the same supplier payment entered twice
            dup = b.on(month, 17)
            for _ in range(2):
                b.add(dup, "Stock purchase – Jyoti Switchgear invoice 7781", "Stock purchases", T.EXPENSE, _paise(86_400),
                      "Jyoti Switchgear Industries")  # fmt: skip
        if month.month == 8 or (index == len(b.months) - 2 and not any(m.month == 8 for m in b.months)):
            b.add(b.on(month, 21), "Godown roof replacement after monsoon leak", "Repairs & maintenance", T.EXPENSE,
                  _paise(2_45_000), "Bhosari Fabricators")  # fmt: skip
        if index == 4:
            b.add(b.on(month, 14), "Return of damaged MCB boxes", "Wholesale sales", T.REFUND_TO_CUSTOMER, _paise(14_600),
                  "Kothrud Hardware Mart")  # fmt: skip
    b.add(b.on(b.months[0], 2), "Owner capital for Diwali stock", "Capital", T.OWNER_INVESTMENT, _paise(3_00_000), "Owner")


# ---------------------------------------------------------------------------- Demo Spice Kitchen

_KITCHEN_CATERING = ("Nimbus Infotech LLP", "Greenfield Montessori School", "Lakeview Residents Association", "Orbit Coworking")
_KITCHEN_SEASON = {6: 0.82, 7: 0.76, 8: 0.8, 9: 0.92, 12: 1.12, 1: 1.05}  # monsoon dip in dine-in footfall


def _kitchen(b: _Builder) -> None:
    rng = b.rng
    catering_no = 100
    for index, month in b.indexed_months():
        season = _KITCHEN_SEASON.get(month.month, 1.0)
        monsoon = month.month in (6, 7, 8)
        for day in b.days(month) if month >= b.start else ():
            weekend = 1.65 if day.weekday() >= 5 else 1.0
            b.add(day, "Daily sales – UPI", "Dine-in sales", T.INCOME, _paise(rng.uniform(7_000, 10_500) * weekend * season, 10),
                  "Walk-in customers")  # fmt: skip
            b.add(day, "Daily sales – cash", "Dine-in sales", T.INCOME, _paise(rng.uniform(1_800, 3_600) * weekend * season, 10),
                  "Walk-in customers")  # fmt: skip
        # Delivery platforms pay out weekly; commission is billed separately. Delivery rises in the monsoon.
        delivery = 1.25 if monsoon else 1.0
        for week, day in enumerate((7, 14, 21, 28)):
            when = b.on(month, day)
            for platform, base in (("FoodRun", 24_000), ("TiffinGo", 15_000)):
                gross = _paise(rng.uniform(0.85, 1.15) * base * delivery, 10)
                b.add(when, f"{platform} weekly payout – week {week + 1}", "Delivery platform sales", T.INCOME, gross,
                      f"{platform} Technologies")  # fmt: skip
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


__all__ = ["DemoDataset", "DemoInvoice", "DemoProfile", "generate", "profile_for"]
