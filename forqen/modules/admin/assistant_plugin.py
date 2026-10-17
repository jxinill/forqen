"""Admin as an assistant plugin: read-only tools over tasks, reminders and the staff directory.

Privacy. Task titles, task notes and reminder titles are free text the user wrote. They are never sent to an AI
provider: the tools put them only in `local_rows`, which template answers (run locally) read and which is never part of
what the model receives, and the core removes them from conversation history (`private_texts`). What the model gets is
counts, dates, priorities, statuses, job titles and assignee labels: staff and member names go through the redactor and
are known to the leak check.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from forqen.assistant.core.contracts import Fact, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.models.wording import count_noun
from forqen.services.auth import BusinessContext

from . import calculations as calc
from .assistant_templates import INTENTS, TOPICS
from .models import LinkKind, Reminder, Task
from .service import AdminService

MODULE_ID = "admin"
MAX_ROWS = 12
SOURCE = "Your Forqen tasks, reminders and staff directory"
PRIVATE = "Task and reminder titles and notes are not included (they stay in Forqen)."
NOT_ASSIGNED = "Not assigned"


def _name(tool: str) -> str:
    return f"{MODULE_ID}.{tool}"


class AdminTools:
    """The handlers behind the Admin tools. Every handler only reads data."""

    def __init__(self, admin: AdminService) -> None:
        self._admin = admin

    # ------------------------------------------------------------------ helpers

    def _assignee(self, task: Task, staff: dict[int, str], members: dict[str, str], names: Redactor) -> str:
        if task.assignee_staff_id is not None and task.assignee_staff_id in staff:
            return names(staff[task.assignee_staff_id], "Staff")
        if task.assignee_user_id is not None and task.assignee_user_id in members:
            return names(members[task.assignee_user_id], "Member")
        return NOT_ASSIGNED

    def _link(self, ctx: BusinessContext, task: Task, names: Redactor) -> str:
        name = self._admin.link_name(ctx, task.link_kind, task.link_id)
        if name is None:
            return ""
        if task.link_kind is LinkKind.PRODUCT:
            return f"Product: {name}"  # product names are not personal data
        return f"{task.link_kind.label}: {names(name, task.link_kind.label)}"

    def _empty(self, ctx: BusinessContext, tool: str, title: str, when: str) -> ToolResult | None:
        if not self._admin.data_state(ctx).is_empty:
            return None
        return ToolResult(_name(tool), title, when, SOURCE, missing=("No staff, tasks or reminders have been added yet.",))

    def _demo(self, ctx: BusinessContext) -> list[str]:
        return ["Records include DEMO DATA, not real figures."] if self._admin.data_state(ctx).has_demo else []

    @staticmethod
    def _when(today: date) -> str:
        return f"As of {today:%d %b %Y}"

    def party_names(self, ctx: BusinessContext) -> list[str]:
        """Staff names and app members' names, for the core's leak check."""
        staff, members = self._admin.assignee_names(ctx)
        return [*staff.values(), *members.values()]

    def private_texts(self, ctx: BusinessContext) -> list[str]:
        """Every task and reminder title and note: never sent to an AI provider."""
        texts = [t for task in self._admin.tasks(ctx) for t in (task.title, task.notes) if t]
        return texts + [t for r in self._admin.reminders(ctx) for t in (r.title, r.notes) if t]

    # ------------------------------------------------------------------ tools

    def tasks_summary(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_tasks_summary"), "Tasks summary"
        today = self._admin.today()
        if empty := self._empty(ctx, "get_tasks_summary", title, self._when(today)):
            return empty
        tasks = self._admin.tasks(ctx)
        staff, members = self._admin.assignee_names(ctx)
        counts = calc.task_counts(tasks, today)
        _, sunday = calc.week_bounds(today)
        by_assignee: dict[str, list[int]] = {}
        for t in (t for t in tasks if t.is_open):
            entry = by_assignee.setdefault(self._assignee(t, staff, members, names), [0, 0, 0])
            entry[0] += 1
            entry[1] += calc.is_overdue(t.due_date, True, today)
            entry[2] += t.due_date is not None and today <= t.due_date <= sunday
        rows = tuple({"assignee": a, "open": o, "overdue": late, "due_this_week": week}
                     for a, (o, late, week) in sorted(by_assignee.items(), key=lambda kv: (-kv[1][0], kv[0]))[:MAX_ROWS])  # fmt: skip
        local = tuple({"title": t.title, "assignee": self._assignee(t, staff, members, names),
                       "due_date": t.due_date.isoformat() if t.due_date else "", "priority": t.priority.value,
                       "overdue": calc.is_overdue(t.due_date, True, today), "mine": self._admin.is_mine(ctx, t)}
                      for t in calc.due_by(tasks, today, sunday))  # fmt: skip
        mine = sum(1 for t in tasks if t.is_open and self._admin.is_mine(ctx, t))
        facts = (
            Fact("Open tasks", f"{counts.open}", amount=counts.open, unit="count", headline=True),
            Fact("Overdue tasks", f"{counts.overdue}", amount=counts.overdue, unit="count"),
            Fact("Tasks due today", f"{counts.due_today}", amount=counts.due_today, unit="count"),
            Fact("Tasks due from today to Sunday", f"{counts.due_this_week}", amount=counts.due_this_week, unit="count"),
            Fact("High-priority open tasks", f"{counts.high_priority_open}", amount=counts.high_priority_open, unit="count"),
            Fact("Open tasks with no due date", f"{counts.no_due_date}", amount=counts.no_due_date, unit="count"),
            Fact("Tasks done in the last 7 days", f"{counts.done_last_7_days}", amount=counts.done_last_7_days, unit="count"),
            Fact("Open tasks assigned to you", f"{mine}", amount=mine, unit="count"),
        )  # fmt: skip
        return ToolResult(tool, title, self._when(today), SOURCE,
                          f"Overdue = open with a due date before today. This week = today to Sunday {sunday:%d %b %Y}. "
                          "Rows: open tasks by who they are assigned to.", facts, rows, (PRIVATE, *self._demo(ctx)),
                          period_start=today, period_end=today, local_rows=local)  # fmt: skip

    def overdue_tasks(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_overdue_tasks"), "Overdue tasks"
        today = self._admin.today()
        if empty := self._empty(ctx, "get_overdue_tasks", title, self._when(today)):
            return empty
        late = calc.overdue_tasks(self._admin.tasks(ctx), today)
        staff, members = self._admin.assignee_names(ctx)

        def row(t: Task) -> dict[str, Any]:
            return {"assignee": self._assignee(t, staff, members, names), "due_date": t.due_date.isoformat(),
                    "days_overdue": calc.days_late(t.due_date, today), "priority": t.priority.value, "linked_to": self._link(ctx, t, names)}  # fmt: skip

        rows = tuple(row(t) for t in late[:MAX_ROWS])
        local = tuple({"title": t.title, **row(t)} for t in late)
        notes = [f"Showing the {MAX_ROWS} oldest of {len(late)}."] if len(late) > MAX_ROWS else []
        oldest = calc.days_late(late[0].due_date, today) if late else 0
        return ToolResult(tool, title, self._when(today), SOURCE, "Overdue = open with a due date before today; oldest first.",
                          (Fact("Overdue tasks", f"{len(late)}", amount=len(late), unit="count", headline=True),
                           Fact("High-priority overdue tasks", f"{sum(t.priority.value == 'high' for t in late)}",
                                amount=sum(t.priority.value == "high" for t in late), unit="count"),
                           Fact("Days overdue (oldest)", f"{oldest}", amount=oldest, unit="count")),
                          rows, (*notes, PRIVATE, *self._demo(ctx)), period_start=today, period_end=today, local_rows=local)  # fmt: skip

    def upcoming_reminders(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_upcoming_reminders"), "Reminders"
        today = self._admin.today()
        days = args.get("days", 14)
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 90:
            raise ValidationError("days must be a whole number from 0 (today only) to 90.")
        last = today + timedelta(days=days)
        when = f"From {today:%d %b %Y} to {last:%d %b %Y}" if days else f"Today, {today:%d %b %Y}"
        if empty := self._empty(ctx, "get_upcoming_reminders", title, when):
            return empty
        due = calc.reminders_due_by(self._admin.reminders(ctx), last)

        def state(r: Reminder) -> str:
            return "overdue" if r.due_date < today else "today" if r.due_date == today else "upcoming"

        rows = tuple({"due_date": r.due_date.isoformat(), "status": state(r), "repeats": r.repeat.label} for r in due[:MAX_ROWS])
        local = tuple({"title": r.title, "due_date": r.due_date.isoformat(), "status": state(r), "repeats": r.repeat.label} for r in due)
        overdue = sum(1 for r in due if r.due_date < today)
        today_n = sum(1 for r in due if r.due_date == today)
        notes = [f"Showing {MAX_ROWS} of {len(due)}."] if len(due) > MAX_ROWS else []
        return ToolResult(tool, title, when, SOURCE,
                          f"Open reminders that are overdue or due by {last:%d %b %Y}. A repeating reminder shows its next "
                          "occurrence only. Reminders are shown only in Forqen: nothing is sent by message or email.",
                          (Fact("Overdue reminders", f"{overdue}", amount=overdue, unit="count"),
                           Fact("Reminders due today", f"{today_n}", amount=today_n, unit="count"),
                           Fact(f"Reminders due in the next {count_noun(days, 'day')}", f"{len(due) - overdue - today_n}",
                                amount=len(due) - overdue - today_n, unit="count", headline=True)),
                          rows, (*notes, PRIVATE, *self._demo(ctx)), period_start=today, period_end=last, local_rows=local)  # fmt: skip

    def staff_summary(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_staff_summary"), "Staff summary"
        today = self._admin.today()
        if empty := self._empty(ctx, "get_staff_summary", title, self._when(today)):
            return empty
        staff = self._admin.staff(ctx)
        open_by_staff: dict[int, int] = {}
        for t in self._admin.tasks(ctx):
            if t.is_open and t.assignee_staff_id is not None:
                open_by_staff[t.assignee_staff_id] = open_by_staff.get(t.assignee_staff_id, 0) + 1
        active = [s for s in staff if s.active]
        rows = tuple({"staff": names(s.name, "Staff"), "job_title": s.job_title or "—", "joined": s.joined_on.isoformat() if s.joined_on else "",
                      "active": s.active, "open_tasks": open_by_staff.get(s.id, 0)} for s in staff[:MAX_ROWS * 2])  # fmt: skip
        roles: dict[str, int] = {}
        for s in active:
            roles[s.job_title or "No job title"] = roles.get(s.job_title or "No job title", 0) + 1
        linked = sum(1 for s in active if s.member_user_id)
        notes = [f"Showing {MAX_ROWS * 2} of {len(staff)}."] if len(staff) > MAX_ROWS * 2 else []
        return ToolResult(tool, title, self._when(today), SOURCE,
                          "Staff are the people who work in the business; most do not use Forqen. No salary or payment data.",
                          (Fact("Active staff", f"{len(active)}", amount=len(active), unit="count", headline=True),
                           Fact("Inactive staff", f"{len(staff) - len(active)}", amount=len(staff) - len(active), unit="count"),
                           Fact("Active staff who are app members", f"{linked}", amount=linked, unit="count"),
                           Fact("Job titles", ", ".join(f"{t} ({n})" for t, n in sorted(roles.items(), key=lambda kv: (-kv[1], kv[0]))) or "none")),
                          rows, (*notes, *self._demo(ctx)), period_start=today, period_end=today)  # fmt: skip


def _routes(*pairs: tuple[str, Sequence[str]]) -> tuple[RouteRule, ...]:
    return tuple(RouteRule(pattern, tuple(_name(n) for n in tools)) for pattern, tools in pairs)


def admin_manifest(admin: AdminService) -> ModuleManifest:
    tools = AdminTools(admin)
    view = Permission.ADMIN_VIEW

    def tool(name: str, description: str, handler, parameters: dict[str, Any]) -> ToolSpec:
        return ToolSpec(_name(name), description, handler, view, read_only=True, parameters=parameters, takes_period=False)

    none: dict[str, Any] = {"type": "object", "properties": {}}
    specs = (
        tool("get_tasks_summary", "Tasks as of today: open, overdue, due today, due from today to Sunday, high priority, done "
             "in the last 7 days, assigned to the person asking, and open tasks by assignee.", tools.tasks_summary, none),
        tool("get_overdue_tasks", "Open tasks past their due date, oldest first: assignee, due date, days overdue, priority.",
             tools.overdue_tasks, none),
        tool("get_upcoming_reminders", "Open reminders that are overdue or due within the next `days` days (default 14).",
             tools.upcoming_reminders, {"type": "object", "properties": {"days": {"type": "integer", "description": "0 to 90; 0 = today only"}}}),
        tool("get_staff_summary", "The staff directory: active and inactive staff, job titles, joining dates and open tasks.",
             tools.staff_summary, none),
    )  # fmt: skip
    return ModuleManifest(
        id=MODULE_ID,
        name="Admin AI",
        description="Tasks (open, overdue, due this week, by assignee), reminders and the staff directory.",
        status=ModuleStatus.AVAILABLE,
        tools=specs,
        assistant_role="admin assistant",
        general_example="how do I plan the week's tasks?",
        planner_rules=("Admin tools give counts, dates and assignee labels for tasks and reminders; task and reminder titles are "
                       "never available to you.",),  # fmt: skip
        answer_rules=("Task and reminder titles are not in the data; never guess what a task or reminder is about.",),
        data_keywords=("task", "reminder", "staff", "overdue task"),
        intents=INTENTS,
        topics=TOPICS,
        # Every pattern names tasks, reminders or staff explicitly, so other modules' questions never pick up these tools.
        routes=_routes(
            (r"overdue tasks?|tasks? (are |that are )?(overdue|late)", ("get_overdue_tasks",)),
            (r"\btasks?\b|to-?dos?\b|\bassigned\b", ("get_tasks_summary",)),
            (r"\breminders?\b|\brenewals?\b", ("get_upcoming_reminders",)),
            (r"staff (list|directory|members?)|\b(my|our) staff\b|\bemployees?\b|who works", ("get_staff_summary",)),
        ),  # fmt: skip
        party_names=tools.party_names,
        private_texts=tools.private_texts,
    )


__all__ = ["AdminTools", "admin_manifest"]
