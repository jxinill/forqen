"""The synthetic demo data generator: deterministic, realistic, distinct per business, no test markers by default."""

from datetime import date

import pytest

from forqen.models.business import BusinessType
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.calculations import compute_totals, expense_breakdown, monthly_trend
from forqen.modules.finance.demo_profiles import DemoProfile, generate, profile_for
from forqen.modules.finance.models import Transaction, TransactionSource, TransactionType

AS_OF = date(2026, 10, 9)


def as_transactions(drafts):
    """Generator drafts as stored transactions, so the real calculation functions can run on them."""
    return [
        Transaction(i, d.date, d.description, d.category, d.txn_type, d.amount_paise, d.counterparty, d.payment_status,
                    TransactionSource.DEMO, True)  # fmt: skip
        for i, d in enumerate(drafts, start=1)
    ]


@pytest.fixture(scope="module", params=list(DemoProfile), ids=str)
def dataset(request):
    return generate(request.param, AS_OF)


def test_same_inputs_always_give_the_same_data(dataset):
    assert generate(dataset.profile, AS_OF) == dataset


def test_twelve_months_up_to_as_of_and_never_in_the_future(dataset):
    assert dataset.months == [date(2025, 11, 1), date(2025, 12, 1)] + [date(2026, m, 1) for m in range(1, 11)]
    assert max(t.date for t in dataset.transactions) <= AS_OF
    assert all(i.draft.issue_date <= AS_OF and (i.paid_paise == 0 or i.paid_on <= AS_OF) for i in dataset.invoices)


def test_money_is_integer_paise_and_invoices_are_consistent(dataset):
    assert all(isinstance(t.amount_paise, int) and t.amount_paise > 0 for t in dataset.transactions)
    for inv in dataset.invoices:
        assert isinstance(inv.draft.amount_paise, int) and 0 <= inv.paid_paise <= inv.draft.amount_paise
        assert inv.draft.due_date > inv.draft.issue_date


def test_deliberate_anomalies_are_found_by_the_real_rules(dataset):
    reasons = " ".join(a.reason for a in find_unusual_transactions(as_transactions(dataset.transactions)))
    assert "Same date, amount, type and counterparty" in reasons
    assert "median" in reasons


def test_no_test_markers_unless_asked(dataset):
    text = repr(dataset)
    assert "SENTINEL" not in text
    marked = generate(dataset.profile, AS_OF, include_sentinels=True)
    assert dataset.profile.sentinel in repr(marked)
    assert len(marked.transactions) == len(dataset.transactions) + 1 and len(marked.invoices) == len(dataset.invoices) + 1


def test_the_two_businesses_are_clearly_different():
    traders, kitchen = (compute_totals(as_transactions(generate(p, AS_OF).transactions)) for p in DemoProfile)
    assert traders.revenue_paise != kitchen.revenue_paise and traders.net_profit_paise != kitchen.net_profit_paise
    assert abs(traders.profit_margin_pct - kitchen.profit_margin_pct) > 3
    top = {p: [c.category for c in expense_breakdown(as_transactions(generate(p, AS_OF).transactions))[:3]] for p in DemoProfile}
    assert top[DemoProfile.TRADERS][0] == "Stock purchases" and "Stock purchases" not in top[DemoProfile.KITCHEN]
    assert "Platform commission" in [c.category for c in expense_breakdown(as_transactions(generate("kitchen", AS_OF).transactions))]


def test_traders_has_late_and_seriously_overdue_b2b_invoices_and_a_diwali_peak():
    data = generate(DemoProfile.TRADERS, AS_OF)
    overdue = [(AS_OF - i.draft.due_date).days for i in data.invoices if i.paid_paise < i.draft.amount_paise and i.draft.due_date < AS_OF]
    assert len(data.invoices) > 50 and len(overdue) >= 3 and max(overdue) > 90
    assert {(i.draft.due_date - i.draft.issue_date).days for i in data.invoices} <= {30, 45, 60}
    revenue = {m.month.month: m.revenue_paise for m in monthly_trend(as_transactions(data.transactions))}
    assert revenue[11] > revenue[7] * 1.3  # Diwali season vs monsoon


def test_kitchen_is_mostly_daily_takings_with_weekend_peaks_and_a_monsoon_dip():
    data = generate(DemoProfile.KITCHEN, AS_OF)
    daily = [t for t in data.transactions if t.description.startswith("Daily sales")]
    assert len(daily) > 600 and len(data.invoices) <= 8
    weekend = [t.amount_paise for t in daily if t.date.weekday() >= 5]
    weekday = [t.amount_paise for t in daily if t.date.weekday() < 5]
    assert sum(weekend) / len(weekend) > 1.4 * sum(weekday) / len(weekday)
    dine_in = {}
    for t in daily:
        dine_in[t.date.month] = dine_in.get(t.date.month, 0) + t.amount_paise
    assert dine_in[7] < 0.85 * dine_in[3]


def test_profile_follows_the_business_type():
    assert profile_for(BusinessType.FOOD_AND_HOSPITALITY) is DemoProfile.KITCHEN
    assert profile_for(BusinessType.WHOLESALE_TRADING) is DemoProfile.TRADERS
    assert profile_for("retail") is DemoProfile.TRADERS


def test_mid_month_anchor_keeps_the_current_month_partial():
    data = generate(DemoProfile.KITCHEN, date(2026, 3, 15))
    assert data.months[-1] == date(2026, 3, 1) and max(t.date for t in data.transactions) == date(2026, 3, 15)
    assert not [t for t in data.transactions if t.txn_type is TransactionType.INCOME and t.date > date(2026, 3, 15)]

