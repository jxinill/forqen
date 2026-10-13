"""Money as integer paise (1 rupee = 100 paise) and its display in Indian rupees. Shared by every module and the
assistant core, so all figures are formatted the same way."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

PAISE_PER_RUPEE = 100
MAX_AMOUNT_PAISE = 10**15  # ₹10 lakh crore — far above any SMB transaction; guards against typos
MINUS = "−"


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


def shared_decimals(amounts) -> int:
    """Decimal places for a set of figures shown together (a reconciliation, a difference and its two sides): 2 when
    any of them has paise, else 0. Rounding each figure to rupees separately can make a displayed total differ from the
    sum of its displayed parts (₹10.50 − ₹5.00 shown as ₹11 − ₹5 = ₹5 instead of ₹6), so the set is shown with paise."""
    return 2 if any(int(a) % PAISE_PER_RUPEE for a in amounts) else 0


__all__ = ["MAX_AMOUNT_PAISE", "MINUS", "PAISE_PER_RUPEE", "format_inr", "group_indian", "shared_decimals"]
