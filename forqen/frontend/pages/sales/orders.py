"""Orders: searchable, filterable list with order detail."""

from __future__ import annotations

from forqen.i18n import tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.models.parties import name_key
from forqen.modules.sales.models import Channel, OrderStatus
from forqen.models.wording import quantity_noun
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, plain_page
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
    with st.expander(tr("sales.orders.add_order"), icon=":material/add:"):
        kind = st.radio(tr("sales.orders.enter"), [tr("sales.orders.product_lines"), tr("sales.orders.a_single_total")], horizontal=True, key="sales_add_kind")
        with st.form("sales_add_order", border=False):
            left, right = st.columns(2)
            when = left.date_input(tr("sales.orders.date"), value=services.sales.today(), max_value=services.sales.today(), format="DD/MM/YYYY")
            channel = right.selectbox(tr("sales.orders.channel"), list(Channel), format_func=lambda c: str(c.label))
            customer = left.text_input(tr("sales.orders.customer_optional"), max_chars=120, placeholder=tr("sales.orders.leave_blank_for_a_walk_in"))
            reference = right.text_input(tr("sales.orders.order_reference_optional"), max_chars=60)
            if kind == tr("sales.orders.product_lines"):
                lines = st.data_editor(pd.DataFrame({tr("sales.orders.product"): [""], tr("sales.orders.quantity"): [1.0], tr("sales.orders.unit_price_in_rupees"): [0.0]}), num_rows="dynamic",
                                       hide_index=True, width="stretch", key="sales_add_lines")  # fmt: skip
                total = None
            else:
                lines, total = None, st.number_input(tr("sales.orders.order_total"), min_value=0.0, step=1.0, format="%.2f")
            anyway = st.checkbox(tr("sales.orders.save_it_anyway_if_it_looks"))
            saved = st.form_submit_button(tr("sales.orders.save_order"), type="primary")
        if saved:
            common = {"date": when, "channel": channel.label, "customer": customer, "reference": reference}
            if lines is None:
                rows = [{**common, "total": str(total)}]
            else:
                rows = [{**common, "product": _cell(r[tr("sales.orders.product")]), "quantity": _cell(r[tr("sales.orders.quantity")]), "unit_price": _cell(r[tr("sales.orders.unit_price_in_rupees")])}
                        for r in lines.to_dict("records") if _cell(r[tr("sales.orders.product")])]  # fmt: skip
            try:
                services.sales.add_order(ctx, rows, save_anyway=anyway)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("sales.orders.order_saved_for", when=when) + (f" ({customer.strip()})." if customer.strip() else "."))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None, *, period=None) -> None:
    """Orders; `period` (start, end) comes from Sales' own date range picker when shown in the section."""
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("sales.orders.orders"), tr("sales.orders.every_order_with_its_items_figures"), eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state(tr("sales.orders.no_business_selected"), tr("sales.orders.you_are_not_a_member_of"))
        return
    show_flash()
    demo_banner(services, ctx, key="sales_orders")
    if can_edit(ctx):
        _add_form(services, ctx)
    if services.sales.data_state(ctx).is_empty:
        empty_sales(services, ctx, key="sales_orders", title=tr("sales.orders.no_orders_yet"))
        return

    c1, c2, c3, c4 = st.columns([2, 2, 1.4, 2], gap="small")
    with c1:
        start, end = period if period is not None else date_range(services.sales.date_bounds(ctx), key="sales_orders_dates")
    channels = c2.multiselect(tr("sales.orders.channel"), list(Channel), format_func=lambda c: str(c.label), placeholder=tr("sales.orders.all_channels"),
                              key="sales_orders_channels")  # fmt: skip
    status = c3.selectbox(tr("sales.orders.status"), [tr("sales.orders.all"), *OrderStatus], format_func=lambda s: str(s if s == tr("sales.orders.all") else s.label), key="sales_orders_status")
    search = c4.text_input(tr("sales.orders.search"), placeholder=tr("sales.orders.reference_customer_or_product"), key="sales_orders_search")

    orders = [o for o in services.sales.orders(ctx, start, end)
              if (not channels or o.channel in channels) and (status == tr("sales.orders.all") or o.status is status) and _matches(o, search)]  # fmt: skip
    booked = sum(o.total_paise for o in orders if o.is_booked)
    st.caption(tr("sales.orders.order_s_sales_booked_cancelled_orders", orders=len(orders), booked=money(booked)))
    if not orders:
        empty_state(tr("sales.orders.no_orders_match"), tr("sales.orders.change_the_filters_or_search_text"), glyph="⌕")
        return

    frame = pd.DataFrame([{
        tr("sales.orders.date"): o.order_date, tr("sales.orders.reference"): o.reference or "—", tr("sales.orders.customer"): o.customer_name or tr("sales.orders.walk_in_no_customer"),
        tr("sales.orders.channel"): o.channel.label, tr("sales.orders.status"): o.status.label,
        tr("sales.orders.items"): tr("sales.orders.item_s", lines=len(o.lines)) if o.has_lines else tr("sales.orders.totals_only"),
        tr("sales.orders.order_total_2"): o.total_paise / 100,
    } for o in orders])  # fmt: skip
    st.dataframe(frame, hide_index=True, width="stretch", height=420,
                 column_config={tr("sales.orders.date"): st.column_config.DateColumn(format="DD/MM/YYYY"),
                                tr("sales.orders.order_total_2"): st.column_config.NumberColumn(tr("sales.orders.order_total"), format="%.2f")})  # fmt: skip

    st.markdown(tr("sales.orders.order_detail"))
    labels = {f"{o.order_date:%d %b %Y} · {o.reference or tr("common.no_reference")} · {o.customer_name or tr("sales.orders.walk_in_lower")} · {money(o.total_paise)}": o
              for o in orders[:500]}  # fmt: skip
    picked = st.selectbox(tr("sales.orders.choose_an_order"), list(labels), key="sales_orders_detail",
                          help=tr("sales.orders.the_500_most_recent_orders_that"))  # fmt: skip
    order = labels[picked]
    st.html(badge(order.status.label, "primary" if order.is_booked else "neutral") + " " + badge(order.channel.label, "neutral"))
    if order.has_lines:
        st.dataframe(pd.DataFrame([{"#": line.line_no, tr("sales.orders.product"): line.product_name, tr("sales.orders.quantity"): quantity_noun(quantity(line.quantity), line.unit.label),
                                    tr("sales.orders.unit_price"): money(line.unit_price_paise), tr("sales.orders.line_total"): money(line.line_total_paise)}
                                   for line in order.lines]), hide_index=True, width="stretch")  # fmt: skip
        st.caption(tr("sales.orders.order_total_sum_of_the_line", total_paise=money(order.total_paise)))
    else:
        st.caption(tr("sales.orders.totals_only_this_order_was_imported", total_paise=money(order.total_paise)))  # fmt: skip
