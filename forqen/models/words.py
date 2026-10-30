"""Amounts in words in the Indian numbering system (thousand, lakh, crore), as printed on invoices."""

from __future__ import annotations

_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen",
         "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen")  # fmt: skip
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _below_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_ONES[hundreds]} Hundred"] if hundreds else []
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def number_in_words(n: int) -> str:
    """'One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight' for 1,23,45,678; 'Zero' for 0."""
    if n == 0:
        return "Zero"
    if n < 0:
        return "Minus " + number_in_words(-n)
    crore, n = divmod(n, 1_00_00_000)
    lakh, n = divmod(n, 1_00_000)
    thousand, rest = divmod(n, 1_000)
    parts = []
    if crore:
        parts.append(f"{number_in_words(crore)} Crore")
    if lakh:
        parts.append(f"{_below_hundred(lakh)} Lakh")
    if thousand:
        parts.append(f"{_below_hundred(thousand)} Thousand")
    if rest:
        parts.append(_below_thousand(rest))
    return " ".join(parts)


def rupees_in_words(paise: int) -> str:
    """'Rupees One Lakh Twenty Thousand and Fifty Paise Only'."""
    rupees, p = divmod(abs(int(paise)), 100)
    text = f"Rupees {number_in_words(rupees)}" + (f" and {number_in_words(p)} Paise" if p else "") + " Only"
    return ("Minus " + text) if paise < 0 else text


__all__ = ["number_in_words", "rupees_in_words"]
