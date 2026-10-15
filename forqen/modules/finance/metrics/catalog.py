"""Every Metrics Center metric: what it means, its formula, its inputs and how to read the result.

Compute functions receive validated Decimal inputs and raise Undefined / Invalid /
NotApplicable instead of ever returning a misleading number.
"""

from __future__ import annotations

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
        raise Undefined(f"{denominator_label} is zero, so this cannot be calculated (division by zero).")
    return numerator / denominator


def _require_positive(value: Decimal, label: str, why: str = "for this metric to be meaningful") -> None:
    if value <= 0:
        raise Undefined(f"{label} must be above zero {why}.")


def _not_more_than(part: Decimal, whole: Decimal, part_label: str, whole_label: str) -> None:
    if part > whole:
        raise Invalid(f"{part_label} cannot be more than {whole_label}. Check the figures cover the same group and period.")


def money(key: str, label: str, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, InputKind.MONEY, help, **kw)


def count(key: str, label: str, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, InputKind.COUNT, help, **kw)


def number(key: str, label: str, kind: InputKind = InputKind.NUMBER, help: str = "", **kw) -> InputSpec:
    return InputSpec(key, label, kind, help, **kw)


def _growth(current: Decimal, previous: Decimal, what: str, f: Formatter) -> Outcome:
    if previous <= 0:
        raise Undefined(
            f"Growth % is not meaningful when the previous period's {what} is zero or negative. "
            f"Compare the amounts directly instead: {f.money(previous)} → {f.money(current)}."
        )
    change = (current - previous) / previous * HUNDRED
    direction = "grew" if change > 0 else "fell" if change < 0 else "did not change"
    amount = f" by {f.pct(abs(change))}" if change else ""
    return Outcome(change, f"{what.capitalize()} {direction}{amount}, from {f.money(previous)} to {f.money(current)}.")


ATTRIBUTION = (
    "Ad platforms report “attributed” revenue using their own attribution windows and models, so the same "
    "campaign can show a different ROAS in Meta Ads and Google Ads, or after changing the attribution setting.",
    "Attributed revenue is not necessarily extra (incremental) revenue: some of those customers might have bought "
    "anyway. It is also revenue, not profit.",
)
REVENUE_NOT_CASH = "Revenue is what you earned in the period, which is not the same as the cash you received."

# ------------------------------------------------------------------ shared inputs

AD_SPEND = money("ad_spend", "Ad spend", "What you paid the ad platform for this period and channel.")
ATTRIBUTED_REVENUE = money("attributed_revenue", "Attributed ad revenue", "Revenue the ad platform reports as coming from these ads.")
TOTAL_REVENUE = money("total_revenue", "Total revenue", "All revenue in the same period, from every channel.", allow_negative=True)
CLICKS = count("clicks", "Clicks", "Clicks on your ads, as reported by the platform.")
IMPRESSIONS = count("impressions", "Impressions", "How many times your ads were shown.")
CONVERSIONS = count("conversions", "Conversions", "Purchases or other goal actions the platform reports.")
LEADS = count("leads", "Leads", "Enquiries, form fills or sign-ups from these ads.")
CUSTOMERS_FROM_LEADS = count("customers_acquired", "Customers acquired", "Leads from this group who became paying customers.")

REVENUE = money("revenue", "Revenue", "Sales in the period after discounts and refunds. " + REVENUE_NOT_CASH, allow_negative=True)
COGS = money("cogs", "Cost of goods sold (COGS)", "Direct cost of what you sold: stock bought for resale, raw materials, direct labour.")
OPEX = money("operating_expenses", "Operating expenses", "Running costs not in COGS: rent, salaries, utilities, marketing, software.")
NET_PROFIT = money("net_profit", "Net profit", "Profit after all expenses for the period. Enter a negative number for a loss.", allow_negative=True)
FIXED_COSTS = money("fixed_costs", "Fixed costs for the period", "Costs that do not change with sales volume: rent, salaries, subscriptions.")
PRICE = money("price_per_unit", "Selling price per unit", "Price you receive per unit, excluding GST you collect for the government.")
VARIABLE_COST = money("variable_cost_per_unit", "Variable cost per unit", "Cost that rises with each unit sold: materials, packaging, delivery, payment fees.")
DAYS = number("days_in_period", "Days in the period", InputKind.DAYS, "For example 30 for a month, 91 for a quarter, 365 for a year.")
OPENING_INVENTORY = money("opening_inventory", "Inventory value at start (at cost)")
CLOSING_INVENTORY = money("closing_inventory", "Inventory value at end (at cost)")

# ================================================================== 1. Advertising & Marketing


def _roas(v, f):
    roas = _div(v["attributed_revenue"], v["ad_spend"], "Ad spend")
    return Outcome(roas, f"For every {f.money(1)} spent on these ads, the platform reports {f.money(roas)} of attributed revenue. "
                         "To know whether ads are profitable, compare this with your break-even ROAS (1 ÷ gross margin).")  # fmt: skip


def _acos(v, f):
    acos = _div(v["ad_spend"], v["attributed_revenue"], "Attributed ad revenue") * HUNDRED
    return Outcome(acos, f"Ad spend was {f.pct(acos)} of the revenue attributed to these ads. Lower is better. If ACOS is "
                         "higher than your gross margin %, these sales are probably not covering their ad cost.")  # fmt: skip


def _cpa(v, f):
    cpa = _div(v["ad_spend"], v["conversions"], "Conversions")
    return Outcome(cpa, f"Each conversion cost {f.money(cpa)} in ad spend on average.")


def _cpc(v, f):
    cpc = _div(v["ad_spend"], v["clicks"], "Clicks")
    return Outcome(cpc, f"Each click cost {f.money(cpc)} on average.")


def _cpm(v, f):
    cpm = _div(v["ad_spend"], v["impressions"], "Impressions") * 1000
    return Outcome(cpm, f"It cost {f.money(cpm)} to show your ads 1,000 times.")


def _ctr(v, f):
    _not_more_than(v["clicks"], v["impressions"], "Clicks", "impressions")
    ctr = _div(v["clicks"], v["impressions"], "Impressions") * HUNDRED
    return Outcome(ctr, f"{f.pct(ctr)} of the people who saw your ads clicked them.")


def _conversion_rate(v, f):
    rate = _div(v["conversions"], v["clicks"], "Clicks") * HUNDRED
    notes = ()
    if rate > HUNDRED:
        notes = ("Conversions are higher than clicks. Platforms can count conversions from people who saw but did "
                 "not click an ad (view-through), so check the platform's conversion settings.",)  # fmt: skip
    return Outcome(rate, f"{f.pct(rate)} of clicks turned into a conversion.", notes)


def _ad_spend_share(v, f):
    _require_positive(v["total_revenue"], "Total revenue")
    share = v["ad_spend"] / v["total_revenue"] * HUNDRED
    return Outcome(share, f"Advertising cost {f.pct(share)} of your total revenue for the period.")


def _cost_per_lead(v, f):
    cpl = _div(v["ad_spend"], v["leads"], "Leads")
    return Outcome(cpl, f"Each lead cost {f.money(cpl)} in ad spend.")


def _lead_to_customer(v, f):
    _not_more_than(v["customers_acquired"], v["leads"], "Customers acquired", "leads")
    rate = _div(v["customers_acquired"], v["leads"], "Leads") * HUNDRED
    return Outcome(rate, f"{f.pct(rate)} of leads became paying customers.")


MARKETING = [
    Metric("roas", "Return on ad spend (ROAS)", Category.MARKETING, Unit.MULTIPLE,
           "How much revenue the ad platform credits to your ads for each rupee spent.",
           "ROAS = Attributed ad revenue ÷ Ad spend", (ATTRIBUTED_REVENUE, AD_SPEND), _roas,
           ATTRIBUTION + ("ROAS is not ROI: it compares revenue to ad spend and ignores product costs.",)),
    Metric("acos", "Advertising cost of sales (ACOS)", Category.MARKETING, Unit.PERCENT,
           "Ad spend as a share of the revenue attributed to those ads (the inverse of ROAS).",
           "ACOS = Ad spend ÷ Attributed ad revenue × 100", (AD_SPEND, ATTRIBUTED_REVENUE), _acos, ATTRIBUTION),
    Metric("cpa", "Cost per acquisition (CPA)", Category.MARKETING, Unit.MONEY,
           "Average ad spend for each conversion (purchase, sign-up or other goal).",
           "CPA = Ad spend ÷ Conversions", (AD_SPEND, CONVERSIONS), _cpa),
    Metric("cpc", "Cost per click (CPC)", Category.MARKETING, Unit.MONEY,
           "Average amount paid for each click on your ads.", "CPC = Ad spend ÷ Clicks", (AD_SPEND, CLICKS), _cpc),
    Metric("cpm", "Cost per thousand impressions (CPM)", Category.MARKETING, Unit.MONEY,
           "Cost of showing your ads 1,000 times.", "CPM = Ad spend ÷ Impressions × 1,000", (AD_SPEND, IMPRESSIONS), _cpm),
    Metric("ctr", "Click-through rate (CTR)", Category.MARKETING, Unit.PERCENT,
           "Share of ad views that led to a click.", "CTR = Clicks ÷ Impressions × 100", (CLICKS, IMPRESSIONS), _ctr),
    Metric("conversion_rate", "Conversion rate", Category.MARKETING, Unit.PERCENT,
           "Share of clicks that led to a conversion.", "Conversion rate = Conversions ÷ Clicks × 100",
           (CONVERSIONS, CLICKS), _conversion_rate),
    Metric("ad_spend_share", "Ad spend as % of total revenue", Category.MARKETING, Unit.PERCENT,
           "How much of all your revenue goes on advertising.", "Ad spend % = Ad spend ÷ Total revenue × 100",
           (AD_SPEND, TOTAL_REVENUE), _ad_spend_share, (REVENUE_NOT_CASH,)),
    Metric("cost_per_lead", "Cost per lead (CPL)", Category.MARKETING, Unit.MONEY,
           "Average ad spend for each new lead.", "CPL = Ad spend ÷ Leads", (AD_SPEND, LEADS), _cost_per_lead),
    Metric("lead_to_customer", "Lead-to-customer conversion rate", Category.MARKETING, Unit.PERCENT,
           "Share of leads who became paying customers.", "Lead-to-customer rate = Customers acquired ÷ Leads × 100",
           (CUSTOMERS_FROM_LEADS, LEADS), _lead_to_customer),
]  # fmt: skip

# ================================================================== 2. Finance & Profitability


def _gross_profit(v, f):
    gp = v["revenue"] - v["cogs"]
    text = (f"After direct costs you kept {f.money(gp)}." if gp >= 0
            else f"Direct costs were {f.money(-gp)} more than revenue: you lose money on each sale before other costs.")  # fmt: skip
    return Outcome(gp, text)


def _gross_margin(v, f):
    _require_positive(v["revenue"], "Revenue")
    gm = (v["revenue"] - v["cogs"]) / v["revenue"] * HUNDRED
    return Outcome(gm, f"You keep {f.pct(gm)} of each sale after direct costs, to pay running costs and make a profit.")


def _operating_profit(v, f):
    op = v["revenue"] - v["cogs"] - v["operating_expenses"]
    text = (f"Your core business made {f.money(op)} before interest and tax." if op >= 0
            else f"Your core business lost {f.money(-op)} before interest and tax.")  # fmt: skip
    return Outcome(op, text)


def _net_profit(v, f):
    expenses = v["cogs"] + v["operating_expenses"] + v["interest_expense"] + v["tax_expense"] + v["other_expenses"]
    net = v["revenue"] - expenses
    text = (f"After all {f.money(expenses)} of expenses, the business made a profit of {f.money(net)}." if net >= 0
            else f"Expenses of {f.money(expenses)} were higher than revenue: a loss of {f.money(-net)}.")  # fmt: skip
    return Outcome(net, text)


def _net_margin(v, f):
    _require_positive(v["revenue"], "Revenue")
    margin = v["net_profit"] / v["revenue"] * HUNDRED
    text = (f"You keep {f.pct(margin)} of revenue as profit." if margin >= 0
            else f"You lose {f.pct(-margin)} of revenue: expenses exceed revenue.")  # fmt: skip
    return Outcome(margin, text)


def _expense_ratio(v, f):
    _require_positive(v["revenue"], "Revenue")
    ratio = v["selected_expenses"] / v["revenue"] * HUNDRED
    return Outcome(ratio, f"These expenses use {f.pct(ratio)} of your revenue.")


def _revenue_growth(v, f):
    return _growth(v["current_revenue"], v["previous_revenue"], "revenue", f)


def _expense_growth(v, f):
    return _growth(v["current_expenses"], v["previous_expenses"], "expenses", f)


def _contribution(v) -> Decimal:
    if v["price_per_unit"] <= 0:
        raise Invalid("Selling price per unit must be above zero.")
    margin = v["price_per_unit"] - v["variable_cost_per_unit"]
    if margin <= 0:
        raise Undefined(
            "Each unit sells for no more than it costs to make or deliver (contribution margin is zero or negative), "
            "so selling more never covers fixed costs. Raise the price or lower the variable cost."
        )
    return margin


def _break_even_units(v, f):
    units = v["fixed_costs"] / _contribution(v)
    whole = units.to_integral_value(rounding=ROUND_CEILING)
    return Outcome(units, f"You need to sell {f.number(whole, 0)} units (exactly {f.number(units)}) in the period to cover "
                          f"{f.money(v['fixed_costs'])} of fixed costs. Every unit after that adds "
                          f"{f.money(v['price_per_unit'] - v['variable_cost_per_unit'])} of profit.")  # fmt: skip


def _break_even_revenue(v, f):
    ratio = _contribution(v) / v["price_per_unit"]
    revenue = v["fixed_costs"] / ratio
    return Outcome(revenue, f"Each {f.money(1)} of sales contributes {f.money(ratio)} towards fixed costs (contribution "
                            f"margin ratio {f.pct(ratio * HUNDRED)}), so you need {f.money(revenue)} of sales to break even.")  # fmt: skip


def _roi(v, f):
    _require_positive(v["investment_cost"], "Investment cost")
    roi = (v["investment_gain"] - v["investment_cost"]) / v["investment_cost"] * HUNDRED
    text = (f"The investment returned {f.pct(roi)} more than it cost." if roi >= 0
            else f"The investment lost {f.pct(-roi)} of what it cost.")  # fmt: skip
    return Outcome(roi, text)


def _roe(v, f):
    _require_positive(v["average_equity"], "Average owner's equity", "for ROE to be meaningful")
    roe = v["net_profit"] / v["average_equity"] * HUNDRED
    return Outcome(roe, f"The business earned {f.pct(roe)} on the money the owners have invested in it.")


def _roa(v, f):
    _require_positive(v["average_total_assets"], "Average total assets")
    roa = v["net_profit"] / v["average_total_assets"] * HUNDRED
    return Outcome(roa, f"The business earned {f.pct(roa)} on everything it owns.")


GROWTH_NOTE = "Use two periods of the same length (for example two full months), and the same definition of revenue."

PROFITABILITY = [
    Metric("gross_profit", "Gross profit", Category.PROFITABILITY, Unit.MONEY,
           "What is left from sales after paying the direct cost of the goods or services sold.",
           "Gross profit = Revenue − Cost of goods sold", (REVENUE, COGS), _gross_profit, (REVENUE_NOT_CASH,)),
    Metric("gross_margin", "Gross margin", Category.PROFITABILITY, Unit.PERCENT,
           "Gross profit as a share of revenue.", "Gross margin = (Revenue − COGS) ÷ Revenue × 100",
           (REVENUE, COGS), _gross_margin),
    Metric("operating_profit", "Operating profit", Category.PROFITABILITY, Unit.MONEY,
           "Profit from day-to-day operations, before interest and tax.",
           "Operating profit = Gross profit − Operating expenses = Revenue − COGS − Operating expenses",
           (REVENUE, COGS, OPEX), _operating_profit),
    # Not the Finance overview's "Net profit" (Revenue − Expenses, which leaves tax payments out of profit).
    Metric("net_profit", "Net profit after interest and tax", Category.PROFITABILITY, Unit.MONEY,
           "What remains after every expense, including interest and income tax. Total expenses = COGS + operating "
           "expenses + interest + tax + other expenses. The Finance overview's Net profit is Revenue − Expenses and leaves "
           "tax payments out.",
           "Net profit after interest and tax = Revenue − (COGS + Operating expenses + Interest + Tax + Other expenses)",
           (REVENUE, COGS, OPEX,
            money("interest_expense", "Interest expense", "Interest on loans (not the principal repaid).", required=False),
            money("tax_expense", "Tax expense", "Income tax for the period. Leave blank if not known.", required=False),
            money("other_expenses", "Other expenses", "Anything not included above.", required=False)),
           _net_profit, ("Profit is not the same as cash flow: loan repayments, asset purchases and unpaid invoices "
                         "affect cash but not profit.",)),
    Metric("net_margin", "Net profit margin", Category.PROFITABILITY, Unit.PERCENT,
           "Net profit as a share of revenue.", "Net profit margin = Net profit ÷ Revenue × 100",
           (NET_PROFIT, REVENUE), _net_margin),
    Metric("expense_ratio", "Expense ratio", Category.PROFITABILITY, Unit.PERCENT,
           "How much of your revenue a chosen group of expenses uses (for example salaries, or rent and utilities).",
           "Expense ratio = Selected expenses ÷ Revenue × 100",
           (money("selected_expenses", "Selected expenses", "Total of the expenses you want to measure."), REVENUE),
           _expense_ratio),
    Metric("revenue_growth", "Revenue growth", Category.PROFITABILITY, Unit.PERCENT,
           "How much revenue changed compared with an earlier period. A negative result means revenue fell.",
           "Revenue growth = (Current revenue − Previous revenue) ÷ Previous revenue × 100",
           (money("current_revenue", "Current-period revenue", allow_negative=True),
            money("previous_revenue", "Previous-period revenue", allow_negative=True)), _revenue_growth, (GROWTH_NOTE,)),
    Metric("expense_growth", "Expense growth", Category.PROFITABILITY, Unit.PERCENT,
           "How much expenses changed compared with an earlier period.",
           "Expense growth = (Current expenses − Previous expenses) ÷ Previous expenses × 100",
           (money("current_expenses", "Current-period expenses", allow_negative=True),
            money("previous_expenses", "Previous-period expenses", allow_negative=True)), _expense_growth, (GROWTH_NOTE,)),
    Metric("break_even_units", "Break-even units", Category.PROFITABILITY, Unit.UNITS,
           "How many units you must sell to cover your fixed costs.",
           "Break-even units = Fixed costs ÷ (Selling price per unit − Variable cost per unit)",
           (FIXED_COSTS, PRICE, VARIABLE_COST), _break_even_units),
    Metric("break_even_revenue", "Break-even revenue", Category.PROFITABILITY, Unit.MONEY,
           "How much you must sell (in money) to cover your fixed costs.",
           "Break-even revenue = Fixed costs ÷ Contribution margin ratio, where "
           "contribution margin ratio = (Price − Variable cost) ÷ Price",
           (FIXED_COSTS, PRICE, VARIABLE_COST), _break_even_revenue),
    Metric("roi", "Return on investment (ROI)", Category.PROFITABILITY, Unit.PERCENT,
           "Profit or loss from an investment compared with what it cost.",
           "ROI = (Gain from investment − Investment cost) ÷ Investment cost × 100",
           (money("investment_gain", "Gain from investment", "Total value the investment brought back (revenue it "
                  "generated minus its running costs, or its sale value).", allow_negative=True),
            money("investment_cost", "Investment cost", "Everything you spent on the investment.")),
           _roi, ("ROI is not ROAS: ROI compares profit with cost, ROAS compares revenue with ad spend.",)),
    Metric("roe", "Return on equity (ROE)", Category.PROFITABILITY, Unit.PERCENT,
           "Profit earned on the owners' money in the business.", "ROE = Net profit ÷ Average owner's equity × 100",
           (NET_PROFIT, money("average_equity", "Average owner's equity", "Average of equity at the start and end of "
                              "the period, from your balance sheet.", allow_negative=True)), _roe,
           ("Use net profit and equity for the same period, usually a full year.",)),
    Metric("roa", "Return on assets (ROA)", Category.PROFITABILITY, Unit.PERCENT,
           "Profit earned on everything the business owns.", "ROA = Net profit ÷ Average total assets × 100",
           (NET_PROFIT, money("average_total_assets", "Average total assets", "Average of total assets at the start "
                              "and end of the period, from your balance sheet.")), _roa,
           ("Use net profit and assets for the same period, usually a full year.",)),
]  # fmt: skip

# ================================================================== 3. Sales & Growth


def _aov(v, f):
    aov = _div(v["revenue"], v["orders"], "Number of sales transactions")
    return Outcome(aov, f"Each sale brought in {f.money(aov)} of revenue on average.")


def _revenue_per_customer(v, f):
    rpc = _div(v["revenue"], v["unique_customers"], "Number of customers")
    return Outcome(rpc, f"Each customer brought in {f.money(rpc)} of revenue on average in this period.")


def _sales_growth(v, f):
    return _growth(v["current_sales"], v["previous_sales"], "sales", f)


def _asp(v, f):
    asp = _div(v["revenue"], v["units_sold"], "Units sold")
    return Outcome(asp, f"You sold {f.number(v['units_sold'], 0)} units at an average of {f.money(asp)} each.")


SALES = [
    # Key "aov" kept so saved calculations still open. Not the Sales overview's "Average order value" (Sales booked ÷
    # completed orders): from your records this is revenue ÷ Income transactions.
    Metric("aov", "Average sale per transaction", Category.SALES, Unit.MONEY,
           "The average revenue from each sale. From your records, each Income transaction counts as one sale, so this is "
           "revenue ÷ Income transactions; it is not the Sales overview's average order value, which is Sales booked ÷ "
           "completed orders.", "Average sale per transaction = Revenue ÷ Number of sales transactions",
           (REVENUE, count("orders", "Number of sales transactions", "From your records: the number of Income transactions. "
                           "If you enter it yourself, count each sale once.")), _aov),
    Metric("revenue_per_customer", "Revenue per customer", Category.SALES, Unit.MONEY,
           "Average revenue from each different customer in the period.", "Revenue per customer = Revenue ÷ Unique customers",
           (REVENUE, count("unique_customers", "Unique customers", "Count each customer once, however many times they bought.")),
           _revenue_per_customer),
    Metric("sales_growth", "Sales revenue growth", Category.SALES, Unit.PERCENT,
           "How much revenue from sales changed compared with an earlier period. From your records this is revenue (money "
           "from sales in your transactions), not Sales booked from orders. A negative result means it fell.",
           "Sales revenue growth = (Current sales revenue − Previous sales revenue) ÷ Previous sales revenue × 100",
           (money("current_sales", "Current-period sales revenue", allow_negative=True),
            money("previous_sales", "Previous-period sales revenue", allow_negative=True)), _sales_growth, (GROWTH_NOTE,)),
    Metric("average_selling_price", "Units sold & average selling price", Category.SALES, Unit.MONEY,
           "The average price you actually received per unit sold.", "Average selling price = Revenue ÷ Units sold",
           (REVENUE, count("units_sold", "Units sold")), _asp),
]  # fmt: skip

# ================================================================== 4. Customer Acquisition & Retention

CAC_COSTS = money(
    "acquisition_costs", "Acquisition costs",
    "Everything spent to win new customers in the period: ad spend, marketing and sales salaries, agency fees, "
    "offers for first-time buyers. Do not include costs of serving existing customers.",
)  # fmt: skip


def _cac(v, f):
    cac = _div(v["acquisition_costs"], v["new_customers"], "New customers acquired")
    return Outcome(cac, f"Winning each new customer cost {f.money(cac)} on average.")


def _repeat_rate(v, f):
    _not_more_than(v["repeat_customers"], v["cohort_customers"], "Repeat customers", "customers in the group")
    rate = _div(v["repeat_customers"], v["cohort_customers"], "Customers in the group") * HUNDRED
    return Outcome(rate, f"{f.pct(rate)} of customers in this group bought more than once.")


def _retention(v, f):
    _require_positive(v["customers_start"], "Customers at the start of the period")
    _not_more_than(v["new_customers_period"], v["customers_end"], "New customers", "customers at the end of the period")
    retained = v["customers_end"] - v["new_customers_period"]
    _not_more_than(retained, v["customers_start"], "Customers kept (end − new)", "customers at the start")
    rate = retained / v["customers_start"] * HUNDRED
    return Outcome(rate, f"You kept {f.pct(rate)} of the customers you had at the start of the period.")


def _churn(v, f):
    _require_positive(v["customers_start"], "Customers at the start of the period")
    _not_more_than(v["customers_lost"], v["customers_start"], "Customers lost", "customers at the start")
    rate = v["customers_lost"] / v["customers_start"] * HUNDRED
    return Outcome(rate, f"{f.pct(rate)} of your customers stopped buying during the period.")


def _ltv(v, f):
    if v["gross_margin_pct"] > HUNDRED:
        raise Invalid("Gross margin cannot be more than 100%.")
    ltv = v["average_order_value"] * v["purchases_per_year"] * v["customer_lifespan_years"] * v["gross_margin_pct"] / HUNDRED
    return Outcome(ltv, f"Estimated gross profit from an average customer over their whole relationship with you: {f.money(ltv)}.")


def _ltv_cac(v, f):
    _require_positive(v["cac"], "CAC")
    _require_positive(v["ltv"], "LTV")
    ratio = v["ltv"] / v["cac"]
    verdict = ("This is generally considered healthy (3 or more)." if ratio >= 3
               else "Each customer earns back their acquisition cost, but with little room to spare." if ratio >= 1
               else "Customers are worth less than they cost to acquire.")  # fmt: skip
    return Outcome(ratio, f"Each customer is expected to bring {f.number(ratio)} times what it cost to acquire them. {verdict}")


def _cac_payback(v, f):
    _require_positive(v["monthly_gross_profit_per_customer"], "Monthly gross profit per customer")
    months = v["cac"] / v["monthly_gross_profit_per_customer"]
    return Outcome(months, f"It takes about {f.number(months, 1)} months of gross profit from a customer to earn back what you spent acquiring them.")


CUSTOMERS = [
    Metric("cac", "Customer acquisition cost (CAC)", Category.CUSTOMERS, Unit.MONEY,
           "Average cost of winning one new customer.", "CAC = Acquisition costs ÷ New customers acquired",
           (CAC_COSTS, count("new_customers", "New customers acquired", "First-time paying customers in the same period.")),
           _cac, ("Use costs and new customers from the same period and channels. Including only ad spend gives a "
                  "lower, “paid media” CAC; say which one you use when comparing.",)),
    Metric("repeat_purchase_rate", "Repeat purchase rate", Category.CUSTOMERS, Unit.PERCENT,
           "Share of a group of customers who bought more than once.",
           "Repeat purchase rate = Customers who bought more than once ÷ Customers in the group × 100",
           (count("repeat_customers", "Customers who bought more than once"),
            count("cohort_customers", "Customers in the group", "For example everyone who first bought in January.")),
           _repeat_rate, ("Both numbers must describe the same group of customers over the same time window.",)),
    Metric("retention_rate", "Customer retention rate", Category.CUSTOMERS, Unit.PERCENT,
           "Share of existing customers you kept over the period (new customers are excluded).",
           "Retention rate = (Customers at end − New customers) ÷ Customers at start × 100",
           (count("customers_start", "Customers at start of period"), count("customers_end", "Customers at end of period"),
            count("new_customers_period", "New customers during period")), _retention),
    Metric("churn_rate", "Customer churn rate", Category.CUSTOMERS, Unit.PERCENT,
           "Share of customers who stopped buying during the period.",
           "Churn rate = Customers lost ÷ Customers at start × 100",
           (count("customers_lost", "Customers lost"), count("customers_start", "Customers at start of period")), _churn),
    Metric("ltv", "Customer lifetime value (LTV)", Category.CUSTOMERS, Unit.MONEY,
           "Estimated gross profit an average customer brings over their whole relationship with you.",
           "LTV = Average spend per purchase × Purchases per year × Customer lifespan (years) × Gross margin %",
           (money("average_order_value", "Average spend per purchase", "What a customer spends each time they buy."),
            number("purchases_per_year", "Purchases per customer per year"),
            number("customer_lifespan_years", "Expected customer lifespan", InputKind.YEARS),
            number("gross_margin_pct", "Gross margin", InputKind.PERCENT, allow_negative=True)),
           _ltv, ("This is an estimate built from averages and assumptions; real customers vary widely.",
                  "LTV here is based on gross margin, not revenue, so it can be compared with CAC."),
           always_estimate=True),
    Metric("ltv_cac_ratio", "LTV to CAC ratio", Category.CUSTOMERS, Unit.RATIO,
           "How many times a customer's lifetime value covers what it cost to acquire them.",
           "LTV : CAC = LTV ÷ CAC",
           (money("ltv", "Customer lifetime value (LTV)", allow_negative=True),
            money("cac", "Customer acquisition cost (CAC)")), _ltv_cac,
           ("Only meaningful when both figures describe the same customers, channels and period.",),
           confirmations=(Confirmation("same_customers", "LTV and CAC are for the same group of customers and period"),
                          Confirmation("margin_basis", "LTV is based on gross margin (not revenue)")),
           always_estimate=True),
    Metric("cac_payback", "CAC payback period", Category.CUSTOMERS, Unit.MONTHS,
           "How many months it takes to earn back the cost of acquiring a customer.",
           "CAC payback = CAC ÷ Monthly gross profit per customer",
           (money("cac", "Customer acquisition cost (CAC)"),
            money("monthly_gross_profit_per_customer", "Monthly gross profit per customer", allow_negative=True)),
           _cac_payback),
]  # fmt: skip

# ================================================================== 5. Cash Flow & Liquidity

NOT_A_STATEMENT = "This is a simple calculation from the figures you enter, not a formal cash flow statement."
CURRENT_ASSETS = money("current_assets", "Current assets", "Cash, bank balances, receivables, stock and other assets turning into cash within 12 months.")
CURRENT_LIABILITIES = money("current_liabilities", "Current liabilities", "Bills, supplier dues, short-term loans, taxes and other amounts due within 12 months.")


def _net_cash_flow(v, f):
    net = v["cash_inflows"] - v["cash_outflows"]
    text = (f"More cash came in than went out: {f.money(net)} net." if net >= 0
            else f"More cash went out than came in: {f.money(-net)} net outflow.")  # fmt: skip
    return Outcome(net, text)


def _operating_cash_flow(v, f):
    ocf = v["cash_from_customers"] - v["cash_paid_operating"] - v["taxes_paid"]
    text = (f"Day-to-day operations generated {f.money(ocf)} of cash." if ocf >= 0
            else f"Day-to-day operations used {f.money(-ocf)} of cash.")  # fmt: skip
    return Outcome(ocf, text)


def _burn(v, f):
    _require_positive(v["months"], "Number of months")
    burn = (v["cash_outflows"] - v["cash_inflows"]) / v["months"]
    if burn <= 0:
        raise NotApplicable(f"Cash grew by {f.money(-burn)} per month on average, so the business is not burning cash.")
    return Outcome(burn, f"On average the business used {f.money(burn)} more cash than it received each month.")


def _runway(v, f):
    if v["monthly_net_burn"] <= 0:
        raise NotApplicable("There is no net cash burn (cash is not falling), so cash runway does not apply.")
    months = v["available_cash"] / v["monthly_net_burn"]
    return Outcome(months, f"At the current burn of {f.money(v['monthly_net_burn'])} a month, {f.money(v['available_cash'])} "
                           f"of cash lasts about {f.number(months, 1)} months, if nothing else changes.")  # fmt: skip


def _current_ratio(v, f):
    ratio = _div(v["current_assets"], v["current_liabilities"], "Current liabilities")
    verdict = "enough" if ratio >= 1 else "not enough"
    return Outcome(ratio, f"You have {f.money(ratio)} of short-term assets for every {f.money(1)} due in the next year, "
                          f"{verdict} to cover short-term obligations on paper.")  # fmt: skip


def _quick_ratio(v, f):
    liquid = v["cash_and_equivalents"] + v["marketable_securities"] + v["accounts_receivable"]
    ratio = _div(liquid, v["current_liabilities"], "Current liabilities")
    return Outcome(ratio, f"Without selling any stock, you have {f.money(ratio)} of quick assets for every {f.money(1)} due soon.")


def _working_capital(v, f):
    wc = v["current_assets"] - v["current_liabilities"]
    text = (f"Short-term assets exceed short-term obligations by {f.money(wc)}." if wc >= 0
            else f"Short-term obligations exceed short-term assets by {f.money(-wc)}.")  # fmt: skip
    return Outcome(wc, text)


def _dso(v, f):
    _require_positive(v["days_in_period"], "Days in the period")
    dso = _div(v["average_receivables"], v["credit_sales"], "Credit sales") * v["days_in_period"]
    return Outcome(dso, f"Customers take about {f.number(dso, 1)} days on average to pay you.")


def _dpo(v, f):
    _require_positive(v["days_in_period"], "Days in the period")
    dpo = _div(v["average_payables"], v["purchases_or_cogs"], "Purchases (or COGS)") * v["days_in_period"]
    return Outcome(dpo, f"You take about {f.number(dpo, 1)} days on average to pay suppliers.")


CASH = [
    Metric("net_cash_flow", "Net cash flow", Category.CASH, Unit.MONEY,
           "The difference between all cash received and all cash paid out in the period.",
           "Net cash flow = Cash inflows − Cash outflows",
           (money("cash_inflows", "Cash inflows", "All money actually received (not invoices raised)."),
            money("cash_outflows", "Cash outflows", "All money actually paid out, including loan repayments and asset purchases.")),
           _net_cash_flow, (NOT_A_STATEMENT, "Cash flow is not profit: it includes loans, owner money and asset purchases.")),
    Metric("operating_cash_flow", "Operating cash flow (simplified)", Category.CASH, Unit.MONEY,
           "Cash generated by day-to-day trading, leaving out loans, owner money and asset purchases.",
           "Operating cash flow = Cash received from customers − Cash paid for operating costs − Taxes paid",
           (money("cash_from_customers", "Cash received from customers"),
            money("cash_paid_operating", "Cash paid for operating costs", "Suppliers, salaries, rent and other running costs actually paid."),
            money("taxes_paid", "Taxes paid", required=False)),
           _operating_cash_flow, (NOT_A_STATEMENT,)),
    Metric("monthly_burn", "Average monthly net cash burn", Category.CASH, Unit.MONEY,
           "For a business spending more cash than it receives: how much cash it uses per month on average.",
           "Average monthly net burn = (Cash outflows − Cash inflows) ÷ Number of months",
           (money("cash_inflows", "Cash inflows for the period"), money("cash_outflows", "Cash outflows for the period"),
            number("months", "Number of months", InputKind.MONTHS)), _burn, (NOT_A_STATEMENT,)),
    Metric("cash_runway", "Cash runway", Category.CASH, Unit.MONTHS,
           "How many months your cash would last at the current net burn rate.",
           "Cash runway = Available cash ÷ Average monthly net burn (only when net burn is above zero)",
           (money("available_cash", "Available cash", "Cash and bank balances you can use now."),
            money("monthly_net_burn", "Average monthly net burn", "Use the burn calculator above. Zero or negative means cash is not falling.",
                  allow_negative=True)),
           _runway, ("Assumes the burn rate stays the same; seasonal businesses should use a longer average.",)),
    Metric("current_ratio", "Current ratio", Category.CASH, Unit.RATIO,
           "Can short-term assets cover short-term obligations?", "Current ratio = Current assets ÷ Current liabilities",
           (CURRENT_ASSETS, CURRENT_LIABILITIES), _current_ratio),
    Metric("quick_ratio", "Quick ratio", Category.CASH, Unit.RATIO,
           "Like the current ratio, but counting only assets that turn into cash quickly (stock and prepaid expenses are left out).",
           "Quick ratio = (Cash and equivalents + Marketable securities + Accounts receivable) ÷ Current liabilities",
           (money("cash_and_equivalents", "Cash and bank balances"),
            money("marketable_securities", "Marketable securities", "Investments you could sell within days, e.g. liquid mutual funds.", required=False),
            money("accounts_receivable", "Accounts receivable", "Money customers owe you."), CURRENT_LIABILITIES), _quick_ratio),
    Metric("working_capital", "Working capital", Category.CASH, Unit.MONEY,
           "The money available to run the business day to day after short-term obligations.",
           "Working capital = Current assets − Current liabilities", (CURRENT_ASSETS, CURRENT_LIABILITIES), _working_capital),
    Metric("dso", "Days sales outstanding (DSO)", Category.CASH, Unit.DAYS,
           "Average number of days customers take to pay.",
           "DSO = Average accounts receivable ÷ Credit sales × Days in the period",
           (money("average_receivables", "Average accounts receivable", "Average of receivables at the start and end of the period."),
            money("credit_sales", "Credit sales", "Sales made on credit (invoiced, paid later) in the same period."), DAYS),
           _dso, ("Use credit sales only: cash sales are paid immediately and would make DSO look better than it is.",)),
    Metric("dpo", "Days payable outstanding (DPO)", Category.CASH, Unit.DAYS,
           "Average number of days you take to pay suppliers (accounts payable summary).",
           "DPO = Average accounts payable ÷ Purchases (or COGS) × Days in the period",
           (money("average_payables", "Average accounts payable", "Average of what you owed suppliers at the start and end of the period."),
            money("purchases_or_cogs", "Purchases on credit (or COGS)"), DAYS), _dpo),
]  # fmt: skip

# ================================================================== 6. Inventory & Operations


def _average_inventory(v) -> Decimal:
    return (v["opening_inventory"] + v["closing_inventory"]) / 2


def _turnover(v, f):
    turnover = _div(v["cogs"], _average_inventory(v), "Average inventory")
    return Outcome(turnover, f"Your average stock was sold and replaced about {f.number(turnover)} times in the period.")


def _inventory_days(v, f):
    _require_positive(v["days_in_period"], "Days in the period")
    turnover = _div(v["cogs"], _average_inventory(v), "Average inventory")
    days = _div(v["days_in_period"], turnover, "Inventory turnover (because COGS is zero)")
    return Outcome(days, f"Stock sits for about {f.number(days, 1)} days on average before it is sold.")


def _sell_through(v, f):
    available = v["opening_units"] + v["units_received"]
    _not_more_than(v["units_sold"], available, "Units sold", "units available (opening stock + units received)")
    rate = _div(v["units_sold"], available, "Units available") * HUNDRED
    return Outcome(rate, f"You sold {f.pct(rate)} of the stock that was available during the period.")


def _gmroi(v, f):
    gmroi = _div(v["gross_margin_amount"], _average_inventory(v), "Average inventory")
    return Outcome(gmroi, f"Every {f.money(1)} invested in stock (at cost) earned {f.money(gmroi)} of gross margin.")


def _stockout_rate(v, f):
    _require_positive(v["days_in_period"], "Days in the period")
    _not_more_than(v["days_out_of_stock"], v["days_in_period"], "Days out of stock", "days in the period")
    rate = v["days_out_of_stock"] / v["days_in_period"] * HUNDRED
    return Outcome(rate, f"The item was unavailable {f.pct(rate)} of the time, which can mean lost sales.")


def _slow_moving(v, f):
    _not_more_than(v["slow_moving_value"], v["total_inventory_value"], "Slow-moving stock value", "total stock value")
    share = _div(v["slow_moving_value"], v["total_inventory_value"], "Total stock value") * HUNDRED
    return Outcome(share, f"{f.pct(share)} of the money tied up in stock is in items that are selling slowly.")


INVENTORY_NOTE = ("Uses figures you enter. When Forqen's Inventory AI module is built, these calculators will be able to "
                  "use item-level stock records instead.")  # fmt: skip

INVENTORY = [
    Metric("inventory_turnover", "Inventory turnover", Category.INVENTORY, Unit.MULTIPLE,
           "How many times your average stock was sold and replaced in the period.",
           "Inventory turnover = COGS ÷ Average inventory, where Average inventory = (Opening + Closing inventory) ÷ 2",
           (COGS, OPENING_INVENTORY, CLOSING_INVENTORY), _turnover, (INVENTORY_NOTE,)),
    Metric("inventory_days", "Inventory days", Category.INVENTORY, Unit.DAYS,
           "Average number of days stock sits before it is sold.",
           "Inventory days = Days in the period ÷ Inventory turnover",
           (COGS, OPENING_INVENTORY, CLOSING_INVENTORY, DAYS), _inventory_days, (INVENTORY_NOTE,)),
    Metric("sell_through_rate", "Sell-through rate", Category.INVENTORY, Unit.PERCENT,
           "Share of the stock available in the period that was sold.",
           "Sell-through rate = Units sold ÷ (Opening units in stock + Units received) × 100",
           (count("units_sold", "Units sold"), count("opening_units", "Units in stock at start"),
            count("units_received", "Units received during the period")), _sell_through, (INVENTORY_NOTE,)),
    Metric("gmroi", "Gross margin return on inventory investment (GMROI)", Category.INVENTORY, Unit.MULTIPLE,
           "Gross margin earned for each rupee of stock you held.",
           "GMROI = Gross margin amount ÷ Average inventory at cost",
           (money("gross_margin_amount", "Gross margin amount (revenue − COGS)", allow_negative=True),
            OPENING_INVENTORY, CLOSING_INVENTORY), _gmroi, (INVENTORY_NOTE,)),
    Metric("stockout_rate", "Stock-out indicator", Category.INVENTORY, Unit.PERCENT,
           "Share of the period an item (or your range) was out of stock.",
           "Stock-out rate = Days out of stock ÷ Days in the period × 100",
           (number("days_out_of_stock", "Days out of stock", InputKind.DAYS), DAYS), _stockout_rate, (INVENTORY_NOTE,)),
    Metric("slow_moving_share", "Slow-moving stock indicator", Category.INVENTORY, Unit.PERCENT,
           "Share of your stock value in items that have not sold for a long time (you choose the cut-off, e.g. 90 days).",
           "Slow-moving share = Value of slow-moving stock ÷ Total stock value × 100",
           (money("slow_moving_value", "Value of slow-moving stock (at cost)"),
            money("total_inventory_value", "Total stock value (at cost)")), _slow_moving, (INVENTORY_NOTE,)),
]  # fmt: skip

METRICS: tuple[Metric, ...] = (*MARKETING, *PROFITABILITY, *SALES, *CUSTOMERS, *CASH, *INVENTORY)
METRICS_BY_KEY: dict[str, Metric] = {m.key: m for m in METRICS}

AD_CHANNELS = ("Meta Ads", "Google Ads", "Amazon Ads", "Other")


def get_metric(key: str) -> Metric:
    try:
        return METRICS_BY_KEY[key]
    except KeyError:
        raise KeyError(f"Unknown metric: {key}") from None


def metrics_in(category: Category) -> list[Metric]:
    return [m for m in METRICS if m.category is category]
