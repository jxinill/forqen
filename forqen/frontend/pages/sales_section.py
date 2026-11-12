"""Sales (Sales.dc.html): Overview, Orders and Customers, with one date range picker for the section.

Overview leads with the figures (sales booked, orders, average order, top product, customers who stopped buying), the
monthly bars, sales by channel and the recent orders. Orders are grouped by day with each day's total. Customers show
how each one pays (from the finance payment behaviour, for people who may see finance). Every figure comes from the
existing sales and finance calculations."""

from __future__ import annotations

from forqen.i18n import tr

from datetime import date, timedelta
from html import escape

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.dates import long_date, short_date
from forqen.models.identity import Permission
from forqen.models.money import format_number, format_percent, money_view
from forqen.modules.sales import calculations as calc
from forqen.modules.sales.assistant_plugin import LAPSED_EARLIER_FROM_DAYS, LAPSED_MIN_EARLIER_ORDERS, LAPSED_QUIET_DAYS
from forqen.services.auth import BusinessContext

from ..design.charts import show_chart
from ..design.components import empty_state
from ..state import page_link
from .money import kpi, kpi_row
from .product_photo import initials
from .sales import customers as customers_page
from .sales import orders as orders_page
from .sales import overview as overview_page
from .sales.charts import sales_trend_chart
from .sales.common import money

KEY = "fq_sales"
RANGES = ("last_7", "last_30", "this_month", "last_month", "this_fy", "last_12", "last_fy", "exact")


def _fy_start(day: date, month: int) -> date:
    return date(day.year if day.month >= month else day.year - 1, month, 1)


def resolve_range(name: str, today: date, fy_month: int) -> tuple[date, date]:
    """The preset ranges of the date picker (Sales mockup)."""
    first = today.replace(day=1)
    if name == "last_7":
        return today - timedelta(days=6), today
    if name == "last_30":
        return today - timedelta(days=29), today
    if name == "this_month":
        return first, today
    if name == "last_month":
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if name == "this_fy":
        return _fy_start(today, fy_month), today
    if name == "last_fy":
        start = _fy_start(today, fy_month)
        return start.replace(year=start.year - 1), start - timedelta(days=1)
    return today - timedelta(days=364), today  # the last 12 months


def _label(name: str) -> str:
    return tr(f"sales_section.range_{name}")


def period(services: AppServices, ctx: BusinessContext) -> tuple[date | None, date | None]:
    """The section's date range: a button with the range on it opening the choices (and exact dates)."""
    bounds = services.sales.date_bounds(ctx)
    today = services.sales.today()
    name = st.session_state.get(f"{KEY}_range", "last_12")
    if name == "exact":
        picked = st.session_state.get(f"{KEY}_exact") or ()
        start, end = (picked[0], picked[1]) if len(picked) == 2 else resolve_range("last_12", today, ctx.business.fy_start_month)
        label = f"{short_date(start)} – {short_date(end)}"
    else:
        start, end = resolve_range(name, today, ctx.business.fy_start_month)
        label = _label(name)
    with st.container(horizontal=True, horizontal_alignment="right", key="fq-sales-range"), st.popover(label, icon=":material/calendar_month:"):
        chosen = st.radio(tr("sales_section.dates"), RANGES, index=RANGES.index(name), format_func=_label, key=f"{KEY}_range_pick",
                          label_visibility="collapsed")  # fmt: skip
        if chosen == "exact":
            low, high = bounds or (today - timedelta(days=364), today)
            st.date_input(tr("sales_section.pick_exact_dates"), value=(start, end), min_value=min(low, start), max_value=max(high, end),
                          format="DD/MM/YYYY", key=f"{KEY}_exact")  # fmt: skip
        if chosen != name:
            st.session_state[f"{KEY}_range"] = chosen
            st.rerun()
    return start, end


def overview_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    if services.sales.data_state(ctx).is_empty:
        return tr("sales_section.no_sales_yet")
    name = st.session_state.get(f"{KEY}_range", "last_12")
    start, end = resolve_range("last_12" if name == "exact" else name, services.sales.today(), ctx.business.fy_start_month)
    totals = services.sales.overview(ctx, start, end).totals
    with money_view((totals.booked_paise,)):
        return tr("sales_section.booked_in", amount=money(totals.booked_paise), period=_label("last_12" if name == "exact" else name).lower())


def _stopped(services: AppServices, ctx: BusinessContext) -> list[tuple[int, list]]:
    today = services.sales.today()
    named = [o for o in calc.booked(services.sales.orders(ctx, None, today)) if o.customer_id is not None]
    found, _ = calc.lapsed_customers(named, today, min_orders=LAPSED_MIN_EARLIER_ORDERS, earlier_from_days=LAPSED_EARLIER_FROM_DAYS,
                                     quiet_days=LAPSED_QUIET_DAYS)  # fmt: skip
    return found


# ------------------------------------------------------------------------------------------------------------ Overview


def overview(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None or services.sales.data_state(ctx).is_empty:
        overview_page.render(services, ctx)
        return
    start, end = period(services, ctx)
    data = services.sales.overview(ctx, start, end)
    totals = data.totals
    stopped = _stopped(services, ctx)
    top = data.top_products[0] if data.top_products else None
    with money_view((totals.booked_paise, totals.average_order_paise)):
        kpi_row([
            kpi(tr("sales_section.sales_booked"), money(totals.booked_paise), f"{short_date(start)} – {short_date(end)}" if start and end else "", strong=True),
            kpi(tr("sales_section.orders"), f"{totals.orders:,}", tr("sales_section.completed_orders")),
            kpi(tr("sales_section.average_order"), money(totals.average_order_paise) if totals.orders else "—", tr("sales_section.booked_per_order")),
            kpi(tr("sales_section.top_product"), top.name if top else "—", tr("sales_section.by_sales_booked")),
            kpi(tr("sales_section.stopped_buying"), tr("payments.n_customers", count=len(stopped)), tr("sales_section.no_orders_in", days=LAPSED_QUIET_DAYS),
                "warn" if stopped else ""),
        ], "fq-figures-sales")  # fmt: skip
    if totals.orders:
        with st.container(key="fq-card-sales-months"):
            st.html(f'<div class="fq-cardhead"><h2>{escape(tr("sales_section.booked_by_month"))}</h2></div>')
            show_chart(st, sales_trend_chart(data.monthly), width="stretch")
        left, right = st.columns(2, gap="medium")
        with left, st.container(key="fq-card-channels"):
            st.html(f'<div class="fq-cardhead"><h2>{escape(tr("sales_section.by_channel"))}</h2></div>')
            with money_view(c.booked_paise for c in data.channels):
                rows = [{tr("sales_section.channel"): c.channel.label, tr("sales_section.orders"): c.orders,
                         tr("sales_section.share"): format_percent(c.share_pct, 0) if getattr(c, "share_pct", None) is not None else "—",
                         tr("sales_section.sales_booked"): money(c.booked_paise)} for c in data.channels]  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        with right, st.container(key="fq-card-recent-orders"):
            head = st.container(horizontal=True, vertical_alignment="center")
            head.html(f'<div class="fq-cardhead"><h2>{escape(tr("sales_section.recent_orders"))}</h2></div>', width="stretch")
            with head:
                page_link("sales-orders", tr("sales_section.see_all_orders"))
            recent = calc.booked(services.sales.orders(ctx, start, end))[:5]
            with money_view(o.total_paise for o in recent):
                st.dataframe(pd.DataFrame([{tr("sales_section.customer"): o.customer_name or tr("sales.orders.walk_in_no_customer"),
                                            tr("sales_section.when"): short_date(o.order_date), tr("sales_section.total"): money(o.total_paise)}
                                           for o in recent]), hide_index=True, width="stretch")  # fmt: skip
        st.caption(tr("sales_section.booked_vs_received"))
    with st.expander(tr("sales_section.more_detail"), icon=":material/insights:"):
        overview_page.render(services, ctx, period=(start, end))


# -------------------------------------------------------------------------------------------------------------- Orders


def orders(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None or services.sales.data_state(ctx).is_empty:
        orders_page.render(services, ctx)
        return
    start, end = period(services, ctx)
    with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key="fq-orders-bar"):
        search = st.text_input(tr("sales_section.search_orders"), placeholder=tr("sales_section.search_placeholder"), key=f"{KEY}_search",
                               label_visibility="collapsed", width=380)  # fmt: skip
        found = services.sales.orders(ctx, start, end)
        channels = sorted({o.channel for o in found}, key=lambda c: c.value)
        pick = st.pills(tr("sales_section.channel"), ["all", *channels, "cancelled"], default="all", key=f"{KEY}_chip", label_visibility="collapsed",
                        format_func=lambda c: str(tr("sales_section.all") if c == "all" else tr("sales_section.cancelled") if c == "cancelled" else c.label)) or "all"  # fmt: skip
    if pick == "cancelled":
        found = [o for o in found if not o.is_booked]
    elif pick != "all":
        found = [o for o in found if o.channel == pick and o.is_booked]
    if search.strip():
        found = [o for o in found if orders_page._matches(o, search)]
    _by_day(found[:120])
    if len(found) > 120:
        st.caption(tr("sales_section.first_orders", count=len(found)))
    with st.expander(tr("sales_section.table_and_detail"), icon=":material/table:"):
        orders_page.render(services, ctx, period=(start, end))


def _items(order) -> str:
    if not order.has_lines:
        return tr("sales.orders.totals_only")
    parts = [f"{line.product_name} × {format_number(line.quantity, 0)}" for line in order.lines[:3]]
    return ", ".join(parts) + (" …" if len(order.lines) > 3 else "")


def _by_day(found) -> None:
    if not found:
        empty_state(tr("sales.orders.no_orders_match"), tr("sales.orders.change_the_filters_or_search_text"), glyph="⌕")
        return
    days: dict[date, list] = {}
    for o in found:
        days.setdefault(o.order_date, []).append(o)
    with money_view(o.total_paise for o in found):
        parts = []
        for day, group in days.items():
            total = sum(o.total_paise for o in group if o.is_booked)
            parts.append(f'<div class="fq-day-head"><span>{escape(long_date(day))}</span><span>{escape(money(total))}</span></div>')
            for o in group:
                name = o.customer_name or tr("sales.orders.walk_in_no_customer")
                status = "" if o.is_booked else f' <span class="fq-badge neutral">{escape(o.status.label)}</span>'
                parts.append(f'<div class="fq-order-row"><span class="fq-initials-tile" style="width:36px;height:36px">{escape(initials(name))}</span>'
                             f'<span class="who"><b>{escape(name)}</b><small>{escape(_items(o))}</small></span>'
                             f'<span class="fq-chip">{escape(o.channel.label)}</span>{status}<span class="amt">{escape(money(o.total_paise))}</span></div>')  # fmt: skip
    with st.container(key="fq-card-orders"):
        st.html("".join(parts))


# ----------------------------------------------------------------------------------------------------------- Customers


def customers(services: AppServices, ctx: BusinessContext | None) -> None:
    customers_page.render(services, ctx, table=False)  # adding a customer and billing details
    if ctx is None:
        return
    summary = [s for s in services.sales.customer_summary(ctx) if s.orders]
    if not summary:
        return
    stopped = {cid for cid, _ in _stopped(services, ctx)}
    pays = {}
    if ctx.can(Permission.FINANCE_VIEW):
        pays = {b.customer_name: b for b in services.finance.payment_behaviour(ctx)}
    with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key="fq-customers-bar"):
        search = st.text_input(tr("sales_section.search_customers"), placeholder=tr("sales_section.search_customers"), key=f"{KEY}_csearch",
                               label_visibility="collapsed", width=380)  # fmt: skip
        show = st.pills(tr("sales_section.show"), ["all", "stopped"], default="all", key=f"{KEY}_cfilter", label_visibility="collapsed",
                        format_func=lambda f: str(tr("sales_section.all") if f == "all" else tr("sales_section.stopped_buying"))) or "all"  # fmt: skip
    rows = [s for s in summary if (show == "all" or s.customer_id in stopped) and search.strip().lower() in s.name.lower()]

    def paying(name: str) -> str:
        b = pays.get(name)
        if b is None or not b.enough_history or b.avg_days_late is None:
            return tr("sales_section.not_enough_history") if ctx.can(Permission.FINANCE_VIEW) else "—"
        if b.avg_days_late <= 0:
            return tr("sales_section.pays_on_time")
        return tr("sales_section.pays_late", days=format_number(b.avg_days_late, 0))

    with money_view(s.booked_paise for s in rows):
        frame = pd.DataFrame([{tr("sales_section.customer"): s.name,
                               tr("sales_section.status"): tr("sales_section.stopped_buying") if s.customer_id in stopped else "",
                               tr("sales_section.orders"): s.orders, tr("sales_section.total_bought"): money(s.booked_paise),
                               tr("sales_section.last_order"): s.last_order, tr("sales_section.pays"): paying(s.name)} for s in rows])  # fmt: skip
    st.dataframe(frame, hide_index=True, width="stretch", height=min(560, 38 + 35 * max(len(rows), 1)),
                 column_config={tr("sales_section.last_order"): st.column_config.DateColumn(format="DD MMM YYYY")})  # fmt: skip
    st.caption(tr("sales_section.pays_explain"))


__all__ = ["customers", "orders", "overview", "overview_subtitle", "period", "resolve_range"]
