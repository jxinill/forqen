"""Shared file reading for every import (Finance transactions, Finance documents, Sales orders).

    text.py     clean_text for values read from files
    tables.py   CSV / Excel (.xlsx) into a table, cell text
    dates.py    date formats and parse_date
    amounts.py  money amounts into integer paise
    uploads.py  upload validation (extension and content signature) and PDF text
"""

from .amounts import parse_amount
from .dates import DateFormat, parse_date
from .tables import MAX_FILE_BYTES, MAX_ROWS, SUPPORTED_EXTENSIONS, SourceTable, cell_text, read_table
from .text import clean_text
from .uploads import read_pdf_text, validate_upload

__all__ = [
    "MAX_FILE_BYTES", "MAX_ROWS", "SUPPORTED_EXTENSIONS", "DateFormat", "SourceTable", "cell_text", "clean_text",
    "parse_amount", "parse_date", "read_pdf_text", "read_table", "validate_upload",
]  # fmt: skip
