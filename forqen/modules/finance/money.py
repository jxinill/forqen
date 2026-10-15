"""Money handling.

All amounts are stored and calculated as integer paise (1 rupee = 100 paise), so totals
never suffer floating-point rounding errors. Conversion to rupees happens only for display.
"""

from __future__ import annotations

from decimal import Decimal

# Shared money display and file amount parsing; re-exported here for Finance code.
from forqen.models.money import MAX_AMOUNT_PAISE, MINUS, PAISE_PER_RUPEE, format_inr, format_money, group_indian  # noqa: F401
from forqen.services.importing.amounts import parse_amount


def to_rupees(paise: int) -> float:
    """For charts only. Never use the result for further money calculations."""
    return paise / PAISE_PER_RUPEE


def rupees_to_paise(rupees: float | int | str | Decimal) -> int:
    """Convert a rupee value from a form input to paise."""
    return parse_amount(rupees)
