"""Expiry: expired and expiring stock by batch, for products that track expiry. What is left of a batch is an estimate
(forqen/modules/inventory/expiry.py); the page says so, and shows any difference from expected stock."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.money import money_view
from forqen.models.wording import quantity_noun
from forqen.modules.inventory.expiry import DEFAULT_WINDOW_DAYS, ESTIMATE_LABEL, BatchStock, ProductBatches
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ...state import flash, page_link, show_flash
from ..sample_ui import sample_notice
from .common import can_edit, demo_banner, inventory_eyebrow, money, qty

KEY = "inv_expiry"


def batch_rows(p: ProductBatches, batches: tuple[BatchStock, ...]) -> list[dict]:
    today = p.today
    return [{"Product": p.product_name, "Batch": b.label, "Expiry": b.expiry_date, "Days left": b.days_left(today),
             f"Left ({ESTIMATE_LABEL})": quantity_noun(qty(b.remaining), p.unit) + (f" (counted {b.counted_on:%d %b})" if b.counted_on else ""),
             "Value at cost": money(b.value_paise) if b.value_paise is not None else "cost unknown"} for b in batches]  # fmt: skip


def _table(rows: list[dict]) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Expiry": st.column_config.DateColumn("Expiry", format="DD MMM YYYY")})  # fmt: skip


def _write_off(services: AppServices, ctx: BusinessContext, products: list[ProductBatches]) -> None:
    expired = [(p, b) for p in products for b in p.expired]
    if not expired or not can_edit(ctx):
        return
    with st.expander("Write off expired stock", icon=":material/delete_sweep:"):
        if services.inventory.data_state(ctx).has_demo:
            sample_notice("write off your own stock") if ctx.business.is_sample else st.caption("Remove the demo data first.")
            return
        st.caption("Check what is really left, then confirm the quantity. This records a stock adjustment with the reason “Expired”, "
                   "in the activity log; it comes from this batch first.")  # fmt: skip
        pick = st.selectbox("Batch", range(len(expired)), key=f"{KEY}_off_pick",
                            format_func=lambda n: f"{expired[n][0].product_name} · {expired[n][1].label} · expired {expired[n][1].expiry_date:%d %b %Y}")  # fmt: skip
        p, b = expired[pick]
        quantity = st.text_input(f"Quantity to write off ({p.unit})", value=qty(b.remaining), help=f"Estimated left: {qty(b.remaining)}.",
                                 key=f"{KEY}_off_qty_{p.product_id}_{pick}").strip()  # fmt: skip
        over, confirmed = _over_expected(services, ctx, p, quantity, pick)
        if st.button("Write off", type="primary", key=f"{KEY}_off_go_{p.product_id}_{pick}", disabled=over and not confirmed):
            try:
                services.inventory.write_off_expired(ctx, p.product_id, b.batch_ref, quantity, over_expected_confirmed=confirmed)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Wrote off {quantity_noun(quantity, p.unit)} of {p.product_name}, batch {b.label}.")
                st.rerun()


def _over_expected(services: AppServices, ctx: BusinessContext, p: ProductBatches, quantity: str, pick: int) -> tuple[bool, bool]:
    """(the quantity is more than the product's total expected stock, the owner ticked that it is right). A warning with both
    quantities and the tick appear as soon as it is more."""
    try:
        excess = services.inventory.write_off_excess(ctx, p.product_id, quantity)
    except ForqenError:
        return False, False  # not a quantity: the service says why when the button is pressed
    if excess is None:
        return False, False
    st.warning(f"You entered {quantity_noun(qty(excess[0]), p.unit)}, but {p.product_name}'s total expected stock is "
               f"{quantity_noun(qty(excess[1]), p.unit)}.", icon=":material/warning:")  # fmt: skip
    return True, st.checkbox("I have checked: write off this quantity anyway", key=f"{KEY}_off_over_{p.product_id}_{pick}")


def by_batch(p: ProductBatches) -> None:
    """One product's batches, with the difference from expected stock when there is one."""
    if p.batches:
        _table(batch_rows(p, p.batches))
    else:
        st.caption("No stock left in any batch.")
    if p.difference != 0:
        st.warning(f"The batches add up to {quantity_noun(qty(p.estimated), p.unit)}, but expected stock is "
                   f"{quantity_noun(qty(p.expected or Decimal(0)), p.unit)}: a difference of {quantity_noun(qty(p.difference), p.unit)}. Count the product or its batches to settle it.", icon=":material/rule:")  # fmt: skip
    window = f"{p.window_days} days" + (" (the default)" if p.window_is_default else f" (the default is {DEFAULT_WINDOW_DAYS})")
    st.caption(f"Expiring soon means within {window}. Change it in the stock settings on the Product stock page.")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Expiry", "Expired and expiring stock by batch, for the products that track expiry.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    products = services.inventory.expiry_overview(ctx)
    if not products:
        empty_state("No products track expiry", "Turn on “Track expiry” for a product in its stock settings. Purchases of it can then "
                    "carry a batch and an expiry date.", glyph="◷")  # fmt: skip
        page_link("inventory-product", "Open Product stock", ":material/timeline:")
        return
    notice(f"What is left of each batch is {ESTIMATE_LABEL}: every sale, use and write-off is taken from the earliest expiring batch "
           "(stock with no expiry date goes first). A count of one batch replaces the estimate for that batch. Value is at the batch's "
           "own purchase cost.", title="Estimate", tone="neutral")  # fmt: skip
    expired = [p for p in products if p.expired]
    expiring = [p for p in products if p.expiring]
    with money_view([*(p.expired_value for p in expired), *(p.expiring_value for p in expiring)]):
        row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-expiry")
        row.metric("Expired, value at cost", money(sum(p.expired_value for p in expired)), border=True)
        row.metric("Expiring soon, value at cost", money(sum(p.expiring_value for p in expiring)), border=True)
        row.metric("Products tracking expiry", len(products), border=True)

        section_title(f"Expired ({sum(len(p.expired) for p in expired)})")
        if expired:
            _table([r for p in expired for r in batch_rows(p, p.expired)])
        else:
            st.caption("Nothing has expired.")
        _write_off(services, ctx, expired)

        section_title(f"Expiring soon ({sum(len(p.expiring) for p in expiring)})")
        if expiring:
            _table([r for p in expiring for r in batch_rows(p, p.expiring)])
        else:
            st.caption("Nothing is expiring within its window.")

        section_title("By batch")
        for p in products:
            with st.expander(f"{p.product_name} · {quantity_noun(qty(p.estimated), p.unit)} in {len(p.batches)} batch{'es' if len(p.batches) != 1 else ''}"):
                by_batch(p)
    st.caption(md("Products without expiry dates are never shown as expiring."))


__all__ = ["by_batch", "render"]
