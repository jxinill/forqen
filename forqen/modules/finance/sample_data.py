"""Synthetic finance data — DEMO DATA only.

Every name is labelled "(sample)" and every figure is generated. Used for:
* the in-app "Load demo data" button (stored with is_demo = 1, labelled DEMO DATA)
* the downloadable sample CSV (to try the import flow)
* tests
"""

from __future__ import annotations

import calendar
import csv
import io
import random
from datetime import date, timedelta
from decimal import Decimal

from forqen.models.money import round_half_up, rupees_text

from .importer import TEMPLATE_HEADERS
from .models import InvoiceDraft, PaymentStatus, TransactionDraft, TransactionType

CUSTOMERS = ("Alpha Retail (sample)", "Beta Traders (sample)", "Gamma Hotels (sample)", "Delta Stores (sample)")
# Revenue factor per month, oldest first. The latest month dips so trend insights have something to show.
_REVENUE_FACTORS = (1.00, 1.08, 1.15, 1.12, 1.20, 0.97)


def last_complete_month(today: date) -> date:
    first = today.replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def _months_back(end_month: date, count: int) -> list[date]:
    months = []
    year, month = end_month.year, end_month.month
    for _ in range(count):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(months))


def _rupees(value: float) -> int:
    """Round to whole rupees and return paise."""
    return int(round_half_up(Decimal(str(value)))) * 100


def demo_transactions(end_month: date, months: int = 6, seed: int = 2026) -> list[TransactionDraft]:
    rng = random.Random(seed)
    month_starts = _months_back(end_month, months)
    factors = list(_REVENUE_FACTORS[-months:]) if months <= len(_REVENUE_FACTORS) else [1.0] * months
    rows: list[TransactionDraft] = []
    order = 1000

    def add(day: date, description: str, category: str, txn_type: TransactionType, paise: int,
            counterparty: str = "", status: PaymentStatus = PaymentStatus.PAID) -> None:  # fmt: skip
        rows.append(TransactionDraft(day, description, category, txn_type, paise, counterparty, status))

    for index, start in enumerate(month_starts):
        last_day = calendar.monthrange(start.year, start.month)[1]
        on = lambda d: start.replace(day=min(d, last_day))  # noqa: E731
        factor = factors[index]
        is_last = index == len(month_starts) - 1

        # ~₹3.7 lakh of sales a month against ~₹3.1 lakh of costs: profitable, until the final month's dip.
        for n in range(10):
            order += 1
            customer = CUSTOMERS[n % len(CUSTOMERS)]
            category = "Service income" if n in (3, 6) else "Product sales"
            status = PaymentStatus.PENDING if n == 9 else PaymentStatus.PAID
            add(on(rng.randint(1, last_day)), f"Sale to {customer} – order #{order}", category,
                TransactionType.INCOME, _rupees(rng.uniform(28_000, 46_000) * factor), customer, status)  # fmt: skip

        add(on(5), "Shop rent", "Rent", TransactionType.EXPENSE, _rupees(45_000), "Sample Landlord")
        add(on(28), "Staff salaries", "Salaries", TransactionType.EXPENSE, _rupees(1_20_000), "Staff payroll")
        for n in range(3):
            add(on(3 + n * 9), f"Stock purchase – lot {index + 1}{'ABC'[n]}", "Stock purchases", TransactionType.EXPENSE,
                _rupees(rng.uniform(25_000, 45_000) * factor), "Sample Wholesale Supplier")  # fmt: skip
        add(on(12), "Electricity bill", "Utilities", TransactionType.EXPENSE, _rupees(rng.uniform(6_000, 9_000)), "Sample Power Co.")
        marketing = 60_000 if is_last else rng.uniform(8_000, 15_000)
        add(on(15), "Marketing campaign" if is_last else "Social media ads", "Marketing", TransactionType.EXPENSE,
            _rupees(marketing), "Sample Ad Agency")  # fmt: skip
        add(on(18), "Delivery charges", "Transport", TransactionType.EXPENSE, _rupees(rng.uniform(3_000, 7_000)), "Sample Transport Co.")
        add(on(2), "Accounting software subscription", "Software", TransactionType.EXPENSE, 2_999_00, "Sample Software Vendor")
        add(on(10), "Loan interest", "Finance costs", TransactionType.EXPENSE, _rupees(4_200), "Sample Bank")
        add(on(10), "Loan EMI – principal", "Loan", TransactionType.LOAN_REPAYMENT, _rupees(15_000), "Sample Bank")

        if index == 0:
            add(on(1), "Owner capital introduced", "Capital", TransactionType.OWNER_INVESTMENT, _rupees(2_00_000), "Owner")
            add(on(2), "Business loan disbursed", "Loan", TransactionType.LOAN_RECEIVED, _rupees(5_00_000), "Sample Bank")
        if index == 2:
            add(on(20), "Refund for damaged goods", "Product sales", TransactionType.REFUND_TO_CUSTOMER, _rupees(6_500), CUSTOMERS[1])
        if index == 3 % months:
            add(on(22), "POS billing machine", "Equipment", TransactionType.ASSET_PURCHASE, _rupees(85_000), "Sample Electronics")
            add(on(24), "Supplier refund – short delivery", "Stock purchases", TransactionType.REFUND_FROM_SUPPLIER,
                _rupees(4_200), "Sample Wholesale Supplier")  # fmt: skip
        if index in (1, 4):
            add(on(20), "GST paid", "Taxes", TransactionType.TAX_PAYMENT, _rupees(38_000), "Government")
        if is_last:
            add(on(25), "Owner drawings", "Drawings", TransactionType.OWNER_WITHDRAWAL, _rupees(30_000), "Owner")

    return sorted(rows, key=lambda r: (r.date, r.description))


def demo_invoices(today: date) -> list[tuple[InvoiceDraft, int, date]]:
    """(invoice, amount already paid in paise, payment date). Dates are relative to today."""
    d = lambda days: today - timedelta(days=days)  # noqa: E731
    return [
        (InvoiceDraft("INV-DEMO-001", CUSTOMERS[0], d(75), d(45), _rupees(48_000)), _rupees(48_000), d(50)),
        (InvoiceDraft("INV-DEMO-002", CUSTOMERS[1], d(60), d(30), _rupees(36_500)), _rupees(15_000), d(35)),
        (InvoiceDraft("INV-DEMO-003", CUSTOMERS[2], d(50), d(20), _rupees(52_000)), 0, d(0)),
        (InvoiceDraft("INV-DEMO-004", CUSTOMERS[3], d(20), d(-10), _rupees(27_800)), _rupees(10_000), d(5)),
        (InvoiceDraft("INV-DEMO-005", CUSTOMERS[0], d(5), d(-25), _rupees(31_200)), 0, d(0)),
    ]


def sample_csv(end_month: date, months: int = 4) -> str:
    """A realistic synthetic file (template column names) for trying the import flow."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TEMPLATE_HEADERS)
    for t in demo_transactions(end_month, months):
        writer.writerow(
            [
                t.date.strftime("%d/%m/%Y"), t.description, t.category, t.txn_type.label,
                rupees_text(t.amount_paise), t.counterparty, t.payment_status.label, "",
            ]
        )  # fmt: skip
    return buffer.getvalue()
