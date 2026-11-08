"""Finance overview: calculated metrics, charts, rule-based insights and calculation rules."""

from __future__ import annotations

from forqen.i18n import tr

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
        [{tr("finance.overview.transaction_type"): t.label, tr("finance.overview.effect"): t.effect.label, tr("finance.overview.what_it_means"): t.description} for t in TransactionType]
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
            (tr("finance.overview.revenue"), money(totals.revenue_paise),
             tr("finance.overview.income_refunds_to_customers", income_paise=money(totals.income_paise), refunds_to_customers_paise=money(totals.refunds_to_customers_paise))),
            (tr("finance.overview.expenses"), money(totals.expenses_paise),
             tr("finance.overview.expenses_refunds_from_suppliers", expense_paise=money(totals.expense_paise), refunds_from_suppliers_paise=money(totals.refunds_from_suppliers_paise))),
            (tr("finance.overview.net_loss") if totals.net_profit_paise < 0 else tr("finance.overview.net_profit"), money(totals.net_profit_paise), tr("finance.overview.revenue_expenses")),
            (tr("finance.overview.profit_margin"), "—" if margin is None else format_percent(margin),
             tr("finance.overview.net_profit_revenue_100") if margin is not None else tr("finance.overview.needs_revenue_above_zero_in_the")),
        ]  # fmt: skip


def render_calculation_rules() -> None:
    with st.expander(tr("finance.overview.how_these_numbers_are_calculated"), icon=":material/calculate:"):
        st.markdown(
            tr("finance.overview.revenue_income_refunds_to_customers_expenses")
        )
        st.dataframe(_rules_table(), hide_index=True, width="stretch")
        st.caption(str(DISCLAIMER))


def _cash_outlook(services: AppServices, ctx: BusinessContext) -> None:
    """The lowest projected balance in the next 30 days (an estimate), linking to the Cash forecast page."""
    section_title(tr("finance.overview.cash_outlook"), badge_html=badge(tr("finance.overview.estimate_next_30_days"), "neutral"))
    fc = services.forecast.forecast(ctx, 30)
    with st.container(border=True, key="fq-cash-outlook"):
        if fc is None:
            st.markdown(tr("finance.overview.add_your_current_bank_balance_to"))
        else:
            with money_view((fc.lowest.closing_paise, fc.overdue_not_counted_paise)):
                st.metric(tr("finance.overview.lowest_projected_balance"), money(fc.lowest.closing_paise), delta=tr("finance.forecast.on_day", day=f"{fc.lowest.day:%d %b %Y}"),
                          delta_color="off", delta_arrow="off")  # fmt: skip
                warn = (tr("finance.overview.it_may_go_below_zero") if fc.below_zero else
                        tr("finance.overview.it_may_go_below_your_safety") if fc.below_buffer else "")  # fmt: skip
                st.caption(" ".join(x for x in (warn, tr("finance.overview.overdue_invoices_not_counted", overdue_not_counted_paise=money(fc.overdue_not_counted_paise))) if x))
        page_link("money-forecast", tr("finance.overview.cash_forecast"), ":material/query_stats:")


def render(services: AppServices, ctx: BusinessContext | None, *, lead: bool = True) -> None:
    """The finance overview. Below Money → Overview's own figures (Phase 8.1), `lead=False` leaves out the figures and the
    cash outlook shown above it and keeps the detail: profit and loss by date range, trends, insights."""
    page_header(
        tr("finance.overview.finance_overview"),
        tr("finance.overview.profit_spending_and_money_owed_to"),
        eyebrow=finance_eyebrow(ctx),
        badge_html=badge(tr("finance.overview.available"), "primary", dot=True),
    )
    if ctx is None:
        empty_state(tr("finance.overview.no_business_selected"), tr("finance.overview.you_are_not_a_member_of"))
        return
    show_flash()

    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_overview")
    if state.is_empty:
        empty_state(
            tr("finance.overview.no_financial_records_yet"),
            tr("finance.overview.import_a_csv_or_excel_file"),
            glyph="₹",
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            page_link("add-data", tr("finance.overview.import_records"), ":material/upload_file:")
        with c2:
            page_link("payments-documents", tr("finance.overview.add_invoices"), ":material/receipt_long:")
        with c3:
            if can_edit(ctx):
                load_demo_button(services, ctx, key="fin_overview_load_demo")
        render_calculation_rules()
        return

    if not lead:
        section_title(tr("money.trends_and_detail"))
    notice(str(DISCLAIMER), title=tr("finance.overview.management_overview"), tone="neutral")
    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_overview")
    with st.spinner(tr("finance.overview.calculating")):
        overview = services.finance.overview(ctx, flt)
    totals = overview.totals

    section_title(tr("finance.overview.profit_and_loss"), badge_html=badge(tr("finance.overview.calculated"), "primary"))
    st.caption(tr("finance.overview.transactions", flt=period_label(flt), transaction_count=totals.transaction_count) + (tr("finance.overview.selected_categories") if flt.categories else ""))
    pl = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics")
    for label, value, help_text in pnl_cards(totals):
        pl.metric(label, value, border=True, help=help_text)
    if lead:
        _owed(services, ctx, overview)

    _trends(overview, totals)
    section_title(tr("finance.overview.insights"), badge_html=badge(tr("finance.overview.rule_based"), "neutral"))
    st.caption(tr("finance.overview.generated_from_your_records_with_transparent"))
    for insight in overview.insights:
        insight_card(insight.kind.value, insight.title, insight.explanation)

    render_calculation_rules()


def _owed(services: AppServices, ctx: BusinessContext, overview) -> None:
    receivables = overview.receivables
    section_title(tr("finance.overview.money_owed_to_you_and_by"), badge_html=badge(tr("finance.overview.calculated_as_of_today"), "primary"))
    st.caption(tr("finance.overview.from_your_invoices_and_supplier_bills"))
    rc = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-receivables")
    with money_view((receivables.outstanding_paise, receivables.overdue_paise)):  # overdue is part of outstanding
        rc.metric(tr("finance.overview.outstanding_customer_payments"), money(receivables.outstanding_paise), border=True,
                  help=tr("finance.overview.unpaid_balance_across_open_invoice_s", open_count=receivables.open_count))
        rc.metric(tr("finance.overview.overdue_invoices"), money(receivables.overdue_paise), border=True,
                  delta=tr("finance.overview.invoice_s_past_due", overdue_count=receivables.overdue_count) if receivables.overdue_count else None,
                  delta_color="inverse", delta_arrow="off",
                  help=tr("finance.overview.unpaid_balance_of_invoices_whose_due"))  # fmt: skip
    payables = services.finance.payables(ctx)
    with money_view((payables.owed_paise, payables.overdue_paise)):
        rc.metric(tr("finance.overview.you_owe_suppliers"), money(payables.owed_paise), border=True,
                  delta=tr("finance.overview.amount_overdue", amount=money(payables.overdue_paise)) if payables.overdue_paise else None,
                  delta_color="inverse", delta_arrow="off",
                  help=tr("finance.overview.unpaid_supplier_bills_open_bills_to", open_bills=payables.open_bills))  # fmt: skip
    if not receivables.has_invoices:
        page_link("payments-documents", tr("finance.overview.add_invoices_to_track_receivables"), ":material/receipt_long:")
    page_link("payments-pay", tr("finance.overview.bills_to_pay"), ":material/request_quote:")
    _cash_outlook(services, ctx)


def _trends(overview, totals) -> None:
    if totals.transaction_count == 0:
        empty_state(tr("finance.overview.no_transactions_match_these_filters"), tr("finance.overview.widen_the_date_range_or_clear"), glyph="⌕")
    else:
        section_title(tr("finance.overview.trends"))
        left, right = st.columns(2, gap="medium")
        with left, st.container(border=True):
            st.markdown(tr("finance.overview.monthly_revenue_vs_expenses"))
            show_chart(st, revenue_expense_chart(overview.monthly), width="stretch")
        with right, st.container(border=True):
            st.markdown(tr("finance.overview.monthly_net_profit_or_loss"))
            show_chart(st, net_profit_chart(overview.monthly), width="stretch")

        left, right = st.columns([3, 2], gap="medium")
        with left, st.container(border=True):
            st.markdown(tr("finance.overview.expenses_by_category"))
            if overview.categories:
                show_chart(st, expense_category_chart(overview.categories), width="stretch")
            else:
                st.caption(tr("finance.overview.no_expenses_in_the_selected_period"))
        with right, st.container(border=True):
            st.markdown(tr("finance.overview.not_counted_in_profit"))
            excluded = [(t, totals.excluded_paise.get(t, 0)) for t in TransactionType if t.effect is ProfitEffect.EXCLUDED]
            with money_view(v for _, v in excluded):
                rows = [{tr("finance.overview.type"): t.label, tr("finance.overview.amount"): money(v)} for t, v in excluded if v]
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            else:
                st.caption(tr("finance.overview.none_in_the_selected_period"))
            st.caption(tr("finance.overview.owner_money_loans_asset_purchases_tax"))
