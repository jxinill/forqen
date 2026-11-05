"""Currencies and consistent display precision for metric results.

Precision rules: money as in forqen.models.money (one precision per view: paise if any figure has paise) · percentages 2 decimals · multiples and ratios 2 decimals ·
days and months 1 decimal · units 2 decimals · counts whole numbers.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from forqen.models.money import record_exact, round_half_up, to_paise, view_decimals

from ..money import MINUS, group_indian


@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    name: str
    indian_grouping: bool = False


CURRENCIES: dict[str, Currency] = {
    "INR": Currency("INR", "₹", lt("finance.metrics.formatting.indian_rupee"), indian_grouping=True),
    "USD": Currency("USD", "$", lt("finance.metrics.formatting.us_dollar")),
    "EUR": Currency("EUR", "€", lt("finance.metrics.formatting.euro")),
    "GBP": Currency("GBP", "£", lt("finance.metrics.formatting.british_pound")),
    "AED": Currency("AED", "AED ", lt("finance.metrics.formatting.uae_dirham")),
    "SGD": Currency("SGD", "S$", lt("finance.metrics.formatting.singapore_dollar")),
}
DEFAULT_CURRENCY = "INR"


class Unit(StrEnum):
    MONEY = "money"
    PERCENT = "percent"
    MULTIPLE = "multiple"  # e.g. ROAS 3.50x
    RATIO = "ratio"  # e.g. current ratio 1.75
    DAYS = "days"
    MONTHS = "months"
    UNITS = "units"
    COUNT = "count"

    @property
    def label(self) -> str:
        return {
            "money": tr("finance.metrics.formatting.amount"), "percent": tr("finance.metrics.formatting.percentage"), "multiple": tr("finance.metrics.formatting.multiple_x"), "ratio": tr("finance.metrics.formatting.ratio"),
            "days": tr("finance.metrics.formatting.days"), "months": tr("finance.metrics.formatting.months"), "units": tr("finance.metrics.formatting.units"), "count": tr("finance.metrics.formatting.count"),
        }[self.value]  # fmt: skip


def quantize(value: Decimal, places: int) -> Decimal:
    return round_half_up(value, places)  # the shared rule (forqen/models/money.py)


def _grouped(value: Decimal, places: int, indian: bool) -> str:
    text = f"{quantize(abs(value), places):f}"
    whole, _, fraction = text.partition(".")
    whole = group_indian(whole) if indian else f"{int(whole):,}"
    return whole + (f".{fraction}" if fraction else "")


class Formatter:
    def __init__(self, currency: str = DEFAULT_CURRENCY) -> None:
        if currency not in CURRENCIES:
            raise ValueError(tr("finance.metrics.formatting.unsupported_currency", currency=currency))
        self.currency = CURRENCIES[currency]

    def money(self, value: Decimal | int) -> str:
        """At the current money view's precision (forqen.models.money): with paise if any amount shown with it has
        paise, else whole units. A figure on its own is a view of one."""
        value = Decimal(value)
        places = view_decimals(to_paise(value))
        text = f"{self.currency.symbol}{_grouped(value, places, self.currency.indian_grouping)}"
        return f"{MINUS}{text}" if quantize(value, places) < 0 else text

    def number(self, value: Decimal | int, places: int = 2) -> str:
        value = Decimal(value)
        text = _grouped(value, places, self.currency.indian_grouping)
        return record_exact("number", value, f"{MINUS}{text}" if quantize(value, places) < 0 else text)

    def pct(self, value: Decimal) -> str:
        return record_exact("percent", value, f"{self.number(value, 2)}%")

    def value(self, value: Decimal, unit: Unit) -> str:
        match unit:
            case Unit.MONEY:
                return self.money(value)
            case Unit.PERCENT:
                return self.pct(value)
            case Unit.MULTIPLE:
                return f"{self.number(value, 2)}x"
            case Unit.RATIO:
                return self.number(value, 2)
            case Unit.DAYS:
                return tr("finance.metrics.formatting.days", count=self.number(value, 1))
            case Unit.MONTHS:
                return tr("finance.metrics.formatting.months", count=self.number(value, 1))
            case Unit.UNITS:
                return tr("finance.metrics.formatting.units", count=self.number(value, 2))
            case Unit.COUNT:
                return self.number(value, 0)
        raise ValueError(unit)
