"""Shared pieces of the Sales pages."""

from __future__ import annotations

from forqen.i18n import lt, tr

from datetime import date

import streamlit as st

from forqen.app_factory import AppServices
from forqen.demo.loader import load_demo, remove_demo

from ..sample_ui import SAMPLE_KEEPS, demo_or_sample
from forqen.models.identity import Permission
from forqen.models.money import format_money
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice
from ...state import flash, page_link

BOOKED_HELP = (
    lt("sales.common.sales_booked_counts_the_orders_placed")
)


def sales_eyebrow(ctx: BusinessContext | None) -> str:
    return tr("sales.common.sales", name=ctx.business.name) if ctx else tr("sales.common.sales_2")


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.SALES_EDIT)


def money(paise: int | None) -> str:
    return "—" if paise is None else format_money(paise)  # at the current money view's precision


def quantity(value) -> str:
    text = format(value.normalize(), "f") if hasattr(value, "normalize") else str(value)
    return text


def demo_banner(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if not services.sales.data_state(ctx).has_demo:
        return
    notice(tr("sales.common.the_sales_records_here_are_synthetic"),
           title=tr("sales.common.demo_data"), tone="warning")  # fmt: skip
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        st.caption(str(SAMPLE_KEEPS))
    elif can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT):
        with st.popover(tr("sales.common.remove_demo_data"), icon=":material/delete:"):
            st.write(tr("sales.common.this_deletes_every_demo_data_record"))  # fmt: skip
            if st.button(tr("sales.common.yes_remove_demo_data"), key=f"{key}_remove_demo", type="primary"):
                with st.spinner(tr("sales.common.removing_demo_data")):
                    remove_demo(services, ctx)
                flash(tr("sales.common.demo_data_removed"))
                st.rerun()


def empty_sales(services: AppServices, ctx: BusinessContext, *, key: str, title: str = lt("sales.common.no_sales_recorded_yet")) -> None:
    empty_state(title, tr("sales.common.import_your_orders_from_a_csv"), glyph="↗")  # fmt: skip
    c1, c2 = st.columns(2)
    with c1:
        page_link("sales-import", tr("sales.common.import_sales"), ":material/upload_file:")
    with c2:
        def demo_button() -> None:
            if not (can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and services.finance.data_state(ctx).is_empty):
                return
            if st.button(tr("sales.common.load_demo_data"), key=f"{key}_load_demo", icon=":material/science:",
                         help=tr("sales.common.adds_12_months_of_synthetic_sales")):  # fmt: skip
                with st.spinner(tr("sales.common.loading_demo_data")):
                    result = load_demo(services, ctx)
                flash(tr("sales.common.loaded_demo_data_sales_orders_transactions", orders=result.orders, transactions=result.transactions, invoices=result.invoices))
                st.rerun()

        demo_or_sample(services, ctx, key=key, demo_button=demo_button)


def date_range(bounds: tuple[date, date] | None, *, key: str, label: str = "") -> tuple[date | None, date | None]:
    if bounds is None:
        return None, None
    label = label or tr("sales.common.order_dates")
    low, high = bounds
    picked = st.date_input(label, value=(low, high), min_value=low, max_value=high, format="DD/MM/YYYY", key=f"{key}_{low}_{high}")
    if isinstance(picked, tuple):
        return (picked[0] if picked else low), (picked[1] if len(picked) > 1 else high)
    return picked, high


def period_text(start: date | None, end: date | None) -> str:
    return f"{start:%d %b %Y} – {end:%d %b %Y}" if start and end else tr("sales.common.all_dates")


__all__ = ["BOOKED_HELP", "can_edit", "date_range", "demo_banner", "empty_sales", "money", "period_text", "quantity", "sales_eyebrow"]
