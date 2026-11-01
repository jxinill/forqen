"""Shared pieces of the Inventory pages."""

from __future__ import annotations

from decimal import Decimal

import streamlit as st

from forqen.app_factory import AppServices
from forqen.demo.loader import load_demo, remove_demo
from forqen.errors import ForqenError

from ..sample_ui import SAMPLE_KEEPS, demo_or_sample
from forqen.models.identity import Permission
from forqen.models.money import format_money
from forqen.models.parties import Product, ProductKind
from forqen.modules.inventory.calculations import ProductStock, StockStatus, counts_as_usage
from forqen.modules.inventory.prices import COMPARE_LABELS, default_compare
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice
from ...design.formatting import md
from ...state import flash, page_link, switch_to

PRODUCT_KEY = "fq_inventory_product"  # the product open on the Product stock page

EXPECTED_HELP = ("Expected stock = the latest count + purchases − sales of products that are sold and tracked ± adjustments, "
                 "each dated after that count. A count describes stock at the end of its day. A product that has never been "
                 "counted starts from zero on its first purchase.")  # fmt: skip
COSTING_METHOD = "Weighted average cost: total purchase cost ÷ total quantity purchased, per product."
NO_RECIPES = ("Forqen does not know your recipes, so selling a dish does not reduce ingredient stock. Ingredient stock "
              "changes only through purchases, counts and adjustments. The difference at each count is shown as "
              "“Used between counts”: mostly what went into cooking, not a loss.")  # fmt: skip


def inventory_eyebrow(ctx: BusinessContext | None) -> str:
    return f"Inventory · {ctx.business.name}" if ctx else "Inventory"


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.INVENTORY_EDIT)


def money(paise: int | None) -> str:
    return "—" if paise is None else format_money(paise)


def qty(value: Decimal | None, product: Product | None = None) -> str:
    if value is None:
        return "—"
    text = format(value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize(), "f")
    return f"{text} {product.unit.label}" if product else text


def status_text(stock: ProductStock) -> str:
    return ", ".join(s.label for s in stock.statuses) or "OK"


def difference_label(product: Product) -> str:
    """What the difference at a count means: usage for stock items that are not sold, variance otherwise."""
    return "Used between counts" if counts_as_usage(product) else "Count variance"


def difference_text(product: Product, difference: Decimal | None) -> str:
    """Variance = counted − expected; for stock items, used = expected − counted."""
    if difference is None:
        return "— (first count)"
    if counts_as_usage(product):
        return qty(-difference, product)
    return ("+" if difference > 0 else "") + qty(difference, product)


def kind_label(product: Product) -> str:
    return product.kind.label + ("" if product.tracks_stock or product.kind is ProductKind.STOCK else " · stock not tracked")


def open_product(product_id: int) -> None:
    st.session_state[PRODUCT_KEY] = product_id
    switch_to("inventory-product")


def demo_banner(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if not services.inventory.data_state(ctx).has_demo:
        return
    notice("The inventory records here are synthetic DEMO DATA for a fictional business, not real figures.",
           title="DEMO DATA", tone="warning")  # fmt: skip
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        st.caption(SAMPLE_KEEPS)
    elif can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and ctx.can(Permission.SALES_EDIT):
        with st.popover("Remove demo data", icon=":material/delete:"):
            st.write("This deletes every DEMO DATA record for this business: purchases, stock counts and adjustments, sales "
                     "orders, transactions, invoices and the demo customers, products and suppliers. Your own records are "
                     "not affected.")  # fmt: skip
            if st.button("Yes, remove demo data", key=f"{key}_remove_demo", type="primary"):
                with st.spinner("Removing demo data…"):
                    remove_demo(services, ctx)
                flash("Demo data removed.")
                st.rerun()


def empty_inventory(services: AppServices, ctx: BusinessContext, *, key: str, title: str = "No stock records yet") -> None:
    empty_state(title, "Import your purchases (what you bought, from whom, at what cost) and count your stock to see "
                       "expected stock, stock value and low stock here.", glyph="▦")  # fmt: skip
    c1, c2, c3 = st.columns(3)
    with c1:
        page_link("inventory-purchases", "Import purchases", ":material/local_shipping:")
    with c2:
        page_link("inventory-counts", "Count stock", ":material/fact_check:")
    with c3:
        def demo_button() -> None:
            everything_empty = (services.finance.data_state(ctx).is_empty and services.sales.data_state(ctx).is_empty
                                and services.inventory.data_state(ctx).is_empty)  # fmt: skip
            if not (everything_empty and can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and ctx.can(Permission.SALES_EDIT)):
                return
            if st.button("Load DEMO DATA", key=f"{key}_load_demo", icon=":material/science:",
                         help="Adds 12 months of synthetic finance, sales and inventory records suited to this business, "
                              "labelled DEMO DATA."):  # fmt: skip
                with st.spinner("Loading demo data…"):
                    result = load_demo(services, ctx)
                flash(f"Loaded DEMO DATA: {result.inventory_records} inventory records, {result.orders} sales orders and "
                      f"{result.transactions} transactions.")  # fmt: skip
                st.rerun()

        demo_or_sample(services, ctx, key=key, demo_button=demo_button)


__all__ = [
    "COSTING_METHOD", "EXPECTED_HELP", "NO_RECIPES", "PRODUCT_KEY", "StockStatus", "can_edit", "demo_banner", "difference_label",
    "difference_text", "empty_inventory", "inventory_eyebrow", "kind_label", "money", "open_product", "qty", "status_text",
]  # fmt: skip


def price_alert_form(services: AppServices, ctx: BusinessContext, product: Product, key: str) -> None:
    """A product's supplier price alert: what its price is compared with, its own threshold and a mute switch. The defaults
    are labelled as defaults. Used on the Product stock page and on the alert itself."""
    default = default_compare(product.tracks_expiry)
    labels = {"": f"{COMPARE_LABELS[default].capitalize()} (the default{' for products that track expiry' if product.tracks_expiry else ''})",
              **{k: v.capitalize() for k, v in COMPARE_LABELS.items()}}  # fmt: skip
    rule = services.inventory.rise_threshold(ctx)
    with st.form(f"{key}_{product.id}", border=False):
        choices = list(labels)
        compare = st.selectbox("Compare price with", choices, index=choices.index(product.price_compare or ""), format_func=labels.get)
        threshold = st.number_input(f"Alert at a rise of (%). Blank uses the rule's {rule}%, the default", min_value=1, max_value=100,
                                    value=product.price_threshold, step=1, placeholder=f"{rule}")  # fmt: skip
        muted = st.toggle("Mute price alerts", value=product.price_alerts_muted)
        saved = st.form_submit_button("Save price alert settings")
    if saved:
        try:
            services.inventory.update_price_alert_settings(ctx, product.id, compare=compare or None, threshold=None if threshold is None else int(threshold),
                                                           muted=muted)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(f"Saved the price alert settings for {md(product.name)}.")
            st.rerun()

