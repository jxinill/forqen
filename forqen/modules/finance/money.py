"""Money handling.

All amounts are stored and calculated as integer paise (1 rupee = 100 paise), so totals
never suffer floating-point rounding errors. Conversion to rupees happens only for display.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

# Parsing amounts from files is shared by every import; re-exported here for Finance code.
from forqen.services.importing.amounts import MAX_AMOUNT_PAISE, MINUS, PAISE_PER_RUPEE, parse_amount  # noqa: F401


def group_indian(digits: str) -> str:
    """'1234567' -> '12,34,567' (Indian digit grouping)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups) + "," + tail


def format_inr(paise: int, *, decimals: int = 0, symbol: str = "₹") -> str:
    """Format paise as Indian rupees, e.g. 12345678 -> '₹1,23,457' or '₹1,23,456.78'."""
    negative = paise < 0
    quantum = Decimal(1) if decimals == 0 else Decimal("0.01")
    rupees = (Decimal(abs(paise)) / PAISE_PER_RUPEE).quantize(quantum, rounding=ROUND_HALF_UP)
    whole, _, fraction = f"{rupees:f}".partition(".")
    text = f"{symbol}{group_indian(whole)}" + (f".{fraction}" if decimals else "")
    return f"{MINUS}{text}" if negative else text


def to_rupees(paise: int) -> float:
    """For charts only. Never use the result for further money calculations."""
    return paise / PAISE_PER_RUPEE


def rupees_to_paise(rupees: float | int | str | Decimal) -> int:
    """Convert a rupee value from a form input to paise."""
    return parse_amount(rupees)
