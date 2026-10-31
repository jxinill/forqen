"""Spreadsheet cells that never run as formulas (CSV injection). Used by the business export (forqen/data_control.py)
and the CA pack workbook (forqen/modules/finance/ca_pack_files.py).

Text starting with =, +, -, @, a tab or a carriage return is what Excel, LibreOffice and Google Sheets may run as a
formula; such text gets a leading apostrophe. Numbers stay numbers, including negative ones, so sums still work.
"""

from __future__ import annotations

import re
from decimal import Decimal

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
NUMBER = re.compile(r"-?\d+(\.\d+)?")  # a plain number (no exponent, no sign other than minus)


def safe_text(text: str) -> str:
    """Text for a text cell: a leading apostrophe when a spreadsheet could read it as a formula."""
    return "'" + text if text.startswith(FORMULA_STARTS) else text


def safe_cell(value: object) -> str:
    """A CSV cell value that a spreadsheet will not run as a formula. Numbers (amounts, quantities, percentages) stay
    plain numbers, including negative ones, so sums work; only text starting with =, +, -, @, a tab or a carriage return
    gets a leading apostrophe."""
    if value is None:
        return ""
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        return format(value, "f") if isinstance(value, Decimal) else str(value)
    text = str(value)
    if NUMBER.fullmatch(text):  # a number stored as text, e.g. a quantity of "-2.5": a number, never a formula
        return text
    return safe_text(text)


__all__ = ["FORMULA_STARTS", "NUMBER", "safe_cell", "safe_text"]
