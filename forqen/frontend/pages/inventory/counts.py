"""Stock counts: count a few items quickly in the app, or import a count sheet. Every count is kept; a recount adds a
new record and the latest one counts."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.inventory.importer import ImportKind, InventoryParseOptions, RecordStatus, validate_count_rows
from forqen.modules.inventory.service import CountEntry
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, demo_banner, difference_label, difference_text, inventory_eyebrow, qty
from .upload import upload_and_map

KEY = "inv_counts"


def _entry(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Count a few items")
    tracked = [p for p in services.inventory.products(ctx) if p.tracks_stock]
    if not tracked:
        st.caption("No products track stock yet. Import purchases or a count sheet first, or turn on stock tracking for a "
                   "product on its Product stock page.")  # fmt: skip
        return
    by_id = {p.id: p for p in tracked}
    chosen = st.multiselect("Products counted", list(by_id), format_func=lambda i: f"{by_id[i].name} ({by_id[i].unit.label})",
                            key=f"{KEY}_pick", placeholder="Choose the products you counted")  # fmt: skip
    if not chosen:
        return
    with st.form(f"{KEY}_form", border=True, clear_on_submit=True):
        when = st.date_input("Count date", value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
        values = {i: st.text_input(f"{md(by_id[i].name)} · counted ({by_id[i].unit.label})", key=f"{KEY}_qty_{i}", placeholder="e.g. 42 or 12.5")
                  for i in chosen}  # fmt: skip
        st.caption("A count describes stock at the end of its day. It is compared with expected stock, and the difference "
                   "is recorded with the count.")  # fmt: skip
        submitted = st.form_submit_button("Save counts", type="primary")
    if submitted:
        entries = [CountEntry(i, v.strip()) for i, v in values.items() if v.strip()]
        try:
            services.inventory.record_counts(ctx, entries, when)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(f"Saved {len(entries)} count(s) for {when:%d %b %Y}.")
        st.rerun()


def _batch_entry(services: AppServices, ctx: BusinessContext) -> None:
    """Optional, for products that track expiry: a count of one batch replaces the estimate for that batch."""
    products = services.inventory.expiry_overview(ctx)
    if not products:
        return
    with st.expander("Count by batch (products that track expiry)", icon=":material/inventory:"):
        by_id = {p.product_id: p for p in products}
        pick = st.selectbox("Product", list(by_id), format_func=lambda i: by_id[i].product_name, key=f"{KEY}_batch_product")
        batches = [b for b in by_id[pick].batches if b.batch_ref]
        with st.form(f"{KEY}_batch_form_{pick}", border=False, clear_on_submit=True):
            when = st.date_input("Count date", value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
            values = {b.batch_ref: st.text_input(f"{md(b.batch_ref)}, estimated {qty(b.remaining)} {by_id[pick].unit}", key=f"{KEY}_b_{pick}_{b.batch_ref}")
                      for b in batches}  # fmt: skip
            other_ref = st.text_input("Another batch reference (optional)", key=f"{KEY}_b_ref_{pick}")
            other_qty = st.text_input("Its counted quantity", key=f"{KEY}_b_qty_{pick}")
            st.caption("Each count replaces the estimate for that batch from that date. Expected stock is not changed; any difference is shown on the Expiry page.")
            submitted = st.form_submit_button("Save batch counts", type="primary")
        if submitted:
            counts = [(ref, v.strip()) for ref, v in values.items() if v.strip()]
            if other_ref.strip() and other_qty.strip():
                counts.append((other_ref, other_qty.strip()))
            try:
                services.inventory.record_batch_count(ctx, pick, counts, when)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Saved {len(counts)} batch count(s).")
                st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Import a count sheet")
    st.markdown("One row per product: **product**, **counted quantity**, and optionally the **count date** (today if blank) "
                "and **unit**.")  # fmt: skip
    staged = upload_and_map(ImportKind.COUNTS, key=KEY)
    if staged is None:
        return
    uploaded, table, rows, date_format = staged
    report = validate_count_rows(rows, InventoryParseOptions(date_format, services.inventory.today()),
                                 existing_fingerprints=services.inventory.count_fingerprints(ctx),
                                 known_products=services.inventory.known_products(ctx))  # fmt: skip
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric("Counts ready", f"{report.count(RecordStatus.READY):,}", border=True)
    m.metric("Duplicates skipped", f"{report.count(RecordStatus.DUPLICATE):,}", border=True)
    m.metric("Errors skipped", f"{report.count(RecordStatus.ERROR):,}", border=True)
    problems = [c for c in report.counts if c.status is not RecordStatus.READY]
    if problems:
        with st.expander(f"Skipped rows ({len(problems)})", icon=":material/report:"):
            st.dataframe(pd.DataFrame([{"File row": c.row, "Status": c.status.label, "Why": " ".join(c.messages)} for c in problems]),
                         hide_index=True, width="stretch")  # fmt: skip
    confirm_new = True
    if report.new_products:
        st.markdown(f"**New products ({len(report.new_products)})** · created as stock items that track stock")
        st.dataframe(pd.DataFrame([{"Product": p.name, "Unit": p.unit.label} for p in report.new_products]), hide_index=True)
        confirm_new = st.checkbox("I have reviewed these new products. Create them with this import.",
                                  key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip
    if not report.ready:
        st.info("Nothing to import: every row is a duplicate or has an error.", icon=":material/info:")
        return
    if st.button(f"Import {len(report.ready):,} counts", type="primary", disabled=not confirm_new, key=f"{KEY}_go",
                 icon=":material/upload:"):  # fmt: skip
        try:
            result = services.inventory.import_counts(ctx, report, source_name=uploaded.name, file_sha256=table.file_sha256,
                                                      confirmed=bool(report.new_products) and confirm_new)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(f"Imported {result.counts:,} counts from {md(uploaded.name)}.")
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()


def _recent(services: AppServices, ctx: BusinessContext) -> None:
    counts = services.inventory.counts(ctx)[:200]
    section_title("Recent counts")
    if not counts:
        empty_state("No counts yet", "Count a few items above, or import a count sheet.", glyph="✓")
        return
    products = {p.id: p for p in services.inventory.products(ctx)}
    st.caption("Count variance = counted − expected (products that are sold and tracked). Used between counts = expected − "
               "counted (stock items that are not sold, such as ingredients).")  # fmt: skip
    st.dataframe(pd.DataFrame([{"Counted on": c.count_date, "Product": products[c.product_id].name,
                                "Counted": qty(c.counted_quantity, products[c.product_id]),
                                "Expected then": qty(c.expected_quantity, products[c.product_id]),
                                "Difference": f"{difference_label(products[c.product_id])}: {difference_text(products[c.product_id], c.variance)}",
                                "Counted by": c.counted_by_name or "—"} for c in counts]), hide_index=True, width="stretch")  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Stock counts", "Count what is on the shelf. Every count is kept; nothing is overwritten.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    if not can_edit(ctx):
        st.info(f"You have view-only access to inventory as **{ctx.role.label}**. Owners and Accountants can record counts.",
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice("record your own counts")
    elif services.inventory.data_state(ctx).has_demo:
        notice("This business has DEMO DATA. Remove it before recording your own counts.", title="DEMO DATA loaded", tone="warning")
    else:
        _entry(services, ctx)
        _batch_entry(services, ctx)
        _import(services, ctx)
    _recent(services, ctx)
