"""Import wizard: upload → match columns → review and fix → import.

Nothing is saved until the user clicks Import. The uploaded file is held in memory for this
session only; it is never written to disk.
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ValidationError
from forqen.modules.finance.importer import (
    FIELDS,
    REQUIRED_FIELDS,
    DateFormat,
    ParseOptions,
    RowStatus,
    SourceTable,
    build_plan,
    build_staging,
    distinct_values,
    guess_mapping,
    guess_type_values,
    read_table,
    template_csv,
    validate_rows,
)
from forqen.modules.finance.models import TransactionType
from forqen.modules.finance.sample_data import last_complete_month, sample_csv
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header
from ...design.formatting import md
from ...state import page_link, scoped_key, show_flash
from .common import finance_eyebrow, can_edit, demo_block_notice, read_only_notice

NOT_IN_FILE = lt("finance.import_page.not_in_my_file")
CHOOSE = lt("finance.import_page.choose_a_type")

# Review table column -> importer field key
REVIEW_COLUMNS = {
    lt("finance.import_page.date"): "date",
    lt("finance.import_page.description"): "description",
    lt("finance.import_page.category"): "category",
    lt("finance.import_page.transaction_type"): "type",
    lt("finance.import_page.amount"): "amount",
    lt("finance.import_page.customer_or_supplier"): "counterparty",
    lt("finance.import_page.payment_status"): "status",
    lt("finance.import_page.invoice_number"): "invoice_number",
}


def _wizard(ctx: BusinessContext) -> dict[str, Any]:
    return st.session_state.setdefault(scoped_key("fin_import", ctx), {"nonce": 0})


def _reset(wizard: dict[str, Any]) -> None:
    nonce = wizard.get("nonce", 0) + 1
    wizard.clear()
    wizard["nonce"] = nonce


def _downloads(today: date) -> None:
    with st.container(border=True):
        st.markdown(tr("finance.import_page.example_file_and_sample_data"))
        c1, c2 = st.columns(2)
        c1.download_button(
            tr("finance.import_page.example_file_transactions_csv"),
            template_csv(),
            file_name="forqen-example-transactions.csv",
            mime="text/csv",
            icon=":material/download:",
            help=tr("finance.import_page.the_column_headings_forqen_recognises_with"),
        )
        c2.download_button(
            tr("finance.import_page.download_sample_data_csv_4_months"),
            sample_csv(last_complete_month(today), months=4),
            file_name="forqen_sample_transactions_SYNTHETIC.csv",
            mime="text/csv",
            icon=":material/dataset:",
            help=tr("finance.import_page.synthetic_transactions_for_a_fictional_busin"),
        )
        st.caption(
            tr("finance.import_page.required_date_transaction_type_and_amount")
        )


def _step_upload(wizard: dict[str, Any]) -> SourceTable | None:
    with st.container(border=True):
        st.markdown(tr("finance.import_page.1_choose_a_file"))
        uploaded = st.file_uploader(
            tr("finance.import_page.csv_or_excel_xlsx_file_up"),
            type=["csv", "xlsx"],
            key=f"fin_upload_{wizard['nonce']}",
        )
        st.caption(tr("finance.import_page.files_are_read_in_memory_and"))
        if uploaded is None:
            if "table" in wizard:
                _reset(wizard)
            return None

        data = uploaded.getvalue()
        sheet = wizard.get("sheet")
        file_key = (uploaded.name, len(data), uploaded.file_id, sheet)
        if wizard.get("file_key") != file_key:
            try:
                with st.spinner(tr("finance.import_page.reading_file")):
                    table = read_table(data, uploaded.name, sheet=sheet)
            except ValidationError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return None
            nonce = wizard["nonce"]
            wizard.clear()
            wizard.update(nonce=nonce, file_key=file_key, table=table, sheet=table.sheet, mapping=guess_mapping(table.columns))
        table: SourceTable = wizard["table"]

        if len(table.sheet_names) > 1:
            chosen = st.selectbox(tr("finance.import_page.sheet"), table.sheet_names, index=table.sheet_names.index(table.sheet))
            if chosen != table.sheet:
                wizard["sheet"] = chosen
                wizard.pop("file_key", None)
                st.rerun()

        st.markdown(tr("finance.import_page.preview_rows_columns", frame=len(table.frame), columns=len(table.columns)) + (tr("finance.import_page.showing_the_first_10") if len(table.frame) > 10 else ""))
        st.dataframe(table.frame.head(10).astype(str), width="stretch", hide_index=True)
        return table


def _step_mapping(wizard: dict[str, Any], table: SourceTable) -> tuple[dict, dict, ParseOptions] | None:
    with st.container(border=True):
        st.markdown(tr("finance.import_page.2_match_your_columns"))
        st.caption(tr("finance.import_page.tell_forqen_which_column_holds_each"))
        options = [str(NOT_IN_FILE), *table.columns]
        mapping: dict[str, str | None] = {}
        grid = st.columns(2)
        for i, f in enumerate(FIELDS):
            current = wizard["mapping"].get(f.key)
            choice = grid[i % 2].selectbox(
                f"{f.label}{' *' if f.required else ''}",
                options,
                index=options.index(current) if current in options else 0,
                help=f.help,
                key=f"fin_map_{wizard['nonce']}_{f.key}",
            )
            mapping[f.key] = None if choice == str(NOT_IN_FILE) else choice
        wizard["mapping"] = mapping

        c1, c2 = st.columns(2)
        date_format = c1.selectbox(
            tr("finance.import_page.date_format_in_your_file"),
            list(DateFormat),
            format_func=lambda d: str(d.label),
            key=f"fin_datefmt_{wizard['nonce']}",
            help=tr("finance.import_page.dates_like_2026_09_05_are"),
        )
        negative = c2.checkbox(
            tr("finance.import_page.treat_negative_amounts_as_positive"),
            key=f"fin_negative_{wizard['nonce']}",
            help=tr("finance.import_page.tick_this_if_your_file_shows"),
        )

        missing = [f.label for f in FIELDS if f.key in REQUIRED_FIELDS and not mapping[f.key]]
        if missing:
            st.warning(tr("finance.import_page.choose_a_column_for", missing=', '.join(missing)), icon=":material/warning:")
            return None
        used = [c for c in mapping.values() if c]
        if len(used) != len(set(used)):
            st.warning(tr("finance.import_page.each_column_can_only_be_used"), icon=":material/warning:")
            return None

        type_values: dict[str, TransactionType | None] = {}
        try:
            values = distinct_values(table, mapping["type"])
        except ValidationError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return None
        guesses = guess_type_values(values)
        st.markdown(tr("finance.import_page.what_do_the_values_in_your"))
        st.caption(
            tr("finance.import_page.each_value_needs_a_forqen_transaction")
        )
        labels = [str(CHOOSE), *[t.label for t in TransactionType]]
        type_grid = st.columns(3)
        for i, value in enumerate(values):
            guess = guesses.get(value)
            choice = type_grid[i % 3].selectbox(
                tr("finance.import_page.means", value=value),
                labels,
                index=labels.index(guess.label) if guess else 0,
                key=f"fin_typeval_{wizard['nonce']}_{value}",
            )
            type_values[value] = next((t for t in TransactionType if t.label == choice), None)
        unmapped = [v for v, t in type_values.items() if t is None]
        if unmapped:
            st.caption(tr("finance.import_page.rows_with_will_need_a_type", value=', '.join(f'“{md(v)}”' for v in unmapped[:5])))

        return mapping, type_values, ParseOptions(date_format=date_format, negative_as_positive=negative)


def _review_frame(staged: list[dict[str, Any]], includes: dict[int, bool]) -> pd.DataFrame:
    records = []
    for row in staged:
        record: dict[str, Any] = {tr("finance.import_page.import"): includes.get(row["row"], False), tr("finance.import_page.row"): row["row"]}
        for column, key in ((str(c), k) for c, k in REVIEW_COLUMNS.items()):
            record[column] = row.get(key, "")
        records.append(record)
    return pd.DataFrame(records)


def _rows_from_editor(frame: pd.DataFrame) -> tuple[list[dict[str, Any]], set[int]]:
    rows, included = [], set()
    for record in frame.to_dict("records"):
        row = {"row": int(record[tr("finance.import_page.row")])}
        for column, key in ((str(c), k) for c, k in REVIEW_COLUMNS.items()):
            value = record.get(column)
            row[key] = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)
        rows.append(row)
        if bool(record.get("Import")):
            included.add(row["row"])
    return rows, included


def _step_review(services: AppServices, ctx: BusinessContext, wizard: dict[str, Any], table: SourceTable) -> None:
    review = wizard["review"]
    options: ParseOptions = ParseOptions(review["options"].date_format, review["options"].negative_as_positive, services.finance.today())
    with st.container(border=True):
        st.markdown(tr("finance.import_page.3_review_and_fix"))
        st.caption(
            tr("finance.import_page.edit_any_cell_to_correct_it")
        )
        type_options = [t.label for t in TransactionType]
        edited = st.data_editor(
            review["frame"],
            key=f"fin_editor_{wizard['nonce']}_{review['version']}",
            hide_index=True,
            width="stretch",
            num_rows="fixed",
            disabled=[tr("finance.import_page.row")],
            column_config={
                tr("finance.import_page.import"): st.column_config.CheckboxColumn(tr("finance.import_page.import"), width="small"),
                tr("finance.import_page.row"): st.column_config.NumberColumn(tr("finance.import_page.row"), help=tr("finance.import_page.row_number_in_your_file"), width="small", format="%d"),
                tr("finance.import_page.transaction_type"): st.column_config.SelectboxColumn(tr("finance.import_page.transaction_type"), options=type_options),
                tr("finance.import_page.amount"): st.column_config.TextColumn(tr("finance.import_page.amount")),
                tr("finance.import_page.date"): st.column_config.TextColumn(tr("finance.import_page.date")),
            },
        )
        rows, included = _rows_from_editor(edited)
        report = validate_rows(rows, options, services.finance.existing_records(ctx))
        selected = [c for c in report.checks if c.row in included and c.importable]
        excluded_valid = sum(1 for c in report.checks if c.importable and c.row not in included)
        invalid_selected = sum(1 for c in report.checks if c.row in included and c.status is RowStatus.NEEDS_FIXING)

        counts = st.container(horizontal=True, wrap=True, gap="small")
        counts.metric(tr("finance.import_page.ready"), report.count(RowStatus.READY), border=True)
        counts.metric(tr("finance.import_page.need_fixing"), report.count(RowStatus.NEEDS_FIXING), border=True)
        counts.metric(tr("finance.import_page.possible_duplicates"), report.count(RowStatus.POSSIBLE_DUPLICATE), border=True)
        counts.metric(tr("finance.import_page.already_imported"), report.count(RowStatus.ALREADY_IMPORTED), border=True)
        counts.metric(tr("finance.import_page.will_be_imported"), len(selected), border=True)

        problems = [
            {tr("finance.import_page.row"): c.row, tr("finance.import_page.status"): c.status.label, tr("finance.import_page.details"): " · ".join(c.messages)}
            for c in report.checks
            if c.status is not RowStatus.READY or c.warnings
        ]
        if problems:
            st.markdown(tr("finance.import_page.rows_to_check"))
            st.dataframe(
                pd.DataFrame(problems), hide_index=True, width="stretch",
                column_config={tr("finance.import_page.row"): st.column_config.NumberColumn(format="%d", width="small"),
                               tr("finance.import_page.status"): st.column_config.TextColumn(width="small")},
            )  # fmt: skip
        if invalid_selected:
            st.caption(tr("finance.import_page.ticked_row_s_still_need_fixing", invalid_selected=invalid_selected))
        if excluded_valid:
            st.caption(tr("finance.import_page.valid_row_s_are_unticked_and", excluded_valid=excluded_valid))

        c1, c2 = st.columns([1, 1])
        if c1.button(
            tr("finance.import_page.import_transaction", selected=len(selected), value='s' if len(selected) != 1 else ''),
            type="primary",
            disabled=not selected,
            icon=":material/check:",
        ):
            try:
                plan = build_plan(
                    report, included, source_name=table.file_name, file_sha256=table.file_sha256, rows_in_file=len(rows)
                )
                with st.spinner(tr("finance.import_page.saving_transactions")):
                    result = services.finance.import_transactions(ctx, plan)
            except ValidationError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                message = tr("finance.import_page.imported_transactions_from", imported=result.imported, file_name=table.file_name)
                if result.skipped_already_imported:
                    message += tr("finance.import_page.skipped_already_imported", skipped_already_imported=result.skipped_already_imported)
                _reset(wizard)
                wizard["result"] = message
                st.rerun()
        if c2.button(tr("finance.import_page.start_over"), icon=":material/restart_alt:"):
            _reset(wizard)
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        tr("finance.import_page.import_financial_records"),
        tr("finance.import_page.upload_a_csv_or_excel_file"),
        eyebrow=finance_eyebrow(ctx),
    )
    render_body(services, ctx)


def render_body(services: AppServices, ctx: BusinessContext | None) -> None:
    """The column-mapping importer, also shown as a tab on the Documents page."""
    if ctx is None:
        empty_state(tr("finance.import_page.no_business_selected"), tr("finance.import_page.you_are_not_a_member_of"))
        return
    show_flash()
    if not can_edit(ctx):
        read_only_notice(ctx)
        return
    if services.finance.data_state(ctx).has_demo:
        demo_block_notice(services, ctx, key="fin_import")
        return

    wizard = _wizard(ctx)
    if wizard.get("result"):
        st.success(md(wizard.pop("result")), icon=":material/check_circle:")
        page_link("finance", tr("finance.import_page.see_your_finance_overview"), ":material/monitoring:")

    _downloads(services.finance.today())
    table = _step_upload(wizard)
    if table is None:
        return
    mapped = _step_mapping(wizard, table)
    if mapped is None:
        return
    mapping, type_values, options = mapped

    signature = (tuple(sorted(mapping.items(), key=lambda kv: kv[0])), tuple(sorted((k, str(v)) for k, v in type_values.items())), options.date_format, options.negative_as_positive)
    review = wizard.get("review")
    if review and review["signature"] != signature:
        st.info(tr("finance.import_page.you_changed_the_column_matching_check"), icon=":material/info:")
        review = None
    if st.button(tr("finance.import_page.check_rows") if review is None else tr("finance.import_page.check_rows_again"), type="primary" if review is None else "secondary", icon=":material/fact_check:"):
        try:
            staged = build_staging(table, mapping, type_values)
        except ValidationError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        with st.spinner(tr("finance.import_page.checking_rows")):
            first = validate_rows(staged, ParseOptions(options.date_format, options.negative_as_positive, services.finance.today()),
                                  services.finance.existing_records(ctx))  # fmt: skip
        includes = {c.row: c.include_by_default for c in first.checks}
        version = (review or wizard.get("review") or {}).get("version", 0) + 1
        wizard["review"] = review = {
            "signature": signature, "frame": _review_frame(staged, includes), "options": options, "version": version,
        }  # fmt: skip
    if review:
        _step_review(services, ctx, wizard, table)
