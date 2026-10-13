"""Parsing dates typed in files, in Indian (day first), US (month first) or year-first order."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from .text import clean_text


class DateFormat(StrEnum):
    DAY_FIRST = "day_first"
    MONTH_FIRST = "month_first"
    YEAR_FIRST = "year_first"

    @property
    def label(self) -> str:
        return {
            "day_first": "DD/MM/YYYY (Indian style)",
            "month_first": "MM/DD/YYYY (US style)",
            "year_first": "YYYY/MM/DD",
        }[self.value]


_ALWAYS_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
_DATE_FORMATS = {
    DateFormat.DAY_FIRST: ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%d-%b-%Y",
                           "%d %b %Y", "%d-%b-%y", "%d %B %Y", "%d-%B-%Y"),
    DateFormat.MONTH_FIRST: ("%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%b %d %Y", "%b %d, %Y", "%B %d, %Y"),
    DateFormat.YEAR_FIRST: ("%Y/%m/%d", "%Y.%m.%d"),
}  # fmt: skip


def parse_date(value: Any, date_format: DateFormat = DateFormat.DAY_FIRST) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = clean_text(value)
    if not text:
        raise ValueError("Date is missing.")
    for pattern in (*_ALWAYS_FORMATS, *_DATE_FORMATS[date_format]):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"“{text}” is not a valid date in {date_format.label} format.")



__all__ = ["DateFormat", "parse_date"]
