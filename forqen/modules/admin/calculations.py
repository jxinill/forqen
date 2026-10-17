"""Dates for tasks and reminders: what is overdue, due today and due this week, and the next occurrence of a repeating
reminder. Pure functions on dates; "today" is always passed in.

* Overdue: open, with a due date before today. Done items are never overdue.
* This week: Monday to Sunday of today's week (as "this week" in the assistant's periods).
* Repeats: weekly adds 7 days; monthly keeps the reminder's day of the month, using the month's last day when the month
  is shorter (31 Jan -> 28 Feb -> 31 Mar); yearly keeps its first date's day and month (29 Feb -> 28 Feb in other
  years, 29 Feb again in leap years). The next occurrence always follows the occurrence marked done.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from .models import Reminder, Repeat, Task


def week_bounds(today: date) -> tuple[date, date]:
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


def is_overdue(due: date | None, is_open: bool, today: date) -> bool:
    return is_open and due is not None and due < today


def _on_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_occurrence(due: date, repeat: Repeat, *, repeat_day: int | None = None, anchor: date | None = None) -> date | None:
    """The occurrence after `due`, or None for a reminder that does not repeat."""
    match repeat:
        case Repeat.WEEKLY:
            return due + timedelta(days=7)
        case Repeat.MONTHLY:
            year, month = (due.year + 1, 1) if due.month == 12 else (due.year, due.month + 1)
            return _on_day(year, month, repeat_day or due.day)
        case Repeat.YEARLY:
            first = anchor or due
            return _on_day(due.year + 1, first.month, first.day)
        case _:
            return None


@dataclass(frozen=True)
class TaskCounts:
    open: int
    overdue: int
    due_today: int
    due_this_week: int  # from today to Sunday (overdue ones are counted as overdue, not here)
    high_priority_open: int
    no_due_date: int
    done_last_7_days: int


def task_counts(tasks: Iterable[Task], today: date) -> TaskCounts:
    tasks = list(tasks)
    open_ = [t for t in tasks if t.is_open]
    _, sunday = week_bounds(today)
    return TaskCounts(
        open=len(open_),
        overdue=sum(1 for t in open_ if is_overdue(t.due_date, True, today)),
        due_today=sum(1 for t in open_ if t.due_date == today),
        due_this_week=sum(1 for t in open_ if t.due_date is not None and today <= t.due_date <= sunday),
        high_priority_open=sum(1 for t in open_ if t.priority.value == "high"),
        no_due_date=sum(1 for t in open_ if t.due_date is None),
        done_last_7_days=sum(1 for t in tasks if not t.is_open and t.completed_on and today - timedelta(days=6) <= t.completed_on <= today),
    )


def overdue_tasks(tasks: Iterable[Task], today: date) -> list[Task]:
    """Open tasks past their due date, oldest first (high priority first on the same day)."""
    late = [t for t in tasks if is_overdue(t.due_date, t.is_open, today)]
    return sorted(late, key=lambda t: (t.due_date, t.priority.value != "high", t.id))


def due_by(tasks: Iterable[Task], today: date, last_day: date) -> list[Task]:
    """Open tasks that are overdue or due from today up to `last_day`, by due date."""
    due = [t for t in tasks if t.is_open and t.due_date is not None and t.due_date <= last_day]
    return sorted(due, key=lambda t: (t.due_date, t.priority.value != "high", t.id))


def reminders_due_by(reminders: Iterable[Reminder], last_day: date) -> list[Reminder]:
    """Open reminders that are overdue or due up to `last_day`, by due date."""
    return sorted((r for r in reminders if r.is_open and r.due_date <= last_day), key=lambda r: (r.due_date, r.id))


def days_late(due: date, today: date) -> int:
    return (today - due).days


__all__ = [
    "TaskCounts", "days_late", "due_by", "is_overdue", "next_occurrence", "overdue_tasks", "reminders_due_by", "task_counts",
    "week_bounds",
]  # fmt: skip
