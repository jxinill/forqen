"""Sales overview: Sales booked, orders, average order value, trend, top products and customers, channels."""

from __future__ import annotations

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


BOOKED_CARD_HELP = "Total of completed orders placed in the period."
AOV_CARD_HELP = "Sales booked ÷ number of completed orders."
# The definitions these cards show, as "Name = formula" (checked against every other metric name in the app).
CARD_HELP = f"Sales booked = {BOOKED_CARD_HELP} Average order value = {AOV_CARD_HELP}"

def _delta(pct: float | None, days: int) -> str | None:
    return None if pct is None else f"{format_percent(pct, signed=True)} vs previous {days} days"


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Sales overview", "Orders placed, what sold and who bought it.", eyebrow=sales_eyebrow(ctx),
                badge_html=badge("Available", "primary", dot=True))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    state = services.sales.data_state(ctx)
    demo_banner(services, ctx, key="sales_overview")
    notice(BOOKED_HELP, title="Sales booked is not money received", tone="info")
    if state.is_empty:
        empty_sales(services, ctx, key="sales_overview")
        return

    start, end = date_range(services.sales.date_bounds(ctx), key="sales_overview_dates")
    with st.spinner("Calculating…"):
        overview = services.sales.overview(ctx, start, end)
    totals = overview.totals
    days = (end - start).days + 1 if start and end else 0

    section_title("Sales booked", badge_html=badge("Orders placed", "primary"))
    st.caption(f"{period_text(start, end)} · completed orders only"
               + (f" · {totals.cancelled_orders:,} cancelled order(s) not counted" if totals.cancelled_orders else "")
               + ("" if overview.previous else " · no earlier period with orders to compare"))  # fmt: skip
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-sales")
    with money_view((totals.booked_paise, totals.average_order_paise)):  # one card group, one precision
        row.metric("Sales booked", money(totals.booked_paise), border=True, delta=_delta(overview.booked_change_pct, days),
                   help=BOOKED_CARD_HELP)  # fmt: skip
        row.metric("Orders", f"{totals.orders:,}", border=True, delta=_delta(overview.orders_change_pct, days))
        row.metric("Average order value (Sales booked)", money(totals.average_order_paise), border=True,
                   help=AOV_CARD_HELP)  # fmt: skip
    if totals.totals_only_orders:
        st.caption(f"{totals.totals_only_orders:,} order(s) were imported as totals only, without items, so they count in "
                   "Sales booked but not in the product figures.")  # fmt: skip

    if totals.orders == 0:
        empty_state("No orders in this period", "Widen the date range to see Sales booked.", glyph="⌕")
        return

    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(border=True):
        st.markdown("**Sales booked by month**")
        show_chart(st, sales_trend_chart(overview.monthly), width="stretch")
    with right, st.container(border=True):
        st.markdown("**Sales booked by channel**")
        show_chart(st, channel_chart(overview.channels), width="stretch")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown("**Top products** · Sales booked")
        if overview.top_products:
            with money_view(p.booked_paise for p in overview.top_products):
                rows = [{"Product": p.name, "Quantity sold": f"{quantity(p.quantity)} {p.unit.label}",
                         "Sales booked": money(p.booked_paise)} for p in overview.top_products]  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption("No item-level orders in this period (totals-only imports have no products).")
    with right, st.container(border=True):
        st.markdown("**Top customers** · Sales booked")
        if overview.top_customers:
            with money_view(c.booked_paise for c in overview.top_customers):
                rows = [{"Customer": c.name, "Orders": c.orders, "Sales booked": money(c.booked_paise)} for c in overview.top_customers]
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption("No orders from named customers in this period (walk-in and counter sales have no customer).")
