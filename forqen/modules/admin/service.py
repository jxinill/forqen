"""Admin use cases: the staff directory, tasks and reminders. Every method takes a BusinessContext and checks permissions
first; every create, edit, completion and deletion is recorded in the activity log.

Permissions: ADMIN_VIEW to read, ADMIN_EDIT to change anything. A member without ADMIN_EDIT may still mark a task that
is assigned to them as done (or open again): assigned to them directly, or to a staff record linked to them.
"""

from __future__ import annotations

from forqen.i18n import tr


from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date

from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.data.repositories import MemberDirectory
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.identity import Permission, role_has_permission
from forqen.services.auth import BusinessContext

from . import calculations as calc
from .models import AdminDataState, LinkKind, Reminder, ReminderDraft, Repeat, Staff, StaffDraft, Status, Task, TaskDraft
from .payroll_repository import PayrollRepository
from .repository import AdminRepository


@dataclass(frozen=True)
class DemoTask:
    draft: TaskDraft
    assignee_staff: str | None  # a staff name from the same demo set
    link_name: str | None  # the shared record's name (customer, supplier or product)
    done_on: date | None = None
    assign_to_loader: bool = False  # assigned to the member who loads the demo data (so "Assigned to me" shows something)


@dataclass(frozen=True)
class DemoReminder:
    draft: ReminderDraft
    done_on: date | None = None


@dataclass(frozen=True)
class DueToday:
    """What the Home "Due today" panel shows."""

    overdue_tasks: tuple[Task, ...]
    tasks_today: tuple[Task, ...]
    overdue_reminders: tuple[Reminder, ...]
    reminders_today: tuple[Reminder, ...]

    @property
    def is_empty(self) -> bool:
        return not (self.overdue_tasks or self.tasks_today or self.overdue_reminders or self.reminders_today)


def _when(d: date | None) -> str:
    return f"{d:%d %b %Y}" if d else tr("admin.service.no_due_date")


class AdminService:
    def __init__(self, clock: Callable[[], date] = date.today) -> None:
        self._clock = clock

    def today(self) -> date:
        return self._clock()

    @staticmethod
    def _repo(ctx: BusinessContext) -> AdminRepository:
        return ctx.repository(AdminRepository)

    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    @staticmethod
    def _who(ctx: BusinessContext) -> str:
        return ctx.principal.user.display_name

    # ------------------------------------------------------------------ reads

    def data_state(self, ctx: BusinessContext) -> AdminDataState:
        ctx.require(Permission.ADMIN_VIEW)
        return self._repo(ctx).data_state()

    def staff(self, ctx: BusinessContext) -> list[Staff]:
        ctx.require(Permission.ADMIN_VIEW)
        return self._repo(ctx).staff()

    def tasks(self, ctx: BusinessContext) -> list[Task]:
        ctx.require(Permission.ADMIN_VIEW)
        return self._repo(ctx).tasks()

    def reminders(self, ctx: BusinessContext) -> list[Reminder]:
        ctx.require(Permission.ADMIN_VIEW)
        return self._repo(ctx).reminders()

    def members(self, ctx: BusinessContext) -> list[tuple[str, str]]:
        """(user id, display name) of the business's app members, for assigning tasks."""
        ctx.require(Permission.ADMIN_VIEW)
        return ctx.repository(MemberDirectory).members()

    def link_options(self, ctx: BusinessContext, kind: LinkKind) -> list[tuple[int, str]]:
        """The shared records a task can be linked to, read through the shared data layer."""
        ctx.require(Permission.ADMIN_VIEW)
        repo = {LinkKind.CUSTOMER: CustomerRepository, LinkKind.SUPPLIER: SupplierRepository, LinkKind.PRODUCT: ProductRepository}[kind]
        return [(r.id, r.name) for r in ctx.repository(repo).list()]

    def link_name(self, ctx: BusinessContext, kind: LinkKind | None, link_id: int | None) -> str | None:
        if kind is None or link_id is None:
            return None
        repo = {LinkKind.CUSTOMER: CustomerRepository, LinkKind.SUPPLIER: SupplierRepository, LinkKind.PRODUCT: ProductRepository}[kind]
        record = ctx.repository(repo).get(link_id)
        return record.name if record else None

    def assignee_names(self, ctx: BusinessContext) -> tuple[dict[int, str], dict[str, str]]:
        """({staff id: name}, {user id: display name}) for showing who a task is assigned to."""
        return {s.id: s.name for s in self.staff(ctx)}, dict(self.members(ctx))

    def my_staff_ids(self, ctx: BusinessContext) -> set[int]:
        return {s.id for s in self._repo(ctx).staff() if s.member_user_id == ctx.principal.user.id}

    def is_mine(self, ctx: BusinessContext, task: Task) -> bool:
        """Assigned to the signed-in member: directly, or through a staff record linked to them."""
        return task.assignee_user_id == ctx.principal.user.id or (task.assignee_staff_id in self.my_staff_ids(ctx))

    def can_complete(self, ctx: BusinessContext, task: Task) -> bool:
        return ctx.can(Permission.ADMIN_EDIT) or (ctx.can(Permission.ADMIN_VIEW) and self.is_mine(ctx, task))

    def due_today(self, ctx: BusinessContext) -> DueToday:
        today = self.today()
        tasks, reminders = self.tasks(ctx), self.reminders(ctx)
        return DueToday(
            tuple(calc.overdue_tasks(tasks, today)), tuple(t for t in tasks if t.is_open and t.due_date == today),
            tuple(r for r in calc.reminders_due_by(reminders, today) if r.due_date < today),
            tuple(r for r in reminders if r.is_open and r.due_date == today),
        )  # fmt: skip

    # ------------------------------------------------------------------ checks

    def _check_task(self, ctx: BusinessContext, draft: TaskDraft) -> TaskDraft:
        draft = draft.validated()
        if draft.assignee_staff_id is not None and draft.assignee_staff_id not in {s.id for s in self._repo(ctx).staff()}:
            raise ValidationError(tr("admin.service.that_staff_member_is_not_in"))
        if draft.assignee_user_id is not None and draft.assignee_user_id not in dict(ctx.repository(MemberDirectory).members()):
            raise ValidationError(tr("admin.service.that_person_is_not_a_member"))
        if draft.link_kind is not None and self.link_name(ctx, draft.link_kind, draft.link_id) is None:
            raise ValidationError(tr("admin.service.that_is_not_in_this_business", value=draft.link_kind.value))
        return draft

    def _check_staff(self, ctx: BusinessContext, draft: StaffDraft) -> StaffDraft:
        draft = draft.validated(self.today())
        if draft.member_user_id is not None and draft.member_user_id not in dict(ctx.repository(MemberDirectory).members()):
            raise ValidationError(tr("admin.service.that_person_is_not_a_member"))
        return draft

    def _task(self, ctx: BusinessContext, task_id: int) -> Task:
        task = self._repo(ctx).task(task_id)
        if task is None:
            raise NotFoundError(tr("admin.service.task_not_found"))
        return task

    def _reminder(self, ctx: BusinessContext, reminder_id: int) -> Reminder:
        reminder = self._repo(ctx).reminder(reminder_id)
        if reminder is None:
            raise NotFoundError(tr("admin.service.reminder_not_found"))
        return reminder

    # ------------------------------------------------------------------ staff

    def add_staff(self, ctx: BusinessContext, draft: StaffDraft) -> int:
        ctx.require(Permission.ADMIN_EDIT)
        draft = self._check_staff(ctx, draft)
        staff_id = self._repo(ctx).add_staff(draft)
        self._audit(ctx, "admin.staff_added", f"Added {draft.name}" + (f" ({draft.job_title})" if draft.job_title else "") + " to staff.")
        return staff_id

    def update_staff(self, ctx: BusinessContext, staff_id: int, draft: StaffDraft) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        draft = self._check_staff(ctx, draft)
        if not self._repo(ctx).update_staff(staff_id, draft):
            raise NotFoundError(tr("admin.service.staff_member_not_found"))
        self._audit(ctx, "admin.staff_edited", f"Edited staff record of {draft.name}" + ("" if draft.active else " (inactive)") + ".")

    def delete_staff(self, ctx: BusinessContext, staff_id: int) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        found = next((s for s in self._repo(ctx).staff() if s.id == staff_id), None)
        if found is not None and ctx.repository(PayrollRepository).has_records_for_staff(staff_id):
            raise ValidationError(tr("admin.service.has_attendance_or_payroll_records_so", name=found.name))
        if found is None or not self._repo(ctx).delete_staff(staff_id):
            raise NotFoundError(tr("admin.service.staff_member_not_found"))
        self._audit(ctx, "admin.staff_deleted", f"Deleted staff record of {found.name}; their tasks are now unassigned.")

    # ------------------------------------------------------------------ tasks

    def add_task(self, ctx: BusinessContext, draft: TaskDraft) -> int:
        ctx.require(Permission.ADMIN_EDIT)
        draft = self._check_task(ctx, draft)
        task_id = self._repo(ctx).add_task(draft, created_by=(ctx.principal.user.id, self._who(ctx)))
        self._audit(ctx, "admin.task_created", f"Created task “{draft.title}” (due {_when(draft.due_date)}, {draft.priority.value} priority).")
        return task_id

    def update_task(self, ctx: BusinessContext, task_id: int, draft: TaskDraft) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        self._task(ctx, task_id)
        draft = self._check_task(ctx, draft)
        self._repo(ctx).update_task(task_id, draft)
        self._audit(ctx, "admin.task_edited", f"Edited task “{draft.title}” (due {_when(draft.due_date)}, {draft.priority.value} priority).")

    def complete_task(self, ctx: BusinessContext, task_id: int, *, done: bool = True) -> None:
        """Mark a task done (or open again). Allowed with ADMIN_EDIT, or for the member the task is assigned to."""
        task = self._task(ctx, task_id)
        role = ctx.require_any(Permission.ADMIN_EDIT, Permission.ADMIN_VIEW)  # the role now, not when the page was drawn
        if not (role_has_permission(role, Permission.ADMIN_EDIT) or self.is_mine(ctx, task)):
            raise PermissionDeniedError(tr("admin.service.your_role_can_mark_only_tasks", label=role.label))
        if done:
            self._repo(ctx).set_task_status(task_id, Status.DONE, on=self.today(), by_user=ctx.principal.user.id, by_name=self._who(ctx))
            self._audit(ctx, "admin.task_completed", f"Marked task “{task.title}” done.")
        else:
            self._repo(ctx).set_task_status(task_id, Status.OPEN, on=None, by_user=None, by_name="")
            self._audit(ctx, "admin.task_reopened", f"Opened task “{task.title}” again.")

    def delete_task(self, ctx: BusinessContext, task_id: int) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        task = self._task(ctx, task_id)
        self._repo(ctx).delete_task(task_id)
        self._audit(ctx, "admin.task_deleted", f"Deleted task “{task.title}”.")

    # ------------------------------------------------------------------ reminders

    @staticmethod
    def _repeat_fields(draft: ReminderDraft) -> tuple[int | None, date | None]:
        return ((draft.day_of_month or draft.due_date.day) if draft.repeat is Repeat.MONTHLY else None,
                draft.due_date if draft.repeat is Repeat.YEARLY else None)  # fmt: skip

    def add_reminder(self, ctx: BusinessContext, draft: ReminderDraft) -> int:
        ctx.require(Permission.ADMIN_EDIT)
        draft = draft.validated()
        day, anchor = self._repeat_fields(draft)
        reminder_id = self._repo(ctx).add_reminder(draft, repeat_day=day, anchor=anchor, series_id=None, created_by_name=self._who(ctx))
        self._audit(ctx, "admin.reminder_created", f"Created reminder “{draft.title}” for {_when(draft.due_date)} ({draft.repeat.label.lower()}).")
        return reminder_id

    def update_reminder(self, ctx: BusinessContext, reminder_id: int, draft: ReminderDraft) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        self._reminder(ctx, reminder_id)
        draft = draft.validated()
        day, anchor = self._repeat_fields(draft)
        self._repo(ctx).update_reminder(reminder_id, draft, repeat_day=day, anchor=anchor)
        self._audit(ctx, "admin.reminder_edited", f"Edited reminder “{draft.title}” for {_when(draft.due_date)} ({draft.repeat.label.lower()}).")

    def complete_reminder(self, ctx: BusinessContext, reminder_id: int) -> int | None:
        """Mark a reminder done. A repeating one gets its next occurrence (returned), after the date just completed."""
        ctx.require(Permission.ADMIN_EDIT)
        reminder = self._reminder(ctx, reminder_id)
        if not reminder.is_open:
            raise ValidationError(tr("admin.service.this_reminder_is_already_done"))
        nxt = calc.next_occurrence(reminder.due_date, reminder.repeat, repeat_day=reminder.repeat_day, anchor=reminder.anchor_date)
        repo = self._repo(ctx)
        new_id = None
        with repo.transaction() as conn:
            repo.complete_reminder(reminder_id, on=self.today(), by_name=self._who(ctx), conn=conn)
            if nxt is not None:
                draft = ReminderDraft(reminder.title, nxt, reminder.repeat, reminder.notes, reminder.repeat_day)
                new_id = repo.add_reminder(draft, repeat_day=reminder.repeat_day, anchor=reminder.anchor_date,
                                           series_id=reminder.series_id or reminder.id, created_by_name=self._who(ctx), conn=conn)  # fmt: skip
        self._audit(ctx, "admin.reminder_completed", f"Marked reminder “{reminder.title}” ({_when(reminder.due_date)}) done"
                    + (f"; next on {_when(nxt)}." if nxt else "."))  # fmt: skip
        return new_id

    def delete_reminder(self, ctx: BusinessContext, reminder_id: int) -> None:
        ctx.require(Permission.ADMIN_EDIT)
        reminder = self._reminder(ctx, reminder_id)
        self._repo(ctx).delete_reminder(reminder_id)
        self._audit(ctx, "admin.reminder_deleted", f"Deleted reminder “{reminder.title}” ({_when(reminder.due_date)}).")

    # ------------------------------------------------------------------ demo data

    def insert_demo(self, ctx: BusinessContext, staff: Sequence[StaffDraft], tasks: Sequence[DemoTask],
                    reminders: Sequence[DemoReminder]) -> int:  # fmt: skip
        """DEMO DATA: staff, tasks (assigned by staff name, linked by record name) and reminders, in one transaction."""
        ctx.require(Permission.ADMIN_EDIT)
        repo = self._repo(ctx)
        links = {kind: {name: i for i, name in self.link_options(ctx, kind)} for kind in LinkKind}
        with repo.transaction() as conn:
            staff_ids = {s.name: repo.add_staff(s.validated(), is_demo=True, conn=conn) for s in staff}
            for t in tasks:
                draft = replace(t.draft, assignee_staff_id=staff_ids.get(t.assignee_staff) if t.assignee_staff else None,
                                assignee_user_id=ctx.principal.user.id if t.assign_to_loader else None)  # fmt: skip
                if draft.link_kind is not None:
                    draft = replace(draft, link_id=links[draft.link_kind].get(t.link_name or ""))
                    if draft.link_id is None:
                        draft = replace(draft, link_kind=None)
                done = (t.done_on, None, staff_names_done(t)) if t.done_on else None
                repo.add_task(draft.validated(), created_by=(None, tr("admin.service.demo_data")), status=Status.DONE if t.done_on else Status.OPEN,
                              completed=done, is_demo=True, conn=conn)  # fmt: skip
            for r in reminders:
                draft = r.draft.validated()
                day, anchor = self._repeat_fields(draft)
                repo.add_reminder(draft, repeat_day=day, anchor=anchor, series_id=None, created_by_name=tr("admin.service.demo_data"),
                                  status=Status.DONE if r.done_on else Status.OPEN,
                                  completed=(r.done_on, tr("admin.service.demo_data")) if r.done_on else None, is_demo=True, conn=conn)  # fmt: skip
        count = len(staff) + len(tasks) + len(reminders)
        self._audit(ctx, "admin.demo_loaded", f"Loaded DEMO DATA: {len(staff)} staff, {len(tasks)} tasks, {len(reminders)} reminders.")
        return count


def staff_names_done(task: DemoTask) -> str:
    return task.assignee_staff or tr("admin.service.demo_data")


__all__ = ["AdminService", "DemoReminder", "DemoTask", "DueToday"]
