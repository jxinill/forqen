"""Named reporting periods, resolved against today's date. The financial year starts on the 1st of the business's
chosen month (1 April, the Indian financial year, unless the Owner chose another month): `financial_year(month)` sets it
for everything inside (the app shell wraps every page run in it, the assistant every answer)."""

from __future__ import annotations

from forqen.i18n import tr

import calendar
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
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


_FY_START: ContextVar[int] = ContextVar("forqen_fy_start_month", default=4)


@contextmanager
def financial_year(start_month: int) -> Iterator[None]:
    """Inside, "this/last financial year" start on the 1st of `start_month` (1-12)."""
    token = _FY_START.set(start_month if 1 <= start_month <= 12 else 4)
    try:
        yield
    finally:
        _FY_START.reset(token)


def financial_year_start(d: date) -> date:
    month = _FY_START.get()
    return date(d.year if d.month >= month else d.year - 1, month, 1)


def _fy_label(start: date) -> str:
    """'2026–27' for a year starting in April, '2026' for a calendar year (starting in January)."""
    return f"{start.year}" if start.month == 1 else f"{start.year}–{str(start.year + 1)[-2:]}"


financial_year_label = _fy_label


def financial_year_wording(text: str) -> str:
    """Descriptions of periods say the financial year starts on "1 April" (India's usual year). For a business whose year
    starts in another month, the same text with that month; for April, exactly the same text."""
    month = _FY_START.get()
    return text if month == 4 or not text else text.replace("1 April", f"1 {calendar.month_name[month]}")


def with_financial_year(value: Any) -> Any:
    """`financial_year_wording` applied to every string in a tool's description or parameter schema."""
    if isinstance(value, str):
        return financial_year_wording(value)
    if isinstance(value, dict):
        return {k: with_financial_year(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(with_financial_year(v) for v in value)
    return value


PERIOD_VALUES = ", ".join(p.value for p in PeriodName)


def resolve_period(name: str | None, today: date, start: str | None = None, end: str | None = None) -> Period:
    """The period a tool was asked for. Never guesses: a missing or unknown period, or dates given with a named period,
    is refused with a clear message instead of quietly using all dates or another period."""
    if name is None or not str(name).strip():
        raise ValidationError(tr("assistant.periods.no_period_was_given_use_one", PERIOD_VALUES=PERIOD_VALUES))
    try:
        period = PeriodName(str(name).strip())
    except ValueError:
        raise ValidationError(tr("assistant.periods.unknown_period_use_one_of", name=name, PERIOD_VALUES=PERIOD_VALUES)) from None
    resolved = _resolve(period, today, start, end)
    if period is not PeriodName.CUSTOM and (start or end):
        _check_dates_match(period, resolved, start, end)
    return resolved


def _check_dates_match(period: PeriodName, resolved: Period, start: str | None, end: str | None) -> None:
    """A named period sent with explicit dates is accepted only when every date given is exactly the date that period
    resolves to (a planner restating the period's own dates). Any difference, an unreadable date, or dates with all
    recorded dates (which has none) is refused, never guessed."""
    refusal = tr("assistant.periods.start_date_and_end_date_are", value=period.value)
    given = {"start_date": (start, resolved.start), "end_date": (end, resolved.end)}
    for label, (text, expected) in given.items():
        if not text:
            continue
        try:
            value = date.fromisoformat(str(text))
        except ValueError:
            raise ValidationError(tr("assistant.periods.is_not_a_date_as_yyyy", refusal=refusal, label=label, text=text)) from None
        if expected is None or value != expected:
            what = "has no dates" if expected is None else tr("assistant.periods.runs_to", start=resolved.start, end=resolved.end)
            raise ValidationError(tr("assistant.periods.is_not_that_period_s_date", refusal=refusal, label=label, value=value, value2=period.value, what=what))  # fmt: skip


def _resolve(period: PeriodName, today: date, start: str | None, end: str | None) -> Period:
    match period:
        case PeriodName.THIS_MONTH:
            return Period(month_start(today), today, today.strftime("This month, %B %Y"), "month still in progress")
        case PeriodName.LAST_MONTH:
            first = previous_month(today)
            return Period(first, month_end(first), first.strftime("Last month, %B %Y"))
        case PeriodName.LAST_3_MONTHS | PeriodName.LAST_6_MONTHS:
            n = 3 if period is PeriodName.LAST_3_MONTHS else 6
            first = _months_back(today, n)
            return Period(first, month_end(previous_month(today)), tr("assistant.periods.last_complete_months", n=n))
        case PeriodName.THIS_FINANCIAL_YEAR:
            fy = financial_year_start(today)
            return Period(fy, today, tr("assistant.periods.financial_year_to_date", fy=_fy_label(fy)), "year still in progress")
        case PeriodName.LAST_FINANCIAL_YEAR:
            this = financial_year_start(today)
            fy = date(this.year - 1, this.month, 1)
            return Period(fy, this - timedelta(days=1), tr("assistant.periods.financial_year", fy=_fy_label(fy)))
        case PeriodName.CUSTOM:
            try:
                s, e = date.fromisoformat(start or ""), date.fromisoformat(end or "")
            except ValueError:
                raise ValidationError(tr("assistant.periods.a_custom_period_needs_start_date")) from None
            if e < s:
                raise ValidationError(tr("assistant.periods.the_period_s_end_date_is"))
            return Period(s, e, tr("assistant.periods.custom_period"))
        case _:
            return Period(None, None, tr("assistant.periods.all_recorded_dates"))


# ------------------------------------------------------------------ weeks and named months
#
# Not PeriodName values (tools are never offered them): template answers resolve them to fixed dates and pass those
# to the tools as a custom period.

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december")  # fmt: skip


def span_text(start: date, end: date) -> str:
    """'12 to 18 October 2026', '27 October to 2 November 2026', '29 December 2025 to 4 January 2026'."""
    if start.year != end.year:
        return f"{start.day} {start:%B %Y} to {end.day} {end:%B %Y}"
    if start.month != end.month:
        return f"{start.day} {start:%B} to {end.day} {end:%B %Y}"
    return f"{start.day} to {end.day} {end:%B %Y}"


def week_period(which: str, today: date) -> Period:
    """'this' or 'last' week, Monday to Sunday. This week includes days still to come (noted as in progress)."""
    if which not in ("this", "last"):
        raise ValidationError(tr("assistant.periods.unknown_week_use_this_or_last", which=which))
    monday = today - timedelta(days=today.weekday() + (7 if which == "last" else 0))
    sunday = monday + timedelta(days=6)
    label = tr("assistant.periods.week", value=tr("assistant.periods.this") if which == 'this' else tr("assistant.periods.last"), monday=span_text(monday, sunday))
    return Period(monday, sunday, label, "week still in progress" if which == "this" else "")


def today_period(today: date) -> Period:
    """Today only (for intents about what is due today)."""
    return Period(today, today, tr("assistant.periods.today", day=today.day, today=today), "day still in progress")


def named_month_period(month: int, today: date) -> Period:
    """The most recent occurrence of calendar month `month` (1–12) that has started. The current month runs to today
    (month to date, still in progress); a later month name means that month last year."""
    if not 1 <= month <= 12:
        raise ValidationError(tr("assistant.periods.a_month_must_be_between_1"))
    year = today.year if month <= today.month else today.year - 1
    first = date(year, month, 1)
    if (year, month) == (today.year, today.month):
        return Period(first, today, tr("assistant.periods.so_far", first=first, first2=span_text(first, today)), "month still in progress")
    return Period(first, month_end(first), f"{first:%B %Y}")


# ------------------------------------------------------------------ comparing two periods

PREVIOUS_PERIOD = "previous_period"
COMPARE_PARAMETERS: dict = {
    "period_a": {"type": "string", "enum": [p.value for p in PeriodName if p is not PeriodName.ALL],
                 "description": "The period to look at (default last_month). Use custom with start_date and end_date."},
    "start_date": {"type": "string", "description": "YYYY-MM-DD, only with period_a=custom"},
    "end_date": {"type": "string", "description": "YYYY-MM-DD, only with period_a=custom"},
    "period_b": {"type": "string", "enum": [PREVIOUS_PERIOD, *(p.value for p in PeriodName if p is not PeriodName.ALL)],
                 "description": "What to compare it with (default previous_period: the same number of calendar months, "
                                "or days, just before period_a). Use custom with compare_start_date and compare_end_date."},
    "compare_start_date": {"type": "string", "description": "YYYY-MM-DD, only with period_b=custom"},
    "compare_end_date": {"type": "string", "description": "YYYY-MM-DD, only with period_b=custom"},
}  # fmt: skip


def short_label(start: date, end: date) -> str:
    """'September 2026', 'Jul 2026 – Sep 2026' for whole calendar months, else the dates."""
    if start.day == 1 and end == month_end(end):
        if (start.year, start.month) == (end.year, end.month):
            return f"{start:%B %Y}"
        return f"{start:%b %Y} – {end:%b %Y}"
    return f"{start:%d %b %Y} – {end:%d %b %Y}"


def is_whole_months(period: Period) -> bool:
    return period.start is not None and period.end is not None and period.start.day == 1 and period.end == month_end(period.end)


def period_before(period: Period) -> Period:
    """The same number of calendar months just before a whole-month period (Jul–Sep -> Apr–Jun), otherwise the same
    number of days just before it."""
    if period.start is None or period.end is None:
        raise ValidationError(tr("assistant.periods.all_recorded_dates_have_no_period"))
    if is_whole_months(period):
        months = (period.end.year - period.start.year) * 12 + period.end.month - period.start.month + 1
        start, end = _months_back(period.start, months), period.start - timedelta(days=1)
    else:
        end = period.start - timedelta(days=1)
        start = end - timedelta(days=(period.end - period.start).days)
    return Period(start, end, short_label(start, end))


def resolve_comparison(args: dict, today: date) -> tuple[Period, Period]:
    """(a, b) for a compare tool from period_a (+ start_date/end_date) and period_b (+ compare_start_date/
    compare_end_date). Refuses all dates and anything unknown; never substitutes another period.

    Labels: a named period that was asked for keeps its relative wording ("Last month, September 2026"); custom dates,
    the period just before, and period_a left to its default are labelled by their dates ("September 2026")."""
    a = resolve_period(args.get("period_a", PeriodName.LAST_MONTH.value), today, args.get("start_date"), args.get("end_date"))
    if a.start is None or a.end is None:
        raise ValidationError(tr("assistant.periods.all_recorded_dates_cannot_be_compared"))
    if "period_a" not in args or args["period_a"] == PeriodName.CUSTOM.value:
        a = Period(a.start, a.end, short_label(a.start, a.end), a.note)
    wanted = args.get("period_b", PREVIOUS_PERIOD)
    if wanted == PREVIOUS_PERIOD:
        if args.get("compare_start_date") or args.get("compare_end_date"):
            raise ValidationError(tr("assistant.periods.compare_start_date_and_compare_end"))
        return a, period_before(a)
    b = resolve_period(wanted, today, args.get("compare_start_date"), args.get("compare_end_date"))
    if b.start is None or b.end is None:
        raise ValidationError(tr("assistant.periods.all_recorded_dates_cannot_be_compared_2"))
    return a, b if wanted != PeriodName.CUSTOM.value else Period(b.start, b.end, short_label(b.start, b.end), b.note)


def comparison_pair(today: date) -> tuple[Period, Period]:
    """The two most recent complete calendar months: (latest, the one before)."""
    latest = previous_month(today)
    before = previous_month(latest)
    return (
        Period(latest, month_end(latest), latest.strftime("%B %Y")),
        Period(before, month_end(before), before.strftime("%B %Y")),
    )
