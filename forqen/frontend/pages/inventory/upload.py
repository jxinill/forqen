"""The upload and column-matching steps shared by the purchase and stock count imports."""

from __future__ import annotations

from forqen.i18n import tr

from typing import Any

import streamlit as st

from forqen.errors import ForqenError
from forqen.modules.inventory.importer import ImportKind, build_staging, fields_for, guess_mapping, missing_required, read_table, template_csv
from forqen.services.importing import DateFormat, SourceTable

from ...design.components import section_title


def upload_and_map(kind: ImportKind, *, key: str) -> tuple[Any, SourceTable, list[dict[str, Any]], DateFormat] | None:
    """Returns (uploaded file, table, staged rows, date format) once every required column is matched."""
    st.download_button(tr("inventory.upload.example_file", lower=kind.label.lower()), template_csv(kind), f"forqen-example-{kind.value}.csv", "text/csv",
                       icon=":material/download:", key=f"{key}_tpl",
                       help=tr("inventory.upload.the_columns_forqen_expects_with_rows"))  # fmt: skip
    uploaded = st.file_uploader(f"{kind.label} file", type=["csv", "xlsx"], key=f"{key}_file", help=tr("inventory.upload.csv_or_excel_up_to_10"))
    if uploaded is None:
        return None
    try:
        table = read_table(uploaded.getvalue(), uploaded.name)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return None
    section_title(tr("inventory.upload.match_your_columns"))
    guessed = guess_mapping(table.columns, kind)
    columns = [None, *table.columns]
    mapping: dict[str, str | None] = {}
    grid = st.columns(3)
    for i, f in enumerate(fields_for(kind)):
        mapping[f.key] = grid[i % 3].selectbox(
            f.label + (" *" if f.required else ""), columns, index=columns.index(guessed[f.key]),
            format_func=lambda c: str(tr("inventory.upload.not_in_file") if c is None else str(c)), key=f"{key}_map_{f.key}_{table.file_sha256[:8]}",
        )  # fmt: skip
    date_format = st.selectbox(tr("inventory.upload.date_format"), list(DateFormat), format_func=lambda d: str(d.label), key=f"{key}_datefmt")
    missing = missing_required(mapping, kind)
    if missing:
        st.warning(tr("inventory.upload.choose_a_column_for") + ", ".join(missing), icon=":material/warning:")
        return None
    return uploaded, table, build_staging(table, mapping), date_format
