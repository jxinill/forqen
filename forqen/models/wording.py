"""Plain wording for counts in answers: "1 product has", "3 products have", never "product(s)"."""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, current_language, from_english


def count_noun(n: int, singular: str, plural: str | None = None) -> str:
    """'1 product', '3 products', '0 products' ('1 tracked product', '2 stock counts')."""
    return f"{n:,} {singular if n == 1 else plural or singular + 's'}"


def agree(n: int, singular: str, plural: str) -> str:
    """The word that agrees with a count: agree(1, "is", "are") -> "is"."""
    return singular if n == 1 else plural


_UNIT_PLURALS = {"kg": "kg", "g": "g", "ml": "ml", "dozen": "dozen", "box": "boxes"}


def quantity_noun(quantity: str, unit: str) -> str:
    """A quantity as shown, with its unit agreeing: '1 piece', '5 pieces', '2.5 litres', '6.2 kg', '2 boxes'."""
    if not unit:
        return quantity
    if current_language() != DEFAULT_LANGUAGE:  # Hindi and Gujarati say "5 पीस"
        return f"{quantity} {from_english(unit)}"
    return f"{quantity} {unit if quantity in ('1', '-1') else _UNIT_PLURALS.get(unit, unit + 's')}"


__all__ = ["agree", "count_noun", "quantity_noun"]
