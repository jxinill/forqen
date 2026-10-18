"""Stock adjustments: damaged, expired, lost or stolen, returned to supplier, corrections. A reason is always
required, and every adjustment is recorded in the activity log."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.inventory.models import AdjustmentDraft, AdjustmentReason
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, demo_banner, inventory_eyebrow, qty


def _form(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Record an adjustment")
    tracked = [p for p in services.inventory.products(ctx) if p.tracks_stock]
    if not tracked:
        st.caption("No products track stock yet, so there is nothing to adjust.")
        return
    by_id = {p.id: p for p in tracked}
    with st.form("inv_adjust", border=True, clear_on_submit=True):
        product_id = st.selectbox("Product", list(by_id), format_func=lambda i: f"{by_id[i].name} ({by_id[i].unit.label})")
        left, right = st.columns(2)
        change = left.text_input("Quantity change", placeholder="e.g. -3 or -0.5",
                                 help="Negative takes stock away, positive adds it (only for a correction or “Other”).")  # fmt: skip
        when = right.date_input("Date", value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
        reason = st.selectbox("Reason (required)", [None, *AdjustmentReason], format_func=lambda r: "Choose a reason…" if r is None else r.label)
        note = st.text_input("Note", placeholder="Required when the reason is “Other”", max_chars=200)
        submitted = st.form_submit_button("Save adjustment", type="primary")
    if submitted:
        try:
            services.inventory.adjust(ctx, AdjustmentDraft(product_id, when, change.strip(), reason, note))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(f"Adjustment saved for {md(by_id[product_id].name)}. It is recorded in the activity log.")
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Adjustments", "Stock that was damaged, expired, lost, returned or corrected, always with a reason.",
                eyebrow=inventory_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inv_adjust")
    if not can_edit(ctx):
        st.info(f"You have view-only access to inventory as **{ctx.role.label}**. Owners and Accountants can record adjustments.",
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice("record your own adjustments")
    elif services.inventory.data_state(ctx).has_demo:
        notice("This business has DEMO DATA. Remove it before recording your own adjustments.", title="DEMO DATA loaded", tone="warning")
    else:
        _form(services, ctx)
    section_title("Adjustment history")
    adjustments = services.inventory.adjustments(ctx)
    if not adjustments:
        empty_state("No adjustments yet", "Damaged, expired, lost or returned stock will appear here with its reason.", glyph="◇")
        return
    products = {p.id: p for p in services.inventory.products(ctx)}
    st.dataframe(pd.DataFrame([{"Date": a.adjustment_date, "Product": products[a.product_id].name,
                                "Change": ("+" if a.quantity_change > 0 else "") + qty(a.quantity_change, products[a.product_id]),
                                "Reason": a.reason.label, "Note": a.note or "—", "By": a.created_by_name or "—"}
                               for a in adjustments[:500]]), hide_index=True, width="stretch")  # fmt: skip
