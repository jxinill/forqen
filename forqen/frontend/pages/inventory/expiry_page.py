"""Expiry: expired and expiring stock by batch, for products that track expiry. What is left of a batch is an estimate
(forqen/modules/inventory/expiry.py); the page says so, and shows any difference from expected stock."""

from __future__ import annotations

from forqen.i18n import tr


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
    return [{tr("inventory.expiry_page.product"): p.product_name, tr("inventory.expiry_page.batch"): b.label, tr("inventory.expiry_page.expiry"): b.expiry_date, tr("inventory.expiry_page.days_left"): b.days_left(today),
             tr("inventory.expiry_page.left", ESTIMATE_LABEL=ESTIMATE_LABEL): quantity_noun(qty(b.remaining), p.unit) + (tr("inventory.expiry_page.counted", counted_on=b.counted_on) if b.counted_on else ""),
             tr("inventory.expiry_page.value_at_cost"): money(b.value_paise) if b.value_paise is not None else tr("common.cost_unknown")} for b in batches]  # fmt: skip


def _table(rows: list[dict]) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={tr("inventory.expiry_page.expiry"): st.column_config.DateColumn(tr("inventory.expiry_page.expiry"), format="DD MMM YYYY")})  # fmt: skip


def _write_off(services: AppServices, ctx: BusinessContext, products: list[ProductBatches]) -> None:
    expired = [(p, b) for p in products for b in p.expired]
    if not expired or not can_edit(ctx):
        return
    with st.expander(tr("inventory.expiry_page.write_off_expired_stock"), icon=":material/delete_sweep:"):
        if services.inventory.data_state(ctx).has_demo:
            sample_notice(tr("inventory.expiry_page.write_off_your_own")) if ctx.business.is_sample else st.caption(tr("inventory.expiry_page.remove_the_demo_data_first"))
            return
        st.caption(tr("inventory.expiry_page.check_what_is_really_left_then"))  # fmt: skip
        pick = st.selectbox(tr("inventory.expiry_page.batch"), range(len(expired)), key=f"{KEY}_off_pick",
                            format_func=lambda n: str(tr("inventory.expiry_page.expired", product_name=expired[n][0].product_name, label=expired[n][1].label, expiry_date=expired[n][1].expiry_date)))  # fmt: skip
        p, b = expired[pick]
        quantity = st.text_input(tr("inventory.expiry_page.quantity_to_write_off", unit=p.unit), value=qty(b.remaining), help=tr("inventory.expiry_page.estimated_left", remaining=qty(b.remaining)),
                                 key=f"{KEY}_off_qty_{p.product_id}_{pick}").strip()  # fmt: skip
        over, confirmed = _over_expected(services, ctx, p, quantity, pick)
        if st.button(tr("inventory.expiry_page.write_off"), type="primary", key=f"{KEY}_off_go_{p.product_id}_{pick}", disabled=over and not confirmed):
            try:
                services.inventory.write_off_expired(ctx, p.product_id, b.batch_ref, quantity, over_expected_confirmed=confirmed)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("inventory.expiry_page.wrote_off_of_batch", quantity=quantity_noun(quantity, p.unit), product_name=p.product_name, label=b.label))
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
    st.warning(tr("inventory.expiry_page.you_entered_but_s_total_expected", excess=quantity_noun(qty(excess[0]), p.unit), product_name=p.product_name, excess2=quantity_noun(qty(excess[1]), p.unit)), icon=":material/warning:")  # fmt: skip
    return True, st.checkbox(tr("inventory.expiry_page.i_have_checked_write_off_this"), key=f"{KEY}_off_over_{p.product_id}_{pick}")


def by_batch(p: ProductBatches) -> None:
    """One product's batches, with the difference from expected stock when there is one."""
    if p.batches:
        _table(batch_rows(p, p.batches))
    else:
        st.caption(tr("inventory.expiry_page.no_stock_left_in_any_batch"))
    if p.difference != 0:
        st.warning(tr("inventory.expiry_page.the_batches_add_up_to_but", estimated=quantity_noun(qty(p.estimated), p.unit), value=quantity_noun(qty(p.expected or Decimal(0)), p.unit), difference=quantity_noun(qty(p.difference), p.unit)), icon=":material/rule:")  # fmt: skip
    window = f"{p.window_days} days" + (tr("inventory.expiry_page.the_default") if p.window_is_default else tr("inventory.expiry_page.the_default_is", DEFAULT_WINDOW_DAYS=DEFAULT_WINDOW_DAYS))
    st.caption(tr("inventory.expiry_page.expiring_soon_means_within_change_it", window=window))


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("inventory.expiry_page.expiry"), tr("inventory.expiry_page.expired_and_expiring_stock_by_batch"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.expiry_page.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    products = services.inventory.expiry_overview(ctx)
    if not products:
        empty_state(tr("inventory.expiry_page.no_products_track_expiry"), tr("inventory.expiry_page.turn_on_track_expiry_for_a"), glyph="◷")  # fmt: skip
        page_link("inventory-product", tr("inventory.expiry_page.open_product_stock"), ":material/timeline:")
        return
    notice(tr("inventory.expiry_page.what_is_left_of_each_batch", ESTIMATE_LABEL=ESTIMATE_LABEL), title=tr("inventory.expiry_page.estimate"), tone="neutral")  # fmt: skip
    expired = [p for p in products if p.expired]
    expiring = [p for p in products if p.expiring]
    with money_view([*(p.expired_value for p in expired), *(p.expiring_value for p in expiring)]):
        row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-expiry")
        row.metric(tr("inventory.expiry_page.expired_value_at_cost"), money(sum(p.expired_value for p in expired)), border=True)
        row.metric(tr("inventory.expiry_page.expiring_soon_value_at_cost"), money(sum(p.expiring_value for p in expiring)), border=True)
        row.metric(tr("inventory.expiry_page.products_tracking_expiry"), len(products), border=True)

        section_title(tr("inventory.expiry_page.expired_2", value=sum(len(p.expired) for p in expired)))
        if expired:
            _table([r for p in expired for r in batch_rows(p, p.expired)])
        else:
            st.caption(tr("inventory.expiry_page.nothing_has_expired"))
        _write_off(services, ctx, expired)

        section_title(tr("inventory.expiry_page.expiring_soon", value=sum(len(p.expiring) for p in expiring)))
        if expiring:
            _table([r for p in expiring for r in batch_rows(p, p.expiring)])
        else:
            st.caption(tr("inventory.expiry_page.nothing_is_expiring_within_its_window"))

        section_title(tr("inventory.expiry_page.by_batch"))
        for p in products:
            with st.expander(tr("inventory.expiry_page.in_batch", product_name=p.product_name, estimated=quantity_noun(qty(p.estimated), p.unit), batches=len(p.batches), value='es' if len(p.batches) != 1 else '')):
                by_batch(p)
    st.caption(md(tr("inventory.expiry_page.products_without_expiry_dates_are_never")))


__all__ = ["by_batch", "render"]
