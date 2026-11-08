"""Product stock: every movement (counts, purchases, sales, adjustments) with the running expected balance, the counts
with their variance (or, for stock items that are not sold, what was used between counts), and the stock settings."""

from __future__ import annotations

from forqen.i18n import tr


import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.parties import ProductKind, parse_reorder_level
from forqen.modules.inventory.calculations import MovementKind, counts_as_usage
from forqen.modules.inventory.expiry import DEFAULT_WINDOW_DAYS, ESTIMATE_LABEL
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, key_value_list, page_header, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from ..product_photo import photo_section
from .expiry_page import by_batch
from .supplier_prices import show_history
from .common import (
    COSTING_METHOD,
    EXPECTED_HELP,
    NO_RECIPES,
    PRODUCT_KEY,
    can_edit,
    demo_banner,
    difference_label,
    difference_text,
    inventory_eyebrow,
    kind_label,
    money,
    price_alert_form,
    qty,
    status_text,
)


def _settings(services: AppServices, ctx: BusinessContext, product) -> None:
    with st.expander(tr("inventory.product.stock_settings"), icon=":material/tune:"):
        if not can_edit(ctx):
            st.caption(tr("inventory.product.reorder_level", product=kind_label(product), value=qty(product.reorder_level, product) if product.reorder_level is not None else tr("common.none_set")))  # fmt: skip
            return
        with st.form(f"inv_settings_{product.id}", border=False):
            kinds = list(ProductKind)
            kind = st.selectbox(tr("inventory.product.what_is_it"), kinds, index=kinds.index(product.kind), format_func=lambda k: str(k.label),
                                help=tr("inventory.product.stock_item_bought_and_used_not"))  # fmt: skip
            tracks = st.checkbox(tr("inventory.product.track_stock"), value=product.tracks_stock,
                                 help=tr("inventory.product.sales_reduce_expected_stock_only_for"))  # fmt: skip
            level = st.text_input(tr("inventory.product.reorder_level_2", label=product.unit.label), value="" if product.reorder_level is None else
                                  qty(product.reorder_level), help=tr("inventory.product.leave_blank_for_no_reorder_level"))  # fmt: skip
            saved = st.form_submit_button(tr("inventory.product.save_settings"), type="primary")
        if saved:
            try:
                services.inventory.update_stock_settings(ctx, product.id, kind, tracks, parse_reorder_level(level))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("inventory.product.saved_the_stock_settings_for", name=md(product.name)))
                st.rerun()
        price_alert_form(services, ctx, product, "inv_price_alert")
        with st.form(f"inv_expiry_{product.id}", border=False):
            track = st.checkbox(tr("inventory.product.track_expiry"), value=product.tracks_expiry,
                                help=tr("inventory.product.purchases_of_it_can_then_carry"))  # fmt: skip
            window = st.number_input(tr("inventory.product.expiring_soon_within_days_the_default", DEFAULT_WINDOW_DAYS=DEFAULT_WINDOW_DAYS), min_value=1, max_value=365,
                                     value=product.expiry_window_days or DEFAULT_WINDOW_DAYS, step=1)  # fmt: skip
            saved_expiry = st.form_submit_button(tr("inventory.product.save_expiry_settings"))
        if saved_expiry:
            try:
                services.inventory.update_expiry_settings(ctx, product.id, track, None if window == DEFAULT_WINDOW_DAYS else int(window))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("inventory.product.saved_the_expiry_settings_for", name=md(product.name)))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("inventory.product.product_stock"), tr("inventory.product.every_movement_of_one_product_with"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.product.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_product")
    products = services.inventory.products(ctx)
    if not products:
        empty_state(tr("inventory.product.no_products_yet"), tr("inventory.product.products_are_added_when_you_import"), glyph="▦")
        return
    by_id = {p.id: p for p in products}
    ids = sorted(by_id, key=lambda i: (not by_id[i].tracks_stock, by_id[i].name.lower()))
    current = st.session_state.get(PRODUCT_KEY)
    product_id = st.selectbox(tr("inventory.product.product"), ids, index=ids.index(current) if current in ids else 0, key="inv_product_pick",
                              format_func=lambda i: str(by_id[i].name + ("" if by_id[i].tracks_stock else tr("inventory.product.stock_not_tracked"))))  # fmt: skip
    st.session_state[PRODUCT_KEY] = product_id
    detail = services.inventory.product_detail(ctx, product_id)
    s, product = detail.stock, detail.stock.product

    key_value_list([
        (tr("inventory.product.kind"), kind_label(product)),
        (tr("inventory.product.expected_stock"), qty(s.expected, product) if s.expected is not None else tr("inventory.product.no_stock_records_yet")),
        (tr("inventory.product.last_counted"), tr("inventory.product.counted_on", quantity=qty(s.last_count_quantity, product), day=f"{s.last_count_date:%d %b %Y}") if s.counted else tr("inventory.product.not_counted_yet")),
        (tr("inventory.product.average_cost"), tr("inventory.product.cost_per_unit", cost=money(int(s.average_cost_paise.to_integral_value())), unit=product.unit.label)
         if s.average_cost_paise is not None else tr("inventory.product.cost_unknown_no_purchases")),
        (tr("inventory.product.stock_value"), money(s.value_paise) if s.value_paise is not None else tr("common.cost_unknown")),
        (tr("inventory.product.days_of_stock_left"), "—" if s.days_left is None else tr("inventory.product.about_estimate_from_the_last_30", days_left=int(s.days_left))),
        (tr("inventory.product.reorder_level_3"), qty(product.reorder_level, product) if product.reorder_level is not None else tr("common.none_set")),
        (tr("inventory.product.status"), status_text(s)),
    ])  # fmt: skip
    st.caption(f"{EXPECTED_HELP} {COSTING_METHOD}")
    photo_section(services, ctx, product)
    if counts_as_usage(product):
        st.caption(str(NO_RECIPES))
    _settings(services, ctx, product)
    if not product.tracks_stock:
        st.info(tr("inventory.product.this_product_does_not_track_stock"), icon=":material/info:")  # fmt: skip

    section_title(tr("inventory.product.cost_history"))
    show_history(services, ctx, product, chart=False)
    if product.tracks_expiry:
        section_title(tr("inventory.product.batches"))
        st.caption(tr("inventory.product.what_is_left_of_each_batch", ESTIMATE_LABEL=ESTIMATE_LABEL))
        batches = services.inventory.product_batches(ctx, product.id)
        if batches is not None:
            by_batch(batches)

    section_title(tr("inventory.product.movements"))
    if not detail.timeline:
        empty_state(tr("inventory.product.no_movements_yet"), tr("inventory.product.purchases_counts_sales_and_adjustments_of"), glyph="◇")
    else:
        rows = []
        for r in reversed(detail.timeline):  # newest first
            m = r.movement
            if m.kind is MovementKind.COUNT:
                change = f"counted {qty(m.quantity, product)}"
                if r.difference is not None:
                    change += f" · {difference_label(product).lower()}: {difference_text(product, r.difference)}"
            else:
                change = ("+" if r.change > 0 else "") + qty(r.change, product)
            rows.append({tr("inventory.product.date"): m.when, tr("inventory.product.movement"): m.kind.label, tr("inventory.product.change"): change,
                         tr("inventory.product.expected_balance"): tr("inventory.product.before_stock_records") if r.before_records else qty(r.balance, product),
                         tr("inventory.product.details"): m.detail})  # fmt: skip
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    if detail.counts:
        section_title(tr("inventory.product.counts"))
        label = difference_label(product)
        st.caption((tr("inventory.product.used_between_counts_expected_counted_at")
                    if counts_as_usage(product) else tr("inventory.product.variance_counted_expected_at_the_time"))
                   + tr("inventory.product.every_count_is_kept_a_recount"))  # fmt: skip
        st.dataframe(pd.DataFrame([{tr("inventory.product.counted_on"): c.count_date, tr("inventory.product.counted"): qty(c.counted_quantity, product),
                                    tr("inventory.product.expected_then"): qty(c.expected_quantity, product), label: difference_text(product, c.variance),
                                    tr("inventory.product.counted_by"): c.counted_by_name or "—", tr("inventory.product.source"): c.source.value}
                                   for c in detail.counts]), hide_index=True, width="stretch")  # fmt: skip
    if detail.adjustments:
        section_title(tr("inventory.product.adjustments"))
        st.dataframe(pd.DataFrame([{tr("inventory.product.date"): a.adjustment_date, tr("inventory.product.change"): ("+" if a.quantity_change > 0 else "") + qty(a.quantity_change, product),
                                    tr("inventory.product.reason"): a.reason.label, tr("inventory.product.note"): a.note or "—", tr("inventory.product.by"): a.created_by_name or "—"}
                                   for a in detail.adjustments]), hide_index=True, width="stretch")  # fmt: skip
