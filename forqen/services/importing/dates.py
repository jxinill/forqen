"""Parsing dates typed in files, in Indian (day first), US (month first) or year-first order."""

from __future__ import annotations

from forqen.i18n import tr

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
            "day_first": tr("services.importing.dates.dd_mm_yyyy_indian_style"),
            "month_first": tr("services.importing.dates.mm_dd_yyyy_us_style"),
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
        raise ValueError(tr("services.importing.dates.date_is_missing"))
    for pattern in (*_ALWAYS_FORMATS, *_DATE_FORMATS[date_format]):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(tr("services.importing.dates.is_not_a_valid_date_in", text=text, label=date_format.label))



__all__ = ["DateFormat", "parse_date"]
