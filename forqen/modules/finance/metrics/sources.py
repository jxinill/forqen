"""Metric inputs derived from imported Finance AI records.

Every value carries a plain-English definition of where it came from, so the user can review the
source and period before using it. Values that cannot be derived honestly from the records are
reported as unavailable with a reason, never filled with a guess or a zero.

Imported records are INR. Using them with any other currency is refused, to avoid mixing currencies.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from forqen.errors import ValidationError

from ..calculations import InvoiceView, compute_totals
from ..models import PaymentStatus, Transaction, TransactionType

RECORDS_CURRENCY = lt("finance.metrics.sources.inr")
DAYS_PER_MONTH = Decimal("30.4375")  # 365.25 / 12

# Single source of truth: TransactionType.cash_direction (transfers between own accounts are neither).
CASH_IN_TYPES = frozenset(t for t in TransactionType if t.cash_direction == "in")
CASH_OUT_TYPES = frozenset(t for t in TransactionType if t.cash_direction == "out")
MARKETING_WORDS = ("marketing", "advert", "ads", "promotion", "campaign")


def rupees(paise: int) -> Decimal:
    return Decimal(paise) / 100


def check_currency(currency: str) -> None:
    if currency != RECORDS_CURRENCY:
        raise ValidationError(
            tr("finance.metrics.sources.your_imported_records_are_in_but", RECORDS_CURRENCY=RECORDS_CURRENCY, currency=currency)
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
    edges = ((tr("finance.metrics.sources.not_yet_due"), 0, 0), (tr("finance.metrics.sources.1_30_days_overdue"), 1, 30), (tr("finance.metrics.sources.31_60_days_overdue"), 31, 60),
             (tr("finance.metrics.sources.61_90_days_overdue"), 61, 90), (tr("finance.metrics.sources.over_90_days_overdue"), 91, 10**9))  # fmt: skip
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
        raise ValidationError(tr("finance.metrics.sources.the_period_end_date_is_before"))
    cogs_set, ad_set = frozenset(cogs_categories), frozenset(ad_categories)
    if cogs_set & ad_set:
        raise ValidationError(tr("finance.metrics.sources.a_category_cannot_be_both_cost"))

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
        unavailable["*"] = tr("finance.metrics.sources.no_imported_transactions_between", period=period)
    else:
        totals = compute_totals(in_period)
        put(("revenue", "total_revenue", "current_revenue", "current_sales"), rupees(totals.revenue_paise),
            tr("finance.metrics.sources.revenue_from_imported_records_income_refunds"))
        put(("current_expenses", "total_expenses"), rupees(totals.expenses_paise),
            tr("finance.metrics.sources.expenses_from_imported_records_expense_refun"))
        put(("net_profit",), rupees(totals.net_profit_paise), tr("finance.metrics.sources.net_profit_from_imported_records_revenue"))

        def expense_in(categories: frozenset[str]) -> Decimal:
            selected = [t for t in in_period if t.category in categories]
            return rupees(compute_totals(selected).expenses_paise)

        if cogs_set:
            cogs = expense_in(cogs_set)
            put(("cogs",), cogs, tr("finance.metrics.sources.expenses_in_categories_you_marked_as", cogs_set=', '.join(sorted(cogs_set))))
            put(("operating_expenses",), rupees(totals.expenses_paise) - cogs,
                tr("finance.metrics.sources.all_other_expenses_from_imported_records"))
        else:
            unavailable["cogs"] = unavailable["operating_expenses"] = tr("finance.metrics.sources.choose_which_categories_are_cost_of")
        if ad_set:
            put(("ad_spend",), expense_in(ad_set), tr("finance.metrics.sources.expenses_in_categories_you_marked_as_2", ad_set=', '.join(sorted(ad_set))))
        else:
            unavailable["ad_spend"] = tr("finance.metrics.sources.choose_which_categories_are_advertising_spen")

        income = [t for t in in_period if t.txn_type is TransactionType.INCOME]
        if income:
            put(("orders",), Decimal(len(income)), tr("finance.metrics.sources.number_of_income_transactions_each_counted"))
        customers = {t.counterparty.strip().lower() for t in income if t.counterparty.strip()}
        if customers:
            put(("unique_customers",), Decimal(len(customers)), tr("finance.metrics.sources.different_customer_names_on_income_transacti"))
        else:
            unavailable["unique_customers"] = tr("finance.metrics.sources.income_transactions_have_no_customer_names")

        paid = [t for t in in_period if t.payment_status is not PaymentStatus.PENDING]
        cash_in = sum(t.amount_paise for t in paid if t.txn_type in CASH_IN_TYPES)
        cash_out = sum(t.amount_paise for t in paid if t.txn_type in CASH_OUT_TYPES)
        cash_note = tr("finance.metrics.sources.transactions_not_marked_pending_transfers_be")
        put(("cash_inflows",), rupees(cash_in), tr("finance.metrics.sources.money_received", cash_note=cash_note))
        put(("cash_outflows",), rupees(cash_out), tr("finance.metrics.sources.money_paid_out", cash_note=cash_note))

        def paid_of(*types: TransactionType) -> int:
            return sum(t.amount_paise for t in paid if t.txn_type in types)

        put(("cash_from_customers",), rupees(paid_of(TransactionType.INCOME) - paid_of(TransactionType.REFUND_TO_CUSTOMER)),
            tr("finance.metrics.sources.income_received_minus_refunds_paid_to"))
        put(("cash_paid_operating",), rupees(paid_of(TransactionType.EXPENSE) - paid_of(TransactionType.REFUND_FROM_SUPPLIER)),
            tr("finance.metrics.sources.expenses_paid_minus_supplier_refunds_not"))
        put(("taxes_paid",), rupees(paid_of(TransactionType.TAX_PAYMENT)), tr("finance.metrics.sources.tax_payments_not_marked_pending"))

        months = Decimal((end - start).days + 1) / DAYS_PER_MONTH
        put(("months",), months.quantize(Decimal("0.01")), tr("finance.metrics.sources.length_of_the_period_in_months", value=(end - start).days + 1))
        put(("days_in_period",), Decimal((end - start).days + 1), tr("finance.metrics.sources.days_in_the_selected_period"))
        burn = (rupees(cash_out) - rupees(cash_in)) / months
        put(("monthly_net_burn",), burn.quantize(Decimal("0.01")),
            tr("finance.metrics.sources.cash_outflows_cash_inflows_months_zero"))

    if in_previous:
        prev = compute_totals(in_previous)
        prev_label = f"{prev_start:%d %b %Y} – {prev_end:%d %b %Y}"
        for key in ("previous_revenue", "previous_sales"):
            values[key] = ImportedValue(rupees(prev.revenue_paise), tr("finance.metrics.sources.revenue_in_the_previous_period_of", prev_label=prev_label))
        values["previous_expenses"] = ImportedValue(rupees(prev.expenses_paise), tr("finance.metrics.sources.expenses_in_the_previous_period_of", prev_label=prev_label))
    else:
        unavailable["previous_revenue"] = unavailable["previous_sales"] = unavailable["previous_expenses"] = (
            tr("finance.metrics.sources.no_imported_transactions_in_the_previous", prev_start=prev_start, prev_end=prev_end)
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
