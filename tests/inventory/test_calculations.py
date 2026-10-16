"""Stock calculations: expected stock in every combination of counts, purchases, sales and adjustments, never-counted
products, variance and usage, weighted average cost, cost unknown, days of stock left, low and slow-moving stock."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import product as combinations

import pytest

from forqen.models.parties import Product, ProductKind, Unit
from forqen.modules.inventory import calculations as calc
from forqen.modules.inventory.calculations import Movement, MovementKind as K

D = Decimal
TODAY = date(2026, 10, 15)


def item(kind=ProductKind.BOTH, tracks=True, reorder=None, pid=1) -> Product:
    return Product(pid, f"Item {pid}", "", Unit.PIECE, "", None, "", False, kind, tracks, reorder)


def buy(day, qty, cost_each=100, seq=0):
    q = D(qty)
    return Movement(K.PURCHASE, day, q, seq, "", int(q * cost_each))


def sell(day, qty):
    return Movement(K.SALE, day, D(qty))


def adjust(day, change, seq=0):
    return Movement(K.ADJUSTMENT, day, D(change), seq)


def count(day, qty, seq=0):
    return Movement(K.COUNT, day, D(qty), seq)


def stock(movements, product=None, **kw):
    return calc.product_stock(product or item(), movements, TODAY, slow_moving_days=kw.pop("slow", 60), **kw)


# ---------------------------------------------------------------- expected stock


def test_no_records_means_unknown_not_zero():
    assert calc.expected_stock([]) is None
    s = stock([])
    assert s.expected is None and s.value_paise == 0 and calc.StockStatus.NOT_COUNTED in s.statuses


@pytest.mark.parametrize("has_count, has_purchase, has_sale, has_adjustment", list(combinations([False, True], repeat=4)))
def test_expected_stock_in_every_combination(has_count, has_purchase, has_sale, has_adjustment):
    """Count on 1 Sep (40), purchase on 5 Sep (+25), sale on 8 Sep (−7), adjustment on 9 Sep (−3)."""
    moves = []
    if has_count:
        moves.append(count(date(2026, 9, 1), 40))
    if has_purchase:
        moves.append(buy(date(2026, 9, 5), 25))
    if has_sale:
        moves.append(sell(date(2026, 9, 8), 7))
    if has_adjustment:
        moves.append(adjust(date(2026, 9, 9), -3))
    if has_count:
        expected = D(40) + (25 if has_purchase else 0) - (7 if has_sale else 0) - (3 if has_adjustment else 0)
    elif has_purchase:  # never counted: starts from zero at the first purchase
        expected = D(25) - (7 if has_sale else 0) - (3 if has_adjustment else 0)
    else:  # sales or adjustments alone: stock records never began
        expected = None
    assert calc.expected_stock(moves, TODAY) == expected


def test_movements_before_the_latest_count_are_replaced_by_it():
    moves = [count(date(2026, 8, 1), 10), buy(date(2026, 8, 3), 50), sell(date(2026, 8, 20), 30), count(date(2026, 9, 1), 25),
             sell(date(2026, 9, 2), 4)]  # fmt: skip
    assert calc.expected_stock(moves, TODAY) == D(21)


def test_same_day_movements_are_included_in_that_days_count():
    moves = [buy(date(2026, 9, 1), 10), count(date(2026, 9, 1), 30), sell(date(2026, 9, 1), 5)]
    assert calc.expected_stock(moves, TODAY) == D(30)  # the sale on the count's day is already in the count


def test_never_counted_ignores_sales_and_adjustments_before_the_first_purchase():
    moves = [sell(date(2026, 8, 1), 9), adjust(date(2026, 8, 2), -1), buy(date(2026, 8, 10), 12), sell(date(2026, 8, 11), 2)]
    rows = calc.timeline(moves, TODAY)
    assert [r.before_records for r in rows] == [True, True, False, False]
    assert calc.expected_stock(moves, TODAY) == D(10)
    assert stock(moves).records_start == date(2026, 8, 10)


def test_decimal_quantities_never_become_floats():
    moves = [buy(date(2026, 9, 1), "12.5"), sell(date(2026, 9, 2), "0.125"), adjust(date(2026, 9, 3), "-0.375")]
    result = calc.expected_stock(moves, TODAY)
    assert result == D("12.000") and isinstance(result, Decimal)


def test_future_movements_are_ignored():
    assert calc.expected_stock([buy(date(2026, 9, 1), 5), buy(TODAY + timedelta(days=1), 5)], TODAY) == D(5)


def test_timeline_has_a_running_balance():
    moves = [buy(date(2026, 9, 1), 20), sell(date(2026, 9, 2), 5), count(date(2026, 9, 3), 14), adjust(date(2026, 9, 4), 2)]
    assert [r.balance for r in calc.timeline(moves, TODAY)] == [D(20), D(15), D(14), D(16)]


# ---------------------------------------------------------------- variance and usage


def test_variance_is_counted_minus_expected_for_sold_and_tracked_products():
    moves = [count(date(2026, 9, 1), 40), sell(date(2026, 9, 5), 10), count(date(2026, 9, 30), 28)]
    s = stock(moves)
    [diff] = s.differences
    assert diff.expected == D(30) and diff.difference == D(-2) and not diff.is_usage


def test_a_first_count_has_nothing_to_compare_with():
    assert stock([count(date(2026, 9, 1), 40)]).differences == ()


def test_stock_items_show_usage_between_counts_not_variance():
    ingredient = item(ProductKind.STOCK)
    moves = [count(date(2026, 10, 1), 20), buy(date(2026, 10, 3), 50, 90), count(date(2026, 10, 8), 22)]
    s = stock(moves, ingredient)
    [diff] = s.differences
    assert diff.is_usage and diff.used == D(48) and diff.difference == D(-48)


def test_largest_variances_list_only_sold_and_tracked_products_and_usage_is_separate():
    trader_item = item(ProductKind.BOTH, pid=1)
    ingredient = item(ProductKind.STOCK, pid=2)
    s1 = stock([buy(date(2026, 9, 1), 30), count(date(2026, 10, 1), 27)], trader_item)
    s2 = stock([buy(date(2026, 9, 1), 30, 50), count(date(2026, 10, 10), 5)], ingredient)
    summary = calc.summarise([s1, s2], TODAY)
    assert [d.product_id for d in summary.largest_variances] == [1]
    assert [(p.id, used) for p, used, _ in summary.recent_usage] == [(2, D(25))]
    assert summary.has_unsold_stock_items


# ---------------------------------------------------------------- cost and value


def test_weighted_average_cost_and_value_in_paise():
    moves = [buy(date(2026, 9, 1), 10, 100), buy(date(2026, 9, 10), 30, 120)]  # (1000 + 3600) / 40 = 115 paise
    s = stock(moves)
    assert s.average_cost_paise == D(115) and s.value_paise == 4600 and isinstance(s.value_paise, int)


def test_value_is_rounded_half_up_to_the_paisa():
    moves = [buy(date(2026, 9, 1), 3, 0), Movement(K.PURCHASE, date(2026, 9, 1), D(3), 1, "", 100), sell(date(2026, 9, 2), 5)]
    # 100 paise for 6 units = 16.666…; 1 unit left = 16.67 → 17 paise
    assert stock(moves).value_paise == 17


def test_stock_without_any_purchase_cost_is_cost_unknown_and_excluded_from_totals():
    known = stock([buy(date(2026, 9, 1), 10, 100)], item(pid=1))
    unknown = stock([count(date(2026, 9, 1), 8)], item(pid=2))
    assert unknown.cost_unknown and calc.StockStatus.COST_UNKNOWN in unknown.statuses
    summary = calc.summarise([known, unknown], TODAY)
    assert summary.stock_value_paise == 1000 and summary.cost_unknown_products == 1 and summary.valued_products == 1


def test_stock_below_zero_is_flagged_and_worth_nothing():
    s = stock([buy(date(2026, 9, 1), 2), sell(date(2026, 9, 2), 5)])
    assert s.expected == D(-3) and s.value_paise == 0 and calc.StockStatus.BELOW_ZERO in s.statuses


# ---------------------------------------------------------------- days left, low and slow moving


def test_days_of_stock_left_is_an_estimate_from_the_last_30_days_of_sales():
    moves = [buy(date(2026, 9, 1), 100), sell(TODAY - timedelta(days=29), 15), sell(TODAY, 15)]  # 30 sold in 30 days
    assert stock(moves).days_left == D(70)  # 70 left ÷ 1 a day
    assert stock([buy(date(2026, 9, 1), 100), sell(TODAY - timedelta(days=30), 15)]).days_left is None  # outside the window


def test_no_days_left_without_sales_or_for_stock_items():
    assert stock([buy(date(2026, 9, 1), 100)]).days_left is None
    assert stock([buy(date(2026, 9, 1), 100), sell(TODAY, 3)], item(ProductKind.STOCK)).days_left is None


@pytest.mark.parametrize("reorder, expected_low", [(None, False), (D(10), True), (D(9), False), (D(0), False)])
def test_low_stock_only_against_the_products_own_reorder_level(reorder, expected_low):
    s = stock([buy(date(2026, 9, 1), 10)], item(reorder=reorder))
    assert s.low is expected_low and (calc.StockStatus.LOW in s.statuses) is expected_low


def test_slow_moving_needs_stock_no_recent_sales_and_enough_history():
    old = date(2026, 6, 1)
    assert stock([buy(old, 10), sell(TODAY - timedelta(days=61), 1)]).slow_moving
    assert not stock([buy(old, 10), sell(TODAY - timedelta(days=59), 1)]).slow_moving  # sold recently
    assert not stock([buy(TODAY - timedelta(days=20), 10)]).slow_moving  # stocked only recently
    assert not stock([buy(old, 1), sell(old, 1)]).slow_moving  # nothing on hand
    assert not stock([buy(old, 10)], item(ProductKind.STOCK)).slow_moving  # ingredients are never "slow moving"
    assert stock([buy(old, 10), sell(TODAY - timedelta(days=31), 1)], slow=30).slow_moving  # configurable


def test_dead_stock_value_is_the_value_of_slow_moving_products():
    slow = stock([buy(date(2026, 5, 1), 10, 250)], item(pid=1))
    fresh = stock([buy(date(2026, 5, 1), 10, 100), sell(TODAY, 1)], item(pid=2))
    summary = calc.summarise([slow, fresh], TODAY)
    assert summary.dead_stock_products == 1 and summary.dead_stock_value_paise == 2500


def test_sold_and_tracked_products_without_sales_data_have_no_expected_stock():
    s = stock([buy(date(2026, 9, 1), 10)], sales_available=False)
    assert s.expected is None and calc.StockStatus.SALES_UNAVAILABLE in s.statuses
    assert stock([buy(date(2026, 9, 1), 10)], item(ProductKind.STOCK), sales_available=False).expected == D(10)
