"""Admin's alert rules (forqen/services/alerts.py), read only. Task and reminder titles are the user's own words: the
alerts are marked private, shown on screen only and never sent to an AI provider."""

from __future__ import annotations

from collections.abc import Mapping

from forqen.models.identity import Permission
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity
from forqen.services.auth import BusinessContext


def _late(gap) -> str:
    return f"{gap.days} day{'s' if gap.days != 1 else ''} late"


def admin_alerts(admin) -> AlertManifest:
    """`admin`: AdminService."""

    def overdue_tasks(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        late = admin.due_today(ctx).overdue_tasks
        if not late:
            return []
        today = admin.today()
        return [Alert("admin.overdue_tasks", "admin.overdue_tasks", "admin", Severity.IMPORTANT,
                      f"{len(late)} task{'s are' if len(late) != 1 else ' is'} overdue", "Open tasks past their due date.",
                      tuple((task.title, f"due {task.due_date:%d %b} ({_late(today - task.due_date)})") for task in late[:5]),
                      ("admin-tasks", "Open Tasks"), ",".join(str(task.id) for task in late), len(late), private=True)]  # fmt: skip

    def reminders_today(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        due = admin.due_today(ctx).reminders_today
        if not due:
            return []
        return [Alert("admin.reminders_today", "admin.reminders_today", "admin", Severity.INFO,
                      f"{len(due)} reminder{'s' if len(due) != 1 else ''} due today", "Reminders set for today.",
                      tuple((r.title, "today") for r in due[:5]), ("admin-reminders", "Open Reminders"),
                      ",".join(str(r.id) for r in due), len(due), private=True)]  # fmt: skip

    view = Permission.ADMIN_VIEW
    return AlertManifest("admin", "Admin", (
        AlertRule("admin.overdue_tasks", "Overdue tasks", "When an open task is past its due date.", view, overdue_tasks),
        AlertRule("admin.reminders_today", "Reminders due today", "When a reminder is due today.", view, reminders_today),
    ))  # fmt: skip


__all__ = ["admin_alerts"]
