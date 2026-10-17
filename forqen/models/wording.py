"""Plain wording for counts in answers: "1 product has", "3 products have", never "product(s)"."""

from __future__ import annotations


def count_noun(n: int, singular: str, plural: str | None = None) -> str:
    """'1 product', '3 products', '0 products' ('1 tracked product', '2 stock counts')."""
    return f"{n:,} {singular if n == 1 else plural or singular + 's'}"


def agree(n: int, singular: str, plural: str) -> str:
    """The word that agrees with a count: agree(1, "is", "are") -> "is"."""
    return singular if n == 1 else plural


__all__ = ["agree", "count_noun"]
