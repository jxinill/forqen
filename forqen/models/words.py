"""Amounts in words in the Indian numbering system (thousand, lakh, crore), as printed on invoices."""

from __future__ import annotations

from forqen.i18n import lt, tr

_ONES = ("", lt("models.words.one"), lt("models.words.two"), lt("models.words.three"), lt("models.words.four"), lt("models.words.five"), lt("models.words.six"), lt("models.words.seven"), lt("models.words.eight"), lt("models.words.nine"), lt("models.words.ten"), lt("models.words.eleven"), lt("models.words.twelve"), lt("models.words.thirteen"), lt("models.words.fourteen"),
         lt("models.words.fifteen"), lt("models.words.sixteen"), lt("models.words.seventeen"), lt("models.words.eighteen"), lt("models.words.nineteen"))  # fmt: skip
_TENS = ("", "", lt("models.words.twenty"), lt("models.words.thirty"), lt("models.words.forty"), lt("models.words.fifty"), lt("models.words.sixty"), lt("models.words.seventy"), lt("models.words.eighty"), lt("models.words.ninety"))


def _below_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [tr("models.words.hundred", ONES=_ONES[hundreds])] if hundreds else []
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def number_in_words(n: int) -> str:
    """'One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight' for 1,23,45,678; 'Zero' for 0."""
    if n == 0:
        return tr("models.words.zero")
    if n < 0:
        return tr("models.words.minus") + number_in_words(-n)
    crore, n = divmod(n, 1_00_00_000)
    lakh, n = divmod(n, 1_00_000)
    thousand, rest = divmod(n, 1_000)
    parts = []
    if crore:
        parts.append(tr("models.words.crore", crore=number_in_words(crore)))
    if lakh:
        parts.append(tr("models.words.lakh", lakh=_below_hundred(lakh)))
    if thousand:
        parts.append(tr("models.words.thousand", thousand=_below_hundred(thousand)))
    if rest:
        parts.append(_below_thousand(rest))
    return " ".join(parts)


def rupees_in_words(paise: int) -> str:
    """'Rupees One Lakh Twenty Thousand and Fifty Paise Only'."""
    rupees, p = divmod(abs(int(paise)), 100)
    text = tr("models.words.rupees", rupees=number_in_words(rupees)) + (tr("models.words.and_paise", p=number_in_words(p)) if p else "") + tr("models.words.only")
    return (tr("models.words.minus") + text) if paise < 0 else text


__all__ = ["number_in_words", "rupees_in_words"]
