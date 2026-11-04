"""Sales import: upload → map columns → review (orders, duplicates, errors, new customers and products) → save."""

from __future__ import annotations

from forqen.i18n import tr



import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.services.importing import DateFormat
from forqen.modules.sales.importer import (
    FIELD_BY_KEY,
    OrderStatusInFile,
    SalesParseOptions,
    Shape,
    build_plan,
    build_staging,
    fields_for,
    guess_mapping,
    guess_shape,
    read_table,
    template_csv,
    validate_sales_rows,
)
from forqen.modules.sales.models import Channel
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ..sample_ui import sample_notice
from ...state import flash, show_flash
from .common import can_edit, money, sales_eyebrow

KEY = "sales_import"


def _templates() -> None:
    c1, c2 = st.columns(2)
    c1.download_button(tr("sales.import_page.example_file_one_row_per_item"), template_csv(Shape.LINES), "forqen-example-sales-items.csv", "text/csv",
                       icon=":material/download:", key=f"{KEY}_tpl_lines",
                       help=tr("sales.import_page.the_columns_forqen_expects_with_rows"))  # fmt: skip
    c2.download_button(tr("sales.import_page.example_file_one_row_per_order"), template_csv(Shape.TOTALS), "forqen-example-sales-totals.csv",
                       "text/csv", icon=":material/download:", key=f"{KEY}_tpl_totals",
                       help=tr("sales.import_page.the_columns_forqen_expects_with_rows"))  # fmt: skip


def _previous_imports(services: AppServices, ctx: BusinessContext) -> None:
    batches = [b for b in services.sales.import_batches(ctx) if not b.is_demo]
    if not batches:
        return
    section_title(tr("sales.import_page.previous_sales_imports"))
    for batch in batches:
        cols = st.columns([4, 1])
        cols[0].markdown(tr("sales.import_page.orders", source_name=md(batch.source_name), orders_imported=batch.orders_imported, value=tr("sales.import_page.items_lower") if batch.shape == "lines" else tr("sales.import_page.totals_only_lower"), created_at=batch.created_at[:10]))  # fmt: skip
        if can_edit(ctx) and cols[1].button(tr("sales.import_page.delete"), key=f"{KEY}_del_{batch.id}", icon=":material/delete:"):
            removed = services.sales.delete_import(ctx, batch.id)
            flash(tr("sales.import_page.deleted_orders_from", removed=removed, source_name=md(batch.source_name)))
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("sales.import_page.import_sales"), tr("sales.import_page.bring_in_orders_from_a_csv"),
                eyebrow=sales_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state(tr("sales.import_page.no_business_selected"), tr("sales.import_page.you_are_not_a_member_of"))
        return
    show_flash()
    if not can_edit(ctx):
        st.info(tr("sales.import_page.you_have_view_only_access_to", label=ctx.role.label),
                icon=":material/lock:")  # fmt: skip
        _previous_imports(services, ctx)
        return
    if services.sales.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice(tr("sales.import_page.import_your_own"))
        return
    if services.sales.data_state(ctx).has_demo:
        notice(tr("sales.import_page.this_business_has_demo_data_remove"),
               title=tr("sales.import_page.demo_data_loaded"), tone="warning")  # fmt: skip
        return

    st.markdown(tr("sales.import_page.two_kinds_of_file_work_one"))  # fmt: skip
    _templates()
    uploaded = st.file_uploader(tr("sales.import_page.sales_file"), type=["csv", "xlsx"], key=f"{KEY}_file", help=tr("sales.import_page.up_to_10_mb"))
    if uploaded is None:
        _previous_imports(services, ctx)
        return
    try:
        table = read_table(uploaded.getvalue(), uploaded.name)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return

    shapes = list(Shape)
    shape = st.radio(tr("sales.import_page.what_does_each_row_hold"), shapes, index=shapes.index(guess_shape(table.columns)), format_func=lambda s: str(s.label),
                     key=f"{KEY}_shape_{table.file_sha256[:8]}")  # fmt: skip
    section_title(tr("sales.import_page.match_your_columns"))
    guessed = guess_mapping(table.columns, shape)
    columns = [None, *table.columns]
    mapping: dict[str, str | None] = {}
    grid = st.columns(3)
    for i, field in enumerate(fields_for(shape)):
        required = shape in field.required_in
        mapping[field.key] = grid[i % 3].selectbox(
            field.label + (" *" if required else ""), columns, index=columns.index(guessed[field.key]),
            format_func=lambda c: str(tr("sales.import_page.not_in_file") if c is None else str(c)), key=f"{KEY}_map_{shape}_{field.key}_{table.file_sha256[:8]}",
        )  # fmt: skip
    c1, c2 = st.columns(2)
    date_format = c1.selectbox(tr("sales.import_page.date_format"), list(DateFormat), format_func=lambda d: str(d.label), key=f"{KEY}_datefmt")
    channel = c2.selectbox(tr("sales.import_page.channel_when_the_file_has_none"), list(Channel), format_func=lambda c: str(c.label), key=f"{KEY}_channel")
    missing = [FIELD_BY_KEY[k].label for k, v in mapping.items() if v is None and shape in FIELD_BY_KEY[k].required_in]
    if missing:
        st.warning(tr("sales.import_page.choose_a_column_for") + ", ".join(missing), icon=":material/warning:")
        return

    rows = build_staging(table, mapping)
    report = validate_sales_rows(
        rows, SalesParseOptions(shape, date_format, channel, services.sales.today()),
        existing_fingerprints=services.sales.existing_fingerprints(ctx),
        known_customers=[c.name for c in services.parties.customers(ctx)],
        known_products=[p.name for p in services.parties.products(ctx)],
    )  # fmt: skip

    section_title(tr("sales.import_page.review"))
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric(tr("sales.import_page.orders_ready"), f"{report.count(OrderStatusInFile.READY):,}", border=True)
    m.metric(tr("sales.import_page.duplicates_skipped"), f"{report.count(OrderStatusInFile.DUPLICATE):,}", border=True)
    m.metric(tr("sales.import_page.errors_skipped"), f"{report.count(OrderStatusInFile.ERROR):,}", border=True)
    m.metric(tr("sales.import_page.sales_booked_to_add"), money(sum(c.draft.total_paise for c in report.ready if c.draft.status.value == "completed")),
             border=True)  # fmt: skip

    problems = [c for c in report.orders if c.status is not OrderStatusInFile.READY]
    if problems:
        with st.expander(tr("sales.import_page.skipped_orders", problems=len(problems)), icon=":material/report:"):
            st.dataframe(pd.DataFrame([{tr("sales.import_page.file_rows"): ", ".join(map(str, c.rows)), tr("sales.import_page.status"): c.status.label, tr("sales.import_page.why"): " ".join(c.messages)}
                                       for c in problems]), hide_index=True, width="stretch")  # fmt: skip
    if report.ready:
        with st.expander(tr("sales.import_page.orders_to_import", ready=len(report.ready)), expanded=False, icon=":material/list_alt:"):
            st.dataframe(pd.DataFrame([{
                tr("sales.import_page.date"): c.draft.order_date, tr("sales.import_page.reference"): c.draft.reference or "—", tr("sales.import_page.customer"): c.draft.customer_name or tr("sales.import_page.walk_in"),
                tr("sales.import_page.channel"): c.draft.channel.label, tr("sales.import_page.status"): c.draft.status.label,
                tr("sales.import_page.items"): len(c.draft.lines) if c.draft.has_lines else tr("sales.import_page.totals_only"), tr("sales.import_page.total"): money(c.draft.total_paise),
            } for c in report.ready[:2000]]), hide_index=True, width="stretch")  # fmt: skip

    confirmed_new = True
    if report.new_customers or report.new_products:
        section_title(tr("sales.import_page.new_customers_and_products"))
        st.caption(tr("sales.import_page.these_names_are_not_in_your"))  # fmt: skip
        left, right = st.columns(2)
        with left:
            st.markdown(tr("sales.import_page.new_customers", new_customers=len(report.new_customers)))
            if report.new_customers:
                st.dataframe(pd.DataFrame({tr("sales.import_page.customer"): report.new_customers}), hide_index=True, width="stretch")
        with right:
            st.markdown(tr("sales.import_page.new_products", new_products=len(report.new_products)))
            if report.new_products:
                st.dataframe(pd.DataFrame([{tr("sales.import_page.product"): p.name, tr("sales.import_page.unit"): p.unit.label, tr("sales.import_page.first_price_seen"): money(p.first_price_paise)}
                                           for p in report.new_products]), hide_index=True, width="stretch")  # fmt: skip
        confirmed_new = st.checkbox(tr("sales.import_page.i_have_reviewed_these_new_customers"),
                                    key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip

    if not report.ready:
        st.info(tr("sales.import_page.nothing_to_import_every_order_is"), icon=":material/info:")
        return
    confirmed = st.checkbox(tr("sales.import_page.i_have_reviewed_these_orders", ready=len(report.ready)), key=f"{KEY}_confirm_{table.file_sha256[:8]}")
    if st.button(tr("sales.import_page.import_orders", ready=len(report.ready)), type="primary", disabled=not (confirmed and confirmed_new),
                 key=f"{KEY}_go", icon=":material/upload:"):  # fmt: skip
        try:
            result = services.sales.import_orders(ctx, build_plan(report), source_name=uploaded.name, shape=shape.value,
                                                  rows_in_file=report.rows_in_file, file_sha256=table.file_sha256,
                                                  confirmed_new=confirmed_new)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("sales.import_page.imported_orders_from", orders=result.orders, name=md(uploaded.name))
              + (tr("sales.import_page.with_new_customer_s_and_new", new_customers=len(result.new_customers), new_products=len(result.new_products)) if
                 result.new_customers or result.new_products else "."))  # fmt: skip
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()
