"""Financial calculations. Pure functions: no database, no UI, fully unit-tested.

Rules (also shown in the app under "How these numbers are calculated"):
* Revenue  = Income − Refunds to customers
* Expenses = Expense − Refunds from suppliers
* Net profit (or loss) = Revenue − Expenses
* Profit margin = Net profit ÷ Revenue × 100, shown only when revenue is above zero
* Owner investment/withdrawal, loans, asset purchases, tax payments and transfers are
  excluded from profit and reported separately.
* Every recorded transaction counts on its date, whatever its payment status.
* Invoices are not revenue. They only drive receivables (outstanding and overdue).
"""

from __future__ import annotations

from forqen.i18n import tr

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.models.money import percent

from .models import DEFAULT_CATEGORY, Invoice, InvoiceStatus, ProfitEffect, TransactionType


class TransactionLike(Protocol):
    date: date
    category: str
    txn_type: TransactionType
    amount_paise: int


# --------------------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TransactionFilter:
    start: date | None = None
    end: date | None = None
    categories: frozenset[str] = frozenset()  # empty = all categories
    types: frozenset[TransactionType] = frozenset()  # empty = all types

    def matches(self, txn: TransactionLike) -> bool:
        if self.start and txn.date < self.start:
            return False
        if self.end and txn.date > self.end:
            return False
        if self.categories and txn.category not in self.categories:
            return False
        return not (self.types and txn.txn_type not in self.types)


def filter_transactions[T: TransactionLike](txns: Iterable[T], flt: TransactionFilter) -> list[T]:
    return [t for t in txns if flt.matches(t)]


# --------------------------------------------------------------------------------------
# Profit and loss totals
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Totals:
    income_paise: int = 0
    refunds_to_customers_paise: int = 0
    expense_paise: int = 0
    refunds_from_suppliers_paise: int = 0
    excluded_paise: dict[TransactionType, int] = field(default_factory=dict)
    transaction_count: int = 0

    @property
    def revenue_paise(self) -> int:
        return self.income_paise - self.refunds_to_customers_paise

    @property
    def expenses_paise(self) -> int:
        return self.expense_paise - self.refunds_from_suppliers_paise

    @property
    def net_profit_paise(self) -> int:
        return self.revenue_paise - self.expenses_paise

    @property
    def profit_margin_pct(self) -> Decimal | None:
        """Exact (not rounded): net profit as a percentage of revenue."""
        if self.revenue_paise <= 0:
            return None
        return percent(self.net_profit_paise, self.revenue_paise)


def compute_totals(txns: Iterable[TransactionLike]) -> Totals:
    buckets: dict[ProfitEffect, int] = defaultdict(int)
    excluded: dict[TransactionType, int] = defaultdict(int)
    count = 0
    for txn in txns:
        count += 1
        effect = txn.txn_type.effect
        if effect is ProfitEffect.EXCLUDED:
            excluded[txn.txn_type] += txn.amount_paise
        else:
            buckets[effect] += txn.amount_paise
    return Totals(
        income_paise=buckets[ProfitEffect.REVENUE],
        refunds_to_customers_paise=buckets[ProfitEffect.REVENUE_REDUCTION],
        expense_paise=buckets[ProfitEffect.EXPENSE],
        refunds_from_suppliers_paise=buckets[ProfitEffect.EXPENSE_REDUCTION],
        excluded_paise=dict(excluded),
        transaction_count=count,
    )


# --------------------------------------------------------------------------------------
# Monthly trend
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MonthlyRow:
    month: date  # first day of the month
    revenue_paise: int
    expenses_paise: int
    transaction_count: int

    @property
    def net_profit_paise(self) -> int:
        return self.revenue_paise - self.expenses_paise

    @property
    def label(self) -> str:
        return self.month.strftime("%b %Y")


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def monthly_trend(txns: Iterable[TransactionLike]) -> list[MonthlyRow]:
    """One row per calendar month from the first to the last transaction, gaps included."""
    by_month: dict[date, list[TransactionLike]] = defaultdict(list)
    for txn in txns:
        by_month[_month_start(txn.date)].append(txn)
    if not by_month:
        return []

    rows: list[MonthlyRow] = []
    month, last = min(by_month), max(by_month)
    while month <= last:
        totals = compute_totals(by_month.get(month, []))
        rows.append(MonthlyRow(month, totals.revenue_paise, totals.expenses_paise, totals.transaction_count))
        month = _next_month(month)
    return rows


# --------------------------------------------------------------------------------------
# Expense breakdown
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CategoryRow:
    category: str
    amount_paise: int
    share_pct: Decimal  # exact


def expense_breakdown(txns: Iterable[TransactionLike]) -> list[CategoryRow]:
    """Net expenses per category (Expense − Refunds from suppliers), largest first."""
    per_category: dict[str, int] = defaultdict(int)
    for txn in txns:
        category = txn.category or DEFAULT_CATEGORY
        if txn.txn_type.effect is ProfitEffect.EXPENSE:
            per_category[category] += txn.amount_paise
        elif txn.txn_type.effect is ProfitEffect.EXPENSE_REDUCTION:
            per_category[category] -= txn.amount_paise

    positive = {k: v for k, v in per_category.items() if v > 0}
    total = sum(positive.values())
    rows = [CategoryRow(k, v, percent(v, total)) for k, v in positive.items()]
    return sorted(rows, key=lambda r: (-r.amount_paise, r.category))


# --------------------------------------------------------------------------------------
# Invoices and receivables
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class InvoiceView:
    invoice: Invoice
    outstanding_paise: int
    status: InvoiceStatus
    days_overdue: int
    is_partially_paid: bool

    @property
    def status_label(self) -> str:
        if self.status is InvoiceStatus.OVERDUE and self.is_partially_paid:
            return tr("finance.calculations.overdue_part_paid")
        return self.status.label


def invoice_view(invoice: Invoice, today: date) -> InvoiceView:
    """Derive balance and status. Status is never stored, so it cannot disagree with the numbers."""
    outstanding = max(invoice.amount_paise - invoice.paid_paise, 0)
    partially_paid = 0 < invoice.paid_paise < invoice.amount_paise
    if outstanding == 0:
        status, days_overdue = InvoiceStatus.PAID, 0
    elif invoice.due_date < today:
        status, days_overdue = InvoiceStatus.OVERDUE, (today - invoice.due_date).days
    elif partially_paid:
        status, days_overdue = InvoiceStatus.PARTIALLY_PAID, 0
    else:
        status, days_overdue = InvoiceStatus.UNPAID, 0
    return InvoiceView(invoice, outstanding, status, days_overdue, partially_paid)


@dataclass(frozen=True)
class ReceivablesSummary:
    outstanding_paise: int
    overdue_paise: int
    open_count: int
    overdue_count: int
    partially_paid_count: int
    oldest_overdue: InvoiceView | None

    @property
    def has_invoices(self) -> bool:
        return self.open_count > 0


def receivables_summary(views: Sequence[InvoiceView]) -> ReceivablesSummary:
    open_views = [v for v in views if v.outstanding_paise > 0]
    overdue = [v for v in open_views if v.status is InvoiceStatus.OVERDUE]
    return ReceivablesSummary(
        outstanding_paise=sum(v.outstanding_paise for v in open_views),
        overdue_paise=sum(v.outstanding_paise for v in overdue),
        open_count=len(open_views),
        overdue_count=len(overdue),
        partially_paid_count=sum(1 for v in open_views if v.is_partially_paid),
        oldest_overdue=max(overdue, key=lambda v: v.days_overdue, default=None),
    )
