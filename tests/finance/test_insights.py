from datetime import date

from forqen.modules.finance.calculations import (
    compute_totals,
    expense_breakdown,
    invoice_view,
    monthly_trend,
    receivables_summary,
)
from forqen.modules.finance.insights import InsightInput, InsightKind, RuleBasedInsightEngine
from forqen.modules.finance.models import Invoice, TransactionDraft, TransactionType as T

TODAY = date(2026, 10, 9)
ENGINE = RuleBasedInsightEngine()


def txn(day, txn_type, rupees, category="General"):
    return TransactionDraft(day, "x", category, txn_type, rupees * 100)


def run(txns, invoices=()):
    views = [invoice_view(i, TODAY) for i in invoices]
    data = InsightInput(compute_totals(txns), monthly_trend(txns), expense_breakdown(txns), receivables_summary(views), TODAY)
    return {i.rule: i for i in ENGINE.generate(data)}


def test_no_data_says_so():
    insights = run([])
    assert "data_available" in insights
    assert insights["data_available"].kind is InsightKind.INFO


def test_single_month_is_not_enough_for_comparisons():
    insights = run([txn(date(2026, 9, 3), T.INCOME, 100), txn(date(2026, 9, 4), T.EXPENSE, 50)])
    assert "month_on_month" in insights
    assert "found 1" in insights["month_on_month"].explanation


def test_current_month_is_excluded_from_comparisons():
    insights = run(
        [
            txn(date(2026, 9, 3), T.EXPENSE, 100),
            txn(date(2026, 10, 3), T.EXPENSE, 900),  # October 2026 is in progress
        ]
    )
    assert "expenses_mom" not in insights
    assert "month_on_month" in insights


def test_expense_increase_and_revenue_decline_are_detected_with_figures():
    insights = run(
        [
            txn(date(2026, 8, 5), T.INCOME, 100_000),
            txn(date(2026, 8, 6), T.EXPENSE, 50_000),
            txn(date(2026, 9, 5), T.INCOME, 80_000),
            txn(date(2026, 9, 6), T.EXPENSE, 60_000),
        ]
    )
    assert insights["expenses_mom"].kind is InsightKind.WARNING
    assert "20%" in insights["expenses_mom"].title
    assert "₹60,000" in insights["expenses_mom"].explanation and "₹50,000" in insights["expenses_mom"].explanation
    assert insights["revenue_mom"].kind is InsightKind.WARNING
    assert "declined 20%" in insights["revenue_mom"].title


def test_small_changes_do_not_produce_insights():
    insights = run(
        [
            txn(date(2026, 8, 5), T.INCOME, 100_000),
            txn(date(2026, 8, 6), T.EXPENSE, 50_000),
            txn(date(2026, 9, 5), T.INCOME, 105_000),
            txn(date(2026, 9, 6), T.EXPENSE, 52_000),
        ]
    )
    assert "expenses_mom" not in insights and "revenue_mom" not in insights


def test_revenue_streak_and_loss_months():
    insights = run(
        [
            txn(date(2026, 7, 5), T.INCOME, 300),
            txn(date(2026, 8, 5), T.INCOME, 200),
            txn(date(2026, 9, 5), T.INCOME, 100),
            txn(date(2026, 9, 6), T.EXPENSE, 150),
        ]
    )
    assert "revenue_streak" in insights
    assert insights["loss_months"].title == "Net loss in 1 of 3 complete months"


def test_category_concentration_and_uncategorised_share():
    insights = run(
        [
            txn(date(2026, 9, 1), T.EXPENSE, 700, "Rent"),
            txn(date(2026, 9, 2), T.EXPENSE, 100, "Utilities"),
            txn(date(2026, 9, 3), T.EXPENSE, 200, "Uncategorised"),
        ]
    )
    assert insights["category_concentration"].title == "Rent is 70% of your expenses"
    assert "uncategorised" in insights


def test_overdue_invoices_are_reported_and_paid_ones_are_not():
    invoices = [
        Invoice(1, "INV-1", "Alpha", date(2026, 8, 1), date(2026, 9, 1), 10_000_00, 0, False),
        Invoice(2, "INV-2", "Beta", date(2026, 8, 1), date(2026, 9, 20), 5_000_00, 1_000_00, False),
        Invoice(3, "INV-3", "Gamma", date(2026, 8, 1), date(2026, 9, 1), 5_000_00, 5_000_00, False),
    ]
    insight = run([], invoices)["overdue_invoices"]
    assert insight.title == "2 invoices are overdue"
    assert "₹14,000" in insight.explanation
    assert "INV-1" in insight.explanation  # the oldest
    assert "overdue_invoices" not in run([], invoices[2:])


def test_warnings_are_listed_first():
    data = InsightInput(
        compute_totals([txn(date(2026, 9, 1), T.EXPENSE, 100, "Rent")]),
        [], [], receivables_summary([]), TODAY,
    )  # fmt: skip
    kinds = [i.kind for i in ENGINE.generate(data)]
    assert kinds == sorted(kinds, key=lambda k: {"warning": 0, "positive": 1, "info": 2}[k.value])
