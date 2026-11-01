"""Admin's alert rules (forqen/services/alerts.py), read only. Task and reminder titles are the user's own words: the
alerts are marked private, shown on screen only and never sent to an AI provider."""

from __future__ import annotations

from collections.abc import Mapping

from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.models.wording import count_noun
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity
from forqen.services.auth import BusinessContext


def _late(gap) -> str:
    return f"{gap.days} day{'s' if gap.days != 1 else ''} late"


def admin_alerts(admin, payroll) -> AlertManifest:
    """`admin`: AdminService; `payroll`: PayrollService."""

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

    def salaries_due(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        due = payroll.salaries_due_within(ctx, 3)
        if due is None:
            return []
        total, day = due
        return [Alert("admin.salaries_due", "admin.salaries_due", "admin", Severity.IMPORTANT, "Salaries due in 3 days", "The total of the salaries due, from payroll.",
                      (("Total", format_inr(total)), ("First date", f"{day:%d %b %Y}")), ("admin-payroll", "Open Payroll"), day.isoformat(), total, private=True)]  # fmt: skip

    def attendance_unmarked(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        found = payroll.yesterday_unmarked(ctx)
        if found is None:
            return []
        day, missing = found
        return [Alert(f"admin.attendance_unmarked:{day.isoformat()}", "admin.attendance_unmarked", "admin", Severity.INFO, "Attendance not marked for yesterday",
                      f"{count_noun(missing, 'staff member', 'staff members')} not marked for {day:%a %d %b}.", (("Date", f"{day:%d %b %Y}"), ("Not marked", str(missing))),
                      ("admin-attendance", "Mark attendance"), day.isoformat(), missing, private=True)]  # fmt: skip

    def stale_advances(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        stale = payroll.stale_advances(ctx)
        if not stale:
            return []
        total = sum(b.balance_paise for b in stale)
        return [Alert("admin.advances_stale", "admin.advances_stale", "admin", Severity.INFO, "Advance balance unrecovered for 3 months",
                      "Nothing has been recovered from these balances for 3 months.", tuple((b.name, format_inr(b.balance_paise)) for b in stale[:5]),
                      ("admin-payroll", "Open Payroll"), ",".join(str(b.staff_id) for b in stale), total, private=True)]  # fmt: skip

    view = Permission.ADMIN_VIEW
    pay = Permission.PAYROLL_VIEW
    return AlertManifest("admin", "Admin", (
        AlertRule("admin.overdue_tasks", "Overdue tasks", "When an open task is past its due date.", view, overdue_tasks),
        AlertRule("admin.reminders_today", "Reminders due today", "When a reminder is due today.", view, reminders_today),
        AlertRule("admin.salaries_due", "Salaries due in 3 days", "When salaries from payroll are due within 3 days. Shows the total only.", pay, salaries_due),
        AlertRule("admin.attendance_unmarked", "Attendance not marked for yesterday", "When an active staff member was not marked yesterday, once attendance or "
                  "payroll is in use.", view, attendance_unmarked),
        AlertRule("admin.advances_stale", "Advance balance unrecovered for 3 months", "When nothing has been recovered from an advance balance for 3 months.",
                  pay, stale_advances),
    ))  # fmt: skip


__all__ = ["admin_alerts"]
