"""A date for a printed document: the month's name in the current language."""

from __future__ import annotations

from datetime import date

from forqen.i18n import DEFAULT_LANGUAGE, current_language, tr


def long_date(day: date) -> str:
    """'05 Nov 2026' in English (as printed so far), '05 नवंबर 2026' and '05 નવેમ્બર 2026'."""
    if current_language() == DEFAULT_LANGUAGE:
        return f"{day:%d %b %Y}"
    return f"{day.day:02d} {tr(f'dates.month_{day.month}')} {day.year}"


def short_date(day: date) -> str:
    """'4 Nov' in English, '4 नवंबर' and '4 નવેમ્બર': a day this year, on screen."""
    if current_language() == DEFAULT_LANGUAGE:
        return f"{day.day} {day:%b}"
    return f"{day.day} {tr(f'dates.month_{day.month}')}"


def long_month(day: date) -> str:
    """'November 2026', 'नवंबर 2026'."""
    return f"{tr(f'dates.month_{day.month}')} {day.year}"


__all__ = ["long_date", "long_month", "short_date"]
