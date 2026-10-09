"""Metric inputs derived from imported Finance AI records.

Every value carries a plain-English definition of where it came from, so the user can review the
source and period before using it. Values that cannot be derived honestly from the records are
reported as unavailable with a reason, never filled with a guess or a zero.

Imported records are INR. Using them with any other currency is refused, to avoid mixing currencies.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from forqen.errors import ValidationError

from ..calculations import InvoiceView, compute_totals
from ..models import PaymentStatus, Transaction, TransactionType

RECORDS_CURRENCY = "INR"
DAYS_PER_MONTH = Decimal("30.4375")  # 365.25 / 12

CASH_IN_TYPES = frozenset({TransactionType.INCOME, TransactionType.REFUND_FROM_SUPPLIER,
                           TransactionType.OWNER_INVESTMENT, TransactionType.LOAN_RECEIVED})  # fmt: skip
CASH_OUT_TYPES = frozenset({TransactionType.EXPENSE, TransactionType.REFUND_TO_CUSTOMER, TransactionType.OWNER_WITHDRAWAL,
                            TransactionType.LOAN_REPAYMENT, TransactionType.ASSET_PURCHASE, TransactionType.TAX_PAYMENT})  # fmt: skip
MARKETING_WORDS = ("marketing", "advert", "ads", "promotion", "campaign")


def rupees(paise: int) -> Decimal:
    return Decimal(paise) / 100


def check_currency(currency: str) -> None:
    if currency != RECORDS_CURRENCY:
        raise ValidationError(
            f"Your imported records are in {RECORDS_CURRENCY}, but the calculator currency is {currency}. "
            f"Switch the currency to {RECORDS_CURRENCY} to use imported records, or enter values manually. "
            "Forqen does not convert currencies."
        )


def suggest_ad_categories(categories: Iterable[str]) -> list[str]:
    return [c for c in categories if any(word in c.lower() for word in MARKETING_WORDS)]


@dataclass(frozen=True)
class ImportedValue:
    value: Decimal
    definition: str


@dataclass(frozen=True)
class AgingBucket:
    label: str
    amount: Decimal
    count: int


@dataclass(frozen=True)
class ReceivablesAging:
    outstanding: Decimal
    overdue: Decimal
    buckets: tuple[AgingBucket, ...]
    open_invoices: int


@dataclass(frozen=True)
class PayablesSummary:
    pending_expenses: Decimal
    pending_count: int


@dataclass(frozen=True)
class ImportedFigures:
    start: date
    end: date
    previous_start: date
    previous_end: date
    values: dict[str, ImportedValue] = field(default_factory=dict)
    unavailable: dict[str, str] = field(default_factory=dict)
    receivables: ReceivablesAging | None = None
    payables: PayablesSummary | None = None
    transaction_count: int = 0
    currency: str = RECORDS_CURRENCY

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def period_label(self) -> str:
        return f"{self.start:%d %b %Y} – {self.end:%d %b %Y}"

    def get(self, key: str) -> ImportedValue | None:
        return self.values.get(key)


def previous_period(start: date, end: date) -> tuple[date, date]:
    """The period of equal length immediately before [start, end]."""
    length = (end - start).days + 1
    previous_end = start - timedelta(days=1)
    return previous_end - timedelta(days=length - 1), previous_end


def _aging(views: Sequence[InvoiceView]) -> ReceivablesAging:
    edges = (("Not yet due", 0, 0), ("1–30 days overdue", 1, 30), ("31–60 days overdue", 31, 60),
             ("61–90 days overdue", 61, 90), ("Over 90 days overdue", 91, 10**9))  # fmt: skip
    open_views = [v for v in views if v.outstanding_paise > 0]
    buckets = []
    for label, low, high in edges:
        inside = [v for v in open_views if low <= v.days_overdue <= high]
        buckets.append(AgingBucket(label, rupees(sum(v.outstanding_paise for v in inside)), len(inside)))
    return ReceivablesAging(
        outstanding=rupees(sum(v.outstanding_paise for v in open_views)),
        overdue=rupees(sum(v.outstanding_paise for v in open_views if v.days_overdue > 0)),
        buckets=tuple(buckets),
        open_invoices=len(open_views),
    )


def build_imported_figures(
    transactions: Sequence[Transaction],
    invoices: Sequence[InvoiceView],
    start: date,
    end: date,
    *,
    cogs_categories: Iterable[str] = (),
    ad_categories: Iterable[str] = (),
    currency: str = RECORDS_CURRENCY,
) -> ImportedFigures:
    check_currency(currency)
    if end < start:
        raise ValidationError("The period end date is before its start date.")
    cogs_set, ad_set = frozenset(cogs_categories), frozenset(ad_categories)
    if cogs_set & ad_set:
        raise ValidationError("A category cannot be both cost of goods sold and advertising.")

    period = f"{start:%d %b %Y} – {end:%d %b %Y}"
    prev_start, prev_end = previous_period(start, end)
    in_period = [t for t in transactions if start <= t.date <= end]
    in_previous = [t for t in transactions if prev_start <= t.date <= prev_end]
    values: dict[str, ImportedValue] = {}
    unavailable: dict[str, str] = {}

    def put(keys: Iterable[str], value: Decimal, definition: str) -> None:
        for key in keys:
            values[key] = ImportedValue(value, f"{definition} · {period}")

    if not in_period:
        unavailable["*"] = f"No imported transactions between {period}."
    else:
        totals = compute_totals(in_period)
        put(("revenue", "total_revenue", "current_revenue", "current_sales"), rupees(totals.revenue_paise),
            "Revenue from imported records (Income − Refunds to customers)")
        put(("current_expenses", "total_expenses"), rupees(totals.expenses_paise),
            "Expenses from imported records (Expense − Refunds from suppliers)")
        put(("net_profit",), rupees(totals.net_profit_paise), "Net profit from imported records (Revenue − Expenses)")

        def expense_in(categories: frozenset[str]) -> Decimal:
            selected = [t for t in in_period if t.category in categories]
            return rupees(compute_totals(selected).expenses_paise)

        if cogs_set:
            cogs = expense_in(cogs_set)
            put(("cogs",), cogs, f"Expenses in categories you marked as COGS ({', '.join(sorted(cogs_set))})")
            put(("operating_expenses",), rupees(totals.expenses_paise) - cogs,
                "All other expenses from imported records (total expenses − COGS categories)")
        else:
            unavailable["cogs"] = unavailable["operating_expenses"] = "Choose which categories are cost of goods sold."
        if ad_set:
            put(("ad_spend",), expense_in(ad_set), f"Expenses in categories you marked as advertising ({', '.join(sorted(ad_set))})")
        else:
            unavailable["ad_spend"] = "Choose which categories are advertising spend."

        income = [t for t in in_period if t.txn_type is TransactionType.INCOME]
        if income:
            put(("orders",), Decimal(len(income)), "Number of Income transactions (used as a stand-in for orders)")
        customers = {t.counterparty.strip().lower() for t in income if t.counterparty.strip()}
        if customers:
            put(("unique_customers",), Decimal(len(customers)), "Different customer names on Income transactions (approximate)")
        else:
            unavailable["unique_customers"] = "Income transactions have no customer names."

        paid = [t for t in in_period if t.payment_status is not PaymentStatus.PENDING]
        cash_in = sum(t.amount_paise for t in paid if t.txn_type in CASH_IN_TYPES)
        cash_out = sum(t.amount_paise for t in paid if t.txn_type in CASH_OUT_TYPES)
        cash_note = "transactions not marked Pending; transfers between own accounts excluded"
        put(("cash_inflows",), rupees(cash_in), f"Money received ({cash_note})")
        put(("cash_outflows",), rupees(cash_out), f"Money paid out ({cash_note})")

        def paid_of(*types: TransactionType) -> int:
            return sum(t.amount_paise for t in paid if t.txn_type in types)

        put(("cash_from_customers",), rupees(paid_of(TransactionType.INCOME) - paid_of(TransactionType.REFUND_TO_CUSTOMER)),
            "Income received minus refunds paid to customers (not marked Pending)")
        put(("cash_paid_operating",), rupees(paid_of(TransactionType.EXPENSE) - paid_of(TransactionType.REFUND_FROM_SUPPLIER)),
            "Expenses paid minus supplier refunds (not marked Pending)")
        put(("taxes_paid",), rupees(paid_of(TransactionType.TAX_PAYMENT)), "Tax payments (not marked Pending)")

        months = Decimal((end - start).days + 1) / DAYS_PER_MONTH
        put(("months",), months.quantize(Decimal("0.01")), f"Length of the period in months ({(end - start).days + 1} days)")
        put(("days_in_period",), Decimal((end - start).days + 1), "Days in the selected period")
        burn = (rupees(cash_out) - rupees(cash_in)) / months
        put(("monthly_net_burn",), burn.quantize(Decimal("0.01")),
            "(Cash outflows − Cash inflows) ÷ months. Zero or negative means cash is not falling")

    if in_previous:
        prev = compute_totals(in_previous)
        prev_label = f"{prev_start:%d %b %Y} – {prev_end:%d %b %Y}"
        for key in ("previous_revenue", "previous_sales"):
            values[key] = ImportedValue(rupees(prev.revenue_paise), f"Revenue in the previous period of equal length · {prev_label}")
        values["previous_expenses"] = ImportedValue(rupees(prev.expenses_paise), f"Expenses in the previous period of equal length · {prev_label}")
    else:
        unavailable["previous_revenue"] = unavailable["previous_sales"] = unavailable["previous_expenses"] = (
            f"No imported transactions in the previous period ({prev_start:%d %b %Y} – {prev_end:%d %b %Y})."
        )

    pending_expenses = [t for t in in_period if t.payment_status is PaymentStatus.PENDING and t.txn_type is TransactionType.EXPENSE]
    return ImportedFigures(
        start=start,
        end=end,
        previous_start=prev_start,
        previous_end=prev_end,
        values=values,
        unavailable=unavailable,
        receivables=_aging(invoices) if invoices else None,
        payables=PayablesSummary(rupees(sum(t.amount_paise for t in pending_expenses)), len(pending_expenses)),
        transaction_count=len(in_period),
    )


# ------------------------------------------------------------------ inventory data (future)


@dataclass(frozen=True)
class StockLevel:
    item: str
    units_on_hand: int
    days_since_last_sale: int | None
    days_out_of_stock: int


class InventoryDataSource(Protocol):
    """Implemented by the future Inventory AI module so these calculators can share its data."""

    def stock_levels(self, business_id: str) -> list[StockLevel] | None: ...


class NoInventoryData:
    def stock_levels(self, business_id: str) -> list[StockLevel] | None:
        return None
