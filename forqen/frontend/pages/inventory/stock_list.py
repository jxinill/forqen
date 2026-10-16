"""Stock list: every tracked product with expected stock, the last count, days of stock left (an estimate) and status."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import money_view
from forqen.models.parties import name_key
from forqen.modules.inventory.calculations import SALES_WINDOW_DAYS, StockStatus
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header
from ...state import show_flash
from .common import EXPECTED_HELP, demo_banner, empty_inventory, inventory_eyebrow, money, open_product, qty, status_text

FILTERS = {"All": None, "Low stock": StockStatus.LOW, "Slow moving": StockStatus.SLOW_MOVING,
           "Not counted yet": StockStatus.NOT_COUNTED, "Cost unknown": StockStatus.COST_UNKNOWN}  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Stock list", "Expected stock for every product you track.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_stock")
    overview = services.inventory.overview(ctx)
    if not overview.stocks:
        empty_inventory(services, ctx, key="inventory_stock", title="No products track stock yet")
        return
    left, right = st.columns([3, 2])
    search = left.text_input("Search products", key="inv_stock_search", placeholder="e.g. LED panel, rice")
    show = right.selectbox("Show", list(FILTERS), key="inv_stock_filter")
    stocks = [x for x in overview.stocks if not search or name_key(search) in name_key(x.product.name)]
    if FILTERS[show] is not None:
        stocks = [x for x in stocks if FILTERS[show] in x.statuses]
    st.caption(f"{EXPECTED_HELP} Days of stock left is an estimate: expected stock ÷ average daily sales over the last "
               f"{SALES_WINDOW_DAYS} days, shown only when there were sales.")  # fmt: skip
    if not stocks:
        empty_state("No products match", "Change the search or the filter.", glyph="⌕")
        return
    with money_view(x.value_paise for x in stocks if x.value_paise is not None):
        rows = [{
            "Product": x.product.name,
            "Expected stock": qty(x.expected, x.product),
            "Last counted": qty(x.last_count_quantity, x.product),
            "Counted on": x.last_count_date,
            "Days of stock left (estimate)": "—" if x.days_left is None else f"about {int(x.days_left)}",
            "Reorder level": qty(x.product.reorder_level, x.product) if x.product.reorder_level is not None else "none set",
            "Value": money(x.value_paise) if x.value_paise is not None else "cost unknown",
            "Status": status_text(x),
        } for x in stocks]  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    names = {x.product.name: x.product.id for x in stocks}
    picked = st.selectbox("Open a product's movements", [None, *names], format_func=lambda n: "Choose a product…" if n is None else n,
                          key="inv_stock_open")  # fmt: skip
    if picked is not None and st.button("Open product stock", key="inv_stock_open_go", icon=":material/open_in_new:"):
        open_product(names[picked])
