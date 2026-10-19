"""Sales import: upload → map columns → review (orders, duplicates, errors, new customers and products) → save."""

from __future__ import annotations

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
    c1.download_button("Example file: one row per item", template_csv(Shape.LINES), "forqen-example-sales-items.csv", "text/csv",
                       icon=":material/download:", key=f"{KEY}_tpl_lines",
                       help="The columns Forqen expects, with rows marked EXAMPLE to replace with your own.")  # fmt: skip
    c2.download_button("Example file: one row per order total", template_csv(Shape.TOTALS), "forqen-example-sales-totals.csv",
                       "text/csv", icon=":material/download:", key=f"{KEY}_tpl_totals",
                       help="The columns Forqen expects, with rows marked EXAMPLE to replace with your own.")  # fmt: skip


def _previous_imports(services: AppServices, ctx: BusinessContext) -> None:
    batches = [b for b in services.sales.import_batches(ctx) if not b.is_demo]
    if not batches:
        return
    section_title("Previous sales imports")
    for batch in batches:
        cols = st.columns([4, 1])
        cols[0].markdown(f"**{md(batch.source_name)}** · {batch.orders_imported:,} orders · "
                         f"{'items' if batch.shape == 'lines' else 'totals only'} · {batch.created_at[:10]}")  # fmt: skip
        if can_edit(ctx) and cols[1].button("Delete", key=f"{KEY}_del_{batch.id}", icon=":material/delete:"):
            removed = services.sales.delete_import(ctx, batch.id)
            flash(f"Deleted {removed} orders from {md(batch.source_name)}.")
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Import sales", "Bring in orders from a CSV or Excel file. Nothing is saved until you review and confirm.",
                eyebrow=sales_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    if not can_edit(ctx):
        st.info(f"You have view-only access to sales as **{ctx.role.label}**. Owners and Accountants can import sales.",
                icon=":material/lock:")  # fmt: skip
        _previous_imports(services, ctx)
        return
    if services.sales.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice("import your own sales")
        return
    if services.sales.data_state(ctx).has_demo:
        notice("This business has DEMO DATA. Remove it (Sales overview → Remove demo data) before importing your own sales.",
               title="DEMO DATA loaded", tone="warning")  # fmt: skip
        return

    st.markdown("Two kinds of file work: **one row per item sold** (order reference, date, customer, product, quantity, "
                "unit price) or **one row per order or day with a total** (for systems that only export totals; these "
                "are saved without items, and Forqen never invents them).")  # fmt: skip
    _templates()
    uploaded = st.file_uploader("Sales file", type=["csv", "xlsx"], key=f"{KEY}_file", help="Up to 10 MB.")
    if uploaded is None:
        _previous_imports(services, ctx)
        return
    try:
        table = read_table(uploaded.getvalue(), uploaded.name)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return

    shapes = list(Shape)
    shape = st.radio("What does each row hold?", shapes, index=shapes.index(guess_shape(table.columns)), format_func=lambda s: s.label,
                     key=f"{KEY}_shape_{table.file_sha256[:8]}")  # fmt: skip
    section_title("Match your columns")
    guessed = guess_mapping(table.columns, shape)
    columns = [None, *table.columns]
    mapping: dict[str, str | None] = {}
    grid = st.columns(3)
    for i, field in enumerate(fields_for(shape)):
        required = shape in field.required_in
        mapping[field.key] = grid[i % 3].selectbox(
            field.label + (" *" if required else ""), columns, index=columns.index(guessed[field.key]),
            format_func=lambda c: "— not in file —" if c is None else str(c), key=f"{KEY}_map_{shape}_{field.key}_{table.file_sha256[:8]}",
        )  # fmt: skip
    c1, c2 = st.columns(2)
    date_format = c1.selectbox("Date format", list(DateFormat), format_func=lambda d: d.label, key=f"{KEY}_datefmt")
    channel = c2.selectbox("Channel when the file has none", list(Channel), format_func=lambda c: c.label, key=f"{KEY}_channel")
    missing = [FIELD_BY_KEY[k].label for k, v in mapping.items() if v is None and shape in FIELD_BY_KEY[k].required_in]
    if missing:
        st.warning("Choose a column for: " + ", ".join(missing), icon=":material/warning:")
        return

    rows = build_staging(table, mapping)
    report = validate_sales_rows(
        rows, SalesParseOptions(shape, date_format, channel, services.sales.today()),
        existing_fingerprints=services.sales.existing_fingerprints(ctx),
        known_customers=[c.name for c in services.parties.customers(ctx)],
        known_products=[p.name for p in services.parties.products(ctx)],
    )  # fmt: skip

    section_title("Review")
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric("Orders ready", f"{report.count(OrderStatusInFile.READY):,}", border=True)
    m.metric("Duplicates skipped", f"{report.count(OrderStatusInFile.DUPLICATE):,}", border=True)
    m.metric("Errors skipped", f"{report.count(OrderStatusInFile.ERROR):,}", border=True)
    m.metric("Sales booked to add", money(sum(c.draft.total_paise for c in report.ready if c.draft.status.value == "completed")),
             border=True)  # fmt: skip

    problems = [c for c in report.orders if c.status is not OrderStatusInFile.READY]
    if problems:
        with st.expander(f"Skipped orders ({len(problems)})", icon=":material/report:"):
            st.dataframe(pd.DataFrame([{"File rows": ", ".join(map(str, c.rows)), "Status": c.status.label, "Why": " ".join(c.messages)}
                                       for c in problems]), hide_index=True, width="stretch")  # fmt: skip
    if report.ready:
        with st.expander(f"Orders to import ({len(report.ready)})", expanded=False, icon=":material/list_alt:"):
            st.dataframe(pd.DataFrame([{
                "Date": c.draft.order_date, "Reference": c.draft.reference or "—", "Customer": c.draft.customer_name or "Walk-in",
                "Channel": c.draft.channel.label, "Status": c.draft.status.label,
                "Items": len(c.draft.lines) if c.draft.has_lines else "Totals only", "Total": money(c.draft.total_paise),
            } for c in report.ready[:2000]]), hide_index=True, width="stretch")  # fmt: skip

    confirmed_new = True
    if report.new_customers or report.new_products:
        section_title("New customers and products")
        st.caption("These names are not in your records yet (names are compared ignoring capital letters and extra spaces; "
                   "no fuzzy matching). They are created only if you confirm below.")  # fmt: skip
        left, right = st.columns(2)
        with left:
            st.markdown(f"**New customers ({len(report.new_customers)})**")
            if report.new_customers:
                st.dataframe(pd.DataFrame({"Customer": report.new_customers}), hide_index=True, width="stretch")
        with right:
            st.markdown(f"**New products ({len(report.new_products)})**")
            if report.new_products:
                st.dataframe(pd.DataFrame([{"Product": p.name, "Unit": p.unit.label, "First price seen": money(p.first_price_paise)}
                                           for p in report.new_products]), hide_index=True, width="stretch")  # fmt: skip
        confirmed_new = st.checkbox("I have reviewed these new customers and products. Create them with this import.",
                                    key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip

    if not report.ready:
        st.info("Nothing to import: every order is a duplicate or has an error.", icon=":material/info:")
        return
    confirmed = st.checkbox(f"I have reviewed these {len(report.ready):,} orders.", key=f"{KEY}_confirm_{table.file_sha256[:8]}")
    if st.button(f"Import {len(report.ready):,} orders", type="primary", disabled=not (confirmed and confirmed_new),
                 key=f"{KEY}_go", icon=":material/upload:"):  # fmt: skip
        try:
            result = services.sales.import_orders(ctx, build_plan(report), source_name=uploaded.name, shape=shape.value,
                                                  rows_in_file=report.rows_in_file, file_sha256=table.file_sha256,
                                                  confirmed_new=confirmed_new)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(f"Imported {result.orders:,} orders from {md(uploaded.name)}"
              + (f", with {len(result.new_customers)} new customer(s) and {len(result.new_products)} new product(s)." if
                 result.new_customers or result.new_products else "."))  # fmt: skip
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()
