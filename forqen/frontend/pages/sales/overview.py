"""Sales overview: Sales booked, orders, average order value, trend, top products and customers, channels."""

from __future__ import annotations

from forqen.i18n import lt, tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import format_percent, money_view
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, notice, page_header, section_title
from ...state import show_flash
from .charts import channel_chart, sales_trend_chart
from .common import BOOKED_HELP, date_range, demo_banner, empty_sales, money, period_text, quantity, sales_eyebrow
from ...design.charts import show_chart


BOOKED_CARD_HELP = lt("sales.overview.total_of_completed_orders_placed_in")
AOV_CARD_HELP = lt("sales.overview.sales_booked_number_of_completed_orders")
# The definitions these cards show, as "Name = formula" (checked against every other metric name in the app).
CARD_HELP = lt("sales.overview.sales_booked_average_order_value", BOOKED_CARD_HELP=BOOKED_CARD_HELP, AOV_CARD_HELP=AOV_CARD_HELP)

def _delta(pct: float | None, days: int) -> str | None:
    return None if pct is None else tr("sales.overview.vs_previous_days", pct=format_percent(pct, signed=True), days=days)


def render(services: AppServices, ctx: BusinessContext | None, *, period=None) -> None:
    """The sales overview; `period` (start, end) comes from Sales' own date range picker when shown in the section."""
    page_header(tr("sales.overview.sales_overview"), tr("sales.overview.orders_placed_what_sold_and_who"), eyebrow=sales_eyebrow(ctx),
                badge_html=badge(tr("sales.overview.available"), "primary", dot=True))  # fmt: skip
    if ctx is None:
        empty_state(tr("sales.overview.no_business_selected"), tr("sales.overview.you_are_not_a_member_of"))
        return
    show_flash()
    state = services.sales.data_state(ctx)
    demo_banner(services, ctx, key="sales_overview")
    notice(str(BOOKED_HELP), title=tr("sales.overview.sales_booked_is_not_money_received"), tone="info")
    if state.is_empty:
        empty_sales(services, ctx, key="sales_overview")
        return

    start, end = period if period is not None else date_range(services.sales.date_bounds(ctx), key="sales_overview_dates")
    with st.spinner(tr("sales.overview.calculating")):
        overview = services.sales.overview(ctx, start, end)
    totals = overview.totals
    days = (end - start).days + 1 if start and end else 0

    section_title(tr("sales.overview.sales_booked"), badge_html=badge(tr("sales.overview.orders_placed"), "primary"))
    st.caption(tr("sales.overview.completed_orders_only", start=period_text(start, end))
               + (tr("sales.overview.cancelled_order_s_not_counted", cancelled_orders=totals.cancelled_orders) if totals.cancelled_orders else "")
               + ("" if overview.previous else tr("sales.overview.no_earlier_period_with_orders_to")))  # fmt: skip
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-sales")
    with money_view((totals.booked_paise, totals.average_order_paise)):  # one card group, one precision
        row.metric(tr("sales.overview.sales_booked"), money(totals.booked_paise), border=True, delta=_delta(overview.booked_change_pct, days),
                   help=str(BOOKED_CARD_HELP))  # fmt: skip
        row.metric(tr("sales.overview.orders"), f"{totals.orders:,}", border=True, delta=_delta(overview.orders_change_pct, days))
        row.metric(tr("sales.overview.average_order_value_sales_booked"), money(totals.average_order_paise), border=True,
                   help=str(AOV_CARD_HELP))  # fmt: skip
    if totals.totals_only_orders:
        st.caption(tr("sales.overview.order_s_were_imported_as_totals", totals_only_orders=totals.totals_only_orders))  # fmt: skip

    if totals.orders == 0:
        empty_state(tr("sales.overview.no_orders_in_this_period"), tr("sales.overview.widen_the_date_range_to_see"), glyph="⌕")
        return

    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(border=True):
        st.markdown(tr("sales.overview.sales_booked_by_month"))
        show_chart(st, sales_trend_chart(overview.monthly), width="stretch")
    with right, st.container(border=True):
        st.markdown(tr("sales.overview.sales_booked_by_channel"))
        show_chart(st, channel_chart(overview.channels), width="stretch")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown(tr("sales.overview.top_products_sales_booked"))
        if overview.top_products:
            with money_view(p.booked_paise for p in overview.top_products):
                rows = [{tr("sales.overview.product"): p.name, tr("sales.overview.quantity_sold"): f"{quantity(p.quantity)} {p.unit.label}",
                         tr("sales.overview.sales_booked"): money(p.booked_paise)} for p in overview.top_products]  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption(tr("sales.overview.no_item_level_orders_in_this"))
    with right, st.container(border=True):
        st.markdown(tr("sales.overview.top_customers_sales_booked"))
        if overview.top_customers:
            with money_view(c.booked_paise for c in overview.top_customers):
                rows = [{tr("sales.overview.customer"): c.name, tr("sales.overview.orders"): c.orders, tr("sales.overview.sales_booked"): money(c.booked_paise)} for c in overview.top_customers]
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption(tr("sales.overview.no_orders_from_named_customers_in"))
