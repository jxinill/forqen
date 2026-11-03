"""Reading CSV and Excel (.xlsx) files into tables, shared by every import (Finance, Sales).

Uploaded files are parsed in memory as data and never written to disk or executed.
"""

from __future__ import annotations

from forqen.i18n import tr

import csv
import hashlib
import io
import logging
import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from forqen.errors import ValidationError

from .text import clean_text
from .uploads import validate_upload

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 10_000
SUPPORTED_EXTENSIONS = (".csv", ".xlsx")


@dataclass(frozen=True)
class SourceTable:
    frame: pd.DataFrame
    file_name: str
    file_sha256: str
    sheet_names: tuple[str, ...] = ()
    sheet: str | None = None

    @property
    def columns(self) -> list[str]:
        return list(self.frame.columns)


def _is_blank(value: Any) -> bool:
    if value is None or value is pd.NaT:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationError(tr("services.importing.tables.the_file_s_text_encoding_is"))


def _read_csv(data: bytes) -> pd.DataFrame:
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, sep=delimiter, skip_blank_lines=True)


def _tidy(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame.columns = [clean_text(c) or tr("services.importing.tables.column", value=i + 1) for i, c in enumerate(frame.columns)]
    if all(str(c).startswith(("Unnamed", "Column ")) for c in frame.columns):
        raise ValidationError(tr("services.importing.tables.the_first_row_of_the_file"))
    blank_rows = frame.apply(lambda row: all(_is_blank(v) for v in row), axis=1)
    frame = frame.loc[~blank_rows]
    empty_cols = [c for c in frame.columns if str(c).startswith("Unnamed") and frame[c].map(_is_blank).all()]
    return frame.drop(columns=empty_cols)


def read_table(data: bytes, file_name: str, sheet: str | None = None) -> SourceTable:
    if not data:
        raise ValidationError(tr("services.importing.tables.the_file_is_empty"))
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError(tr("services.importing.tables.the_file_is_larger_than_mb", value=MAX_FILE_BYTES // (1024 * 1024)))
    extension = Path(file_name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValidationError(tr("services.importing.tables.upload_a_csv_or_xlsx_file"))
    validate_upload(file_name, data)  # content matches the name; an Excel file's unpacked size is checked before opening

    sheet_names: tuple[str, ...] = ()
    try:
        if extension == ".csv":
            frame = _read_csv(data)
        else:
            book = pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
            sheet_names = tuple(str(s) for s in book.sheet_names)
            sheet = sheet if sheet in sheet_names else sheet_names[0]
            frame = book.parse(sheet, dtype=object)
    except ValidationError:
        raise
    except Exception as exc:  # pandas/openpyxl raise many exception types for malformed files
        logger.warning("Could not read uploaded file %r: %s", file_name, exc)
        raise ValidationError(tr("services.importing.tables.this_file_could_not_be_read")) from None

    frame = _tidy(frame)
    if frame.empty:
        raise ValidationError(tr("services.importing.tables.no_data_rows_were_found_in"))
    if len(frame) > MAX_ROWS:
        raise ValidationError(tr("services.importing.tables.the_file_has_rows_the_limit", frame=len(frame), MAX_ROWS=MAX_ROWS))
    return SourceTable(frame, file_name, hashlib.sha256(data).hexdigest(), sheet_names, sheet)



def cell_text(value: Any) -> str:
    """Convert a cell to the text shown in the review table."""
    if _is_blank(value):
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(Decimal(str(value)).normalize(), "f")
    return str(value).strip()



__all__ = ["MAX_FILE_BYTES", "MAX_ROWS", "SUPPORTED_EXTENSIONS", "SourceTable", "cell_text", "read_table"]
