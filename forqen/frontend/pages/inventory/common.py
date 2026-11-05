"""Shared pieces of the Inventory pages."""

from __future__ import annotations

from forqen.models.wording import quantity_noun

from forqen.i18n import lt, tr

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

EXPECTED_HELP = (lt("inventory.common.expected_stock_the_latest_count_purchases"))  # fmt: skip
COSTING_METHOD = lt("inventory.common.weighted_average_cost_total_purchase_cost")
NO_RECIPES = (lt("inventory.common.forqen_does_not_know_your_recipes"))  # fmt: skip


def inventory_eyebrow(ctx: BusinessContext | None) -> str:
    return tr("inventory.common.inventory", name=ctx.business.name) if ctx else tr("inventory.common.inventory_2")


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.INVENTORY_EDIT)


def money(paise: int | None) -> str:
    return "—" if paise is None else format_money(paise)


def qty(value: Decimal | None, product: Product | None = None) -> str:
    if value is None:
        return "—"
    text = format(value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize(), "f")
    return quantity_noun(text, product.unit.label) if product else text


def status_text(stock: ProductStock) -> str:
    return ", ".join(s.label for s in stock.statuses) or "OK"


def difference_label(product: Product) -> str:
    """What the difference at a count means: usage for stock items that are not sold, variance otherwise."""
    return tr("inventory.common.used_between_counts") if counts_as_usage(product) else tr("inventory.common.count_variance")


def difference_text(product: Product, difference: Decimal | None) -> str:
    """Variance = counted − expected; for stock items, used = expected − counted."""
    if difference is None:
        return tr("inventory.common.first_count")
    if counts_as_usage(product):
        return qty(-difference, product)
    return ("+" if difference > 0 else "") + qty(difference, product)


def kind_label(product: Product) -> str:
    return product.kind.label + ("" if product.tracks_stock or product.kind is ProductKind.STOCK else tr("inventory.common.stock_not_tracked"))


def open_product(product_id: int) -> None:
    st.session_state[PRODUCT_KEY] = product_id
    switch_to("inventory-product")


def demo_banner(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if not services.inventory.data_state(ctx).has_demo:
        return
    notice(tr("inventory.common.the_inventory_records_here_are_synthetic"),
           title=tr("inventory.common.demo_data"), tone="warning")  # fmt: skip
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        st.caption(str(SAMPLE_KEEPS))
    elif can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and ctx.can(Permission.SALES_EDIT):
        with st.popover(tr("inventory.common.remove_demo_data"), icon=":material/delete:"):
            st.write(tr("inventory.common.this_deletes_every_demo_data_record"))  # fmt: skip
            if st.button(tr("inventory.common.yes_remove_demo_data"), key=f"{key}_remove_demo", type="primary"):
                with st.spinner(tr("inventory.common.removing_demo_data")):
                    remove_demo(services, ctx)
                flash(tr("inventory.common.demo_data_removed"))
                st.rerun()


def empty_inventory(services: AppServices, ctx: BusinessContext, *, key: str, title: str = lt("inventory.common.no_stock_records_yet")) -> None:
    empty_state(title, tr("inventory.common.import_your_purchases_what_you_bought"), glyph="▦")  # fmt: skip
    c1, c2, c3 = st.columns(3)
    with c1:
        page_link("inventory-purchases", tr("inventory.common.import_purchases"), ":material/local_shipping:")
    with c2:
        page_link("inventory-counts", tr("inventory.common.count_stock"), ":material/fact_check:")
    with c3:
        def demo_button() -> None:
            everything_empty = (services.finance.data_state(ctx).is_empty and services.sales.data_state(ctx).is_empty
                                and services.inventory.data_state(ctx).is_empty)  # fmt: skip
            if not (everything_empty and can_edit(ctx) and ctx.can(Permission.FINANCE_EDIT) and ctx.can(Permission.SALES_EDIT)):
                return
            if st.button(tr("inventory.common.load_demo_data"), key=f"{key}_load_demo", icon=":material/science:",
                         help=tr("inventory.common.adds_12_months_of_synthetic_finance")):  # fmt: skip
                with st.spinner(tr("inventory.common.loading_demo_data")):
                    result = load_demo(services, ctx)
                flash(tr("inventory.common.loaded_demo_data_inventory_records_sales", inventory_records=result.inventory_records, orders=result.orders, transactions=result.transactions))  # fmt: skip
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
    labels = {"": tr("inventory.common.the_default", capitalize=COMPARE_LABELS[default].capitalize(), value=tr("inventory.common.for_products_that_track_expiry") if product.tracks_expiry else ""),
              **{k: v.capitalize() for k, v in COMPARE_LABELS.items()}}  # fmt: skip
    rule = services.inventory.rise_threshold(ctx)
    with st.form(f"{key}_{product.id}", border=False):
        choices = list(labels)
        compare = st.selectbox(tr("inventory.common.compare_price_with"), choices, index=choices.index(product.price_compare or ""), format_func=labels.get)
        threshold = st.number_input(tr("inventory.common.alert_at_a_rise_of_blank", rule=rule), min_value=1, max_value=100,
                                    value=product.price_threshold, step=1, placeholder=f"{rule}")  # fmt: skip
        muted = st.toggle(tr("inventory.common.mute_price_alerts"), value=product.price_alerts_muted)
        saved = st.form_submit_button(tr("inventory.common.save_price_alert_settings"))
    if saved:
        try:
            services.inventory.update_price_alert_settings(ctx, product.id, compare=compare or None, threshold=None if threshold is None else int(threshold),
                                                           muted=muted)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("inventory.common.saved_the_price_alert_settings_for", name=md(product.name)))
            st.rerun()

