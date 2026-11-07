"""Products: shared product records with quantity sold and Sales booked."""

from __future__ import annotations

from forqen.i18n import tr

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
from ..shell import wants_create


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander(tr("sales.products.add_product"), icon=":material/add_box:", expanded=wants_create("product")):
        with st.form("sales_add_product", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input(tr("sales.products.name"), max_chars=120)
            unit = right.selectbox(tr("sales.products.sold_per"), list(Unit), format_func=lambda u: str(u.label))
            category = left.text_input(tr("sales.products.category_optional"), max_chars=60)
            price = right.number_input(tr("sales.products.usual_selling_price_optional"), min_value=0.0, value=None, step=1.0, format="%.2f")
            saved = st.form_submit_button(tr("sales.products.save_product"), type="primary")
        if saved:
            try:
                services.parties.create_product(ctx, ProductDraft(name, unit, category=category,
                                                                  default_price_paise=None if price is None else parse_amount(str(price))))  # fmt: skip
            except (ForqenError, ValueError) as exc:
                st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
            else:
                flash(tr("sales.products.product_added", strip=name.strip()))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("sales.products.products"), tr("sales.products.what_you_sell_quantities_and_sales"), eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state(tr("sales.products.no_business_selected"), tr("sales.products.you_are_not_a_member_of"))
        return
    show_flash()
    demo_banner(services, ctx, key="sales_products")
    if can_edit(ctx):
        _add_form(services, ctx)
    products = {p.id: p for p in services.parties.products(ctx)}
    if not products:
        empty_sales(services, ctx, key="sales_products", title=tr("sales.products.no_products_yet"))
        return
    summary = services.sales.product_summary(ctx)
    rows = []
    for s in summary:
        p = products.get(s.product_id)
        rows.append({
            tr("sales.products.product"): s.name, "SKU": (p.sku if p else "") or "—", tr("sales.products.category"): (p.category if p else "") or "—",
            tr("sales.products.unit"): s.unit.label, tr("sales.products.default_price"): money(p.default_price_paise) if p and p.default_price_paise is not None else "—",
            tr("sales.products.quantity_sold"): f"{quantity(s.quantity)}", tr("sales.products.orders"): s.orders, tr("sales.products.sales_booked"): s.booked_paise / 100,
        })  # fmt: skip
    st.caption(tr("sales.products.product_s_orders_imported_as_totals", products=len(products)))
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=480,
                 column_config={tr("sales.products.sales_booked"): st.column_config.NumberColumn(tr("sales.products.sales_booked_2"), format="%.2f")})  # fmt: skip
