"""The synthetic demo data generator: deterministic, realistic, distinct per business, no test markers by default."""

from datetime import date

import pytest

from forqen.models.business import BusinessType
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.calculations import compute_totals, expense_breakdown, monthly_trend
from forqen.demo.profiles import DemoProfile, generate, profile_for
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
    # Diwali season vs monsoon. On 30-60 day credit, festive sales are paid in November and December; November is the
    # window's first month, so most of its payments are for invoices from before the window.
    assert max(revenue[11], revenue[12]) > revenue[7] * 1.3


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



# ------------------------------------------------------------------ sales orders, customers and products


def test_every_order_is_valid_and_invoices_equal_their_orders(dataset):
    assert dataset.orders and all(o.draft.validated() == o.draft for o in dataset.orders)  # totals equal their lines
    orders_by_invoice = {o.invoice_number: o.draft for o in dataset.orders if o.invoice_number}
    linked = [i for i in dataset.invoices if i.draft.invoice_number in orders_by_invoice]
    assert linked and all(orders_by_invoice[i.draft.invoice_number].total_paise == i.draft.amount_paise for i in linked)
    assert all(orders_by_invoice[i.draft.invoice_number].customer_name == i.draft.customer_name for i in linked)
    used = {line.product_name for o in dataset.orders for line in o.draft.lines}
    stocked = {line.product_name for x in dataset.purchases for line in x.draft.lines} | {c.product_name for c in dataset.counts}
    assert used | stocked == {p.name for p in dataset.products}  # every product is sold, stocked, or both
    named = {o.draft.customer_name for o in dataset.orders if o.draft.customer_name}
    assert named <= {c.name for c in dataset.customers}


def test_sales_booked_is_plausible_next_to_money_received(dataset):
    booked = sum(o.draft.total_paise for o in dataset.orders if o.draft.status.value == "completed")
    received = sum(t.amount_paise for t in dataset.transactions if t.txn_type is TransactionType.INCOME)
    assert 0.85 < booked / received < 1.15 and booked != received  # close, not identical


def test_traders_orders_are_b2b_with_lapsed_customers_and_a_diwali_spike():
    data = generate(DemoProfile.TRADERS, AS_OF)
    b2b = [o.draft for o in data.orders if o.invoice_number]
    assert len(b2b) > 60 and all(o.customer_name for o in b2b)
    counter = [o.draft for o in data.orders if o.draft.reference.startswith("CS-")]
    assert counter and all(not o.customer_name for o in counter)
    assert sum(o.total_paise for o in b2b) / len(b2b) > 5 * sum(o.total_paise for o in counter) / len(counter)
    last_order = {}
    for o in data.orders:
        last_order[o.draft.customer_name] = max(last_order.get(o.draft.customer_name, o.draft.order_date), o.draft.order_date)
    for lapsed in ("Sahyadri Interiors", "Om Sai Contractors"):
        assert (AS_OF - last_order[lapsed]).days > 150  # used to buy regularly, then stopped
    by_month = {}
    for o in data.orders:
        by_month[o.draft.order_date.month] = by_month.get(o.draft.order_date.month, 0) + o.draft.total_paise
    assert by_month[11] > 1.3 * by_month[7]  # Diwali season vs monsoon
    assert any(o.draft.status.value == "cancelled" for o in data.orders)
    categories = {p.category for p in data.products}
    assert {"Cables & wires", "Switches & sockets", "MCBs & protection", "Lighting", "Fans", "Pipes & fittings"} <= categories


def test_kitchen_orders_are_many_small_mostly_anonymous_with_weekend_peaks_and_a_monsoon_dip():
    data = generate(DemoProfile.KITCHEN, AS_OF)
    orders = [o.draft for o in data.orders]
    assert len(orders) > 5000
    assert sum(1 for o in orders if not o.customer_name) / len(orders) > 0.9
    channels = {o.channel.value for o in orders}
    assert {"counter", "delivery_platform"} <= channels
    counter = [o for o in orders if o.channel.value == "counter"]
    per_day = {}
    for o in counter:
        per_day[o.order_date] = per_day.get(o.order_date, 0) + o.total_paise
    weekend = [v for d, v in per_day.items() if d.weekday() >= 5]
    weekday = [v for d, v in per_day.items() if d.weekday() < 5]
    assert sum(weekend) / len(weekend) > 1.4 * sum(weekday) / len(weekday)
    july = sum(v for d, v in per_day.items() if d.month == 7)
    march = sum(v for d, v in per_day.items() if d.month == 3)
    assert july < 0.85 * march
    catering = [o for o in data.orders if o.invoice_number.startswith("SK-CAT")]
    assert catering and len(catering) == len([i for i in data.invoices if i.draft.invoice_number.startswith("SK-CAT")])
    assert {p.category for p in data.products} >= {"Thalis", "Biryanis", "Curries", "Breads", "Beverages"}


def test_sentinels_reach_sales_records_only_when_asked():
    for profile in DemoProfile:
        plain = generate(profile, AS_OF)
        marked = generate(profile, AS_OF, include_sentinels=True)
        assert "SENTINEL" not in repr((plain.orders, plain.customers, plain.products))
        assert profile.sentinel in repr(marked.orders) and profile.sentinel in repr(marked.customers)
        assert profile.sentinel in repr(marked.products)


def test_a_smaller_dataset_covers_fewer_months_and_is_cached():
    small = generate(DemoProfile.KITCHEN, AS_OF, months=3)
    assert small.months == [date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)]
    assert len(small.orders) < len(generate(DemoProfile.KITCHEN, AS_OF).orders) / 3
    assert all(o.draft.validated() == o.draft for o in small.orders)
    assert generate(DemoProfile.KITCHEN, AS_OF, months=3) is small  # generated once per process
    with pytest.raises(ValueError):
        generate(DemoProfile.KITCHEN, AS_OF, months=13)


def test_traders_has_a_few_realistic_stock_adjustments():
    from forqen.modules.inventory.models import AdjustmentDraft, AdjustmentReason

    data = generate(DemoProfile.TRADERS, AS_OF)
    assert 3 <= len(data.adjustments) <= 5
    reasons = {a.reason for a in data.adjustments}
    assert {AdjustmentReason.DAMAGED, AdjustmentReason.RETURNED_TO_SUPPLIER, AdjustmentReason.CORRECTION} <= reasons
    for a in data.adjustments:  # each one is a valid adjustment with a note, inside the window
        assert AdjustmentDraft(1, a.adjustment_date, a.change, a.reason, a.note).validated() and a.note
        assert min(t.date for t in data.transactions) <= a.adjustment_date <= AS_OF
