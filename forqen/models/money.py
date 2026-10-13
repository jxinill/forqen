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


__all__ = [
    "MAX_AMOUNT_PAISE", "MINUS", "PAISE_PER_RUPEE", "as_one_view", "format_inr", "format_money", "group_indian", "money_view",
    "no_view", "one_view", "shared_decimals", "to_paise", "view_decimals",
]  # fmt: skip
