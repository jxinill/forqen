"""Customers: shared customer records with what each has bought (Sales booked)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header
from ...state import show_flash
from .common import demo_banner, empty_sales, money, sales_eyebrow


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Customers", "Who buys from you. Shared with Finance invoices. Figures are Sales booked.", eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    demo_banner(services, ctx, key="sales_customers")
    customers = {c.id: c for c in services.parties.customers(ctx)}
    summary = services.sales.customer_summary(ctx)
    if not customers and services.sales.data_state(ctx).is_empty:
        empty_sales(services, ctx, key="sales_customers", title="No customers yet")
        return

    report = services.parties.link_report(ctx)
    if report.name_variants:
        notice("These customer names differ only by capital letters or spaces. Forqen keeps them separate rather than guess: "
               + "; ".join(" / ".join(f"“{n}”" for n in group) for group in report.name_variants) + ".",
               title="Possible duplicates, not merged", tone="warning")  # fmt: skip

    rows = []
    for s in summary:
        c = customers.get(s.customer_id) if s.customer_id is not None else None
        rows.append({
            "Customer": s.name, "Type": c.customer_type.label if c else "—", "City": (c.city if c else "") or "—",
            "Phone": (c.phone if c else "") or "—", "Orders": s.orders, "Total bought (Sales booked)": s.booked_paise / 100,
            "Last order": s.last_order,
        })  # fmt: skip
    st.caption(f"{len(customers):,} customer record(s)" + (" · walk-in and counter sales are shown as one row" if any(
        s.customer_id is None for s in summary) else ""))  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=480,
                 column_config={"Total bought (Sales booked)": st.column_config.NumberColumn(format="₹%.2f"),
                                "Last order": st.column_config.DateColumn(format="DD/MM/YYYY")})  # fmt: skip
    if not summary or all(s.orders == 0 for s in summary):
        st.caption(f"No orders yet. Total bought {money(0)}.")
