"""Orders: searchable, filterable list with order detail."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.parties import name_key
from forqen.modules.sales.models import Channel, OrderStatus
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header
from ...state import show_flash
from .common import date_range, demo_banner, empty_sales, money, quantity, sales_eyebrow


def _matches(order, text: str) -> bool:
    if not text:
        return True
    haystack = " ".join([order.reference, order.customer_name, *(line.product_name for line in order.lines)])
    return name_key(text) in name_key(haystack)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Orders", "Every order, with its items. Figures are Sales booked (orders placed).", eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    demo_banner(services, ctx, key="sales_orders")
    if services.sales.data_state(ctx).is_empty:
        empty_sales(services, ctx, key="sales_orders", title="No orders yet")
        return

    c1, c2, c3, c4 = st.columns([2, 2, 1.4, 2], gap="small")
    with c1:
        start, end = date_range(services.sales.date_bounds(ctx), key="sales_orders_dates")
    channels = c2.multiselect("Channel", list(Channel), format_func=lambda c: c.label, placeholder="All channels",
                              key="sales_orders_channels")  # fmt: skip
    status = c3.selectbox("Status", ["All", *OrderStatus], format_func=lambda s: s if s == "All" else s.label, key="sales_orders_status")
    search = c4.text_input("Search", placeholder="Reference, customer or product", key="sales_orders_search")

    orders = [o for o in services.sales.orders(ctx, start, end)
              if (not channels or o.channel in channels) and (status == "All" or o.status is status) and _matches(o, search)]  # fmt: skip
    booked = sum(o.total_paise for o in orders if o.is_booked)
    st.caption(f"{len(orders):,} order(s) · Sales booked {money(booked)} (cancelled orders not counted)")
    if not orders:
        empty_state("No orders match", "Change the filters or search text.", glyph="⌕")
        return

    frame = pd.DataFrame([{
        "Date": o.order_date, "Reference": o.reference or "—", "Customer": o.customer_name or "Walk-in / no customer",
        "Channel": o.channel.label, "Status": o.status.label,
        "Items": f"{len(o.lines)} item(s)" if o.has_lines else "Totals only",
        "Order total": o.total_paise / 100,
    } for o in orders])  # fmt: skip
    st.dataframe(frame, hide_index=True, width="stretch", height=420,
                 column_config={"Date": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                "Order total": st.column_config.NumberColumn("Order total (₹)", format="%.2f")})  # fmt: skip

    st.markdown("**Order detail**")
    labels = {f"{o.order_date:%d %b %Y} · {o.reference or 'no reference'} · {o.customer_name or 'walk-in'} · {money(o.total_paise)}": o
              for o in orders[:500]}  # fmt: skip
    picked = st.selectbox("Choose an order", list(labels), key="sales_orders_detail",
                          help="The 500 most recent orders that match the filters.")  # fmt: skip
    order = labels[picked]
    st.html(badge(order.status.label, "primary" if order.is_booked else "neutral") + " " + badge(order.channel.label, "neutral"))
    if order.has_lines:
        st.dataframe(pd.DataFrame([{"#": line.line_no, "Product": line.product_name, "Quantity": f"{quantity(line.quantity)} {line.unit.label}",
                                    "Unit price": money(line.unit_price_paise), "Line total": money(line.line_total_paise)}
                                   for line in order.lines]), hide_index=True, width="stretch")  # fmt: skip
        st.caption(f"Order total {money(order.total_paise)} = sum of the line totals.")
    else:
        st.caption(f"Totals only: this order was imported as a total of {money(order.total_paise)} with no items. "
                   "Forqen does not invent line items.")  # fmt: skip
