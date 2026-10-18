"""Shared pieces of the Sales pages."""

from __future__ import annotations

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
    "Sales booked counts the orders placed in the period (completed orders, on their order date). "
    "Finance counts the money actually received. The two can differ: orders sold on credit are booked now and "
    "paid later, part payments and unpaid invoices are still booked, and cancelled orders are not counted at all."
)


def sales_eyebrow(ctx: BusinessContext | None) -> str:
    return f"Sales · {ctx.business.name}" if ctx else "Sales"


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
    notice("The sales records here are synthetic DEMO DATA for a fictional business, not real figures.",
           title="DEMO DATA", tone="warning")  # fmt: skip
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        st.caption(SAMPLE_KEEPS)
    elif can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT):
        with st.popover("Remove demo data", icon=":material/delete:"):
            st.write("This deletes every DEMO DATA record for this business: sales orders, transactions, invoices and the "
                     "demo customers and products. Your own records are not affected.")  # fmt: skip
            if st.button("Yes, remove demo data", key=f"{key}_remove_demo", type="primary"):
                with st.spinner("Removing demo data…"):
                    remove_demo(services, ctx)
                flash("Demo data removed.")
                st.rerun()


def empty_sales(services: AppServices, ctx: BusinessContext, *, key: str, title: str = "No sales recorded yet") -> None:
    empty_state(title, "Import your orders from a CSV or Excel file (one row per item sold, or one row per order or day "
                       "with a total) to see Sales booked, customers and products here.", glyph="↗")  # fmt: skip
    c1, c2 = st.columns(2)
    with c1:
        page_link("sales-import", "Import sales", ":material/upload_file:")
    with c2:
        def demo_button() -> None:
            if not (can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and services.finance.data_state(ctx).is_empty):
                return
            if st.button("Load DEMO DATA", key=f"{key}_load_demo", icon=":material/science:",
                         help="Adds 12 months of synthetic sales and finance records suited to this business, labelled DEMO DATA."):  # fmt: skip
                with st.spinner("Loading demo data…"):
                    result = load_demo(services, ctx)
                flash(f"Loaded DEMO DATA: {result.orders} sales orders, {result.transactions} transactions and {result.invoices} invoices.")
                st.rerun()

        demo_or_sample(services, ctx, key=key, demo_button=demo_button)


def date_range(bounds: tuple[date, date] | None, *, key: str, label: str = "Order dates") -> tuple[date | None, date | None]:
    if bounds is None:
        return None, None
    low, high = bounds
    picked = st.date_input(label, value=(low, high), min_value=low, max_value=high, format="DD/MM/YYYY", key=f"{key}_{low}_{high}")
    if isinstance(picked, tuple):
        return (picked[0] if picked else low), (picked[1] if len(picked) > 1 else high)
    return picked, high


def period_text(start: date | None, end: date | None) -> str:
    return f"{start:%d %b %Y} – {end:%d %b %Y}" if start and end else "All dates"


__all__ = ["BOOKED_HELP", "can_edit", "date_range", "demo_banner", "empty_sales", "money", "period_text", "quantity", "sales_eyebrow"]
