"""Parsing money amounts typed in files into integer paise (no floating-point rounding)."""

from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

PAISE_PER_RUPEE = 100
MAX_AMOUNT_PAISE = 10**15  # ₹10 lakh crore — far above any SMB transaction; guards against typos
MINUS = "−"

_CURRENCY_TOKENS = re.compile(r"(?i)₹|\brs\.?|\binr")
_NUMBER = re.compile(r"\d+(\.\d+)?|\.\d+")
_EMPTY_TOKENS = {"", "nan", "none", "null", "-", "n/a", "na"}



def parse_amount(value: Any) -> int:
    """Parse a user-supplied amount into signed paise.

    Accepts numbers and text such as "1,23,456.50", "₹ 500", "Rs. 2,000", "-750" and
    accounting-style negatives "(1,200)". Raises ValueError with a readable message.
    """
    if value is None or isinstance(value, bool):
        raise ValueError("Amount is missing.")
    if isinstance(value, float) and math.isnan(value):
        raise ValueError("Amount is missing.")

    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
    else:
        original = str(value).strip()
        text = original.replace(" ", " ")
        if text.lower() in _EMPTY_TOKENS:
            raise ValueError("Amount is missing.")
        negative = False
        if text.startswith("(") and text.endswith(")"):
            negative, text = True, text[1:-1]
        text = _CURRENCY_TOKENS.sub("", text).replace(",", "").replace(" ", "")
        if text.startswith(("-", MINUS)):
            negative, text = not negative, text[1:]
        elif text.startswith("+"):
            text = text[1:]
        if not _NUMBER.fullmatch(text):
            raise ValueError(f"“{original}” is not a valid amount.")
        number = Decimal(text)
        if negative:
            number = -number

    try:
        paise = int((number * PAISE_PER_RUPEE).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("Amount is not a valid number.") from None
    if abs(paise) > MAX_AMOUNT_PAISE:
        raise ValueError("Amount is too large.")
    return paise



__all__ = ["MAX_AMOUNT_PAISE", "MINUS", "PAISE_PER_RUPEE", "parse_amount"]
