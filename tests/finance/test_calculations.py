from datetime import date
from decimal import Decimal

import pytest

from forqen.modules.finance.calculations import (
    TransactionFilter,
    compute_totals,
    expense_breakdown,
    filter_transactions,
    invoice_view,
    monthly_trend,
    receivables_summary,
)
from forqen.modules.finance.models import Invoice, InvoiceStatus, TransactionDraft, TransactionType as T
from forqen.modules.finance.sample_data import demo_transactions

TODAY = date(2026, 10, 9)


def txn(day: date, txn_type: T, rupees: int, category: str = "General") -> TransactionDraft:
    return TransactionDraft(day, "x", category, txn_type, rupees * 100)


def test_revenue_expenses_and_profit_follow_type_rules():
    totals = compute_totals(
        [
            txn(date(2026, 7, 1), T.INCOME, 100_000),
            txn(date(2026, 7, 2), T.REFUND_TO_CUSTOMER, 5_000),
            txn(date(2026, 7, 3), T.EXPENSE, 60_000),
            txn(date(2026, 7, 4), T.REFUND_FROM_SUPPLIER, 2_000),
            # None of these are revenue or expenses:
            txn(date(2026, 7, 5), T.OWNER_INVESTMENT, 200_000),
            txn(date(2026, 7, 6), T.LOAN_RECEIVED, 500_000),
            txn(date(2026, 7, 7), T.LOAN_REPAYMENT, 15_000),
            txn(date(2026, 7, 8), T.ASSET_PURCHASE, 85_000),
            txn(date(2026, 7, 9), T.TAX_PAYMENT, 38_000),
            txn(date(2026, 7, 10), T.TRANSFER, 10_000),
            txn(date(2026, 7, 11), T.OWNER_WITHDRAWAL, 30_000),
        ]
    )
    assert totals.revenue_paise == 95_000_00
    assert totals.expenses_paise == 58_000_00
    assert totals.net_profit_paise == 37_000_00
    assert totals.profit_margin_pct == Decimal(37_000) * 100 / Decimal(95_000)  # exact Decimal, not a float
    assert totals.excluded_paise[T.LOAN_RECEIVED] == 500_000_00
    assert sum(totals.excluded_paise.values()) == 878_000_00
    assert totals.transaction_count == 11


def test_profit_margin_is_none_without_revenue_and_negative_for_loss():
    assert compute_totals([txn(TODAY, T.EXPENSE, 10)]).profit_margin_pct is None
    assert compute_totals([]).profit_margin_pct is None
    loss = compute_totals([txn(TODAY, T.INCOME, 100), txn(TODAY, T.EXPENSE, 150)])
    assert loss.net_profit_paise == -50_00
    assert loss.profit_margin_pct == pytest.approx(-50.0)


def test_monthly_trend_fills_gaps_in_order():
    rows = monthly_trend(
        [
            txn(date(2026, 9, 15), T.INCOME, 300),
            txn(date(2026, 6, 1), T.INCOME, 100),
            txn(date(2026, 6, 20), T.EXPENSE, 40),
        ]
    )
    assert [r.month for r in rows] == [date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1)]
    assert rows[0].net_profit_paise == 60_00
    assert rows[1].transaction_count == 0 and rows[1].revenue_paise == 0
    assert rows[3].revenue_paise == 300_00


def test_monthly_trend_crosses_year_boundary():
    rows = monthly_trend([txn(date(2025, 11, 5), T.INCOME, 1), txn(date(2026, 2, 5), T.INCOME, 1)])
    assert [r.label for r in rows] == ["Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026"]


def test_expense_breakdown_nets_supplier_refunds_and_sorts():
    rows = expense_breakdown(
        [
            txn(TODAY, T.EXPENSE, 600, "Rent"),
            txn(TODAY, T.EXPENSE, 300, "Stock"),
            txn(TODAY, T.REFUND_FROM_SUPPLIER, 100, "Stock"),
            txn(TODAY, T.INCOME, 5_000, "Sales"),
            txn(TODAY, T.ASSET_PURCHASE, 9_000, "Equipment"),
        ]
    )
    assert [(r.category, r.amount_paise) for r in rows] == [("Rent", 600_00), ("Stock", 200_00)]
    assert sum(r.share_pct for r in rows) == pytest.approx(100)
    assert rows[0].share_pct == pytest.approx(75)


def test_filters_by_date_range_category_and_type():
    data = [
        txn(date(2026, 6, 30), T.INCOME, 1, "Sales"),
        txn(date(2026, 7, 1), T.INCOME, 2, "Sales"),
        txn(date(2026, 7, 31), T.EXPENSE, 3, "Rent"),
        txn(date(2026, 8, 1), T.EXPENSE, 4, "Rent"),
    ]
    july = TransactionFilter(start=date(2026, 7, 1), end=date(2026, 7, 31))
    assert [t.amount_paise for t in filter_transactions(data, july)] == [200, 300]
    rent = TransactionFilter(categories=frozenset({"Rent"}))
    assert [t.amount_paise for t in filter_transactions(data, rent)] == [300, 400]
    income = TransactionFilter(types=frozenset({T.INCOME}))
    assert len(filter_transactions(data, income)) == 2


def _invoice(amount: int, paid: int, due: date, number: str = "INV-1") -> Invoice:
    return Invoice(1, number, "Customer", date(2026, 8, 1), due, amount * 100, paid * 100, False)


@pytest.mark.parametrize(
    ("amount", "paid", "due", "status", "outstanding", "days_overdue", "partial"),
    [
        (1000, 1000, date(2026, 9, 1), InvoiceStatus.PAID, 0, 0, False),
        (1000, 0, date(2026, 10, 30), InvoiceStatus.UNPAID, 1000, 0, False),
        (1000, 400, date(2026, 10, 30), InvoiceStatus.PARTIALLY_PAID, 600, 0, True),
        (1000, 0, date(2026, 10, 1), InvoiceStatus.OVERDUE, 1000, 8, False),
        (1000, 250, date(2026, 9, 9), InvoiceStatus.OVERDUE, 750, 30, True),
        (1000, 0, TODAY, InvoiceStatus.UNPAID, 1000, 0, False),  # due today is not yet overdue
    ],
)
def test_invoice_status_and_balances(amount, paid, due, status, outstanding, days_overdue, partial):
    view = invoice_view(_invoice(amount, paid, due), TODAY)
    assert view.status is status
    assert view.outstanding_paise == outstanding * 100
    assert view.days_overdue == days_overdue
    assert view.is_partially_paid is partial


def test_invoice_balance_never_goes_negative():
    assert invoice_view(_invoice(1000, 1200, date(2026, 9, 1)), TODAY).outstanding_paise == 0


def test_receivables_summary_totals_outstanding_and_overdue():
    views = [
        invoice_view(_invoice(1000, 1000, date(2026, 9, 1), "A"), TODAY),  # paid
        invoice_view(_invoice(2000, 500, date(2026, 9, 1), "B"), TODAY),  # overdue 1500, 38 days
        invoice_view(_invoice(3000, 0, date(2026, 10, 2), "C"), TODAY),  # overdue 3000, 7 days
        invoice_view(_invoice(4000, 1000, date(2026, 11, 1), "D"), TODAY),  # partial, not due
    ]
    summary = receivables_summary(views)
    assert summary.outstanding_paise == (1500 + 3000 + 3000) * 100
    assert summary.overdue_paise == 4500 * 100
    assert summary.overdue_count == 2
    assert summary.open_count == 3
    assert summary.partially_paid_count == 2
    assert summary.oldest_overdue.invoice.invoice_number == "B"


def test_synthetic_six_month_dataset_reconciles():
    data = demo_transactions(date(2026, 9, 1), months=6)
    rows = monthly_trend(data)
    assert len(rows) == 6 and rows[0].month == date(2026, 4, 1)
    totals = compute_totals(data)
    assert sum(r.revenue_paise for r in rows) == totals.revenue_paise
    assert sum(r.expenses_paise for r in rows) == totals.expenses_paise
    assert T.OWNER_INVESTMENT in totals.excluded_paise and T.LOAN_RECEIVED in totals.excluded_paise
    assert sum(r.amount_paise for r in expense_breakdown(data)) == totals.expenses_paise
