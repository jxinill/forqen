"""Finance overview: calculated metrics, charts, rule-based insights and calculation rules."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import format_percent, money_view
from forqen.modules.finance.calculations import Totals
from forqen.modules.finance.models import ProfitEffect, TransactionType
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, insight_card, notice, page_header, section_title
from ...state import page_link, show_flash
from .charts import expense_category_chart, net_profit_chart, revenue_expense_chart
from .common import finance_eyebrow, DISCLAIMER, can_edit, demo_banner, filter_bar, load_demo_button, money, period_label
from ...design.charts import show_chart


def _rules_table() -> pd.DataFrame:
    return pd.DataFrame(
        [{"Transaction type": t.label, "Effect": t.effect.label, "What it means": t.description} for t in TransactionType]
    )


def pnl_amounts(totals: Totals) -> tuple[int, ...]:
    """Every amount the profit and loss cards show (values and their help text)."""
    return (totals.revenue_paise, totals.expenses_paise, totals.net_profit_paise, totals.income_paise,
            totals.refunds_to_customers_paise, totals.expense_paise, totals.refunds_from_suppliers_paise)  # fmt: skip


def pnl_cards(totals: Totals) -> list[tuple[str, str, str]]:
    """(label, value, help) for the profit and loss cards. One card group, one precision (forqen.models.money): with
    paise if any amount has paise, so Revenue − Expenses = Net profit exactly as displayed, and so do the help lines."""
    margin = totals.profit_margin_pct
    with money_view(pnl_amounts(totals)):
        return [
            ("Revenue", money(totals.revenue_paise),
             f"Income {money(totals.income_paise)} − refunds to customers {money(totals.refunds_to_customers_paise)}"),
            ("Expenses", money(totals.expenses_paise),
             f"Expenses {money(totals.expense_paise)} − refunds from suppliers {money(totals.refunds_from_suppliers_paise)}"),
            ("Net loss" if totals.net_profit_paise < 0 else "Net profit", money(totals.net_profit_paise), "Revenue − Expenses"),
            ("Profit margin", "—" if margin is None else format_percent(margin),
             "Net profit ÷ Revenue × 100" if margin is not None else "Needs revenue above zero in the selected period."),
        ]  # fmt: skip


def render_calculation_rules() -> None:
    with st.expander("How these numbers are calculated", icon=":material/calculate:"):
        st.markdown(
            "- **Revenue** = Income − Refunds to customers\n"
            "- **Expenses** = Expense − Refunds from suppliers\n"
            "- **Net profit (or loss)** = Revenue − Expenses\n"
            "- **Profit margin** = Net profit ÷ Revenue × 100. Shown only when revenue is above zero.\n"
            "- Every transaction counts on its date, whether it is marked Paid or Pending.\n"
            "- Money moving in or out is **not** automatically revenue or expense. The transaction type decides, "
            "and owner money, loans, asset purchases, tax payments and transfers are left out of profit.\n"
            "- **Invoices are not revenue.** They only drive *Outstanding* and *Overdue*. A payment on an invoice "
            "counts as revenue only if you choose to add it as an income transaction, and then exactly once.\n"
            "- Months are calendar months. Insights compare complete months only.\n"
            "- Amounts are calculated in whole paise, so totals are exact."
        )
        st.dataframe(_rules_table(), hide_index=True, width="stretch")
        st.caption(DISCLAIMER)


def _cash_outlook(services: AppServices, ctx: BusinessContext) -> None:
    """The lowest projected balance in the next 30 days (an estimate), linking to the Cash forecast page."""
    section_title("Cash outlook", badge_html=badge("Estimate · next 30 days", "neutral"))
    fc = services.forecast.forecast(ctx, 30)
    with st.container(border=True, key="fq-cash-outlook"):
        if fc is None:
            st.markdown("Add your current bank balance to see a forecast.")
        else:
            with money_view((fc.lowest.closing_paise, fc.overdue_not_counted_paise)):
                st.metric("Lowest projected balance", money(fc.lowest.closing_paise), delta=f"on {fc.lowest.day:%d %b %Y}",
                          delta_color="off", delta_arrow="off")  # fmt: skip
                warn = ("It may go below zero." if fc.below_zero else
                        "It may go below your safety buffer." if fc.below_buffer else "")  # fmt: skip
                st.caption(" ".join(x for x in (warn, f"Overdue invoices not counted: {money(fc.overdue_not_counted_paise)}.") if x))
        page_link("finance-forecast", "Cash forecast", ":material/query_stats:")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        "Finance overview",
        "Profit, spending and money owed to you, calculated from your records.",
        eyebrow=finance_eyebrow(ctx),
        badge_html=badge("Available", "primary", dot=True),
    )
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()

    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_overview")
    if state.is_empty:
        empty_state(
            "No financial records yet",
            "Import a CSV or Excel file of your transactions, or add your invoices, to see revenue, "
            "expenses, profit and insights here.",
            glyph="₹",
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            page_link("finance-import", "Import records", ":material/upload_file:")
        with c2:
            page_link("finance-invoices", "Add invoices", ":material/receipt_long:")
        with c3:
            if can_edit(ctx):
                load_demo_button(services, ctx, key="fin_overview_load_demo")
        render_calculation_rules()
        return

    notice(DISCLAIMER, title="Management overview", tone="neutral")
    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_overview")
    with st.spinner("Calculating…"):
        overview = services.finance.overview(ctx, flt)
    totals = overview.totals

    section_title("Profit and loss", badge_html=badge("Calculated", "primary"))
    st.caption(f"{period_label(flt)} · {totals.transaction_count:,} transactions" + (" · selected categories" if flt.categories else ""))
    pl = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics")
    for label, value, help_text in pnl_cards(totals):
        pl.metric(label, value, border=True, help=help_text)

    receivables = overview.receivables
    section_title("Money owed, to you and by you", badge_html=badge("Calculated · as of today", "primary"))
    st.caption("From your invoices and supplier bills. Not affected by the date or category filters.")
    rc = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-receivables")
    with money_view((receivables.outstanding_paise, receivables.overdue_paise)):  # overdue is part of outstanding
        rc.metric("Outstanding customer payments", money(receivables.outstanding_paise), border=True,
                  help=f"Unpaid balance across {receivables.open_count} open invoice(s).")
        rc.metric("Overdue invoices", money(receivables.overdue_paise), border=True,
                  delta=f"{receivables.overdue_count} invoice(s) past due" if receivables.overdue_count else None,
                  delta_color="inverse", delta_arrow="off",
                  help="Unpaid balance of invoices whose due date has passed.")  # fmt: skip
    payables = services.finance.payables(ctx)
    with money_view((payables.owed_paise, payables.overdue_paise)):
        rc.metric("You owe suppliers", money(payables.owed_paise), border=True,
                  delta=f"{money(payables.overdue_paise)} overdue" if payables.overdue_paise else None,
                  delta_color="inverse", delta_arrow="off",
                  help=f"Unpaid supplier bills ({payables.open_bills} open). Bills to pay has the details.")  # fmt: skip
    if not receivables.has_invoices:
        page_link("finance-invoices", "Add invoices to track receivables", ":material/receipt_long:")
    page_link("finance-bills", "Bills to pay", ":material/request_quote:")
    _cash_outlook(services, ctx)

    if totals.transaction_count == 0:
        empty_state("No transactions match these filters", "Widen the date range or clear the category filter.", glyph="⌕")
    else:
        section_title("Trends")
        left, right = st.columns(2, gap="medium")
        with left, st.container(border=True):
            st.markdown("**Monthly revenue vs expenses**")
            show_chart(st, revenue_expense_chart(overview.monthly), width="stretch")
        with right, st.container(border=True):
            st.markdown("**Monthly net profit or loss**")
            show_chart(st, net_profit_chart(overview.monthly), width="stretch")

        left, right = st.columns([3, 2], gap="medium")
        with left, st.container(border=True):
            st.markdown("**Expenses by category**")
            if overview.categories:
                show_chart(st, expense_category_chart(overview.categories), width="stretch")
            else:
                st.caption("No expenses in the selected period.")
        with right, st.container(border=True):
            st.markdown("**Not counted in profit**")
            excluded = [(t, totals.excluded_paise.get(t, 0)) for t in TransactionType if t.effect is ProfitEffect.EXCLUDED]
            with money_view(v for _, v in excluded):
                rows = [{"Type": t.label, "Amount": money(v)} for t, v in excluded if v]
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            else:
                st.caption("None in the selected period.")
            st.caption("Owner money, loans, asset purchases, tax payments and transfers are shown here for reference.")

    section_title("Insights", badge_html=badge("Rule-based", "neutral"))
    st.caption("Generated from your records with transparent rules. Each one shows the comparison behind it.")
    for insight in overview.insights:
        insight_card(insight.kind.value, insight.title, insight.explanation)

    render_calculation_rules()
