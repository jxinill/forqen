"""Demo Traders' economics stay realistic whatever day the demo data ends on.

The demo data always covers the twelve months up to "today", so every end date gives a different window. For every end
date from 16 Oct 2026 (when this was tuned) through one year ahead, the trailing net margin on revenue received must
stay between 5% and 10%, with the September pre-Diwali stock build-up and loss and realistic gross margins by product
line intact."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import pytest

from forqen.demo.profiles import DemoProfile, generate
from forqen.modules.finance.models import TransactionType as T

FIRST_END_DATE = date(2026, 10, 16)
END_DATES = [FIRST_END_DATE + timedelta(days=k) for k in range(367)]  # through 16 Oct 2027, both ends included


def net_margin(as_of: date) -> float:
    """Finance's definitions: revenue = income − refunds to customers; expenses = expenses (tax, loans, owner money and
    assets are not in profit)."""
    data = generate(DemoProfile.TRADERS, as_of)
    revenue = sum(t.amount_paise for t in data.transactions if t.txn_type is T.INCOME)
    revenue -= sum(t.amount_paise for t in data.transactions if t.txn_type is T.REFUND_TO_CUSTOMER)
    expenses = sum(t.amount_paise for t in data.transactions if t.txn_type is T.EXPENSE)
    expenses -= sum(t.amount_paise for t in data.transactions if t.txn_type is T.REFUND_FROM_SUPPLIER)
    return (revenue - expenses) / revenue * 100


@pytest.mark.slow
def test_the_trailing_net_margin_stays_between_5_and_10_percent_for_every_end_date():
    outside = [(d, round(m, 2)) for d in END_DATES if not 5 <= (m := net_margin(d)) <= 10]
    assert outside == []


def _monthly(as_of: date):
    data = generate(DemoProfile.TRADERS, as_of)
    purchases, net = defaultdict(int), defaultdict(int)
    for t in data.transactions:
        month = (t.date.year, t.date.month)
        if t.category == "Stock purchases":
            purchases[month] += t.amount_paise
        if t.txn_type is T.INCOME:
            net[month] += t.amount_paise
        elif t.txn_type is T.EXPENSE:
            net[month] -= t.amount_paise
    return purchases, net


@pytest.mark.parametrize("as_of", [date(2026, 10, 9), date(2026, 10, 16), date(2027, 10, 16)])
def test_september_still_builds_stock_before_diwali_and_shows_a_loss(as_of):
    purchases, net = _monthly(as_of)
    september, august = (as_of.year, 9), (as_of.year, 8)
    assert purchases[september] > purchases[august] * Decimal("1.2")  # a clear pre-Diwali build-up
    assert net[september] < 0  # paid for in September, sold in October and November


def test_gross_margins_by_product_line_stay_realistic():
    data = generate(DemoProfile.TRADERS, FIRST_END_DATE)
    category = {p.name: p.category for p in data.products}
    cost, quantity = defaultdict(int), defaultdict(Decimal)
    for x in data.purchases:
        for line in x.draft.lines:
            cost[line.product_name] += line.line_total_paise
            quantity[line.product_name] += line.quantity
    sales, cogs = defaultdict(int), defaultdict(Decimal)
    for order in data.orders:
        if order.draft.status.value == "completed":
            for line in order.draft.lines:
                sales[category[line.product_name]] += line.line_total_paise
                cogs[category[line.product_name]] += line.quantity * cost[line.product_name] / quantity[line.product_name]
    margins = {c: float(1 - cogs[c] / sales[c]) * 100 for c in sales}
    assert all(15 <= m <= 22.5 for m in margins.values()), margins
    assert margins["Cables & wires"] < margins["Lighting"] and margins["Cables & wires"] < margins["Fans"]  # by product type
