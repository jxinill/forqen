"""Named reporting periods, resolved against today's date. Indian financial year: 1 April – 31 March."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from forqen.errors import ValidationError


class PeriodName(StrEnum):
    THIS_MONTH = "this_month"
    LAST_MONTH = "last_month"
    LAST_3_MONTHS = "last_3_months"
    LAST_6_MONTHS = "last_6_months"
    THIS_FINANCIAL_YEAR = "this_financial_year"
    LAST_FINANCIAL_YEAR = "last_financial_year"
    ALL = "all"
    CUSTOM = "custom"


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date | None
    label: str
    note: str = ""

    def describe(self) -> str:
        if self.start and self.end:
            text = f"{self.label} ({self.start:%d %b %Y} – {self.end:%d %b %Y})"
        else:
            text = self.label
        return f"{text}; {self.note}" if self.note else text


def month_start(d: date) -> date:
    return d.replace(day=1)


def previous_month(d: date) -> date:
    return month_start(month_start(d) - timedelta(days=1))


def month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _months_back(d: date, n: int) -> date:
    start = month_start(d)
    for _ in range(n):
        start = previous_month(start)
    return start


def financial_year_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def resolve_period(name: str | None, today: date, start: str | None = None, end: str | None = None) -> Period:
    try:
        period = PeriodName(name or PeriodName.ALL)
    except ValueError:
        raise ValidationError(f"Unknown period “{name}”.") from None

    match period:
        case PeriodName.THIS_MONTH:
            return Period(month_start(today), today, today.strftime("This month, %B %Y"), "month still in progress")
        case PeriodName.LAST_MONTH:
            first = previous_month(today)
            return Period(first, month_end(first), first.strftime("Last month, %B %Y"))
        case PeriodName.LAST_3_MONTHS | PeriodName.LAST_6_MONTHS:
            n = 3 if period is PeriodName.LAST_3_MONTHS else 6
            first = _months_back(today, n)
            return Period(first, month_end(previous_month(today)), f"Last {n} complete months")
        case PeriodName.THIS_FINANCIAL_YEAR:
            fy = financial_year_start(today)
            return Period(fy, today, f"Financial year {fy.year}–{str(fy.year + 1)[-2:]} to date", "year still in progress")
        case PeriodName.LAST_FINANCIAL_YEAR:
            fy = date(financial_year_start(today).year - 1, 4, 1)
            return Period(fy, date(fy.year + 1, 3, 31), f"Financial year {fy.year}–{str(fy.year + 1)[-2:]}")
        case PeriodName.CUSTOM:
            try:
                s, e = date.fromisoformat(start or ""), date.fromisoformat(end or "")
            except ValueError:
                raise ValidationError("A custom period needs start_date and end_date as YYYY-MM-DD.") from None
            if e < s:
                raise ValidationError("The period's end date is before its start date.")
            return Period(s, e, "Custom period")
        case _:
            return Period(None, None, "All recorded dates")


def comparison_pair(today: date) -> tuple[Period, Period]:
    """The two most recent complete calendar months: (latest, the one before)."""
    latest = previous_month(today)
    before = previous_month(latest)
    return (
        Period(latest, month_end(latest), latest.strftime("%B %Y")),
        Period(before, month_end(before), before.strftime("%B %Y")),
    )
