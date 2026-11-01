"""Product stock: every movement (counts, purchases, sales, adjustments) with the running expected balance, the counts
with their variance (or, for stock items that are not sold, what was used between counts), and the stock settings."""

from __future__ import annotations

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
    with st.expander("Stock settings", icon=":material/tune:"):
        if not can_edit(ctx):
            st.caption(f"{kind_label(product)} · reorder level: "
                       f"{qty(product.reorder_level, product) if product.reorder_level is not None else 'none set'}")  # fmt: skip
            return
        with st.form(f"inv_settings_{product.id}", border=False):
            kinds = list(ProductKind)
            kind = st.selectbox("What is it?", kinds, index=kinds.index(product.kind), format_func=lambda k: k.label,
                                help="Stock item: bought and used, not sold (e.g. ingredients). Sold item: sold, stock not "
                                     "followed (e.g. a menu dish). Stock and sold item: bought and sold as it is.")  # fmt: skip
            tracks = st.checkbox("Track stock", value=product.tracks_stock,
                                 help="Sales reduce expected stock only for stock and sold items that track stock.")  # fmt: skip
            level = st.text_input(f"Reorder level ({product.unit.label})", value="" if product.reorder_level is None else
                                  qty(product.reorder_level), help="Leave blank for no reorder level: the product is then never marked low.")  # fmt: skip
            saved = st.form_submit_button("Save settings", type="primary")
        if saved:
            try:
                services.inventory.update_stock_settings(ctx, product.id, kind, tracks, parse_reorder_level(level))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Saved the stock settings for {md(product.name)}.")
                st.rerun()
        price_alert_form(services, ctx, product, "inv_price_alert")
        with st.form(f"inv_expiry_{product.id}", border=False):
            track = st.checkbox("Track expiry", value=product.tracks_expiry,
                                help="Purchases of it can then carry a batch and an expiry date, and it appears on the Expiry page.")  # fmt: skip
            window = st.number_input(f"Expiring soon within (days). The default is {DEFAULT_WINDOW_DAYS}", min_value=1, max_value=365,
                                     value=product.expiry_window_days or DEFAULT_WINDOW_DAYS, step=1)  # fmt: skip
            saved_expiry = st.form_submit_button("Save expiry settings")
        if saved_expiry:
            try:
                services.inventory.update_expiry_settings(ctx, product.id, track, None if window == DEFAULT_WINDOW_DAYS else int(window))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Saved the expiry settings for {md(product.name)}.")
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Product stock", "Every movement of one product, with the running expected balance.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_product")
    products = services.inventory.products(ctx)
    if not products:
        empty_state("No products yet", "Products are added when you import purchases, counts or sales.", glyph="▦")
        return
    by_id = {p.id: p for p in products}
    ids = sorted(by_id, key=lambda i: (not by_id[i].tracks_stock, by_id[i].name.lower()))
    current = st.session_state.get(PRODUCT_KEY)
    product_id = st.selectbox("Product", ids, index=ids.index(current) if current in ids else 0, key="inv_product_pick",
                              format_func=lambda i: by_id[i].name + ("" if by_id[i].tracks_stock else " (stock not tracked)"))  # fmt: skip
    st.session_state[PRODUCT_KEY] = product_id
    detail = services.inventory.product_detail(ctx, product_id)
    s, product = detail.stock, detail.stock.product

    key_value_list([
        ("Kind", kind_label(product)),
        ("Expected stock", qty(s.expected, product) if s.expected is not None else "no stock records yet"),
        ("Last counted", f"{qty(s.last_count_quantity, product)} on {s.last_count_date:%d %b %Y}" if s.counted else "not counted yet"),
        ("Average cost", (money(int(s.average_cost_paise.to_integral_value())) + f" per {product.unit.label}")
         if s.average_cost_paise is not None else "cost unknown (no purchases)"),
        ("Stock value", money(s.value_paise) if s.value_paise is not None else "cost unknown"),
        ("Days of stock left", "—" if s.days_left is None else f"about {int(s.days_left)} (estimate from the last 30 days of sales)"),
        ("Reorder level", qty(product.reorder_level, product) if product.reorder_level is not None else "none set"),
        ("Status", status_text(s)),
    ])  # fmt: skip
    st.caption(f"{EXPECTED_HELP} {COSTING_METHOD}")
    if counts_as_usage(product):
        st.caption(NO_RECIPES)
    _settings(services, ctx, product)
    if not product.tracks_stock:
        st.info("This product does not track stock, so it has no expected stock. Turn on stock tracking in the settings "
                "above to follow it.", icon=":material/info:")  # fmt: skip

    section_title("Cost history")
    show_history(services, ctx, product, chart=False)
    if product.tracks_expiry:
        section_title("Batches")
        st.caption(f"What is left of each batch is {ESTIMATE_LABEL}.")
        batches = services.inventory.product_batches(ctx, product.id)
        if batches is not None:
            by_batch(batches)

    section_title("Movements")
    if not detail.timeline:
        empty_state("No movements yet", "Purchases, counts, sales and adjustments of this product will appear here.", glyph="◇")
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
            rows.append({"Date": m.when, "Movement": m.kind.label, "Change": change,
                         "Expected balance": "before stock records began" if r.before_records else qty(r.balance, product),
                         "Details": m.detail})  # fmt: skip
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    if detail.counts:
        section_title("Counts")
        label = difference_label(product)
        st.caption(("Used between counts = expected − counted at the time of each count."
                    if counts_as_usage(product) else "Variance = counted − expected at the time of each count.")
                   + " Every count is kept; a recount adds a new one.")  # fmt: skip
        st.dataframe(pd.DataFrame([{"Counted on": c.count_date, "Counted": qty(c.counted_quantity, product),
                                    "Expected then": qty(c.expected_quantity, product), label: difference_text(product, c.variance),
                                    "Counted by": c.counted_by_name or "—", "Source": c.source.value}
                                   for c in detail.counts]), hide_index=True, width="stretch")  # fmt: skip
    if detail.adjustments:
        section_title("Adjustments")
        st.dataframe(pd.DataFrame([{"Date": a.adjustment_date, "Change": ("+" if a.quantity_change > 0 else "") + qty(a.quantity_change, product),
                                    "Reason": a.reason.label, "Note": a.note or "—", "By": a.created_by_name or "—"}
                                   for a in detail.adjustments]), hide_index=True, width="stretch")  # fmt: skip
