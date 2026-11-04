"""Inventory overview: stock value (with the costing method), low stock, dead stock, products not counted yet, the
largest recent count variances, and, for stock items such as ingredients, what was used between counts."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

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

VALUE_HELP = lt("inventory.overview.expected_stock_weighted_average_cost_for", COSTING_METHOD=COSTING_METHOD)
DEAD_HELP = lt("inventory.overview.stock_value_of_slow_moving_products")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("inventory.overview.inventory_overview"), tr("inventory.overview.what_you_should_have_on_the"),
                eyebrow=inventory_eyebrow(ctx), badge_html=badge(tr("inventory.overview.available"), "primary", dot=True))  # fmt: skip
    if ctx is None:
        st.info(tr("inventory.overview.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_overview")
    with st.spinner(tr("inventory.overview.calculating_stock")):
        overview = services.inventory.overview(ctx)
    s = overview.summary
    if overview.state.is_empty and s.tracked_products == 0:
        empty_inventory(services, ctx, key="inventory_overview")
        return
    if not overview.sales_available:
        notice(tr("inventory.overview.sales_figures_are_not_available_so"),
               title=tr("inventory.overview.sales_not_available"), tone="warning")  # fmt: skip
    if s.has_unsold_stock_items or s.has_untracked_sold_items:
        notice(str(NO_RECIPES), title=tr("inventory.overview.ingredients_and_recipes"), tone="info")

    section_title(tr("inventory.overview.stock_position"), badge_html=badge(tr("inventory.overview.as_of", as_of=overview.as_of), "primary"))
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-inventory")
    counts = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-inventory-counts")
    with money_view((s.stock_value_paise, s.dead_stock_value_paise)):  # two money cards per row, so figures fit
        row.metric(tr("inventory.overview.stock_value_weighted_average_cost"), money(s.stock_value_paise), border=True, help=str(VALUE_HELP))
        row.metric(tr("inventory.overview.dead_stock_value"), money(s.dead_stock_value_paise), border=True, help=str(DEAD_HELP))
    counts.metric(tr("inventory.overview.low_stock_items"), f"{s.low_stock_products:,}", border=True,
                  help=tr("inventory.overview.expected_stock_at_or_below_the"))  # fmt: skip
    counts.metric(tr("inventory.overview.not_counted_yet"), f"{s.not_counted_products:,}", border=True,
                  help=tr("inventory.overview.tracked_products_that_have_never_been"))  # fmt: skip
    batches = services.inventory.expiry_overview(ctx)
    if batches:  # only when the business has products tracking expiry
        soon = sum(b.value_paise or 0 for p in batches for b in p.batches if b.is_expiring(overview.as_of, 30))
        counts.metric(tr("inventory.overview.expiring_in_30_days"), money(soon), border=True,
                      help=tr("inventory.overview.value_at_cost_of_batches_expiring"))  # fmt: skip
    notes = [tr("inventory.overview.costing_method", COSTING_METHOD=str(COSTING_METHOD)), services.inventory.stock_cost_rule(ctx)]
    if s.cost_unknown_products:
        notes.append(tr("inventory.overview.product_s_with_stock_but_no", cost_unknown_products=s.cost_unknown_products))  # fmt: skip
    if s.dead_stock_products:
        notes.append(tr("inventory.overview.slow_moving_product_s_no_sales", dead_stock_products=s.dead_stock_products, slow_moving_days=overview.slow_moving_days)
                     + (tr("inventory.overview.with_cost_unknown_not_in_the", dead_stock_cost_unknown=s.dead_stock_cost_unknown) if s.dead_stock_cost_unknown else "."))  # fmt: skip
    st.caption(" ".join(notes))
    st.caption(str(EXPECTED_HELP))

    products = {x.product.id: x.product for x in overview.stocks}
    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown(tr("inventory.overview.largest_recent_count_variances_last_days", RECENT_COUNT_DAYS=RECENT_COUNT_DAYS))
        st.caption(tr("inventory.overview.products_that_are_sold_and_tracked"))  # fmt: skip
        if s.largest_variances:
            with money_view(d.value_paise for d in s.largest_variances if d.value_paise is not None):
                rows = [{tr("inventory.overview.product"): products[d.product_id].name, tr("inventory.overview.counted_on"): d.count_date, tr("inventory.overview.counted"): qty(d.counted),
                         tr("inventory.overview.expected"): qty(d.expected), tr("inventory.overview.variance"): ("+" if d.difference > 0 else "") + qty(d.difference, products[d.product_id]),
                         tr("inventory.overview.at_cost"): money(d.value_paise) if d.value_paise is not None else tr("common.cost_unknown")}
                        for d in s.largest_variances]  # fmt: skip
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption(tr("inventory.overview.no_count_differences_in_this_period"))
    with right, st.container(border=True):
        low = [x for x in overview.stocks if x.low]
        st.markdown(tr("inventory.overview.low_stock_item_s", low=len(low)))
        if low:
            st.dataframe(pd.DataFrame([{tr("inventory.overview.product"): x.product.name, tr("inventory.overview.expected"): qty(x.expected, x.product),
                                        tr("inventory.overview.reorder_level"): qty(x.product.reorder_level, x.product)} for x in low]),
                         hide_index=True, width="stretch")  # fmt: skip
        else:
            st.caption(tr("inventory.overview.nothing_is_at_or_below_its"))

    if s.recent_usage:
        with st.container(border=True):
            st.markdown(tr("inventory.overview.used_between_counts_last_days", USAGE_WINDOW_DAYS=USAGE_WINDOW_DAYS))
            st.caption(tr("inventory.overview.for_stock_items_that_are_not"))  # fmt: skip
            with money_view(v for _, _, v in s.recent_usage if v is not None):
                st.dataframe(pd.DataFrame([{tr("inventory.overview.ingredient_or_item"): p.name, tr("inventory.overview.used"): qty(used, p),
                                            tr("inventory.overview.at_cost"): money(value) if value is not None else tr("common.cost_unknown")}
                                           for p, used, value in s.recent_usage]), hide_index=True, width="stretch")  # fmt: skip
    page_link("inventory-stock", tr("inventory.overview.open_the_stock_list"), ":material/inventory:")
