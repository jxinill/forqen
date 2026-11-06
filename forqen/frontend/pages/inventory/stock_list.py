"""Stock list: every tracked product with expected stock, the last count, days of stock left (an estimate) and status."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import money_view
from forqen.models.parties import name_key
from forqen.modules.inventory.calculations import SALES_WINDOW_DAYS, StockStatus
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header, plain_page
from ...state import show_flash
from .common import EXPECTED_HELP, demo_banner, empty_inventory, inventory_eyebrow, money, open_product, qty, status_text

FILTERS = {lt("inventory.stock_list.all"): None, lt("inventory.stock_list.low_stock"): StockStatus.LOW, lt("inventory.stock_list.slow_moving"): StockStatus.SLOW_MOVING,
           lt("inventory.stock_list.not_counted_yet"): StockStatus.NOT_COUNTED, lt("inventory.stock_list.cost_unknown"): StockStatus.COST_UNKNOWN}  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("inventory.stock_list.stock_list"), tr("inventory.stock_list.expected_stock_for_every_product_you"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.stock_list.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_stock")
    overview = services.inventory.overview(ctx)
    if not overview.stocks:
        empty_inventory(services, ctx, key="inventory_stock", title=tr("inventory.stock_list.no_products_track_stock_yet"))
        return
    left, right = st.columns([3, 2])
    search = left.text_input(tr("inventory.stock_list.search_products"), key="inv_stock_search", placeholder=tr("inventory.stock_list.e_g_led_panel_rice"))
    filters = {str(label): status for label, status in FILTERS.items()}
    show = right.selectbox(tr("inventory.stock_list.show"), list(filters), key="inv_stock_filter")
    stocks = [x for x in overview.stocks if not search or name_key(search) in name_key(x.product.name)]
    if filters[show] is not None:
        stocks = [x for x in stocks if filters[show] in x.statuses]
    st.caption(tr("inventory.stock_list.days_of_stock_left_is_an", EXPECTED_HELP=str(EXPECTED_HELP), SALES_WINDOW_DAYS=SALES_WINDOW_DAYS))  # fmt: skip
    if not stocks:
        empty_state(tr("inventory.stock_list.no_products_match"), tr("inventory.stock_list.change_the_search_or_the_filter"), glyph="⌕")
        return
    with money_view(x.value_paise for x in stocks if x.value_paise is not None):
        rows = [{
            tr("inventory.stock_list.product"): x.product.name,
            tr("inventory.stock_list.expected_stock"): qty(x.expected, x.product),
            tr("inventory.stock_list.last_counted"): qty(x.last_count_quantity, x.product),
            tr("inventory.stock_list.counted_on"): x.last_count_date,
            tr("inventory.stock_list.days_of_stock_left_estimate"): "—" if x.days_left is None else f"about {int(x.days_left)}",
            tr("inventory.stock_list.reorder_level"): qty(x.product.reorder_level, x.product) if x.product.reorder_level is not None else tr("common.none_set"),
            tr("inventory.stock_list.value"): money(x.value_paise) if x.value_paise is not None else tr("common.cost_unknown"),
            tr("inventory.stock_list.status"): status_text(x),
        } for x in stocks]  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    names = {x.product.name: x.product.id for x in stocks}
    picked = st.selectbox(tr("inventory.stock_list.open_a_product_s_movements"), [None, *names], format_func=lambda n: str(tr("inventory.stock_list.choose_a_product") if n is None else n),
                          key="inv_stock_open")  # fmt: skip
    if picked is not None and st.button(tr("inventory.stock_list.open_product_stock"), key="inv_stock_open_go", icon=":material/open_in_new:"):
        open_product(names[picked])
