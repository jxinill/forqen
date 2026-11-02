"""Inventory overview: stock value (with the costing method), low stock, dead stock, products not counted yet, the
largest recent count variances, and, for stock items such as ingredients, what was used between counts."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import money_view
from forqen.modules.inventory.calculations import RECENT_COUNT_DAYS, USAGE_WINDOW_DAYS
from forqen.services.auth import BusinessContext

from ...design.components import badge, notice, page_header, section_title
from ...state import page_link, show_flash
from .common import (
    COSTING_METHOD,
    EXPECTED_HELP,
    NO_RECIPES,
    demo_banner,
    empty_inventory,
    inventory_eyebrow,
    money,
    qty,
)

VALUE_HELP = f"Expected stock × weighted average cost, for products whose cost is known. {COSTING_METHOD}"
DEAD_HELP = "Stock value of slow-moving products: sold and tracked, with stock on hand and no sales in the slow-moving window."


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Inventory overview", "What you should have on the shelf, what it is worth and what needs attention.",
                eyebrow=inventory_eyebrow(ctx), badge_html=badge("Available", "primary", dot=True))  # fmt: skip
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_overview")
    with st.spinner("Calculating stock…"):
        overview = services.inventory.overview(ctx)
    s = overview.summary
    if overview.state.is_empty and s.tracked_products == 0:
        empty_inventory(services, ctx, key="inventory_overview")
        return
    if not overview.sales_available:
        notice("Sales figures are not available, so expected stock is not shown for products that are sold and tracked.",
               title="Sales not available", tone="warning")  # fmt: skip
    if s.has_unsold_stock_items or s.has_untracked_sold_items:
        notice(NO_RECIPES, title="Ingredients and recipes", tone="info")

    section_title("Stock position", badge_html=badge(f"as of {overview.as_of:%d %b %Y}", "primary"))
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-inventory")
    counts = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-inventory-counts")
    with money_view((s.stock_value_paise, s.dead_stock_value_paise)):  # two money cards per row, so figures fit
        row.metric("Stock value (weighted average cost)", money(s.stock_value_paise), border=True, help=VALUE_HELP)
        row.metric("Dead stock value", money(s.dead_stock_value_paise), border=True, help=DEAD_HELP)
    counts.metric("Low stock items", f"{s.low_stock_products:,}", border=True,
                  help="Expected stock at or below the product's own reorder level. Products without a reorder level never count.")  # fmt: skip
    counts.metric("Not counted yet", f"{s.not_counted_products:,}", border=True,
                  help="Tracked products that have never been counted: their expected stock starts from the first purchase.")  # fmt: skip
    batches = services.inventory.expiry_overview(ctx)
    if batches:  # only when the business has products tracking expiry
        soon = sum(b.value_paise or 0 for p in batches for b in p.batches if b.is_expiring(overview.as_of, 30))
        counts.metric("Expiring in 30 days", money(soon), border=True,
                      help="Value at cost of batches expiring within 30 days (estimated, first expiry first out). See the Expiry page.")  # fmt: skip
    notes = [f"Costing method: {COSTING_METHOD}", services.inventory.stock_cost_rule(ctx)]
    if s.cost_unknown_products:
        notes.append(f"{s.cost_unknown_products} product(s) with stock but no purchase cost are shown as “cost unknown” and "
                     "are not included in the stock value.")  # fmt: skip
    if s.dead_stock_products:
        notes.append(f"{s.dead_stock_products} slow-moving product(s): no sales in the last {overview.slow_moving_days} days"
                     + (f" ({s.dead_stock_cost_unknown} with cost unknown, not in the dead stock value)." if s.dead_stock_cost_unknown else "."))  # fmt: skip
    st.caption(" ".join(notes))
    st.caption(EXPECTED_HELP)

    products = {x.product.id: x.product for x in overview.stocks}
    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown(f"**Largest recent count variances** · last {RECENT_COUNT_DAYS} days")
        st.caption("Products that are sold and tracked: counted − expected at the time of the count. Ingredients and other "
                   "stock items are not listed here; what they used is shown separately.")  # fmt: skip
        if s.largest_variances:
            with money_view(d.value_paise for d in s.largest_variances if d.value_paise is not None):
                rows = [{"Product": products[d.product_id].name, "Counted on": d.count_date, "Counted": qty(d.counted),
                         "Expected": qty(d.expected), "Variance": ("+" if d.difference > 0 else "") + qty(d.difference, products[d.product_id]),
                         "At cost": money(d.value_paise) if d.value_paise is not None else "cost unknown"}
                        for d in s.largest_variances]  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption("No count differences in this period.")
    with right, st.container(border=True):
        low = [x for x in overview.stocks if x.low]
        st.markdown(f"**Low stock** · {len(low)} item(s)")
        if low:
            st.dataframe(pd.DataFrame([{"Product": x.product.name, "Expected": qty(x.expected, x.product),
                                        "Reorder level": qty(x.product.reorder_level, x.product)} for x in low]),
                         hide_index=True, width="stretch")  # fmt: skip
        else:
            st.caption("Nothing is at or below its reorder level. Products without a reorder level are never marked low.")

    if s.recent_usage:
        with st.container(border=True):
            st.markdown(f"**Used between counts** · last {USAGE_WINDOW_DAYS} days")
            st.caption("For stock items that are not sold (such as ingredients): expected − counted at each count. Mostly what "
                       "was used, not lost.")  # fmt: skip
            with money_view(v for _, _, v in s.recent_usage if v is not None):
                st.dataframe(pd.DataFrame([{"Ingredient or item": p.name, "Used": qty(used, p),
                                            "At cost": money(value) if value is not None else "cost unknown"}
                                           for p, used, value in s.recent_usage]), hide_index=True, width="stretch")  # fmt: skip
    page_link("inventory-stock", "Open the stock list", ":material/inventory:")
