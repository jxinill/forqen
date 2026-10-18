"""Import wizard: upload → match columns → review and fix → import.

Nothing is saved until the user clicks Import. The uploaded file is held in memory for this
session only; it is never written to disk.
"""

from __future__ import annotations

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
from ...state import page_link, show_flash
from .common import finance_eyebrow, can_edit, demo_block_notice, read_only_notice

NOT_IN_FILE = "— Not in my file —"
CHOOSE = "— Choose a type —"

# Review table column -> importer field key
REVIEW_COLUMNS = {
    "Date": "date",
    "Description": "description",
    "Category": "category",
    "Transaction type": "type",
    "Amount (₹)": "amount",
    "Customer or supplier": "counterparty",
    "Payment status": "status",
    "Invoice number": "invoice_number",
}


def _wizard(ctx: BusinessContext) -> dict[str, Any]:
    return st.session_state.setdefault(f"fin_import_{ctx.business.id}", {"nonce": 0})


def _reset(wizard: dict[str, Any]) -> None:
    nonce = wizard.get("nonce", 0) + 1
    wizard.clear()
    wizard["nonce"] = nonce


def _downloads(today: date) -> None:
    with st.container(border=True):
        st.markdown("**Example file and sample data**")
        c1, c2 = st.columns(2)
        c1.download_button(
            "Example file: transactions (CSV)",
            template_csv(),
            file_name="forqen-example-transactions.csv",
            mime="text/csv",
            icon=":material/download:",
            help="The column headings Forqen recognises, with three rows marked EXAMPLE to replace with your own.",
        )
        c2.download_button(
            "Download sample data (CSV, 4 months)",
            sample_csv(last_complete_month(today), months=4),
            file_name="forqen_sample_transactions_SYNTHETIC.csv",
            mime="text/csv",
            icon=":material/dataset:",
            help="Synthetic transactions for a fictional business, for trying out the import.",
        )
        st.caption(
            "Required: **Date**, **Transaction type** and **Amount**. Optional: Description, Category, "
            "Customer or supplier, Payment status, Invoice number. Your column names can be different; "
            "you will match them in step 2."
        )


def _step_upload(wizard: dict[str, Any]) -> SourceTable | None:
    with st.container(border=True):
        st.markdown("**1 · Choose a file**")
        uploaded = st.file_uploader(
            "CSV or Excel (.xlsx) file, up to 10 MB",
            type=["csv", "xlsx"],
            key=f"fin_upload_{wizard['nonce']}",
        )
        st.caption("Files are read in memory and not stored. Only the rows you import are saved, in this computer's Forqen database.")
        if uploaded is None:
            if "table" in wizard:
                _reset(wizard)
            return None

        data = uploaded.getvalue()
        sheet = wizard.get("sheet")
        file_key = (uploaded.name, len(data), uploaded.file_id, sheet)
        if wizard.get("file_key") != file_key:
            try:
                with st.spinner("Reading file…"):
                    table = read_table(data, uploaded.name, sheet=sheet)
            except ValidationError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return None
            nonce = wizard["nonce"]
            wizard.clear()
            wizard.update(nonce=nonce, file_key=file_key, table=table, sheet=table.sheet, mapping=guess_mapping(table.columns))
        table: SourceTable = wizard["table"]

        if len(table.sheet_names) > 1:
            chosen = st.selectbox("Sheet", table.sheet_names, index=table.sheet_names.index(table.sheet))
            if chosen != table.sheet:
                wizard["sheet"] = chosen
                wizard.pop("file_key", None)
                st.rerun()

        st.markdown(f"**Preview** · {len(table.frame):,} rows, {len(table.columns)} columns" + (" · showing the first 10" if len(table.frame) > 10 else ""))
        st.dataframe(table.frame.head(10).astype(str), width="stretch", hide_index=True)
        return table


def _step_mapping(wizard: dict[str, Any], table: SourceTable) -> tuple[dict, dict, ParseOptions] | None:
    with st.container(border=True):
        st.markdown("**2 · Match your columns**")
        st.caption("Tell Forqen which column holds each piece of information. Fields marked * are required.")
        options = [NOT_IN_FILE, *table.columns]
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
            mapping[f.key] = None if choice == NOT_IN_FILE else choice
        wizard["mapping"] = mapping

        c1, c2 = st.columns(2)
        date_format = c1.selectbox(
            "Date format in your file",
            list(DateFormat),
            format_func=lambda d: d.label,
            key=f"fin_datefmt_{wizard['nonce']}",
            help="Dates like 2026-09-05 are always understood. This setting decides how 05/09/2026 is read.",
        )
        negative = c2.checkbox(
            "Treat negative amounts as positive",
            key=f"fin_negative_{wizard['nonce']}",
            help="Tick this if your file shows money going out as negative numbers. The transaction type still decides "
            "whether a row is income or an expense.",
        )

        missing = [f.label for f in FIELDS if f.key in REQUIRED_FIELDS and not mapping[f.key]]
        if missing:
            st.warning(f"Choose a column for: {', '.join(missing)}.", icon=":material/warning:")
            return None
        used = [c for c in mapping.values() if c]
        if len(used) != len(set(used)):
            st.warning("Each column can only be used for one field.", icon=":material/warning:")
            return None

        type_values: dict[str, TransactionType | None] = {}
        try:
            values = distinct_values(table, mapping["type"])
        except ValidationError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return None
        guesses = guess_type_values(values)
        st.markdown("**What do the values in your type column mean?**")
        st.caption(
            "Each value needs a Forqen transaction type, because it decides whether a row counts as revenue, "
            "an expense, or neither. Words like Credit or Debit only show which way money moved, so please "
            "choose for those yourself."
        )
        labels = [CHOOSE, *[t.label for t in TransactionType]]
        type_grid = st.columns(3)
        for i, value in enumerate(values):
            guess = guesses.get(value)
            choice = type_grid[i % 3].selectbox(
                f"“{value}” means",
                labels,
                index=labels.index(guess.label) if guess else 0,
                key=f"fin_typeval_{wizard['nonce']}_{value}",
            )
            type_values[value] = next((t for t in TransactionType if t.label == choice), None)
        unmapped = [v for v, t in type_values.items() if t is None]
        if unmapped:
            st.caption(f"Rows with {', '.join(f'“{md(v)}”' for v in unmapped[:5])} will need a type in the review step.")

        return mapping, type_values, ParseOptions(date_format=date_format, negative_as_positive=negative)


def _review_frame(staged: list[dict[str, Any]], includes: dict[int, bool]) -> pd.DataFrame:
    records = []
    for row in staged:
        record: dict[str, Any] = {"Import": includes.get(row["row"], False), "Row": row["row"]}
        for column, key in REVIEW_COLUMNS.items():
            record[column] = row.get(key, "")
        records.append(record)
    return pd.DataFrame(records)


def _rows_from_editor(frame: pd.DataFrame) -> tuple[list[dict[str, Any]], set[int]]:
    rows, included = [], set()
    for record in frame.to_dict("records"):
        row = {"row": int(record["Row"])}
        for column, key in REVIEW_COLUMNS.items():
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
        st.markdown("**3 · Review and fix**")
        st.caption(
            "Edit any cell to correct it, and untick **Import** to leave a row out. Rows that need fixing, "
            "possible duplicates and rows already imported are left out unless you choose otherwise."
        )
        type_options = [t.label for t in TransactionType]
        edited = st.data_editor(
            review["frame"],
            key=f"fin_editor_{wizard['nonce']}_{review['version']}",
            hide_index=True,
            width="stretch",
            num_rows="fixed",
            disabled=["Row"],
            column_config={
                "Import": st.column_config.CheckboxColumn("Import", width="small"),
                "Row": st.column_config.NumberColumn("Row", help="Row number in your file", width="small", format="%d"),
                "Transaction type": st.column_config.SelectboxColumn("Transaction type", options=type_options),
                "Amount (₹)": st.column_config.TextColumn("Amount (₹)"),
                "Date": st.column_config.TextColumn("Date"),
            },
        )
        rows, included = _rows_from_editor(edited)
        report = validate_rows(rows, options, services.finance.existing_records(ctx))
        selected = [c for c in report.checks if c.row in included and c.importable]
        excluded_valid = sum(1 for c in report.checks if c.importable and c.row not in included)
        invalid_selected = sum(1 for c in report.checks if c.row in included and c.status is RowStatus.NEEDS_FIXING)

        counts = st.container(horizontal=True, wrap=True, gap="small")
        counts.metric("Ready", report.count(RowStatus.READY), border=True)
        counts.metric("Need fixing", report.count(RowStatus.NEEDS_FIXING), border=True)
        counts.metric("Possible duplicates", report.count(RowStatus.POSSIBLE_DUPLICATE), border=True)
        counts.metric("Already imported", report.count(RowStatus.ALREADY_IMPORTED), border=True)
        counts.metric("Will be imported", len(selected), border=True)

        problems = [
            {"Row": c.row, "Status": c.status.label, "Details": " · ".join(c.messages)}
            for c in report.checks
            if c.status is not RowStatus.READY or c.warnings
        ]
        if problems:
            st.markdown("**Rows to check**")
            st.dataframe(
                pd.DataFrame(problems), hide_index=True, width="stretch",
                column_config={"Row": st.column_config.NumberColumn(format="%d", width="small"),
                               "Status": st.column_config.TextColumn(width="small")},
            )  # fmt: skip
        if invalid_selected:
            st.caption(f"{invalid_selected} ticked row(s) still need fixing and will be skipped until corrected.")
        if excluded_valid:
            st.caption(f"{excluded_valid} valid row(s) are unticked and will not be imported.")

        c1, c2 = st.columns([1, 1])
        if c1.button(
            f"Import {len(selected):,} transaction{'s' if len(selected) != 1 else ''}",
            type="primary",
            disabled=not selected,
            icon=":material/check:",
        ):
            try:
                plan = build_plan(
                    report, included, source_name=table.file_name, file_sha256=table.file_sha256, rows_in_file=len(rows)
                )
                with st.spinner("Saving transactions…"):
                    result = services.finance.import_transactions(ctx, plan)
            except ValidationError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                message = f"Imported {result.imported:,} transactions from {table.file_name}."
                if result.skipped_already_imported:
                    message += f" Skipped {result.skipped_already_imported} already imported."
                _reset(wizard)
                wizard["result"] = message
                st.rerun()
        if c2.button("Start over", icon=":material/restart_alt:"):
            _reset(wizard)
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        "Import financial records",
        "Upload a CSV or Excel file of your transactions. You will check every row before anything is saved.",
        eyebrow=finance_eyebrow(ctx),
    )
    render_body(services, ctx)


def render_body(services: AppServices, ctx: BusinessContext | None) -> None:
    """The column-mapping importer, also shown as a tab on the Documents page."""
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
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
        page_link("finance", "See your finance overview", ":material/monitoring:")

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
        st.info("You changed the column matching. Check the rows again to update the review.", icon=":material/info:")
        review = None
    if st.button("Check rows" if review is None else "Check rows again", type="primary" if review is None else "secondary", icon=":material/fact_check:"):
        try:
            staged = build_staging(table, mapping, type_values)
        except ValidationError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        with st.spinner("Checking rows…"):
            first = validate_rows(staged, ParseOptions(options.date_format, options.negative_as_positive, services.finance.today()),
                                  services.finance.existing_records(ctx))  # fmt: skip
        includes = {c.row: c.include_by_default for c in first.checks}
        version = (review or wizard.get("review") or {}).get("version", 0) + 1
        wizard["review"] = review = {
            "signature": signature, "frame": _review_frame(staged, includes), "options": options, "version": version,
        }  # fmt: skip
    if review:
        _step_review(services, ctx, wizard, table)
