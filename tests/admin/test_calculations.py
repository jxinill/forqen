"""Admin dates: repeating reminders (month ends, the 31st in February, 29 February, year ends), overdue, due today and
this week (Monday to Sunday)."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.modules.admin import calculations as calc
from forqen.modules.admin.models import Priority, Repeat, Status, Task

D = date


@pytest.mark.parametrize(("due", "repeat", "day", "anchor", "expected"), [
    (D(2026, 10, 12), Repeat.WEEKLY, None, None, D(2026, 10, 19)),
    (D(2026, 12, 28), Repeat.WEEKLY, None, None, D(2027, 1, 4)),  # across the year end
    (D(2026, 1, 31), Repeat.MONTHLY, 31, None, D(2026, 2, 28)),  # the 31st in February: its last day
    (D(2026, 2, 28), Repeat.MONTHLY, 31, None, D(2026, 3, 31)),  # back to the 31st, not stuck on the 28th
    (D(2026, 3, 31), Repeat.MONTHLY, 31, None, D(2026, 4, 30)),
    (D(2028, 1, 31), Repeat.MONTHLY, 31, None, D(2028, 2, 29)),  # a leap year
    (D(2026, 1, 30), Repeat.MONTHLY, 30, None, D(2026, 2, 28)),
    (D(2026, 12, 5), Repeat.MONTHLY, 5, None, D(2027, 1, 5)),  # December to January
    (D(2026, 10, 15), Repeat.MONTHLY, None, None, D(2026, 11, 15)),  # no day stored: the due date's day
    (D(2028, 2, 29), Repeat.YEARLY, None, D(2028, 2, 29), D(2029, 2, 28)),  # 29 Feb in a common year
    (D(2031, 2, 28), Repeat.YEARLY, None, D(2028, 2, 29), D(2032, 2, 29)),  # and back to the 29th in a leap year
    (D(2026, 3, 31), Repeat.YEARLY, None, D(2026, 3, 31), D(2027, 3, 31)),
    (D(2026, 10, 15), Repeat.NONE, None, None, None),
])  # fmt: skip
def test_next_occurrence(due, repeat, day, anchor, expected):
    assert calc.next_occurrence(due, repeat, repeat_day=day, anchor=anchor) == expected


def test_a_monthly_reminder_on_the_31st_keeps_its_day_through_a_year():
    due, seen = D(2026, 1, 31), []
    for _ in range(12):
        due = calc.next_occurrence(due, Repeat.MONTHLY, repeat_day=31)
        seen.append(due)
    assert [d.day for d in seen] == [28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31, 31]


def _task(i, due, *, status=Status.OPEN, priority=Priority.NORMAL, done_on=None):
    return Task(i, f"t{i}", "", None, None, due, priority, status, done_on, "", None, None, "", False)


TODAY = D(2026, 10, 14)  # a Wednesday


def test_overdue_means_open_and_due_before_today():
    assert calc.is_overdue(D(2026, 10, 13), True, TODAY) and not calc.is_overdue(TODAY, True, TODAY)
    assert not calc.is_overdue(D(2026, 10, 1), False, TODAY)  # done: never overdue
    assert not calc.is_overdue(None, True, TODAY)  # no due date: never overdue


def test_task_counts_and_the_week_runs_monday_to_sunday():
    assert calc.week_bounds(TODAY) == (D(2026, 10, 12), D(2026, 10, 18))
    tasks = [
        _task(1, D(2026, 10, 10)),  # overdue
        _task(2, TODAY, priority=Priority.HIGH),  # due today
        _task(3, D(2026, 10, 18)),  # Sunday: this week
        _task(4, D(2026, 10, 19)),  # next Monday: not this week
        _task(5, None),  # no due date
        _task(6, D(2026, 10, 1), status=Status.DONE, done_on=D(2026, 10, 9)),  # done within the last 7 days
        _task(7, D(2026, 9, 1), status=Status.DONE, done_on=D(2026, 10, 7)),  # done 8 days ago
    ]
    c = calc.task_counts(tasks, TODAY)
    assert (c.open, c.overdue, c.due_today, c.due_this_week, c.high_priority_open, c.no_due_date, c.done_last_7_days) == (5, 1, 1, 2, 1, 1, 1)
    assert [t.id for t in calc.overdue_tasks(tasks, TODAY)] == [1]
    assert [t.id for t in calc.due_by(tasks, TODAY, D(2026, 10, 18))] == [1, 2, 3]
