"""Every Metrics Center metric: what it means, its formula, its inputs and how to read the result.

Compute functions receive validated Decimal inputs and raise Undefined / Invalid /
NotApplicable instead of ever returning a misleading number.
"""

from __future__ import annotations

from forqen.i18n import lt, tr



from decimal import ROUND_CEILING, Decimal

from .engine import (
    Category,
    Confirmation,
    InputKind,
    InputSpec,
    Invalid,
    Metric,
    NotApplicable,
    Outcome,
    Undefined,
)
from .formatting import Formatter, Unit

D = Decimal
HUNDRED = D(100)


# ------------------------------------------------------------------ helpers


def _div(numerator: Decimal, denominator: Decimal, denominator_label: str) -> Decimal:
    if denominator == 0:
        raise Undefined(tr("finance.metrics.catalog.is_zero_so_this_cannot_be", denominator_label=denominator_label))
    return numerator / denominator


def _require_positive(value: Decimal, label: str, why: str = lt("finance.metrics.catalog.for_this_metric_to_be_meaningful")) -> None:
    if value <= 0:
        raise Undefined(tr("finance.metrics.catalog.must_be_above_zero", label=label, why=why))


def _not_more_than(part: Decimal, whole: Decimal, part_label: str, whole_label: str) -> None:
    if part > whole:
        raise Invalid(tr("finance.metrics.catalog.cannot_be_more_than_check_the", part_label=part_label, whole_label=whole_label))


def money(key: str, label: str, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, InputKind.MONEY, help, **kw)


def count(key: str, label: str, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, InputKind.COUNT, help, **kw)


def number(key: str, label: str, kind: InputKind = InputKind.NUMBER, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, kind, help, **kw)


def _growth(current: Decimal, previous: Decimal, what: str, f: Formatter) -> Outcome:
    if previous <= 0:
        raise Undefined(
            tr("finance.metrics.catalog.growth_is_not_meaningful_when_the", what=what, previous=f.money(previous), current=f.money(current))
        )
    change = (current - previous) / previous * HUNDRED
    direction = tr("finance.metrics.catalog.grew") if change > 0 else tr("finance.metrics.catalog.fell") if change < 0 else tr("finance.metrics.catalog.did_not_change")
    amount = f" by {f.pct(abs(change))}" if change else ""
    return Outcome(change, tr("finance.metrics.catalog.from_to", capitalize=what.capitalize(), direction=direction, amount=amount, previous=f.money(previous), current=f.money(current)))


ATTRIBUTION = (
    lt("finance.metrics.catalog.ad_platforms_report_attributed_revenue_using"),
    lt("finance.metrics.catalog.attributed_revenue_is_not_necessarily_extra"),
)
REVENUE_NOT_CASH = lt("finance.metrics.catalog.revenue_is_what_you_earned_in")

# ------------------------------------------------------------------ shared inputs

AD_SPEND = money("ad_spend", lt("finance.metrics.catalog.ad_spend"), lt("finance.metrics.catalog.what_you_paid_the_ad_platform"))
ATTRIBUTED_REVENUE = money("attributed_revenue", lt("finance.metrics.catalog.attributed_ad_revenue"), lt("finance.metrics.catalog.revenue_the_ad_platform_reports_as"))
TOTAL_REVENUE = money("total_revenue", lt("finance.metrics.catalog.total_revenue"), lt("finance.metrics.catalog.all_revenue_in_the_same_period"), allow_negative=True)
CLICKS = count("clicks", lt("finance.metrics.catalog.clicks"), lt("finance.metrics.catalog.clicks_on_your_ads_as_reported"))
IMPRESSIONS = count("impressions", lt("finance.metrics.catalog.impressions"), lt("finance.metrics.catalog.how_many_times_your_ads_were"))
CONVERSIONS = count("conversions", lt("finance.metrics.catalog.conversions"), lt("finance.metrics.catalog.purchases_or_other_goal_actions_the"))
LEADS = count("leads", lt("finance.metrics.catalog.leads"), lt("finance.metrics.catalog.enquiries_form_fills_or_sign_ups"))
CUSTOMERS_FROM_LEADS = count("customers_acquired", lt("finance.metrics.catalog.customers_acquired"), lt("finance.metrics.catalog.leads_from_this_group_who_became"))

REVENUE = money("revenue", lt("finance.metrics.catalog.revenue"), lt("finance.metrics.catalog.sales_in_the_period_after_discounts") + REVENUE_NOT_CASH, allow_negative=True)
COGS = money("cogs", lt("finance.metrics.catalog.cost_of_goods_sold_cogs"), lt("finance.metrics.catalog.direct_cost_of_what_you_sold"))
OPEX = money("operating_expenses", lt("finance.metrics.catalog.operating_expenses"), lt("finance.metrics.catalog.running_costs_not_in_cogs_rent"))
NET_PROFIT = money("net_profit", lt("finance.metrics.catalog.net_profit"), lt("finance.metrics.catalog.profit_after_all_expenses_for_the"), allow_negative=True)
FIXED_COSTS = money("fixed_costs", lt("finance.metrics.catalog.fixed_costs_for_the_period"), lt("finance.metrics.catalog.costs_that_do_not_change_with"))
PRICE = money("price_per_unit", lt("finance.metrics.catalog.selling_price_per_unit"), lt("finance.metrics.catalog.price_you_receive_per_unit_excluding"))
VARIABLE_COST = money("variable_cost_per_unit", lt("finance.metrics.catalog.variable_cost_per_unit"), lt("finance.metrics.catalog.cost_that_rises_with_each_unit"))
DAYS = number("days_in_period", lt("finance.metrics.catalog.days_in_the_period"), InputKind.DAYS, lt("finance.metrics.catalog.for_example_30_for_a_month"))
OPENING_INVENTORY = money("opening_inventory", lt("finance.metrics.catalog.inventory_value_at_start_at_cost"))
CLOSING_INVENTORY = money("closing_inventory", lt("finance.metrics.catalog.inventory_value_at_end_at_cost"))

# ================================================================== 1. Advertising & Marketing


def _roas(v, f):
    roas = _div(v["attributed_revenue"], v["ad_spend"], tr("finance.metrics.catalog.ad_spend"))
    return Outcome(roas, tr("finance.metrics.catalog.for_every_spent_on_these_ads", value=f.money(1), roas=f.money(roas)))  # fmt: skip


def _acos(v, f):
    acos = _div(v["ad_spend"], v["attributed_revenue"], tr("finance.metrics.catalog.attributed_ad_revenue")) * HUNDRED
    return Outcome(acos, tr("finance.metrics.catalog.ad_spend_was_of_the_revenue", acos=f.pct(acos)))  # fmt: skip


def _cpa(v, f):
    cpa = _div(v["ad_spend"], v["conversions"], tr("finance.metrics.catalog.conversions"))
    return Outcome(cpa, tr("finance.metrics.catalog.each_conversion_cost_in_ad_spend", cpa=f.money(cpa)))


def _cpc(v, f):
    cpc = _div(v["ad_spend"], v["clicks"], tr("finance.metrics.catalog.clicks"))
    return Outcome(cpc, tr("finance.metrics.catalog.each_click_cost_on_average", cpc=f.money(cpc)))


def _cpm(v, f):
    cpm = _div(v["ad_spend"], v["impressions"], tr("finance.metrics.catalog.impressions")) * 1000
    return Outcome(cpm, tr("finance.metrics.catalog.it_cost_to_show_your_ads", cpm=f.money(cpm)))


def _ctr(v, f):
    _not_more_than(v["clicks"], v["impressions"], tr("finance.metrics.catalog.clicks"), "impressions")
    ctr = _div(v["clicks"], v["impressions"], tr("finance.metrics.catalog.impressions")) * HUNDRED
    return Outcome(ctr, tr("finance.metrics.catalog.of_the_people_who_saw_your", ctr=f.pct(ctr)))


def _conversion_rate(v, f):
    rate = _div(v["conversions"], v["clicks"], tr("finance.metrics.catalog.clicks")) * HUNDRED
    notes = ()
    if rate > HUNDRED:
        notes = (tr("finance.metrics.catalog.conversions_are_higher_than_clicks_platforms"),)  # fmt: skip
    return Outcome(rate, tr("finance.metrics.catalog.of_clicks_turned_into_a_conversion", rate=f.pct(rate)), notes)


def _ad_spend_share(v, f):
    _require_positive(v["total_revenue"], tr("finance.metrics.catalog.total_revenue"))
    share = v["ad_spend"] / v["total_revenue"] * HUNDRED
    return Outcome(share, tr("finance.metrics.catalog.advertising_cost_of_your_total_revenue", share=f.pct(share)))


def _cost_per_lead(v, f):
    cpl = _div(v["ad_spend"], v["leads"], tr("finance.metrics.catalog.leads"))
    return Outcome(cpl, tr("finance.metrics.catalog.each_lead_cost_in_ad_spend", cpl=f.money(cpl)))


def _lead_to_customer(v, f):
    _not_more_than(v["customers_acquired"], v["leads"], tr("finance.metrics.catalog.customers_acquired"), "leads")
    rate = _div(v["customers_acquired"], v["leads"], tr("finance.metrics.catalog.leads")) * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.of_leads_became_paying_customers", rate=f.pct(rate)))


MARKETING = [
    Metric("roas", lt("finance.metrics.catalog.return_on_ad_spend_roas"), Category.MARKETING, Unit.MULTIPLE,
           lt("finance.metrics.catalog.how_much_revenue_the_ad_platform"),
           lt("finance.metrics.catalog.roas_attributed_ad_revenue_ad_spend"), (ATTRIBUTED_REVENUE, AD_SPEND), _roas,
           ATTRIBUTION + (lt("finance.metrics.catalog.roas_is_not_roi_it_compares"),)),
    Metric("acos", lt("finance.metrics.catalog.advertising_cost_of_sales_acos"), Category.MARKETING, Unit.PERCENT,
           lt("finance.metrics.catalog.ad_spend_as_a_share_of"),
           lt("finance.metrics.catalog.acos_ad_spend_attributed_ad_revenue"), (AD_SPEND, ATTRIBUTED_REVENUE), _acos, ATTRIBUTION),
    Metric("cpa", lt("finance.metrics.catalog.cost_per_acquisition_cpa"), Category.MARKETING, Unit.MONEY,
           lt("finance.metrics.catalog.average_ad_spend_for_each_conversion"),
           lt("finance.metrics.catalog.cpa_ad_spend_conversions"), (AD_SPEND, CONVERSIONS), _cpa),
    Metric("cpc", lt("finance.metrics.catalog.cost_per_click_cpc"), Category.MARKETING, Unit.MONEY,
           lt("finance.metrics.catalog.average_amount_paid_for_each_click"), lt("finance.metrics.catalog.cpc_ad_spend_clicks"), (AD_SPEND, CLICKS), _cpc),
    Metric("cpm", lt("finance.metrics.catalog.cost_per_thousand_impressions_cpm"), Category.MARKETING, Unit.MONEY,
           lt("finance.metrics.catalog.cost_of_showing_your_ads_1"), lt("finance.metrics.catalog.cpm_ad_spend_impressions_1_000"), (AD_SPEND, IMPRESSIONS), _cpm),
    Metric("ctr", lt("finance.metrics.catalog.click_through_rate_ctr"), Category.MARKETING, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_ad_views_that_led"), lt("finance.metrics.catalog.ctr_clicks_impressions_100"), (CLICKS, IMPRESSIONS), _ctr),
    Metric("conversion_rate", lt("finance.metrics.catalog.conversion_rate"), Category.MARKETING, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_clicks_that_led_to"), lt("finance.metrics.catalog.conversion_rate_conversions_clicks_100"),
           (CONVERSIONS, CLICKS), _conversion_rate),
    Metric("ad_spend_share", lt("finance.metrics.catalog.ad_spend_as_of_total_revenue"), Category.MARKETING, Unit.PERCENT,
           lt("finance.metrics.catalog.how_much_of_all_your_revenue"), lt("finance.metrics.catalog.ad_spend_ad_spend_total_revenue"),
           (AD_SPEND, TOTAL_REVENUE), _ad_spend_share, (REVENUE_NOT_CASH,)),
    Metric("cost_per_lead", lt("finance.metrics.catalog.cost_per_lead_cpl"), Category.MARKETING, Unit.MONEY,
           lt("finance.metrics.catalog.average_ad_spend_for_each_new"), lt("finance.metrics.catalog.cpl_ad_spend_leads"), (AD_SPEND, LEADS), _cost_per_lead),
    Metric("lead_to_customer", lt("finance.metrics.catalog.lead_to_customer_conversion_rate"), Category.MARKETING, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_leads_who_became_paying"), lt("finance.metrics.catalog.lead_to_customer_rate_customers_acquired"),
           (CUSTOMERS_FROM_LEADS, LEADS), _lead_to_customer),
]  # fmt: skip

# ================================================================== 2. Finance & Profitability


def _gross_profit(v, f):
    gp = v["revenue"] - v["cogs"]
    text = (tr("finance.metrics.catalog.after_direct_costs_you_kept", gp=f.money(gp)) if gp >= 0
            else tr("finance.metrics.catalog.direct_costs_were_more_than_revenue", value=f.money(-gp)))  # fmt: skip
    return Outcome(gp, text)


def _gross_margin(v, f):
    _require_positive(v["revenue"], tr("finance.metrics.catalog.revenue"))
    gm = (v["revenue"] - v["cogs"]) / v["revenue"] * HUNDRED
    return Outcome(gm, tr("finance.metrics.catalog.you_keep_of_each_sale_after", gm=f.pct(gm)))


def _operating_profit(v, f):
    op = v["revenue"] - v["cogs"] - v["operating_expenses"]
    text = (tr("finance.metrics.catalog.your_core_business_made_before_interest", op=f.money(op)) if op >= 0
            else tr("finance.metrics.catalog.your_core_business_lost_before_interest", value=f.money(-op)))  # fmt: skip
    return Outcome(op, text)


def _net_profit(v, f):
    expenses = v["cogs"] + v["operating_expenses"] + v["interest_expense"] + v["tax_expense"] + v["other_expenses"]
    net = v["revenue"] - expenses
    text = (tr("finance.metrics.catalog.after_all_of_expenses_the_business", expenses=f.money(expenses), net=f.money(net)) if net >= 0
            else tr("finance.metrics.catalog.expenses_of_were_higher_than_revenue", expenses=f.money(expenses), value=f.money(-net)))  # fmt: skip
    return Outcome(net, text)


def _net_margin(v, f):
    _require_positive(v["revenue"], tr("finance.metrics.catalog.revenue"))
    margin = v["net_profit"] / v["revenue"] * HUNDRED
    text = (tr("finance.metrics.catalog.you_keep_of_revenue_as_profit", margin=f.pct(margin)) if margin >= 0
            else tr("finance.metrics.catalog.you_lose_of_revenue_expenses_exceed", value=f.pct(-margin)))  # fmt: skip
    return Outcome(margin, text)


def _expense_ratio(v, f):
    _require_positive(v["revenue"], tr("finance.metrics.catalog.revenue"))
    ratio = v["selected_expenses"] / v["revenue"] * HUNDRED
    return Outcome(ratio, tr("finance.metrics.catalog.these_expenses_use_of_your_revenue", ratio=f.pct(ratio)))


def _revenue_growth(v, f):
    return _growth(v["current_revenue"], v["previous_revenue"], "revenue", f)


def _expense_growth(v, f):
    return _growth(v["current_expenses"], v["previous_expenses"], "expenses", f)


def _contribution(v) -> Decimal:
    if v["price_per_unit"] <= 0:
        raise Invalid(tr("finance.metrics.catalog.selling_price_per_unit_must_be"))
    margin = v["price_per_unit"] - v["variable_cost_per_unit"]
    if margin <= 0:
        raise Undefined(
            tr("finance.metrics.catalog.each_unit_sells_for_no_more")
        )
    return margin


def _break_even_units(v, f):
    units = v["fixed_costs"] / _contribution(v)
    whole = units.to_integral_value(rounding=ROUND_CEILING)
    return Outcome(units, tr("finance.metrics.catalog.you_need_to_sell_units_exactly", whole=f.number(whole, 0), units=f.number(units), v=f.money(v['fixed_costs']), value=f.money(v['price_per_unit'] - v['variable_cost_per_unit'])))  # fmt: skip


def _break_even_revenue(v, f):
    ratio = _contribution(v) / v["price_per_unit"]
    revenue = v["fixed_costs"] / ratio
    return Outcome(revenue, tr("finance.metrics.catalog.each_of_sales_contributes_towards_fixed", value=f.money(1), ratio=f.money(ratio), value2=f.pct(ratio * HUNDRED), revenue=f.money(revenue)))  # fmt: skip


def _roi(v, f):
    _require_positive(v["investment_cost"], tr("finance.metrics.catalog.investment_cost"))
    roi = (v["investment_gain"] - v["investment_cost"]) / v["investment_cost"] * HUNDRED
    text = (tr("finance.metrics.catalog.the_investment_returned_more_than_it", roi=f.pct(roi)) if roi >= 0
            else tr("finance.metrics.catalog.the_investment_lost_of_what_it", value=f.pct(-roi)))  # fmt: skip
    return Outcome(roi, text)


def _roe(v, f):
    _require_positive(v["average_equity"], tr("finance.metrics.catalog.average_owner_s_equity"), tr("finance.metrics.catalog.for_roe_to_be_meaningful"))
    roe = v["net_profit"] / v["average_equity"] * HUNDRED
    return Outcome(roe, tr("finance.metrics.catalog.the_business_earned_on_the_money", roe=f.pct(roe)))


def _roa(v, f):
    _require_positive(v["average_total_assets"], tr("finance.metrics.catalog.average_total_assets"))
    roa = v["net_profit"] / v["average_total_assets"] * HUNDRED
    return Outcome(roa, tr("finance.metrics.catalog.the_business_earned_on_everything_it", roa=f.pct(roa)))


GROWTH_NOTE = lt("finance.metrics.catalog.use_two_periods_of_the_same")

PROFITABILITY = [
    Metric("gross_profit", lt("finance.metrics.catalog.gross_profit"), Category.PROFITABILITY, Unit.MONEY,
           lt("finance.metrics.catalog.what_is_left_from_sales_after"),
           lt("finance.metrics.catalog.gross_profit_revenue_cost_of_goods"), (REVENUE, COGS), _gross_profit, (REVENUE_NOT_CASH,)),
    Metric("gross_margin", lt("finance.metrics.catalog.gross_margin"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.gross_profit_as_a_share_of"), lt("finance.metrics.catalog.gross_margin_revenue_cogs_revenue_100"),
           (REVENUE, COGS), _gross_margin),
    Metric("operating_profit", lt("finance.metrics.catalog.operating_profit"), Category.PROFITABILITY, Unit.MONEY,
           lt("finance.metrics.catalog.profit_from_day_to_day_operations"),
           lt("finance.metrics.catalog.operating_profit_gross_profit_operating_expe"),
           (REVENUE, COGS, OPEX), _operating_profit),
    # Not the Finance overview's "Net profit" (Revenue − Expenses, which leaves tax payments out of profit).
    Metric("net_profit", lt("finance.metrics.catalog.net_profit_after_interest_and_tax"), Category.PROFITABILITY, Unit.MONEY,
           lt("finance.metrics.catalog.what_remains_after_every_expense_including"),
           lt("finance.metrics.catalog.net_profit_after_interest_and_tax_2"),
           (REVENUE, COGS, OPEX,
            money("interest_expense", lt("finance.metrics.catalog.interest_expense"), lt("finance.metrics.catalog.interest_on_loans_not_the_principal"), required=False),
            money("tax_expense", lt("finance.metrics.catalog.tax_expense"), lt("finance.metrics.catalog.income_tax_for_the_period_leave"), required=False),
            money("other_expenses", lt("finance.metrics.catalog.other_expenses"), lt("finance.metrics.catalog.anything_not_included_above"), required=False)),
           _net_profit, (lt("finance.metrics.catalog.profit_is_not_the_same_as"),)),
    Metric("net_margin", lt("finance.metrics.catalog.net_profit_margin"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.net_profit_as_a_share_of"), lt("finance.metrics.catalog.net_profit_margin_net_profit_revenue"),
           (NET_PROFIT, REVENUE), _net_margin),
    Metric("expense_ratio", lt("finance.metrics.catalog.expense_ratio"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.how_much_of_your_revenue_a"),
           lt("finance.metrics.catalog.expense_ratio_selected_expenses_revenue_100"),
           (money("selected_expenses", lt("finance.metrics.catalog.selected_expenses"), lt("finance.metrics.catalog.total_of_the_expenses_you_want")), REVENUE),
           _expense_ratio),
    Metric("revenue_growth", lt("finance.metrics.catalog.revenue_growth"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.how_much_revenue_changed_compared_with"),
           lt("finance.metrics.catalog.revenue_growth_current_revenue_previous_reve"),
           (money("current_revenue", lt("finance.metrics.catalog.current_period_revenue"), allow_negative=True),
            money("previous_revenue", lt("finance.metrics.catalog.previous_period_revenue"), allow_negative=True)), _revenue_growth, (GROWTH_NOTE,)),
    Metric("expense_growth", lt("finance.metrics.catalog.expense_growth"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.how_much_expenses_changed_compared_with"),
           lt("finance.metrics.catalog.expense_growth_current_expenses_previous_exp"),
           (money("current_expenses", lt("finance.metrics.catalog.current_period_expenses"), allow_negative=True),
            money("previous_expenses", lt("finance.metrics.catalog.previous_period_expenses"), allow_negative=True)), _expense_growth, (GROWTH_NOTE,)),
    Metric("break_even_units", lt("finance.metrics.catalog.break_even_units"), Category.PROFITABILITY, Unit.UNITS,
           lt("finance.metrics.catalog.how_many_units_you_must_sell"),
           lt("finance.metrics.catalog.break_even_units_fixed_costs_selling"),
           (FIXED_COSTS, PRICE, VARIABLE_COST), _break_even_units),
    Metric("break_even_revenue", lt("finance.metrics.catalog.break_even_revenue"), Category.PROFITABILITY, Unit.MONEY,
           lt("finance.metrics.catalog.how_much_you_must_sell_in"),
           lt("finance.metrics.catalog.break_even_revenue_fixed_costs_contribution"),
           (FIXED_COSTS, PRICE, VARIABLE_COST), _break_even_revenue),
    Metric("roi", lt("finance.metrics.catalog.return_on_investment_roi"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.profit_or_loss_from_an_investment"),
           lt("finance.metrics.catalog.roi_gain_from_investment_investment_cost"),
           (money("investment_gain", lt("finance.metrics.catalog.gain_from_investment"), lt("finance.metrics.catalog.total_value_the_investment_brought_back"), allow_negative=True),
            money("investment_cost", lt("finance.metrics.catalog.investment_cost"), lt("finance.metrics.catalog.everything_you_spent_on_the_investment"))),
           _roi, (lt("finance.metrics.catalog.roi_is_not_roas_roi_compares"),)),
    Metric("roe", lt("finance.metrics.catalog.return_on_equity_roe"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.profit_earned_on_the_owners_money"), lt("finance.metrics.catalog.roe_net_profit_average_owner_s"),
           (NET_PROFIT, money("average_equity", lt("finance.metrics.catalog.average_owner_s_equity"), lt("finance.metrics.catalog.average_of_equity_at_the_start"), allow_negative=True)), _roe,
           (lt("finance.metrics.catalog.use_net_profit_and_equity_for"),)),
    Metric("roa", lt("finance.metrics.catalog.return_on_assets_roa"), Category.PROFITABILITY, Unit.PERCENT,
           lt("finance.metrics.catalog.profit_earned_on_everything_the_business"), lt("finance.metrics.catalog.roa_net_profit_average_total_assets"),
           (NET_PROFIT, money("average_total_assets", lt("finance.metrics.catalog.average_total_assets"), lt("finance.metrics.catalog.average_of_total_assets_at_the"))), _roa,
           (lt("finance.metrics.catalog.use_net_profit_and_assets_for"),)),
]  # fmt: skip

# ================================================================== 3. Sales & Growth


def _aov(v, f):
    aov = _div(v["revenue"], v["orders"], tr("finance.metrics.catalog.number_of_sales_transactions"))
    return Outcome(aov, tr("finance.metrics.catalog.each_sale_brought_in_of_revenue", aov=f.money(aov)))


def _revenue_per_customer(v, f):
    rpc = _div(v["revenue"], v["unique_customers"], tr("finance.metrics.catalog.number_of_customers"))
    return Outcome(rpc, tr("finance.metrics.catalog.each_customer_brought_in_of_revenue", rpc=f.money(rpc)))


def _sales_growth(v, f):
    return _growth(v["current_sales"], v["previous_sales"], "sales", f)


def _asp(v, f):
    asp = _div(v["revenue"], v["units_sold"], tr("finance.metrics.catalog.units_sold"))
    return Outcome(asp, tr("finance.metrics.catalog.you_sold_units_at_an_average", v=f.number(v['units_sold'], 0), asp=f.money(asp)))


SALES = [
    # Key "aov" kept so saved calculations still open. Not the Sales overview's "Average order value" (Sales booked ÷
    # completed orders): from your records this is revenue ÷ Income transactions.
    Metric("aov", lt("finance.metrics.catalog.average_sale_per_transaction"), Category.SALES, Unit.MONEY,
           lt("finance.metrics.catalog.the_average_revenue_from_each_sale"), lt("finance.metrics.catalog.average_sale_per_transaction_revenue_number"),
           (REVENUE, count("orders", lt("finance.metrics.catalog.number_of_sales_transactions"), lt("finance.metrics.catalog.from_your_records_the_number_of"))), _aov),
    Metric("revenue_per_customer", lt("finance.metrics.catalog.revenue_per_customer"), Category.SALES, Unit.MONEY,
           lt("finance.metrics.catalog.average_revenue_from_each_different_customer"), lt("finance.metrics.catalog.revenue_per_customer_revenue_unique_customer"),
           (REVENUE, count("unique_customers", lt("finance.metrics.catalog.unique_customers"), lt("finance.metrics.catalog.count_each_customer_once_however_many"))),
           _revenue_per_customer),
    Metric("sales_growth", lt("finance.metrics.catalog.sales_revenue_growth"), Category.SALES, Unit.PERCENT,
           lt("finance.metrics.catalog.how_much_revenue_from_sales_changed"),
           lt("finance.metrics.catalog.sales_revenue_growth_current_sales_revenue"),
           (money("current_sales", lt("finance.metrics.catalog.current_period_sales_revenue"), allow_negative=True),
            money("previous_sales", lt("finance.metrics.catalog.previous_period_sales_revenue"), allow_negative=True)), _sales_growth, (GROWTH_NOTE,)),
    Metric("average_selling_price", lt("finance.metrics.catalog.units_sold_average_selling_price"), Category.SALES, Unit.MONEY,
           lt("finance.metrics.catalog.the_average_price_you_actually_received"), lt("finance.metrics.catalog.average_selling_price_revenue_units_sold"),
           (REVENUE, count("units_sold", lt("finance.metrics.catalog.units_sold"))), _asp),
]  # fmt: skip

# ================================================================== 4. Customer Acquisition & Retention

CAC_COSTS = money(
    "acquisition_costs", lt("finance.metrics.catalog.acquisition_costs"),
    lt("finance.metrics.catalog.everything_spent_to_win_new_customers"),
)  # fmt: skip


def _cac(v, f):
    cac = _div(v["acquisition_costs"], v["new_customers"], tr("finance.metrics.catalog.new_customers_acquired"))
    return Outcome(cac, tr("finance.metrics.catalog.winning_each_new_customer_cost_on", cac=f.money(cac)))


def _repeat_rate(v, f):
    _not_more_than(v["repeat_customers"], v["cohort_customers"], tr("finance.metrics.catalog.repeat_customers"), tr("finance.metrics.catalog.customers_in_the_group_2"))
    rate = _div(v["repeat_customers"], v["cohort_customers"], tr("finance.metrics.catalog.customers_in_the_group")) * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.of_customers_in_this_group_bought", rate=f.pct(rate)))


def _retention(v, f):
    _require_positive(v["customers_start"], tr("finance.metrics.catalog.customers_at_the_start_of_the"))
    _not_more_than(v["new_customers_period"], v["customers_end"], tr("finance.metrics.catalog.new_customers"), tr("finance.metrics.catalog.customers_at_the_end_of_the"))
    retained = v["customers_end"] - v["new_customers_period"]
    _not_more_than(retained, v["customers_start"], tr("finance.metrics.catalog.customers_kept_end_new"), tr("finance.metrics.catalog.customers_at_the_start"))
    rate = retained / v["customers_start"] * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.you_kept_of_the_customers_you", rate=f.pct(rate)))


def _churn(v, f):
    _require_positive(v["customers_start"], tr("finance.metrics.catalog.customers_at_the_start_of_the"))
    _not_more_than(v["customers_lost"], v["customers_start"], tr("finance.metrics.catalog.customers_lost"), tr("finance.metrics.catalog.customers_at_the_start"))
    rate = v["customers_lost"] / v["customers_start"] * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.of_your_customers_stopped_buying_during", rate=f.pct(rate)))


def _ltv(v, f):
    if v["gross_margin_pct"] > HUNDRED:
        raise Invalid(tr("finance.metrics.catalog.gross_margin_cannot_be_more_than"))
    ltv = v["average_order_value"] * v["purchases_per_year"] * v["customer_lifespan_years"] * v["gross_margin_pct"] / HUNDRED
    return Outcome(ltv, tr("finance.metrics.catalog.estimated_gross_profit_from_an_average", ltv=f.money(ltv)))


def _ltv_cac(v, f):
    _require_positive(v["cac"], tr("finance.metrics.catalog.cac"))
    _require_positive(v["ltv"], tr("finance.metrics.catalog.ltv"))
    ratio = v["ltv"] / v["cac"]
    verdict = (tr("finance.metrics.catalog.this_is_generally_considered_healthy_3") if ratio >= 3
               else tr("finance.metrics.catalog.each_customer_earns_back_their_acquisition") if ratio >= 1
               else tr("finance.metrics.catalog.customers_are_worth_less_than_they"))  # fmt: skip
    return Outcome(ratio, tr("finance.metrics.catalog.each_customer_is_expected_to_bring", ratio=f.number(ratio), verdict=verdict))


def _cac_payback(v, f):
    _require_positive(v["monthly_gross_profit_per_customer"], tr("finance.metrics.catalog.monthly_gross_profit_per_customer"))
    months = v["cac"] / v["monthly_gross_profit_per_customer"]
    return Outcome(months, tr("finance.metrics.catalog.it_takes_about_months_of_gross", months=f.number(months, 1)))


CUSTOMERS = [
    Metric("cac", lt("finance.metrics.catalog.customer_acquisition_cost_cac"), Category.CUSTOMERS, Unit.MONEY,
           lt("finance.metrics.catalog.average_cost_of_winning_one_new"), lt("finance.metrics.catalog.cac_acquisition_costs_new_customers_acquired"),
           (CAC_COSTS, count("new_customers", lt("finance.metrics.catalog.new_customers_acquired"), lt("finance.metrics.catalog.first_time_paying_customers_in_the"))),
           _cac, (lt("finance.metrics.catalog.use_costs_and_new_customers_from"),)),
    Metric("repeat_purchase_rate", lt("finance.metrics.catalog.repeat_purchase_rate"), Category.CUSTOMERS, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_a_group_of_customers"),
           lt("finance.metrics.catalog.repeat_purchase_rate_customers_who_bought"),
           (count("repeat_customers", lt("finance.metrics.catalog.customers_who_bought_more_than_once")),
            count("cohort_customers", lt("finance.metrics.catalog.customers_in_the_group"), lt("finance.metrics.catalog.for_example_everyone_who_first_bought"))),
           _repeat_rate, (lt("finance.metrics.catalog.both_numbers_must_describe_the_same"),)),
    Metric("retention_rate", lt("finance.metrics.catalog.customer_retention_rate"), Category.CUSTOMERS, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_existing_customers_you_kept"),
           lt("finance.metrics.catalog.retention_rate_customers_at_end_new"),
           (count("customers_start", lt("finance.metrics.catalog.customers_at_start_of_period")), count("customers_end", lt("finance.metrics.catalog.customers_at_end_of_period")),
            count("new_customers_period", lt("finance.metrics.catalog.new_customers_during_period"))), _retention),
    Metric("churn_rate", lt("finance.metrics.catalog.customer_churn_rate"), Category.CUSTOMERS, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_customers_who_stopped_buying"),
           lt("finance.metrics.catalog.churn_rate_customers_lost_customers_at"),
           (count("customers_lost", lt("finance.metrics.catalog.customers_lost")), count("customers_start", lt("finance.metrics.catalog.customers_at_start_of_period"))), _churn),
    Metric("ltv", lt("finance.metrics.catalog.customer_lifetime_value_ltv"), Category.CUSTOMERS, Unit.MONEY,
           lt("finance.metrics.catalog.estimated_gross_profit_an_average_customer"),
           lt("finance.metrics.catalog.ltv_average_spend_per_purchase_purchases"),
           (money("average_order_value", lt("finance.metrics.catalog.average_spend_per_purchase"), lt("finance.metrics.catalog.what_a_customer_spends_each_time")),
            number("purchases_per_year", lt("finance.metrics.catalog.purchases_per_customer_per_year")),
            number("customer_lifespan_years", lt("finance.metrics.catalog.expected_customer_lifespan"), InputKind.YEARS),
            number("gross_margin_pct", lt("finance.metrics.catalog.gross_margin"), InputKind.PERCENT, allow_negative=True)),
           _ltv, (lt("finance.metrics.catalog.this_is_an_estimate_built_from"),
                  lt("finance.metrics.catalog.ltv_here_is_based_on_gross")),
           always_estimate=True),
    Metric("ltv_cac_ratio", lt("finance.metrics.catalog.ltv_to_cac_ratio"), Category.CUSTOMERS, Unit.RATIO,
           lt("finance.metrics.catalog.how_many_times_a_customer_s"),
           lt("finance.metrics.catalog.ltv_cac_ltv_cac"),
           (money("ltv", lt("finance.metrics.catalog.customer_lifetime_value_ltv"), allow_negative=True),
            money("cac", lt("finance.metrics.catalog.customer_acquisition_cost_cac"))), _ltv_cac,
           (lt("finance.metrics.catalog.only_meaningful_when_both_figures_describe"),),
           confirmations=(Confirmation("same_customers", lt("finance.metrics.catalog.ltv_and_cac_are_for_the")),
                          Confirmation("margin_basis", lt("finance.metrics.catalog.ltv_is_based_on_gross_margin"))),
           always_estimate=True),
    Metric("cac_payback", lt("finance.metrics.catalog.cac_payback_period"), Category.CUSTOMERS, Unit.MONTHS,
           lt("finance.metrics.catalog.how_many_months_it_takes_to"),
           lt("finance.metrics.catalog.cac_payback_cac_monthly_gross_profit"),
           (money("cac", lt("finance.metrics.catalog.customer_acquisition_cost_cac")),
            money("monthly_gross_profit_per_customer", lt("finance.metrics.catalog.monthly_gross_profit_per_customer"), allow_negative=True)),
           _cac_payback),
]  # fmt: skip

# ================================================================== 5. Cash Flow & Liquidity

NOT_A_STATEMENT = lt("finance.metrics.catalog.this_is_a_simple_calculation_from")
CURRENT_ASSETS = money("current_assets", lt("finance.metrics.catalog.current_assets"), lt("finance.metrics.catalog.cash_bank_balances_receivables_stock_and"))
CURRENT_LIABILITIES = money("current_liabilities", lt("finance.metrics.catalog.current_liabilities"), lt("finance.metrics.catalog.bills_supplier_dues_short_term_loans"))


def _net_cash_flow(v, f):
    net = v["cash_inflows"] - v["cash_outflows"]
    text = (tr("finance.metrics.catalog.more_cash_came_in_than_went", net=f.money(net)) if net >= 0
            else tr("finance.metrics.catalog.more_cash_went_out_than_came", value=f.money(-net)))  # fmt: skip
    return Outcome(net, text)


def _operating_cash_flow(v, f):
    ocf = v["cash_from_customers"] - v["cash_paid_operating"] - v["taxes_paid"]
    text = (tr("finance.metrics.catalog.day_to_day_operations_generated_of", ocf=f.money(ocf)) if ocf >= 0
            else tr("finance.metrics.catalog.day_to_day_operations_used_of", value=f.money(-ocf)))  # fmt: skip
    return Outcome(ocf, text)


def _burn(v, f):
    _require_positive(v["months"], tr("finance.metrics.catalog.number_of_months"))
    burn = (v["cash_outflows"] - v["cash_inflows"]) / v["months"]
    if burn <= 0:
        raise NotApplicable(tr("finance.metrics.catalog.cash_grew_by_per_month_on", value=f.money(-burn)))
    return Outcome(burn, tr("finance.metrics.catalog.on_average_the_business_used_more", burn=f.money(burn)))


def _runway(v, f):
    if v["monthly_net_burn"] <= 0:
        raise NotApplicable(tr("finance.metrics.catalog.there_is_no_net_cash_burn"))
    months = v["available_cash"] / v["monthly_net_burn"]
    return Outcome(months, tr("finance.metrics.catalog.at_the_current_burn_of_a", v=f.money(v['monthly_net_burn']), v2=f.money(v['available_cash']), months=f.number(months, 1)))  # fmt: skip


def _current_ratio(v, f):
    ratio = _div(v["current_assets"], v["current_liabilities"], tr("finance.metrics.catalog.current_liabilities"))
    verdict = tr("finance.metrics.catalog.enough") if ratio >= 1 else tr("finance.metrics.catalog.not_enough")
    return Outcome(ratio, tr("finance.metrics.catalog.you_have_of_short_term_assets", ratio=f.money(ratio), value=f.money(1), verdict=verdict))  # fmt: skip


def _quick_ratio(v, f):
    liquid = v["cash_and_equivalents"] + v["marketable_securities"] + v["accounts_receivable"]
    ratio = _div(liquid, v["current_liabilities"], tr("finance.metrics.catalog.current_liabilities"))
    return Outcome(ratio, tr("finance.metrics.catalog.without_selling_any_stock_you_have", ratio=f.money(ratio), value=f.money(1)))


def _working_capital(v, f):
    wc = v["current_assets"] - v["current_liabilities"]
    text = (tr("finance.metrics.catalog.short_term_assets_exceed_short_term", wc=f.money(wc)) if wc >= 0
            else tr("finance.metrics.catalog.short_term_obligations_exceed_short_term", value=f.money(-wc)))  # fmt: skip
    return Outcome(wc, text)


def _dso(v, f):
    _require_positive(v["days_in_period"], tr("finance.metrics.catalog.days_in_the_period"))
    dso = _div(v["average_receivables"], v["credit_sales"], tr("finance.metrics.catalog.credit_sales")) * v["days_in_period"]
    return Outcome(dso, tr("finance.metrics.catalog.customers_take_about_days_on_average", dso=f.number(dso, 1)))


def _dpo(v, f):
    _require_positive(v["days_in_period"], tr("finance.metrics.catalog.days_in_the_period"))
    dpo = _div(v["average_payables"], v["purchases_or_cogs"], tr("finance.metrics.catalog.purchases_or_cogs")) * v["days_in_period"]
    return Outcome(dpo, tr("finance.metrics.catalog.you_take_about_days_on_average", dpo=f.number(dpo, 1)))


CASH = [
    Metric("net_cash_flow", lt("finance.metrics.catalog.net_cash_flow"), Category.CASH, Unit.MONEY,
           lt("finance.metrics.catalog.the_difference_between_all_cash_received"),
           lt("finance.metrics.catalog.net_cash_flow_cash_inflows_cash"),
           (money("cash_inflows", lt("finance.metrics.catalog.cash_inflows"), lt("finance.metrics.catalog.all_money_actually_received_not_invoices")),
            money("cash_outflows", lt("finance.metrics.catalog.cash_outflows"), lt("finance.metrics.catalog.all_money_actually_paid_out_including"))),
           _net_cash_flow, (NOT_A_STATEMENT, lt("finance.metrics.catalog.cash_flow_is_not_profit_it"))),
    Metric("operating_cash_flow", lt("finance.metrics.catalog.operating_cash_flow_simplified"), Category.CASH, Unit.MONEY,
           lt("finance.metrics.catalog.cash_generated_by_day_to_day"),
           lt("finance.metrics.catalog.operating_cash_flow_cash_received_from"),
           (money("cash_from_customers", lt("finance.metrics.catalog.cash_received_from_customers")),
            money("cash_paid_operating", lt("finance.metrics.catalog.cash_paid_for_operating_costs"), lt("finance.metrics.catalog.suppliers_salaries_rent_and_other_running")),
            money("taxes_paid", lt("finance.metrics.catalog.taxes_paid"), required=False)),
           _operating_cash_flow, (NOT_A_STATEMENT,)),
    Metric("monthly_burn", lt("finance.metrics.catalog.average_monthly_net_cash_burn"), Category.CASH, Unit.MONEY,
           lt("finance.metrics.catalog.for_a_business_spending_more_cash"),
           lt("finance.metrics.catalog.average_monthly_net_burn_cash_outflows"),
           (money("cash_inflows", lt("finance.metrics.catalog.cash_inflows_for_the_period")), money("cash_outflows", lt("finance.metrics.catalog.cash_outflows_for_the_period")),
            number("months", lt("finance.metrics.catalog.number_of_months"), InputKind.MONTHS)), _burn, (NOT_A_STATEMENT,)),
    Metric("cash_runway", lt("finance.metrics.catalog.cash_runway"), Category.CASH, Unit.MONTHS,
           lt("finance.metrics.catalog.how_many_months_your_cash_would"),
           lt("finance.metrics.catalog.cash_runway_available_cash_average_monthly"),
           (money("available_cash", lt("finance.metrics.catalog.available_cash"), lt("finance.metrics.catalog.cash_and_bank_balances_you_can")),
            money("monthly_net_burn", lt("finance.metrics.catalog.average_monthly_net_burn"), lt("finance.metrics.catalog.use_the_burn_calculator_above_zero"),
                  allow_negative=True)),
           _runway, (lt("finance.metrics.catalog.assumes_the_burn_rate_stays_the"),)),
    Metric("current_ratio", lt("finance.metrics.catalog.current_ratio"), Category.CASH, Unit.RATIO,
           lt("finance.metrics.catalog.can_short_term_assets_cover_short"), lt("finance.metrics.catalog.current_ratio_current_assets_current_liabili"),
           (CURRENT_ASSETS, CURRENT_LIABILITIES), _current_ratio),
    Metric("quick_ratio", lt("finance.metrics.catalog.quick_ratio"), Category.CASH, Unit.RATIO,
           lt("finance.metrics.catalog.like_the_current_ratio_but_counting"),
           lt("finance.metrics.catalog.quick_ratio_cash_and_equivalents_marketable"),
           (money("cash_and_equivalents", lt("finance.metrics.catalog.cash_and_bank_balances")),
            money("marketable_securities", lt("finance.metrics.catalog.marketable_securities"), lt("finance.metrics.catalog.investments_you_could_sell_within_days"), required=False),
            money("accounts_receivable", lt("finance.metrics.catalog.accounts_receivable"), lt("finance.metrics.catalog.money_customers_owe_you")), CURRENT_LIABILITIES), _quick_ratio),
    Metric("working_capital", lt("finance.metrics.catalog.working_capital"), Category.CASH, Unit.MONEY,
           lt("finance.metrics.catalog.the_money_available_to_run_the"),
           lt("finance.metrics.catalog.working_capital_current_assets_current_liabi"), (CURRENT_ASSETS, CURRENT_LIABILITIES), _working_capital),
    Metric("dso", lt("finance.metrics.catalog.days_sales_outstanding_dso"), Category.CASH, Unit.DAYS,
           lt("finance.metrics.catalog.average_number_of_days_customers_take"),
           lt("finance.metrics.catalog.dso_average_accounts_receivable_credit_sales"),
           (money("average_receivables", lt("finance.metrics.catalog.average_accounts_receivable"), lt("finance.metrics.catalog.average_of_receivables_at_the_start")),
            money("credit_sales", lt("finance.metrics.catalog.credit_sales"), lt("finance.metrics.catalog.sales_made_on_credit_invoiced_paid")), DAYS),
           _dso, (lt("finance.metrics.catalog.use_credit_sales_only_cash_sales"),)),
    Metric("dpo", lt("finance.metrics.catalog.days_payable_outstanding_dpo"), Category.CASH, Unit.DAYS,
           lt("finance.metrics.catalog.average_number_of_days_you_take"),
           lt("finance.metrics.catalog.dpo_average_accounts_payable_purchases_or"),
           (money("average_payables", lt("finance.metrics.catalog.average_accounts_payable"), lt("finance.metrics.catalog.average_of_what_you_owed_suppliers")),
            money("purchases_or_cogs", lt("finance.metrics.catalog.purchases_on_credit_or_cogs")), DAYS), _dpo),
]  # fmt: skip

# ================================================================== 6. Inventory & Operations


def _average_inventory(v) -> Decimal:
    return (v["opening_inventory"] + v["closing_inventory"]) / 2


def _turnover(v, f):
    turnover = _div(v["cogs"], _average_inventory(v), tr("finance.metrics.catalog.average_inventory"))
    return Outcome(turnover, tr("finance.metrics.catalog.your_average_stock_was_sold_and", turnover=f.number(turnover)))


def _inventory_days(v, f):
    _require_positive(v["days_in_period"], tr("finance.metrics.catalog.days_in_the_period"))
    turnover = _div(v["cogs"], _average_inventory(v), tr("finance.metrics.catalog.average_inventory"))
    days = _div(v["days_in_period"], turnover, tr("finance.metrics.catalog.inventory_turnover_because_cogs_is_zero"))
    return Outcome(days, tr("finance.metrics.catalog.stock_sits_for_about_days_on", days=f.number(days, 1)))


def _sell_through(v, f):
    available = v["opening_units"] + v["units_received"]
    _not_more_than(v["units_sold"], available, tr("finance.metrics.catalog.units_sold"), tr("finance.metrics.catalog.units_available_opening_stock_units_received"))
    rate = _div(v["units_sold"], available, tr("finance.metrics.catalog.units_available")) * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.you_sold_of_the_stock_that", rate=f.pct(rate)))


def _gmroi(v, f):
    gmroi = _div(v["gross_margin_amount"], _average_inventory(v), tr("finance.metrics.catalog.average_inventory"))
    return Outcome(gmroi, tr("finance.metrics.catalog.every_invested_in_stock_at_cost", value=f.money(1), gmroi=f.money(gmroi)))


def _stockout_rate(v, f):
    _require_positive(v["days_in_period"], tr("finance.metrics.catalog.days_in_the_period"))
    _not_more_than(v["days_out_of_stock"], v["days_in_period"], tr("finance.metrics.catalog.days_out_of_stock"), tr("finance.metrics.catalog.days_in_the_period_2"))
    rate = v["days_out_of_stock"] / v["days_in_period"] * HUNDRED
    return Outcome(rate, tr("finance.metrics.catalog.the_item_was_unavailable_of_the", rate=f.pct(rate)))


def _slow_moving(v, f):
    _not_more_than(v["slow_moving_value"], v["total_inventory_value"], tr("finance.metrics.catalog.slow_moving_stock_value"), tr("finance.metrics.catalog.total_stock_value_2"))
    share = _div(v["slow_moving_value"], v["total_inventory_value"], tr("finance.metrics.catalog.total_stock_value")) * HUNDRED
    return Outcome(share, tr("finance.metrics.catalog.of_the_money_tied_up_in", share=f.pct(share)))


INVENTORY_NOTE = (lt("finance.metrics.catalog.uses_figures_you_enter_when_forqen"))  # fmt: skip

INVENTORY = [
    Metric("inventory_turnover", lt("finance.metrics.catalog.inventory_turnover"), Category.INVENTORY, Unit.MULTIPLE,
           lt("finance.metrics.catalog.how_many_times_your_average_stock"),
           lt("finance.metrics.catalog.inventory_turnover_cogs_average_inventory_wh"),
           (COGS, OPENING_INVENTORY, CLOSING_INVENTORY), _turnover, (INVENTORY_NOTE,)),
    Metric("inventory_days", lt("finance.metrics.catalog.inventory_days"), Category.INVENTORY, Unit.DAYS,
           lt("finance.metrics.catalog.average_number_of_days_stock_sits"),
           lt("finance.metrics.catalog.inventory_days_days_in_the_period"),
           (COGS, OPENING_INVENTORY, CLOSING_INVENTORY, DAYS), _inventory_days, (INVENTORY_NOTE,)),
    Metric("sell_through_rate", lt("finance.metrics.catalog.sell_through_rate"), Category.INVENTORY, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_the_stock_available_in"),
           lt("finance.metrics.catalog.sell_through_rate_units_sold_opening"),
           (count("units_sold", lt("finance.metrics.catalog.units_sold")), count("opening_units", lt("finance.metrics.catalog.units_in_stock_at_start")),
            count("units_received", lt("finance.metrics.catalog.units_received_during_the_period"))), _sell_through, (INVENTORY_NOTE,)),
    Metric("gmroi", lt("finance.metrics.catalog.gross_margin_return_on_inventory_investment"), Category.INVENTORY, Unit.MULTIPLE,
           lt("finance.metrics.catalog.gross_margin_earned_for_each_rupee"),
           lt("finance.metrics.catalog.gmroi_gross_margin_amount_average_inventory"),
           (money("gross_margin_amount", lt("finance.metrics.catalog.gross_margin_amount_revenue_cogs"), allow_negative=True),
            OPENING_INVENTORY, CLOSING_INVENTORY), _gmroi, (INVENTORY_NOTE,)),
    Metric("stockout_rate", lt("finance.metrics.catalog.stock_out_indicator"), Category.INVENTORY, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_the_period_an_item"),
           lt("finance.metrics.catalog.stock_out_rate_days_out_of"),
           (number("days_out_of_stock", lt("finance.metrics.catalog.days_out_of_stock"), InputKind.DAYS), DAYS), _stockout_rate, (INVENTORY_NOTE,)),
    Metric("slow_moving_share", lt("finance.metrics.catalog.slow_moving_stock_indicator"), Category.INVENTORY, Unit.PERCENT,
           lt("finance.metrics.catalog.share_of_your_stock_value_in"),
           lt("finance.metrics.catalog.slow_moving_share_value_of_slow"),
           (money("slow_moving_value", lt("finance.metrics.catalog.value_of_slow_moving_stock_at")),
            money("total_inventory_value", lt("finance.metrics.catalog.total_stock_value_at_cost"))), _slow_moving, (INVENTORY_NOTE,)),
]  # fmt: skip

METRICS: tuple[Metric, ...] = (*MARKETING, *PROFITABILITY, *SALES, *CUSTOMERS, *CASH, *INVENTORY)
METRICS_BY_KEY: dict[str, Metric] = {m.key: m for m in METRICS}

AD_CHANNELS = (lt("finance.metrics.catalog.meta_ads"), lt("finance.metrics.catalog.google_ads"), lt("finance.metrics.catalog.amazon_ads"), lt("finance.metrics.catalog.other"))


def get_metric(key: str) -> Metric:
    try:
        return METRICS_BY_KEY[key]
    except KeyError:
        raise KeyError(tr("finance.metrics.catalog.unknown_metric", key_=key)) from None


def metrics_in(category: Category) -> list[Metric]:
    return [m for m in METRICS if m.category is category]
