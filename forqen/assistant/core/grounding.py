"""Grounding check: every figure in an AI answer should come from the verified tool results
(or from the user's own message). Figures that cannot be matched are reported to the user.

Matching tolerates formatting and rounding: ₹1,23,456.78 matches "₹1,23,457", "123456.78" and
"₹1.23 lakh". Small plain numbers (≤ 31) and years are ignored as they are usually dates or counts
of things like months.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

_NUMBER = re.compile(
    r"(?P<sign>[−-])?\s?(?P<cur>₹|rs\.?\s?|inr\s?)?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|lakh|lac|crore|cr\b|k\b)?",
    re.IGNORECASE,
)
_MULTIPLIER = {"lakh": Decimal(100_000), "lac": Decimal(100_000), "crore": Decimal(10_000_000), "cr": Decimal(10_000_000),
               "k": Decimal(1_000)}  # fmt: skip


def _numbers(text: str) -> list[tuple[str, Decimal, bool]]:
    """(raw text, value, is_significant) for each number in text."""
    found = []
    for m in _NUMBER.finditer(text or ""):
        try:
            value = Decimal(m.group("num").replace(",", ""))
        except InvalidOperation:
            continue
        unit = (m.group("unit") or "").lower()
        if unit in _MULTIPLIER:
            value *= _MULTIPLIER[unit]
        if m.group("sign"):
            value = -value
        money_or_pct = bool(m.group("cur")) or unit == "%" or unit in _MULTIPLIER
        plain = abs(value)
        is_year = not money_or_pct and plain == plain.to_integral_value() and 1900 <= plain <= 2100
        significant = money_or_pct or (plain > 31 and not is_year)
        found.append((m.group(0).strip(), value, significant))
    return found


def _close(a: Decimal, b: Decimal) -> bool:
    if a == b:
        return True
    a, b = abs(a), abs(b)
    if b == 0:
        return a == 0
    if abs(a - b) <= Decimal("0.5"):  # rounding to whole rupees / one decimal place
        return True
    return abs(a - b) / b <= Decimal("0.006")  # "₹1.23 lakh" style rounding


def unverified_figures(answer: str, verified_texts: Iterable[str]) -> list[str]:
    allowed = [value for text in verified_texts for _, value, _ in _numbers(text)]
    problems = []
    for raw, value, significant in _numbers(answer):
        if not significant:
            continue
        if not any(_close(value, ok) for ok in allowed) and raw not in problems:
            problems.append(raw)
    return problems
