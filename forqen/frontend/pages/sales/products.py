"""Products: shared product records with quantity sold and Sales booked."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.parties import ProductDraft, Unit
from forqen.modules.finance.money import parse_amount
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header
from ...state import flash, show_flash
from .common import can_edit, demo_banner, empty_sales, money, quantity, sales_eyebrow


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander("Add product", icon=":material/add_box:"):
        with st.form("sales_add_product", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input("Name", max_chars=120)
            unit = right.selectbox("Sold per", list(Unit), format_func=lambda u: u.label)
            category = left.text_input("Category (optional)", max_chars=60)
            price = right.number_input("Usual selling price (₹, optional)", min_value=0.0, value=None, step=1.0, format="%.2f")
            saved = st.form_submit_button("Save product", type="primary")
        if saved:
            try:
                services.parties.create_product(ctx, ProductDraft(name, unit, category=category,
                                                                  default_price_paise=None if price is None else parse_amount(str(price))))  # fmt: skip
            except (ForqenError, ValueError) as exc:
                st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
            else:
                flash(f"Product {name.strip()} added.")
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Products", "What you sell. Quantities and Sales booked come from order items.", eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    demo_banner(services, ctx, key="sales_products")
    if can_edit(ctx):
        _add_form(services, ctx)
    products = {p.id: p for p in services.parties.products(ctx)}
    if not products:
        empty_sales(services, ctx, key="sales_products", title="No products yet")
        return
    summary = services.sales.product_summary(ctx)
    rows = []
    for s in summary:
        p = products.get(s.product_id)
        rows.append({
            "Product": s.name, "SKU": (p.sku if p else "") or "—", "Category": (p.category if p else "") or "—",
            "Unit": s.unit.label, "Default price": money(p.default_price_paise) if p and p.default_price_paise is not None else "—",
            "Quantity sold": f"{quantity(s.quantity)}", "Orders": s.orders, "Sales booked": s.booked_paise / 100,
        })  # fmt: skip
    st.caption(f"{len(products):,} product(s) · orders imported as totals only have no items and are not included here")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=480,
                 column_config={"Sales booked": st.column_config.NumberColumn("Sales booked (₹)", format="%.2f")})  # fmt: skip
