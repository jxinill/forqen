"""Stock counts: count a few items quickly in the app, or import a count sheet. Every count is kept; a recount adds a
new record and the latest one counts."""

from __future__ import annotations

from forqen.i18n import tr



import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.inventory.importer import ImportKind, InventoryParseOptions, RecordStatus, validate_count_rows
from forqen.modules.inventory.service import CountEntry
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, demo_banner, difference_label, difference_text, inventory_eyebrow, qty
from .upload import upload_and_map

KEY = "inv_counts"


def _entry(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.counts.count_a_few_items"))
    tracked = [p for p in services.inventory.products(ctx) if p.tracks_stock]
    if not tracked:
        st.caption(tr("inventory.counts.no_products_track_stock_yet_import"))  # fmt: skip
        return
    by_id = {p.id: p for p in tracked}
    chosen = st.multiselect(tr("inventory.counts.products_counted"), list(by_id), format_func=lambda i: str(f"{by_id[i].name} ({by_id[i].unit.label})"),
                            key=f"{KEY}_pick", placeholder=tr("inventory.counts.choose_the_products_you_counted"))  # fmt: skip
    if not chosen:
        return
    with st.form(f"{KEY}_form", border=True, clear_on_submit=True):
        when = st.date_input(tr("inventory.counts.count_date"), value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
        values = {i: st.text_input(tr("inventory.counts.counted", name=md(by_id[i].name), label=by_id[i].unit.label), key=f"{KEY}_qty_{i}", placeholder=tr("inventory.counts.e_g_42_or_12_5"))
                  for i in chosen}  # fmt: skip
        st.caption(tr("inventory.counts.a_count_describes_stock_at_the"))  # fmt: skip
        submitted = st.form_submit_button(tr("inventory.counts.save_counts"), type="primary")
    if submitted:
        entries = [CountEntry(i, v.strip()) for i, v in values.items() if v.strip()]
        try:
            services.inventory.record_counts(ctx, entries, when)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("inventory.counts.saved_count_s_for", entries=len(entries), when=when))
        st.rerun()


def _batch_entry(services: AppServices, ctx: BusinessContext) -> None:
    """Optional, for products that track expiry: a count of one batch replaces the estimate for that batch."""
    products = services.inventory.expiry_overview(ctx)
    if not products:
        return
    with st.expander(tr("inventory.counts.count_by_batch_products_that_track"), icon=":material/inventory:"):
        by_id = {p.product_id: p for p in products}
        pick = st.selectbox(tr("inventory.counts.product"), list(by_id), format_func=lambda i: str(by_id[i].product_name), key=f"{KEY}_batch_product")
        batches = [b for b in by_id[pick].batches if b.batch_ref]
        with st.form(f"{KEY}_batch_form_{pick}", border=False, clear_on_submit=True):
            when = st.date_input(tr("inventory.counts.count_date"), value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
            values = {b.batch_ref: st.text_input(tr("inventory.counts.estimated", batch_ref=md(b.batch_ref), remaining=qty(b.remaining), unit=by_id[pick].unit), key=f"{KEY}_b_{pick}_{b.batch_ref}")
                      for b in batches}  # fmt: skip
            other_ref = st.text_input(tr("inventory.counts.another_batch_reference_optional"), key=f"{KEY}_b_ref_{pick}")
            other_qty = st.text_input(tr("inventory.counts.its_counted_quantity"), key=f"{KEY}_b_qty_{pick}")
            st.caption(tr("inventory.counts.each_count_replaces_the_estimate_for"))
            submitted = st.form_submit_button(tr("inventory.counts.save_batch_counts"), type="primary")
        if submitted:
            counts = [(ref, v.strip()) for ref, v in values.items() if v.strip()]
            if other_ref.strip() and other_qty.strip():
                counts.append((other_ref, other_qty.strip()))
            try:
                services.inventory.record_batch_count(ctx, pick, counts, when)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("inventory.counts.saved_batch_count_s", counts=len(counts)))
                st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.counts.import_a_count_sheet"))
    st.markdown(tr("inventory.counts.one_row_per_product_product_counted"))  # fmt: skip
    staged = upload_and_map(ImportKind.COUNTS, key=KEY)
    if staged is None:
        return
    uploaded, table, rows, date_format = staged
    report = validate_count_rows(rows, InventoryParseOptions(date_format, services.inventory.today()),
                                 existing_fingerprints=services.inventory.count_fingerprints(ctx),
                                 known_products=services.inventory.known_products(ctx))  # fmt: skip
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric(tr("inventory.counts.counts_ready"), f"{report.count(RecordStatus.READY):,}", border=True)
    m.metric(tr("inventory.counts.duplicates_skipped"), f"{report.count(RecordStatus.DUPLICATE):,}", border=True)
    m.metric(tr("inventory.counts.errors_skipped"), f"{report.count(RecordStatus.ERROR):,}", border=True)
    problems = [c for c in report.counts if c.status is not RecordStatus.READY]
    if problems:
        with st.expander(tr("inventory.counts.skipped_rows", problems=len(problems)), icon=":material/report:"):
            st.dataframe(pd.DataFrame([{tr("inventory.counts.file_row"): c.row, tr("inventory.counts.status"): c.status.label, tr("inventory.counts.why"): " ".join(c.messages)} for c in problems]),
                         hide_index=True, width="stretch")  # fmt: skip
    confirm_new = True
    if report.new_products:
        st.markdown(tr("inventory.counts.new_products_created_as_stock_items", new_products=len(report.new_products)))
        st.dataframe(pd.DataFrame([{tr("inventory.counts.product"): p.name, tr("inventory.counts.unit"): p.unit.label} for p in report.new_products]), hide_index=True)
        confirm_new = st.checkbox(tr("inventory.counts.i_have_reviewed_these_new_products"),
                                  key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip
    if not report.ready:
        st.info(tr("inventory.counts.nothing_to_import_every_row_is"), icon=":material/info:")
        return
    if st.button(tr("inventory.counts.import_counts", ready=len(report.ready)), type="primary", disabled=not confirm_new, key=f"{KEY}_go",
                 icon=":material/upload:"):  # fmt: skip
        try:
            result = services.inventory.import_counts(ctx, report, source_name=uploaded.name, file_sha256=table.file_sha256,
                                                      confirmed=bool(report.new_products) and confirm_new)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("inventory.counts.imported_counts_from", counts=result.counts, name=md(uploaded.name)))
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()


def _recent(services: AppServices, ctx: BusinessContext) -> None:
    counts = services.inventory.counts(ctx)[:200]
    section_title(tr("inventory.counts.recent_counts"))
    if not counts:
        empty_state(tr("inventory.counts.no_counts_yet"), tr("inventory.counts.count_a_few_items_above_or"), glyph="✓")
        return
    products = {p.id: p for p in services.inventory.products(ctx)}
    st.caption(tr("inventory.counts.count_variance_counted_expected_products_tha"))  # fmt: skip
    st.dataframe(pd.DataFrame([{tr("inventory.counts.counted_on"): c.count_date, tr("inventory.counts.product"): products[c.product_id].name,
                                tr("inventory.counts.counted_2"): qty(c.counted_quantity, products[c.product_id]),
                                tr("inventory.counts.expected_then"): qty(c.expected_quantity, products[c.product_id]),
                                tr("inventory.counts.difference"): f"{difference_label(products[c.product_id])}: {difference_text(products[c.product_id], c.variance)}",
                                tr("inventory.counts.counted_by"): c.counted_by_name or "—"} for c in counts]), hide_index=True, width="stretch")  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("inventory.counts.stock_counts"), tr("inventory.counts.count_what_is_on_the_shelf"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.counts.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    if not can_edit(ctx):
        st.info(tr("inventory.counts.you_have_view_only_access_to", label=ctx.role.label),
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice(tr("inventory.counts.record_your_own"))
    elif services.inventory.data_state(ctx).has_demo:
        notice(tr("inventory.counts.this_business_has_demo_data_remove"), title=tr("inventory.counts.demo_data_loaded"), tone="warning")
    else:
        _entry(services, ctx)
        _batch_entry(services, ctx)
        _import(services, ctx)
    _recent(services, ctx)
