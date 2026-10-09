"""Every metric formula, verified against values computed independently with exact fractions."""

from fractions import Fraction as F

import pytest

from forqen.modules.finance.metrics.catalog import METRICS, METRICS_BY_KEY, get_metric, metrics_in
from forqen.modules.finance.metrics.engine import Category, Status, evaluate

BOTH_CONFIRMED = {"same_customers": True, "margin_basis": True}

# metric key -> (inputs, independently computed expected value)
CASES = {
    # Advertising & Marketing
    "roas": ({"attributed_revenue": 35000, "ad_spend": 10000}, F(35000, 10000)),
    "acos": ({"ad_spend": 10000, "attributed_revenue": 40000}, F(10000, 40000) * 100),
    "cpa": ({"ad_spend": 10000, "conversions": 40}, F(10000, 40)),
    "cpc": ({"ad_spend": 10000, "clicks": 2000}, F(10000, 2000)),
    "cpm": ({"ad_spend": 10000, "impressions": 500000}, F(10000, 500000) * 1000),
    "ctr": ({"clicks": 2000, "impressions": 500000}, F(2000, 500000) * 100),
    "conversion_rate": ({"conversions": 40, "clicks": 2000}, F(40, 2000) * 100),
    "ad_spend_share": ({"ad_spend": 10000, "total_revenue": 200000}, F(10000, 200000) * 100),
    "cost_per_lead": ({"ad_spend": 10000, "leads": 125}, F(10000, 125)),
    "lead_to_customer": ({"customers_acquired": 25, "leads": 125}, F(25, 125) * 100),
    # Finance & Profitability
    "gross_profit": ({"revenue": 100000, "cogs": 60000}, F(40000)),
    "gross_margin": ({"revenue": 100000, "cogs": 60000}, F(40)),
    "operating_profit": ({"revenue": 100000, "cogs": 60000, "operating_expenses": 25000}, F(15000)),
    "net_profit": ({"revenue": 100000, "cogs": 60000, "operating_expenses": 25000, "interest_expense": 2000,
                    "tax_expense": 3000, "other_expenses": 1000}, F(9000)),
    "net_margin": ({"net_profit": 9000, "revenue": 100000}, F(9)),
    "expense_ratio": ({"selected_expenses": 30000, "revenue": 100000}, F(30)),
    "revenue_growth": ({"current_revenue": 120000, "previous_revenue": 100000}, F(20)),
    "expense_growth": ({"current_expenses": 45000, "previous_expenses": 50000}, F(-10)),
    "break_even_units": ({"fixed_costs": 50000, "price_per_unit": 500, "variable_cost_per_unit": 300}, F(250)),
    "break_even_revenue": ({"fixed_costs": 50000, "price_per_unit": 500, "variable_cost_per_unit": 300}, F(50000) / F(200, 500)),
    "roi": ({"investment_gain": 150000, "investment_cost": 100000}, F(50)),
    "roe": ({"net_profit": 200000, "average_equity": 1000000}, F(20)),
    "roa": ({"net_profit": 200000, "average_total_assets": 2500000}, F(8)),
    # Sales & Growth
    "aov": ({"revenue": 250000, "orders": 500}, F(500)),
    "revenue_per_customer": ({"revenue": 250000, "unique_customers": 200}, F(1250)),
    "sales_growth": ({"current_sales": 90000, "previous_sales": 100000}, F(-10)),
    "average_selling_price": ({"revenue": 250000, "units_sold": 1000}, F(250)),
    # Customer Acquisition & Retention
    "cac": ({"acquisition_costs": 60000, "new_customers": 40}, F(1500)),
    "repeat_purchase_rate": ({"repeat_customers": 30, "cohort_customers": 120}, F(25)),
    "retention_rate": ({"customers_start": 200, "customers_end": 210, "new_customers_period": 30}, F(180, 200) * 100),
    "churn_rate": ({"customers_lost": 20, "customers_start": 200}, F(10)),
    "ltv": ({"average_order_value": 800, "purchases_per_year": 4, "customer_lifespan_years": 3, "gross_margin_pct": 40},
            F(800 * 4 * 3 * 40, 100)),
    "ltv_cac_ratio": ({"ltv": 3840, "cac": 1500}, F(3840, 1500)),
    "cac_payback": ({"cac": 1500, "monthly_gross_profit_per_customer": 250}, F(6)),
    # Cash Flow & Liquidity
    "net_cash_flow": ({"cash_inflows": 300000, "cash_outflows": 350000}, F(-50000)),
    "operating_cash_flow": ({"cash_from_customers": 280000, "cash_paid_operating": 230000, "taxes_paid": 10000}, F(40000)),
    "monthly_burn": ({"cash_inflows": 300000, "cash_outflows": 360000, "months": 3}, F(20000)),
    "cash_runway": ({"available_cash": 240000, "monthly_net_burn": 20000}, F(12)),
    "current_ratio": ({"current_assets": 500000, "current_liabilities": 250000}, F(2)),
    "quick_ratio": ({"cash_and_equivalents": 100000, "marketable_securities": 50000, "accounts_receivable": 150000,
                     "current_liabilities": 250000}, F(300000, 250000)),
    "working_capital": ({"current_assets": 500000, "current_liabilities": 250000}, F(250000)),
    "dso": ({"average_receivables": 120000, "credit_sales": 730000, "days_in_period": 365}, F(120000, 730000) * 365),
    "dpo": ({"average_payables": 50000, "purchases_or_cogs": 365000, "days_in_period": 365}, F(50)),
    # Inventory & Operations
    "inventory_turnover": ({"cogs": 600000, "opening_inventory": 100000, "closing_inventory": 140000}, F(600000, 120000)),
    "inventory_days": ({"cogs": 600000, "opening_inventory": 100000, "closing_inventory": 140000, "days_in_period": 365},
                       F(365) / F(600000, 120000)),
    "sell_through_rate": ({"units_sold": 300, "opening_units": 200, "units_received": 300}, F(300, 500) * 100),
    "gmroi": ({"gross_margin_amount": 360000, "opening_inventory": 100000, "closing_inventory": 140000}, F(3)),
    "stockout_rate": ({"days_out_of_stock": 6, "days_in_period": 30}, F(20)),
    "slow_moving_share": ({"slow_moving_value": 30000, "total_inventory_value": 120000}, F(25)),
}  # fmt: skip


def run(key, inputs, **kw):
    if key == "ltv_cac_ratio":
        kw.setdefault("confirmations", BOTH_CONFIRMED)
    return evaluate(get_metric(key), inputs, **kw)


def test_every_metric_has_a_formula_test():
    assert set(CASES) == set(METRICS_BY_KEY)


@pytest.mark.parametrize("key", sorted(CASES))
def test_formula(key):
    inputs, expected = CASES[key]
    result = run(key, inputs)
    assert result.status is Status.OK, result.message
    assert abs(F(result.value) - expected) < F(1, 10**18), (result.value, float(expected))
    assert result.interpretation
    assert result.display != "—"


def test_catalog_integrity():
    assert len(METRICS) == len(METRICS_BY_KEY)
    for category in Category:
        assert metrics_in(category), category
    for m in METRICS:
        assert m.name and m.explanation and m.formula and m.inputs, m.key
        assert len({i.key for i in m.inputs}) == len(m.inputs), m.key


# ------------------------------------------------------------------ zero denominators

ZERO_DENOMINATORS = [
    ("roas", {"attributed_revenue": 100, "ad_spend": 0}),
    ("acos", {"ad_spend": 100, "attributed_revenue": 0}),
    ("cpa", {"ad_spend": 100, "conversions": 0}),
    ("cpc", {"ad_spend": 100, "clicks": 0}),
    ("cpm", {"ad_spend": 100, "impressions": 0}),
    ("ctr", {"clicks": 0, "impressions": 0}),
    ("conversion_rate", {"conversions": 5, "clicks": 0}),
    ("ad_spend_share", {"ad_spend": 100, "total_revenue": 0}),
    ("cost_per_lead", {"ad_spend": 100, "leads": 0}),
    ("lead_to_customer", {"customers_acquired": 0, "leads": 0}),
    ("gross_margin", {"revenue": 0, "cogs": 10}),
    ("net_margin", {"net_profit": -5, "revenue": 0}),
    ("expense_ratio", {"selected_expenses": 10, "revenue": 0}),
    ("revenue_growth", {"current_revenue": 100, "previous_revenue": 0}),
    ("expense_growth", {"current_expenses": 100, "previous_expenses": 0}),
    ("roi", {"investment_gain": 100, "investment_cost": 0}),
    ("roe", {"net_profit": 100, "average_equity": 0}),
    ("roa", {"net_profit": 100, "average_total_assets": 0}),
    ("aov", {"revenue": 100, "orders": 0}),
    ("revenue_per_customer", {"revenue": 100, "unique_customers": 0}),
    ("sales_growth", {"current_sales": 100, "previous_sales": 0}),
    ("average_selling_price", {"revenue": 100, "units_sold": 0}),
    ("cac", {"acquisition_costs": 100, "new_customers": 0}),
    ("repeat_purchase_rate", {"repeat_customers": 0, "cohort_customers": 0}),
    ("retention_rate", {"customers_start": 0, "customers_end": 5, "new_customers_period": 5}),
    ("churn_rate", {"customers_lost": 0, "customers_start": 0}),
    ("ltv_cac_ratio", {"ltv": 100, "cac": 0}),
    ("cac_payback", {"cac": 100, "monthly_gross_profit_per_customer": 0}),
    ("monthly_burn", {"cash_inflows": 0, "cash_outflows": 100, "months": 0}),
    ("current_ratio", {"current_assets": 100, "current_liabilities": 0}),
    ("quick_ratio", {"cash_and_equivalents": 100, "accounts_receivable": 0, "current_liabilities": 0}),
    ("dso", {"average_receivables": 100, "credit_sales": 0, "days_in_period": 30}),
    ("dpo", {"average_payables": 100, "purchases_or_cogs": 0, "days_in_period": 30}),
    ("inventory_turnover", {"cogs": 100, "opening_inventory": 0, "closing_inventory": 0}),
    ("inventory_days", {"cogs": 0, "opening_inventory": 100, "closing_inventory": 100, "days_in_period": 30}),
    ("sell_through_rate", {"units_sold": 0, "opening_units": 0, "units_received": 0}),
    ("gmroi", {"gross_margin_amount": 100, "opening_inventory": 0, "closing_inventory": 0}),
    ("stockout_rate", {"days_out_of_stock": 0, "days_in_period": 0}),
    ("slow_moving_share", {"slow_moving_value": 0, "total_inventory_value": 0}),
]


@pytest.mark.parametrize(("key", "inputs"), ZERO_DENOMINATORS, ids=[c[0] for c in ZERO_DENOMINATORS])
def test_zero_denominators_are_undefined_not_zero(key, inputs):
    result = run(key, inputs)
    assert result.status is Status.UNDEFINED, (result.status, result.message)
    assert result.value is None and result.display == "—"
    assert result.message


# ------------------------------------------------------------------ missing inputs


@pytest.mark.parametrize("key", sorted(CASES))
def test_missing_required_input_is_reported(key):
    metric = get_metric(key)
    required = next(i for i in metric.inputs if i.required)
    inputs = {k: v for k, v in CASES[key][0].items() if k != required.key}
    result = run(key, inputs)
    assert result.status is Status.MISSING
    assert required.label in result.message
    assert result.value is None


def test_blank_values_are_missing_but_zero_is_a_real_value():
    assert run("cpc", {"ad_spend": "", "clicks": 10}).status is Status.MISSING
    assert run("cpc", {"ad_spend": None, "clicks": 10}).status is Status.MISSING
    zero = run("cpc", {"ad_spend": 0, "clicks": 10})
    assert zero.status is Status.OK and zero.value == 0 and zero.display == "₹0.00"


def test_optional_inputs_default_to_zero_with_a_note():
    result = run("net_profit", {"revenue": 1000, "cogs": 400, "operating_expenses": 300})
    assert result.status is Status.OK and result.value == 300
    assert any("Interest expense was left blank" in n for n in result.notes)
    assert run("quick_ratio", {"cash_and_equivalents": 50, "accounts_receivable": 50, "current_liabilities": 100}).value == 1


# ------------------------------------------------------------------ legitimate negatives


@pytest.mark.parametrize(
    ("key", "inputs", "expected"),
    [
        ("gross_profit", {"revenue": 1000, "cogs": 1500}, F(-500)),
        ("operating_profit", {"revenue": 1000, "cogs": 600, "operating_expenses": 700}, F(-300)),
        ("net_profit", {"revenue": 1000, "cogs": 800, "operating_expenses": 400}, F(-200)),
        ("net_margin", {"net_profit": -200, "revenue": 1000}, F(-20)),
        ("revenue_growth", {"current_revenue": 75, "previous_revenue": 100}, F(-25)),
        ("roi", {"investment_gain": 60000, "investment_cost": 100000}, F(-40)),
        ("roi", {"investment_gain": -10000, "investment_cost": 100000}, F(-110)),
        ("roe", {"net_profit": -50000, "average_equity": 1000000}, F(-5)),
        ("net_cash_flow", {"cash_inflows": 10, "cash_outflows": 30}, F(-20)),
        ("operating_cash_flow", {"cash_from_customers": 100, "cash_paid_operating": 150}, F(-50)),
        ("working_capital", {"current_assets": 100, "current_liabilities": 400}, F(-300)),
        ("gmroi", {"gross_margin_amount": -12000, "opening_inventory": 100000, "closing_inventory": 140000}, F(-1, 10)),
        ("ltv", {"average_order_value": 500, "purchases_per_year": 2, "customer_lifespan_years": 1, "gross_margin_pct": -10}, F(-100)),
    ],
)
def test_losses_and_declines_are_accepted(key, inputs, expected):
    result = run(key, inputs)
    assert result.status is Status.OK, result.message
    assert F(result.value) == expected
    assert result.display.startswith("−")


def test_negative_growth_is_described_as_a_fall():
    result = run("sales_growth", {"current_sales": 90000, "previous_sales": 100000})
    assert "fell by 10.00%" in result.interpretation


def test_growth_from_a_negative_base_is_not_meaningful():
    assert run("revenue_growth", {"current_revenue": 100, "previous_revenue": -50}).status is Status.UNDEFINED


# ------------------------------------------------------------------ invalid and inconsistent inputs


@pytest.mark.parametrize(
    ("key", "inputs", "fragment"),
    [
        ("roas", {"attributed_revenue": 100, "ad_spend": -5}, "cannot be negative"),
        ("cpc", {"ad_spend": 100, "clicks": 10.5}, "whole number"),
        ("cpc", {"ad_spend": "abc", "clicks": 10}, "not a valid number"),
        ("ctr", {"clicks": 600, "impressions": 500}, "Clicks cannot be more than impressions"),
        ("lead_to_customer", {"customers_acquired": 30, "leads": 25}, "cannot be more than leads"),
        ("repeat_purchase_rate", {"repeat_customers": 130, "cohort_customers": 120}, "cannot be more than"),
        ("retention_rate", {"customers_start": 100, "customers_end": 50, "new_customers_period": 60}, "New customers cannot be more"),
        ("retention_rate", {"customers_start": 100, "customers_end": 200, "new_customers_period": 20}, "Customers kept"),
        ("churn_rate", {"customers_lost": 120, "customers_start": 100}, "cannot be more than"),
        ("sell_through_rate", {"units_sold": 600, "opening_units": 200, "units_received": 300}, "cannot be more than units available"),
        ("stockout_rate", {"days_out_of_stock": 40, "days_in_period": 30}, "cannot be more than days"),
        ("slow_moving_share", {"slow_moving_value": 200, "total_inventory_value": 100}, "cannot be more than total"),
        ("ltv", {"average_order_value": 500, "purchases_per_year": 2, "customer_lifespan_years": 1, "gross_margin_pct": 140}, "more than 100%"),
        ("break_even_units", {"fixed_costs": 1000, "price_per_unit": 0, "variable_cost_per_unit": 0}, "price per unit must be above zero"),
        ("current_ratio", {"current_assets": -1, "current_liabilities": 10}, "cannot be negative"),
    ],
)
def test_impossible_inputs_are_rejected_with_a_reason(key, inputs, fragment):
    result = run(key, inputs)
    assert result.status is Status.INVALID, (result.status, result.message)
    assert fragment.lower() in result.message.lower()
    assert result.value is None


def test_conversion_rate_above_100_is_allowed_with_a_warning():
    result = run("conversion_rate", {"conversions": 120, "clicks": 100})
    assert result.status is Status.OK and result.value == 120
    assert any("view-through" in n for n in result.notes)


# ------------------------------------------------------------------ cash runway and burn


@pytest.mark.parametrize("burn", [0, -5000])
def test_cash_runway_without_net_burn_is_not_applicable(burn):
    result = run("cash_runway", {"available_cash": 100000, "monthly_net_burn": burn})
    assert result.status is Status.NOT_APPLICABLE
    assert "no net cash burn" in result.message.lower()


def test_monthly_burn_when_cash_is_growing_is_not_applicable():
    result = run("monthly_burn", {"cash_inflows": 400000, "cash_outflows": 300000, "months": 2})
    assert result.status is Status.NOT_APPLICABLE
    assert "₹50,000.00" in result.message and "not burning cash" in result.message


def test_runway_with_zero_cash_is_zero_months():
    assert run("cash_runway", {"available_cash": 0, "monthly_net_burn": 1000}).value == 0


# ------------------------------------------------------------------ break-even


@pytest.mark.parametrize("variable_cost", [500, 650])
@pytest.mark.parametrize("key", ["break_even_units", "break_even_revenue"])
def test_break_even_with_zero_or_negative_contribution_margin(key, variable_cost):
    result = run(key, {"fixed_costs": 50000, "price_per_unit": 500, "variable_cost_per_unit": variable_cost})
    assert result.status is Status.UNDEFINED
    assert "contribution margin is zero or negative" in result.message


def test_break_even_units_explains_rounding_up():
    result = run("break_even_units", {"fixed_costs": 1000, "price_per_unit": 10, "variable_cost_per_unit": 7})
    assert abs(F(result.value) - F(1000, 3)) < F(1, 10**18)
    assert "sell 334 units" in result.interpretation


def test_break_even_with_no_fixed_costs_is_zero():
    assert run("break_even_units", {"fixed_costs": 0, "price_per_unit": 10, "variable_cost_per_unit": 7}).value == 0


# ------------------------------------------------------------------ comparability (LTV : CAC)


@pytest.mark.parametrize("confirmations", [None, {}, {"same_customers": True}, {"margin_basis": True}])
def test_ltv_cac_requires_both_confirmations(confirmations):
    result = evaluate(get_metric("ltv_cac_ratio"), {"ltv": 3000, "cac": 1000}, confirmations=confirmations)
    assert result.status is Status.INCOMPATIBLE
    assert result.value is None


def test_ltv_cac_with_non_positive_ltv_is_undefined():
    assert run("ltv_cac_ratio", {"ltv": -100, "cac": 1000}).status is Status.UNDEFINED


def test_estimate_metrics_are_flagged():
    assert get_metric("ltv").always_estimate and get_metric("ltv_cac_ratio").always_estimate
    assert not get_metric("roas").always_estimate


def test_roas_and_roi_are_explained_as_different():
    assert any("ROAS is not ROI" in c for c in get_metric("roas").caveats)
    assert any("ROI is not ROAS" in c for c in get_metric("roi").caveats)
    assert any("not necessarily extra (incremental) revenue" in c for c in get_metric("roas").caveats)
