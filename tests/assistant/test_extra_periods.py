"""Weeks and named months: the shared resolver (Monday to Sunday; the most recent month of that name that has started,
month to date when it is the current month) and the template matcher, where an intent must opt in to them and anything
more ("in September 2026", "last year", a range) means no match."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.assistant.core.contracts import Intent, ModuleManifest, ModuleStatus, PeriodUse
from forqen.assistant.core.periods import named_month_period, span_text, week_period
from forqen.assistant.core.templates import match_intent, match_opening
from forqen.errors import ValidationError

# ------------------------------------------------------------------ the resolver: weeks


@pytest.mark.parametrize(("today", "which", "start", "end"), [
    (date(2026, 10, 14), "this", date(2026, 10, 12), date(2026, 10, 18)),  # a Wednesday
    (date(2026, 10, 14), "last", date(2026, 10, 5), date(2026, 10, 11)),
    (date(2026, 10, 12), "this", date(2026, 10, 12), date(2026, 10, 18)),  # on the Monday itself
    (date(2026, 10, 18), "this", date(2026, 10, 12), date(2026, 10, 18)),  # on the Sunday itself
    (date(2026, 10, 18), "last", date(2026, 10, 5), date(2026, 10, 11)),
    (date(2026, 11, 2), "last", date(2026, 10, 26), date(2026, 11, 1)),  # crosses a month end
    (date(2026, 10, 1), "this", date(2026, 9, 28), date(2026, 10, 4)),
    (date(2027, 1, 1), "this", date(2026, 12, 28), date(2027, 1, 3)),  # crosses a year end
    (date(2027, 1, 5), "last", date(2026, 12, 28), date(2027, 1, 3)),
])  # fmt: skip
def test_weeks_run_monday_to_sunday(today, which, start, end):
    period = week_period(which, today)
    assert (period.start, period.end) == (start, end) and period.start.weekday() == 0 and period.end.weekday() == 6
    assert (period.note == "week still in progress") is (which == "this")


def test_week_labels_state_the_exact_dates():
    assert week_period("this", date(2026, 10, 14)).label == "This week (12 to 18 October 2026)"
    assert week_period("last", date(2026, 11, 2)).label == "Last week (26 October to 1 November 2026)"
    assert week_period("this", date(2027, 1, 1)).label == "This week (28 December 2026 to 3 January 2027)"
    with pytest.raises(ValidationError):
        week_period("next", date(2026, 10, 14))


# ------------------------------------------------------------------ the resolver: named months


@pytest.mark.parametrize(("today", "month", "start", "end", "in_progress"), [
    (date(2026, 10, 16), 9, date(2026, 9, 1), date(2026, 9, 30), False),  # last month
    (date(2026, 10, 16), 10, date(2026, 10, 1), date(2026, 10, 16), True),  # the current month: to date
    (date(2026, 10, 16), 11, date(2025, 11, 1), date(2025, 11, 30), False),  # not started this year: last year's
    (date(2026, 10, 16), 1, date(2026, 1, 1), date(2026, 1, 31), False),
    (date(2026, 10, 1), 10, date(2026, 10, 1), date(2026, 10, 1), True),  # the first day of the month
    (date(2026, 10, 1), 9, date(2026, 9, 1), date(2026, 9, 30), False),
    (date(2026, 9, 30), 9, date(2026, 9, 1), date(2026, 9, 30), True),  # the last day: still the current month
    (date(2027, 1, 10), 12, date(2026, 12, 1), date(2026, 12, 31), False),  # January looks back to December
    (date(2027, 1, 10), 1, date(2027, 1, 1), date(2027, 1, 10), True),
    (date(2028, 3, 5), 2, date(2028, 2, 1), date(2028, 2, 29), False),  # a leap year
])  # fmt: skip
def test_a_named_month_is_the_most_recent_one_that_has_started(today, month, start, end, in_progress):
    period = named_month_period(month, today)
    assert (period.start, period.end) == (start, end)
    assert (period.note == "month still in progress") is in_progress
    assert str(start.year) in period.label  # the year is always stated


def test_span_text_names_months_and_years_only_when_needed():
    assert span_text(date(2026, 10, 12), date(2026, 10, 18)) == "12 to 18 October 2026"
    assert span_text(date(2026, 10, 26), date(2026, 11, 1)) == "26 October to 1 November 2026"
    assert span_text(date(2026, 12, 28), date(2027, 1, 3)) == "28 December 2026 to 3 January 2027"


# ------------------------------------------------------------------ the matcher: opt in per intent

TODAY = date(2026, 10, 16)  # a Friday


def _manifest() -> ModuleManifest:
    def render(inp):
        return f"{inp.when}, done."

    return ModuleManifest("alpha", "Alpha", "", ModuleStatus.AVAILABLE, (), intents=(
        Intent("alpha.loss", (r"why did (?:i|we) make a loss",), ("alpha.t",), render, period=PeriodUse.SPECIFIC,
               explains_causes=True, extra_periods=("month",)),
        Intent("alpha.usage", (r"what did (?:i|we) use (?:the )?most",), ("alpha.t",), render, extra_periods=("week",)),
        Intent("alpha.sold", (r"what did (?:i|we) sell",), ("alpha.t",), render),  # no extra periods
    ))  # fmt: skip


def found(question):
    return match_intent(question, [_manifest()], None, TODAY)


@pytest.mark.parametrize(("question", "intent", "start", "end"), [
    ("Why did I make a loss in September?", "alpha.loss", date(2026, 9, 1), date(2026, 9, 30)),
    ("Why did we make a loss in sept?", "alpha.loss", date(2026, 9, 1), date(2026, 9, 30)),
    ("why did i make a loss in sep", "alpha.loss", date(2026, 9, 1), date(2026, 9, 30)),
    ("Why did I make a loss in October?", "alpha.loss", date(2026, 10, 1), date(2026, 10, 16)),  # month to date
    ("Why did I make a loss in December?", "alpha.loss", date(2025, 12, 1), date(2025, 12, 31)),
    ("What did we use most this week?", "alpha.usage", date(2026, 10, 12), date(2026, 10, 18)),
    ("What did we use the most last week?", "alpha.usage", date(2026, 10, 5), date(2026, 10, 11)),
])  # fmt: skip
def test_intents_that_opt_in_accept_a_week_or_a_named_month(question, intent, start, end):
    match = found(question)
    assert match is not None and match.intent.id == intent and match.period_name == "custom" and match.stated_period
    assert (match.dates.start, match.dates.end) == (start, end)


@pytest.mark.parametrize("question", [
    "Why did I make a loss in September 2026?",  # a year: no match
    "Why did I make a loss in September last year?",
    "Why did I make a loss in September and October?",  # two months
    "Why did I make a loss between August and September?",  # a range
    "Why did I make a loss before Diwali?",
    "Why did I make a loss in September last month?",  # two periods
    "Why did I make a loss this week?",  # the loss intent takes months only
    "What did we use most in September?",  # the usage intent takes weeks only
    "What did we use most this week and last week?",
    "What did we use most last week of August?",
    "What did I sell in September?",  # an intent that did not opt in
    "What did I sell this week?",
    "Why did I make a loss in Septembre?",  # not a month name it knows
    "What did we use most this week only?",
])  # fmt: skip
def test_anything_more_than_one_week_or_month_means_no_match(question):
    assert found(question) is None


def test_without_today_weeks_and_months_never_match():
    assert match_intent("Why did I make a loss in September?", [_manifest()], None) is None


def test_the_opening_states_the_dates_and_whether_the_period_is_in_progress():
    assert match_opening(found("Why did I make a loss in September?"), TODAY) == "In September 2026"
    assert match_opening(found("Why did I make a loss in December?"), TODAY) == "In December 2025"
    assert match_opening(found("Why did I make a loss in October?"), TODAY) == (
        "So far in October 2026 (1 to 16 October 2026; the month is still in progress)")
    assert match_opening(found("What did we use most this week?"), TODAY) == "This week (12 to 18 October 2026, still in progress)"
    assert match_opening(found("What did we use most last week?"), TODAY) == "Last week (5 to 11 October 2026)"
