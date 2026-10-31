"""Supplier bills for the demo businesses, built from the demo Finance records so every figure stays as it was.

Each paid bill is matched to an existing demo expense transaction (the money that actually left) and linked to it for
its full amount; bills never add or change a transaction, so revenue, expenses, profit and cash are unchanged. A few
recent bills are left unpaid (some overdue), which only adds what is owed.

* Demo Traders: stock purchases on 30 or 45 days of supplier credit (mostly paid around the due date, some late),
  monthly rent, electricity and transport bills.
* Demo Spice Kitchen: ingredient bills on 7 days of credit, monthly gas, rent and utilities bills.

Deterministic (seeded) so the demo data is the same every time. Suppliers get no phone numbers.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from forqen.modules.finance.bills import BillCategory, BillDraft
from forqen.modules.finance.models import Transaction, TransactionType

from .profiles import DemoProfile

CATEGORY = {"Stock purchases": BillCategory.STOCK_PURCHASES, "Ingredients": BillCategory.STOCK_PURCHASES,
            "Rent": BillCategory.RENT, "Electricity": BillCategory.UTILITIES, "Utilities": BillCategory.UTILITIES,
            "Gas": BillCategory.UTILITIES, "Transport": BillCategory.TRANSPORT}  # fmt: skip


@dataclass(frozen=True)
class DemoBill:
    draft: BillDraft
    transaction_id: int | None  # the expense transaction that paid it (None: still unpaid)


def _prefix(supplier: str) -> str:
    letters = "".join(word[0] for word in supplier.split() if word[:1].isalpha()).upper()
    return (letters or "B")[:4]


def demo_bills(profile: DemoProfile, transactions: Sequence[Transaction], today: date) -> tuple[list[DemoBill], dict[str, int]]:
    """(bills, supplier credit days) for this demo business."""
    rng = random.Random(f"forqen-demo-bills-{profile.value}")
    stock_credit = (30, 45) if profile is DemoProfile.TRADERS else (7,)
    credit_days: dict[str, int] = {}
    numbers: dict[str, int] = {}
    bills: list[DemoBill] = []

    def number(supplier: str, bill_date: date) -> str:
        numbers[supplier] = numbers.get(supplier, 0) + 1
        return f"{_prefix(supplier)}-{bill_date:%y%m}-{numbers[supplier]:03d}"

    paid = sorted((t for t in transactions if t.txn_type is TransactionType.EXPENSE and t.category in CATEGORY and t.counterparty
                   and t.amount_paise > 0), key=lambda t: (t.date, t.id))  # fmt: skip
    for t in paid:
        category = CATEGORY[t.category]
        if category is BillCategory.STOCK_PURCHASES:
            credit = credit_days.setdefault(t.counterparty, rng.choice(stock_credit))
            late = rng.choice((-6, -3, -1, 0, 0, 0, 1, 2, 4, 9, 15)) if profile is DemoProfile.TRADERS else rng.choice((-2, -1, 0, 0, 1, 3))
            bill_date = t.date - timedelta(days=max(0, credit + late))
        else:
            credit = 5 if category is BillCategory.RENT else 7
            bill_date = t.date - timedelta(days=rng.randint(2, credit))
        bill_date = min(bill_date, t.date)
        bills.append(DemoBill(BillDraft(t.counterparty, number(t.counterparty, bill_date), bill_date, bill_date + timedelta(days=credit),
                                        t.amount_paise, category, **_stock_gst(category, t.amount_paise)), t.id))  # fmt: skip

    # A few recent bills still unpaid: some overdue, the rest due soon. They add only to what is owed.
    stock_suppliers = sorted({t.counterparty for t in paid if CATEGORY[t.category] is BillCategory.STOCK_PURCHASES})
    if stock_suppliers:
        if profile is DemoProfile.TRADERS:
            open_bills = [(48, 30), (41, 30), (52, 45), (20, 30), (12, 45), (6, 30)]  # (days ago, credit days)
            amounts = (rng.randint(60_000, 1_80_000) for _ in open_bills)
        else:
            open_bills = [(10, 7), (5, 7), (3, 7), (1, 7)]
            amounts = (rng.randint(6_000, 18_000) for _ in open_bills)
        for (ago, credit), rupees in zip(open_bills, amounts, strict=False):
            supplier = stock_suppliers[ago % len(stock_suppliers)]
            bill_date = today - timedelta(days=ago)
            bills.append(DemoBill(BillDraft(supplier, number(supplier, bill_date), bill_date, bill_date + timedelta(days=credit),
                                            rupees * 100, BillCategory.STOCK_PURCHASES,
                                            **_stock_gst(BillCategory.STOCK_PURCHASES, rupees * 100)), None))  # fmt: skip
    utilities = sorted({t.counterparty for t in paid if CATEGORY[t.category] is BillCategory.UTILITIES})
    if utilities:
        supplier = utilities[0]
        bill_date = today - timedelta(days=4)
        bills.append(DemoBill(BillDraft(supplier, number(supplier, bill_date), bill_date, bill_date + timedelta(days=7),
                                        rng.randint(12_000, 20_000) * 100, BillCategory.UTILITIES), None))  # fmt: skip
    return bills, credit_days


def _stock_gst(category: BillCategory, amount_paise: int) -> dict[str, int]:
    """Stock purchase bills carry GST at 18% in the same state (CGST + SGST), the tax inside the amount; other bills have
    no tax recorded. No supplier GSTIN in sample data. Integer arithmetic: taxable = amount × 100 ÷ 118, half up."""
    if category is not BillCategory.STOCK_PURCHASES:
        return {}
    taxable = (amount_paise * 100 + 59) // 118
    tax = amount_paise - taxable
    return {"taxable_paise": taxable, "cgst_paise": tax // 2, "sgst_paise": tax - tax // 2}


__all__ = ["DemoBill", "demo_bills"]
