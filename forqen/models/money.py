"""Money as integer paise (1 rupee = 100 paise) and its display in Indian rupees. Shared by every module and the
assistant core, so all figures are formatted the same way."""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TypeVar

T = TypeVar("T")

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


# ------------------------------------------------------------------ the display rule
#
# Figures shown together in one view (a table, a card group, a tool output, an assistant answer) use ONE precision:
# with paise if any of them has paise, otherwise whole rupees. Figures are never rounded separately and then shown next
# to a figure computed from their exact values (₹10.50 − ₹5.00 shown as ₹11 − ₹5 = ₹5.50 → "₹6").
#
# * format_money(paise) formats at the current view's precision. Outside a view, a figure is a view of one.
# * money_view(amounts) declares a view whose amounts are known up front (pages: every amount the view shows).
# * one_view(build) builds a view whose amounts are known only while building (tool outputs): it builds once in whole
#   rupees while recording every amount formatted, and builds again with paise if any had paise. `build` must have no
#   side effects. `minimum=2` forces paise (an assistant answer where another output already has paise).


def shared_decimals(amounts: Iterable[int]) -> int:
    """Decimal places for a set of paise amounts shown together: 2 when any has paise, else 0."""
    return 2 if any(int(a) % PAISE_PER_RUPEE for a in amounts) else 0


def to_paise(rupees: Decimal | int) -> int:
    """Rupees (Decimal) to whole paise, rounding half up: Decimal('12.345') -> 1235."""
    return int((Decimal(rupees) * PAISE_PER_RUPEE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass
class _View:
    decimals: int
    seen: list[int] | None = None  # amounts formatted while recording (first pass of one_view)


_VIEW: ContextVar[_View | None] = ContextVar("forqen_money_view", default=None)


def view_decimals(paise: int) -> int:
    """The precision for this amount in the current view (recording it if the view is still being measured)."""
    view = _VIEW.get()
    if view is None:
        return shared_decimals((paise,))
    if view.seen is not None:
        view.seen.append(int(paise))
    return view.decimals


def format_money(paise: int, *, signed: bool = False, symbol: str = "₹") -> str:
    """Format paise at the current view's shared precision; `signed` adds "+" to positive amounts."""
    text = format_inr(int(paise), decimals=view_decimals(paise), symbol=symbol)
    return f"+{text}" if signed and paise > 0 else text


@contextmanager
def money_view(amounts: Iterable[int], *, minimum: int = 0) -> Iterator[int]:
    """Every format_money call inside uses one precision, decided by `amounts` (all the paise amounts the view shows)."""
    decimals = max(shared_decimals(amounts), minimum)
    token = _VIEW.set(_View(decimals))
    try:
        yield decimals
    finally:
        _VIEW.reset(token)


def one_view(build: Callable[[], T], *, minimum: int = 0) -> tuple[T, int]:
    """Build a view whose amounts are found while building; returns (output, decimals used). See the rule above.
    Inside another view being built, this joins it (its amounts are part of the outer view)."""
    outer = _VIEW.get()
    if outer is not None:
        return build(), outer.decimals
    if minimum < 2:
        measuring = _View(0, seen=[])
        token = _VIEW.set(measuring)
        try:
            output = build()
        finally:
            _VIEW.reset(token)
        if shared_decimals(measuring.seen) == 0:
            return output, 0
    token = _VIEW.set(_View(2))
    try:
        return build(), 2
    finally:
        _VIEW.reset(token)


def as_one_view(function: Callable[..., T]) -> Callable[..., T]:
    """Decorator: the function's output (a chart, a list of insights) is one money view. The function must be pure."""

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        return one_view(lambda: function(*args, **kwargs))[0]

    return wrapper


@contextmanager
def no_view() -> Iterator[None]:
    """Format inside as if no view were active (for work whose figures are not shown in the surrounding view)."""
    token = _VIEW.set(None)
    try:
        yield
    finally:
        _VIEW.reset(token)


# ------------------------------------------------------------------ percentages, ratios and plain amounts
#
# Every percentage (margin, growth, share, change) and ratio is computed as an exact Decimal from integer paise or
# Decimal quantities, and shown through format_percent / format_number, which round half up (16.25% -> "16.3%"; Python's
# float formatting would show "16.2%"). Nothing else in the app may format money or percentages with float formatting
# or round() (tests/test_architecture.py). While a tool runs, every exact value formatted is recorded with the text it
# was shown as, so the assistant's grounding check can compare figures the AI writes with the exact values behind the
# figures the tool shows, not with the rounded text.

Exact = tuple[str, Decimal, str]  # ("percent" | "number", exact value, the text it was shown as)
_EXACT: ContextVar[list[Exact] | None] = ContextVar("forqen_exact_values", default=None)


def round_half_up(value: Decimal | int, decimals: int = 0) -> Decimal:
    return Decimal(value).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def percent(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    """part as a percentage of whole, exact (not rounded). None when whole is zero."""
    return None if not whole else Decimal(part) * 100 / Decimal(whole)


def change_percent(current: int | Decimal, previous: int | Decimal) -> Decimal | None:
    """Change from previous to current in percent, exact. None when there is nothing positive to compare with."""
    return None if previous <= 0 else (Decimal(current) - Decimal(previous)) * 100 / Decimal(previous)


def ratio(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return None if not whole else Decimal(part) / Decimal(whole)


def divide_paise(total: int, count: int) -> int:
    """An average in whole paise, rounded half up (never Python's round(), which rounds half to even)."""
    return int(round_half_up(Decimal(total) / Decimal(count))) if count else 0


def record_exact(kind: str, value: Decimal | int, shown: str) -> str:
    """Note the exact value behind a figure shown rounded as `shown` (for formatters with their own layout); returns
    `shown`."""
    collector = _EXACT.get()
    if collector is not None:
        collector.append((kind, Decimal(value), shown))
    return shown


def _decimal_text(value: Decimal, decimals: int, signed: bool) -> str:
    text = f"{round_half_up(value, decimals):f}"
    return f"+{text}" if signed and not text.startswith("-") else text


def format_percent(value: Decimal | int, decimals: int = 1, *, signed: bool = False) -> str:
    """'16.3%' for Decimal('16.25'): rounded half up to `decimals`; `signed` adds "+" to non-negative values."""
    return record_exact("percent", value, _decimal_text(Decimal(value), decimals, signed) + "%")


def format_number(value: Decimal | int, decimals: int = 1, *, signed: bool = False) -> str:
    """A plain number such as a ratio ('39.6' for 39.63), rounded half up."""
    return record_exact("number", value, _decimal_text(Decimal(value), decimals, signed))


def rupees_text(paise: int) -> str:
    """Plain rupees with two decimals and no grouping or symbol ('1818.75'), for messages and CSV values."""
    return f"{Decimal(int(paise)) / PAISE_PER_RUPEE:.2f}"  # exact: paise always have at most two decimals


@contextmanager
def exact_values() -> Iterator[list[Exact]]:
    """Collect the exact value of every percentage and number formatted inside (also passed on to an outer collector)."""
    outer = _EXACT.get()
    collected: list[Exact] = []
    token = _EXACT.set(collected)
    try:
        yield collected
    finally:
        _EXACT.reset(token)
        if outer is not None:
            outer.extend(collected)


__all__ = [
    "MAX_AMOUNT_PAISE", "MINUS", "PAISE_PER_RUPEE", "Exact", "as_one_view", "change_percent", "divide_paise", "exact_values",
    "format_inr", "format_money", "format_number", "format_percent", "group_indian", "money_view", "no_view", "one_view",
    "percent", "ratio", "record_exact", "round_half_up", "rupees_text", "shared_decimals", "to_paise", "view_decimals",
]  # fmt: skip
