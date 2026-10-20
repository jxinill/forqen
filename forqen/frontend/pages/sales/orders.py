"""Orders: searchable, filterable list with order detail."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.models.parties import name_key
from forqen.modules.sales.models import Channel, OrderStatus
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header
from ...state import flash, show_flash
from .common import can_edit, date_range, demo_banner, empty_sales, money, quantity, sales_eyebrow


def _matches(order, text: str) -> bool:
    if not text:
        return True
    haystack = " ".join([order.reference, order.customer_name, *(line.product_name for line in order.lines)])
    return name_key(text) in name_key(haystack)


def _cell(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    """Add one order by hand. The import's checks, duplicate check and activity log apply; new customers and products
    typed here are added to the lists."""
    with st.expander("Add order", icon=":material/add:"):
        kind = st.radio("Enter", ["Product lines", "A single total"], horizontal=True, key="sales_add_kind")
        with st.form("sales_add_order", border=False):
            left, right = st.columns(2)
            when = left.date_input("Date", value=services.sales.today(), max_value=services.sales.today(), format="DD/MM/YYYY")
            channel = right.selectbox("Channel", list(Channel), format_func=lambda c: c.label)
            customer = left.text_input("Customer (optional)", max_chars=120, placeholder="Leave blank for a walk-in sale")
            reference = right.text_input("Order reference (optional)", max_chars=60)
            if kind == "Product lines":
                lines = st.data_editor(pd.DataFrame({"Product": [""], "Quantity": [1.0], "Unit price in rupees": [0.0]}), num_rows="dynamic",
                                       hide_index=True, width="stretch", key="sales_add_lines")  # fmt: skip
                total = None
            else:
                lines, total = None, st.number_input("Order total (₹)", min_value=0.0, step=1.0, format="%.2f")
            anyway = st.checkbox("Save it anyway if it looks like a duplicate")
            saved = st.form_submit_button("Save order", type="primary")
        if saved:
            common = {"date": when, "channel": channel.label, "customer": customer, "reference": reference}
            if lines is None:
                rows = [{**common, "total": str(total)}]
            else:
                rows = [{**common, "product": _cell(r["Product"]), "quantity": _cell(r["Quantity"]), "unit_price": _cell(r["Unit price in rupees"])}
                        for r in lines.to_dict("records") if _cell(r["Product"])]  # fmt: skip
            try:
                services.sales.add_order(ctx, rows, save_anyway=anyway)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Order saved for {when:%d %b %Y}" + (f" ({customer.strip()})." if customer.strip() else "."))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Orders", "Every order, with its items. Figures are Sales booked (orders placed).", eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    demo_banner(services, ctx, key="sales_orders")
    if can_edit(ctx):
        _add_form(services, ctx)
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
