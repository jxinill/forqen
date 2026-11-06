"""Admin records: staff, tasks and reminders, and the drafts the service validates before saving.

Staff are the people who work in the business; most never sign in, and a staff record may be linked to an app member.
Pay is kept apart (forqen/modules/admin/payroll.py), behind its own permissions. Task and reminder titles and notes are free text written by the user: they are
shown in ForQen (pages and template answers, which run locally) but never sent to an AI provider.
"""

from __future__ import annotations

from forqen.i18n import LANGUAGES, tr

import re
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum

from forqen.errors import ValidationError

MAX_NAME = 80
MAX_JOB_TITLE = 60
MAX_TITLE = 120
MAX_NOTES = 500
_PHONE = re.compile(r"^\+?[\d\s-]{6,20}$")


class Priority(StrEnum):
    NORMAL = "normal"
    HIGH = "high"

    @property
    def label(self) -> str:
        return self.value.title()


class Status(StrEnum):
    OPEN = "open"
    DONE = "done"

    @property
    def label(self) -> str:
        return self.value.title()


class Repeat(StrEnum):
    NONE = "none"
    WEEKLY = "weekly"
    MONTHLY = "monthly"  # on a day of the month (the month's last day when it is shorter)
    YEARLY = "yearly"

    @property
    def label(self) -> str:
        return {"none": tr("admin.models.does_not_repeat"), "weekly": tr("admin.models.every_week"), "monthly": tr("admin.models.every_month"), "yearly": tr("admin.models.every_year")}[self.value]


class LinkKind(StrEnum):
    CUSTOMER = "customer"
    SUPPLIER = "supplier"
    PRODUCT = "product"

    @property
    def label(self) -> str:
        return self.value.title()


def _text(value: str, label: str, limit: int, *, required: bool = False) -> str:
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValidationError(tr("admin.models.is_required", label=label))
    if len(text) > limit:
        raise ValidationError(tr("admin.models.can_be_at_most_characters", label=label, limit=limit))
    return text


def _notes(value: str) -> str:
    text = str(value or "").strip()
    if len(text) > MAX_NOTES:
        raise ValidationError(tr("admin.models.notes_can_be_at_most_characters", MAX_NOTES=MAX_NOTES))
    return text


# ---------------------------------------------------------------------------------------------------- staff


@dataclass(frozen=True)
class StaffDraft:
    name: str
    job_title: str = ""
    phone: str = ""
    joined_on: date | None = None
    active: bool = True
    member_user_id: str | None = None  # optional link to an app member
    not_on_payroll: bool = False  # not paid through payroll (for example a family member)
    language: str = ""  # payslips in this language; blank: the business's

    def validated(self, today: date | None = None) -> StaffDraft:
        phone = str(self.phone or "").strip()
        if phone and not _PHONE.match(phone):
            raise ValidationError(tr("admin.models.phone_can_contain_only_digits_spaces"))
        if self.joined_on and today and self.joined_on > today:
            raise ValidationError(tr("admin.models.the_joining_date_cannot_be_in"))
        return replace(self, name=_text(self.name, tr("admin.models.name"), MAX_NAME, required=True),
                       job_title=_text(self.job_title, tr("admin.models.job_title"), MAX_JOB_TITLE), phone=phone,
                       member_user_id=self.member_user_id or None, language=self.language if self.language in LANGUAGES else "")  # fmt: skip


@dataclass(frozen=True)
class Staff:
    id: int
    name: str
    job_title: str
    phone: str
    joined_on: date | None
    active: bool
    member_user_id: str | None
    is_demo: bool
    not_on_payroll: bool = False
    language: str = ""


# ---------------------------------------------------------------------------------------------------- tasks


@dataclass(frozen=True)
class TaskDraft:
    title: str
    notes: str = ""
    assignee_staff_id: int | None = None
    assignee_user_id: str | None = None  # an app member; a task has at most one assignee
    due_date: date | None = None
    priority: Priority = Priority.NORMAL
    link_kind: LinkKind | None = None
    link_id: int | None = None

    def validated(self) -> TaskDraft:
        if self.assignee_staff_id and self.assignee_user_id:
            raise ValidationError(tr("admin.models.a_task_can_be_assigned_to"))
        if (self.link_kind is None) != (self.link_id is None):
            raise ValidationError(tr("admin.models.choose_both_the_kind_of_record"))
        return replace(self, title=_text(self.title, tr("admin.models.title"), MAX_TITLE, required=True), notes=_notes(self.notes),
                       priority=Priority(self.priority), link_kind=LinkKind(self.link_kind) if self.link_kind else None,
                       assignee_staff_id=self.assignee_staff_id or None, assignee_user_id=self.assignee_user_id or None)  # fmt: skip


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    notes: str
    assignee_staff_id: int | None
    assignee_user_id: str | None
    due_date: date | None
    priority: Priority
    status: Status
    completed_on: date | None
    completed_by_name: str
    link_kind: LinkKind | None
    link_id: int | None
    created_by_name: str
    is_demo: bool

    @property
    def is_open(self) -> bool:
        return self.status is Status.OPEN


# ---------------------------------------------------------------------------------------------------- reminders


@dataclass(frozen=True)
class ReminderDraft:
    title: str
    due_date: date
    repeat: Repeat = Repeat.NONE
    notes: str = ""
    day_of_month: int | None = None  # monthly: the day it repeats on (default: the due date's day); 31 = each month's last

    def validated(self) -> ReminderDraft:
        if not isinstance(self.due_date, date):
            raise ValidationError(tr("admin.models.a_reminder_needs_a_due_date"))
        if self.day_of_month is not None and not 1 <= self.day_of_month <= 31:
            raise ValidationError(tr("admin.models.the_day_of_the_month_must"))
        return replace(self, title=_text(self.title, tr("admin.models.title"), MAX_TITLE, required=True), notes=_notes(self.notes),
                       repeat=Repeat(self.repeat))  # fmt: skip


@dataclass(frozen=True)
class Reminder:
    id: int
    title: str
    notes: str
    due_date: date
    repeat: Repeat
    repeat_day: int | None
    anchor_date: date | None
    status: Status
    completed_on: date | None
    completed_by_name: str
    series_id: int | None
    is_demo: bool

    @property
    def is_open(self) -> bool:
        return self.status is Status.OPEN


@dataclass(frozen=True)
class AdminDataState:
    real_records: int
    demo_records: int

    @property
    def is_empty(self) -> bool:
        return self.real_records == 0 and self.demo_records == 0

    @property
    def has_demo(self) -> bool:
        return self.demo_records > 0


__all__ = [
    "AdminDataState", "LinkKind", "MAX_NOTES", "MAX_TITLE", "Priority", "Reminder", "ReminderDraft", "Repeat", "Staff",
    "StaffDraft", "Status", "Task", "TaskDraft",
]  # fmt: skip
