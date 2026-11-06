"""Stock adjustments: damaged, expired, lost or stolen, returned to supplier, corrections. A reason is always
required, and every adjustment is recorded in the activity log."""

from __future__ import annotations

from forqen.i18n import tr



import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.inventory.models import AdjustmentDraft, AdjustmentReason
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, demo_banner, inventory_eyebrow, qty


def _form(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.adjustments.record_an_adjustment"))
    tracked = [p for p in services.inventory.products(ctx) if p.tracks_stock]
    if not tracked:
        st.caption(tr("inventory.adjustments.no_products_track_stock_yet_so"))
        return
    by_id = {p.id: p for p in tracked}
    with st.form("inv_adjust", border=True, clear_on_submit=True):
        product_id = st.selectbox(tr("inventory.adjustments.product"), list(by_id), format_func=lambda i: str(f"{by_id[i].name} ({by_id[i].unit.label})"))
        left, right = st.columns(2)
        change = left.text_input(tr("inventory.adjustments.quantity_change"), placeholder=tr("inventory.adjustments.e_g_3_or_0_5"),
                                 help=tr("inventory.adjustments.negative_takes_stock_away_positive_adds"))  # fmt: skip
        when = right.date_input(tr("inventory.adjustments.date"), value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
        reason = st.selectbox(tr("inventory.adjustments.reason_required"), [None, *AdjustmentReason], format_func=lambda r: str(tr("inventory.adjustments.choose_a_reason") if r is None else r.label))
        note = st.text_input(tr("inventory.adjustments.note"), placeholder=tr("inventory.adjustments.required_when_the_reason_is_other"), max_chars=200)
        submitted = st.form_submit_button(tr("inventory.adjustments.save_adjustment"), type="primary")
    if submitted:
        try:
            services.inventory.adjust(ctx, AdjustmentDraft(product_id, when, change.strip(), reason, note))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("inventory.adjustments.adjustment_saved_for_it_is_recorded", name=md(by_id[product_id].name)))
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("inventory.adjustments.adjustments"), tr("inventory.adjustments.stock_that_was_damaged_expired_lost"),
                eyebrow=inventory_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        st.info(tr("inventory.adjustments.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inv_adjust")
    if not can_edit(ctx):
        st.info(tr("inventory.adjustments.you_have_view_only_access_to", label=ctx.role.label),
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice(tr("inventory.adjustments.record_your_own"))
    elif services.inventory.data_state(ctx).has_demo:
        notice(tr("inventory.adjustments.this_business_has_demo_data_remove"), title=tr("inventory.adjustments.demo_data_loaded"), tone="warning")
    else:
        _form(services, ctx)
    section_title(tr("inventory.adjustments.adjustment_history"))
    adjustments = services.inventory.adjustments(ctx)
    if not adjustments:
        empty_state(tr("inventory.adjustments.no_adjustments_yet"), tr("inventory.adjustments.damaged_expired_lost_or_returned_stock"), glyph="◇")
        return
    products = {p.id: p for p in services.inventory.products(ctx)}
    st.dataframe(pd.DataFrame([{tr("inventory.adjustments.date"): a.adjustment_date, tr("inventory.adjustments.product"): products[a.product_id].name,
                                tr("inventory.adjustments.change"): ("+" if a.quantity_change > 0 else "") + qty(a.quantity_change, products[a.product_id]),
                                tr("inventory.adjustments.reason"): a.reason.label, tr("inventory.adjustments.note"): a.note or "—", tr("inventory.adjustments.by"): a.created_by_name or "—"}
                               for a in adjustments[:500]]), hide_index=True, width="stretch")  # fmt: skip
