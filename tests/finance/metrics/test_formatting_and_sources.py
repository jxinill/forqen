from datetime import date
from decimal import Decimal

import pytest

from forqen.errors import ValidationError
from forqen.modules.finance.calculations import invoice_view
from forqen.modules.finance.metrics.formatting import Formatter, Unit
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.metrics.sources import (
    build_imported_figures,
    check_currency,
    previous_period,
    suggest_ad_categories,
)
from forqen.modules.finance.models import (
    Invoice,
    PaymentStatus,
    Transaction,
    TransactionSource,
    TransactionType as T,
)

TODAY = date(2026, 10, 9)


# ------------------------------------------------------------------ formatting


@pytest.mark.parametrize(
    ("currency", "value", "unit", "expected"),
    [
        ("INR", Decimal("1234567.891"), Unit.MONEY, "₹12,34,567.89"),
        ("USD", Decimal("1234567.891"), Unit.MONEY, "$1,234,567.89"),
        ("EUR", Decimal("-50"), Unit.MONEY, "−€50"),  # whole units: no paise to show
        ("INR", Decimal("12.345"), Unit.PERCENT, "12.35%"),
        ("INR", Decimal("3.5"), Unit.MULTIPLE, "3.50x"),
        ("INR", Decimal("1.2"), Unit.RATIO, "1.20"),
        ("INR", Decimal("59.999"), Unit.DAYS, "60.0 days"),
        ("INR", Decimal("12.04"), Unit.MONTHS, "12.0 months"),
        ("INR", Decimal("333.3333"), Unit.UNITS, "333.33 units"),
        ("INR", Decimal("-0.001"), Unit.MONEY, "₹0"),  # rounds to zero: no "negative zero"
    ],
)
def test_consistent_precision_and_currency_formatting(currency, value, unit, expected):
    assert Formatter(currency).value(value, unit) == expected


def test_unknown_currency_is_rejected():
    with pytest.raises(ValueError):
        Formatter("XYZ")
    with pytest.raises(ValidationError):
        MetricsService.calculate("roas", {"attributed_revenue": 1, "ad_spend": 1}, currency="XYZ")


def test_results_use_the_selected_currency():
    result = MetricsService.calculate("cpc", {"ad_spend": 1000, "clicks": 400}, currency="USD")
    assert result.display == "$2.50"


# ------------------------------------------------------------------ imported records


def txn(day, txn_type, rupees, category="General", counterparty="", status=PaymentStatus.PAID):
    return Transaction(0, day, "x", category, txn_type, rupees * 100, counterparty, status, TransactionSource.IMPORT, False)


RECORDS = [
    # Previous period (Jun 2026) for a July period
    txn(date(2026, 6, 10), T.INCOME, 80_000, "Sales", "Alpha"),
    txn(date(2026, 6, 12), T.EXPENSE, 30_000, "Stock"),
    # July 2026
    txn(date(2026, 7, 2), T.INCOME, 50_000, "Sales", "Alpha"),
    txn(date(2026, 7, 5), T.INCOME, 30_000, "Sales", "beta "),
    txn(date(2026, 7, 6), T.INCOME, 20_000, "Sales", "Alpha", PaymentStatus.PENDING),
    txn(date(2026, 7, 8), T.REFUND_TO_CUSTOMER, 5_000, "Sales", "Alpha"),
    txn(date(2026, 7, 9), T.EXPENSE, 40_000, "Stock"),
    txn(date(2026, 7, 10), T.REFUND_FROM_SUPPLIER, 2_000, "Stock"),
    txn(date(2026, 7, 11), T.EXPENSE, 10_000, "Marketing"),
    txn(date(2026, 7, 12), T.EXPENSE, 15_000, "Rent", status=PaymentStatus.PENDING),
    txn(date(2026, 7, 13), T.OWNER_INVESTMENT, 100_000, "Capital"),
    txn(date(2026, 7, 14), T.LOAN_REPAYMENT, 8_000, "Loan"),
    txn(date(2026, 7, 15), T.TRANSFER, 70_000, "Bank"),
    txn(date(2026, 7, 16), T.TAX_PAYMENT, 3_000, "Taxes"),
]


def figures(**kw):
    return build_imported_figures(RECORDS, [], date(2026, 7, 1), date(2026, 7, 31), **kw)


def value(f, key):
    return f.get(key).value


def test_revenue_expenses_and_profit_follow_finance_rules():
    f = figures()
    assert value(f, "revenue") == 95_000  # 50k + 30k + 20k − 5k refund
    assert value(f, "current_expenses") == 63_000  # 40k + 10k + 15k − 2k supplier refund
    assert value(f, "net_profit") == 32_000
    assert "01 Jul 2026 – 31 Jul 2026" in f.get("revenue").definition


def test_previous_period_has_equal_length_and_is_reported():
    assert previous_period(date(2026, 7, 1), date(2026, 7, 31)) == (date(2026, 5, 31), date(2026, 6, 30))
    assert previous_period(date(2026, 3, 1), date(2026, 3, 1)) == (date(2026, 2, 28), date(2026, 2, 28))
    f = figures()
    assert value(f, "previous_revenue") == 80_000 and value(f, "previous_expenses") == 30_000
    assert "31 May 2026 – 30 Jun 2026" in f.get("previous_revenue").definition


def test_missing_previous_period_is_unavailable_not_zero():
    f = build_imported_figures(RECORDS, [], date(2026, 6, 1), date(2026, 6, 30))
    assert f.get("previous_revenue") is None
    assert "No imported transactions in the previous period" in f.unavailable["previous_revenue"]


def test_cogs_and_ad_spend_need_category_choices():
    f = figures()
    assert f.get("cogs") is None and f.get("ad_spend") is None
    assert "cost of goods sold" in f.unavailable["cogs"]
    f = figures(cogs_categories=["Stock"], ad_categories=["Marketing"])
    assert value(f, "cogs") == 38_000  # 40k − 2k supplier refund
    assert value(f, "operating_expenses") == 25_000
    assert value(f, "ad_spend") == 10_000
    with pytest.raises(ValidationError, match="both"):
        figures(cogs_categories=["Stock"], ad_categories=["Stock"])


def test_orders_and_customers_are_labelled_approximations():
    f = figures()
    assert value(f, "orders") == 3
    assert value(f, "unique_customers") == 2  # "Alpha" and "beta " (case/space-insensitive)
    assert "stand-in" in f.get("orders").definition and "approximate" in f.get("unique_customers").definition


def test_cash_figures_exclude_pending_and_transfers():
    f = figures()
    # in: 50k + 30k income + 2k supplier refund + 100k owner investment (pending 20k income excluded)
    assert value(f, "cash_inflows") == 182_000
    # out: 40k + 10k expenses + 5k refund + 8k loan + 3k tax (pending 15k rent and 70k transfer excluded)
    assert value(f, "cash_outflows") == 66_000
    assert value(f, "cash_from_customers") == 75_000
    assert value(f, "cash_paid_operating") == 48_000
    assert value(f, "taxes_paid") == 3_000
    assert value(f, "monthly_net_burn") < 0  # cash grew
    assert value(f, "days_in_period") == 31
    assert f.payables.pending_expenses == 15_000 and f.payables.pending_count == 1


def test_imported_values_drive_metrics_consistently():
    f = figures(cogs_categories=["Stock"])
    raw = {k: f.get(k).value for k in ("revenue", "cogs")}
    assert MetricsService.calculate("gross_profit", raw).value == 57_000
    burn = MetricsService.calculate("cash_runway", {"available_cash": 500000, "monthly_net_burn": value(f, "monthly_net_burn")})
    assert burn.status.value == "not_applicable"


def test_currency_mismatch_with_imported_records_is_refused():
    with pytest.raises(ValidationError, match="does not convert currencies"):
        check_currency("USD")
    with pytest.raises(ValidationError):
        figures(currency="EUR")


def test_empty_period_marks_everything_unavailable():
    f = build_imported_figures(RECORDS, [], date(2026, 1, 1), date(2026, 1, 31))
    assert f.get("revenue") is None and "*" in f.unavailable
    with pytest.raises(ValidationError, match="before its start"):
        build_imported_figures(RECORDS, [], date(2026, 2, 1), date(2026, 1, 1))


def test_receivables_aging_buckets():
    invoices = [
        Invoice(1, "A", "x", date(2026, 9, 1), date(2026, 10, 30), 1_000_00, 0, False),  # not yet due
        Invoice(2, "B", "x", date(2026, 8, 1), date(2026, 9, 20), 2_000_00, 500_00, False),  # 19 days overdue
        Invoice(3, "C", "x", date(2026, 5, 1), date(2026, 6, 1), 3_000_00, 0, False),  # 130 days overdue
        Invoice(4, "D", "x", date(2026, 5, 1), date(2026, 6, 1), 4_000_00, 4_000_00, False),  # paid
    ]
    f = build_imported_figures(RECORDS, [invoice_view(i, TODAY) for i in invoices], date(2026, 7, 1), date(2026, 7, 31))
    aging = f.receivables
    assert aging.outstanding == 5_500 and aging.overdue == 4_500 and aging.open_invoices == 3
    amounts = {b.label: b.amount for b in aging.buckets}
    assert amounts["Not yet due"] == 1_000 and amounts["1–30 days overdue"] == 1_500 and amounts["Over 90 days overdue"] == 3_000


def test_ad_category_suggestions():
    assert suggest_ad_categories(["Rent", "Marketing", "Google Ads", "Salaries"]) == ["Marketing", "Google Ads"]
