"""Grounding check: every figure in an AI answer should come from the verified tool results
(or from the user's own message). Figures that cannot be matched are reported to the user.

A figure passes only if a real figure, rounded to exactly the precision the figure is written in, equals it:

* written in lakh, crore or thousand ("₹9.86 lakh", "₹1.2 crore", "₹45k"): a real amount converted to that unit and
  rounded to the written number of decimals equals it ("₹9.9 lakh" and "₹9.86 lakh" pass for ₹9,85,875; "₹9.8 lakh"
  does not);
* written in whole rupees ("₹9,87,654"): a real amount rounded to the rupee equals it ("₹3,64,446" passes for
  ₹3,64,445.50; "₹9,87,654" does not pass for ₹9,85,875, however close);
* written with paise ("₹3,64,445.50"): a real amount equals it exactly;
* percentages ("34.2%", "34%"): a real percentage rounded to the written number of decimals equals it.

The real figures are the exact values behind a tool's output, never its rounded display text: the exact percentage
or ratio recorded while the tool formatted it (ToolResult.exact), the typed amount of every fact, and the money and
whole numbers shown (money is shown exactly: whole rupees only when no amount in the output has paise). Figures in the
user's own message count as written.

Signs are not compared ("a loss of ₹2,51,082" matches −₹2,51,082). Small plain numbers (≤ 31) and years are ignored
as they are usually dates or counts of things like months.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .contracts import ToolResult

_NUMBER = re.compile(
    r"(?P<sign>[−-])?\s?(?P<cur>₹|rs\.?\s?|inr\s?)?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|lakh|lac|crore|cr\b|k\b)?",
    re.IGNORECASE,
)
_MULTIPLIER = {"lakh": Decimal(100_000), "lac": Decimal(100_000), "crore": Decimal(10_000_000), "cr": Decimal(10_000_000),
               "k": Decimal(1_000)}  # fmt: skip


@dataclass(frozen=True)
class _Figure:
    raw: str
    written: Decimal  # as written, in its own unit (lakh, %, rupees), without sign
    unit: str  # "", "%", or a multiplier unit
    decimals: int  # how many decimals were written
    significant: bool
    money: bool = False  # written with a currency sign

    @property
    def is_percent(self) -> bool:
        return self.unit == "%"

    @property
    def amount(self) -> Decimal:
        """The value in rupees (or the plain number), without sign."""
        return self.written * _MULTIPLIER.get(self.unit, Decimal(1))


def _numbers(text: str) -> list[_Figure]:
    found = []
    for m in _NUMBER.finditer(text or ""):
        digits = m.group("num").replace(",", "")
        try:
            written = Decimal(digits)
        except InvalidOperation:
            continue
        unit = (m.group("unit") or "").lower()
        decimals = len(digits.split(".", 1)[1]) if "." in digits else 0
        money_or_pct = bool(m.group("cur")) or unit == "%" or unit in _MULTIPLIER
        plain = written * _MULTIPLIER.get(unit, Decimal(1))
        is_year = not money_or_pct and plain == plain.to_integral_value() and 1900 <= plain <= 2100
        significant = money_or_pct or (plain > 31 and not is_year)
        found.append(_Figure(m.group(0).strip(), written, unit, decimals, significant, bool(m.group("cur"))))
    return found


def _rounded(value: Decimal, decimals: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def _exact(value: Decimal, unit: str = "") -> _Figure:
    return _Figure(str(value), abs(value), unit, 0, True)


def _real_figures(result: ToolResult) -> list[_Figure]:
    """The exact figures behind one tool output (see the module docstring)."""
    real = [_exact(value, "%" if kind == "percent" else "") for kind, value, _shown in result.exact]
    for fact in result.facts:
        if fact.amount is None:
            continue
        if fact.unit == "paise":
            real.append(_exact(Decimal(fact.amount) / 100))
        elif fact.unit == "percent":
            real.append(_exact(Decimal(fact.amount), "%"))
        else:
            real.append(_exact(Decimal(fact.amount)))
    # Shown money and whole numbers are exact; shown percentages, lakh figures and decimals are rounded, so not used.
    real += [f for f in _numbers(result.as_text()) if not f.is_percent and f.unit not in _MULTIPLIER
             and (f.decimals == 0 or f.money)]  # fmt: skip
    return real


def _matches(figure: _Figure, real: _Figure) -> bool:
    """Does `figure`, as written, equal the real figure rounded half up to the precision it is written in?"""
    if figure.is_percent != real.is_percent:
        return False
    if figure.is_percent:
        return _rounded(real.written, figure.decimals) == figure.written
    if figure.unit in _MULTIPLIER:  # "₹9.86 lakh": the real amount in lakh, rounded to the written decimals
        return _rounded(real.amount / _MULTIPLIER[figure.unit], figure.decimals) == figure.written
    # "₹9,85,875" (to the rupee), "₹3,64,445.50" (to the paisa: exact, as real money has at most two decimals), "39.6"
    return _rounded(real.amount, figure.decimals) == figure.written


def unverified_figures(answer: str, verified: Iterable[ToolResult | str], *, user_texts: Iterable[str] = ()) -> list[str]:
    """Significant figures in `answer` that no real figure supports. `verified` holds tool results (their exact values
    are used) or texts whose figures count as written; `user_texts` are the user's own messages."""
    allowed: list[_Figure] = []
    for item in verified:
        allowed += _numbers(item) if isinstance(item, str) else _real_figures(item)
    for text in user_texts:
        allowed += _numbers(text)
    problems = []
    for figure in _numbers(answer):
        if not figure.significant:
            continue
        if not any(_matches(figure, real) for real in allowed) and figure.raw not in problems:
            problems.append(figure.raw)
    return problems
