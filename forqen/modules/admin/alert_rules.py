"""Admin's alert rules (forqen/services/alerts.py), read only. Task and reminder titles are the user's own words: the
alerts are marked private, shown on screen only and never sent to an AI provider."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

from collections.abc import Mapping

from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.models.wording import count_noun
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity
from forqen.services.auth import BusinessContext


def _late(gap) -> str:
    return tr("admin.alert_rules.day_late", days=gap.days, value='s' if gap.days != 1 else '')


def admin_alerts(admin, payroll) -> AlertManifest:
    """`admin`: AdminService; `payroll`: PayrollService."""

    def overdue_tasks(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        late = admin.due_today(ctx).overdue_tasks
        if not late:
            return []
        today = admin.today()
        return [Alert("admin.overdue_tasks", "admin.overdue_tasks", "admin", Severity.IMPORTANT,
                      tr("admin.alert_rules.task_overdue", late=len(late), value='s are' if len(late) != 1 else ' is'), tr("admin.alert_rules.open_tasks_past_their_due_date"),
                      tuple((task.title, tr("admin.alert_rules.due", due_date=task.due_date, value=_late(today - task.due_date))) for task in late[:5]),
                      ("admin-tasks", tr("admin.alert_rules.open_tasks")), ",".join(str(task.id) for task in late), len(late), private=True)]  # fmt: skip

    def reminders_today(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        due = admin.due_today(ctx).reminders_today
        if not due:
            return []
        return [Alert("admin.reminders_today", "admin.reminders_today", "admin", Severity.INFO,
                      tr("admin.alert_rules.reminder_due_today", due=len(due), value='s' if len(due) != 1 else ''), tr("admin.alert_rules.reminders_set_for_today"),
                      tuple((r.title, "today") for r in due[:5]), ("admin-reminders", tr("admin.alert_rules.open_reminders")),
                      ",".join(str(r.id) for r in due), len(due), private=True)]  # fmt: skip

    def salaries_due(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        due = payroll.salaries_due_within(ctx, 3)
        if due is None:
            return []
        total, day = due
        return [Alert("admin.salaries_due", "admin.salaries_due", "admin", Severity.IMPORTANT, lt("admin.alert_rules.salaries_due_in_3_days"), tr("admin.alert_rules.the_total_of_the_salaries_due"),
                      ((tr("admin.alert_rules.total"), format_inr(total)), (tr("admin.alert_rules.first_date"), f"{day:%d %b %Y}")), ("admin-payroll", tr("admin.alert_rules.open_payroll")), day.isoformat(), total, private=True)]  # fmt: skip

    def attendance_unmarked(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        found = payroll.yesterday_unmarked(ctx)
        if found is None:
            return []
        day, missing = found
        return [Alert(f"admin.attendance_unmarked:{day.isoformat()}", "admin.attendance_unmarked", "admin", Severity.INFO, lt("admin.alert_rules.attendance_not_marked_for_yesterday"),
                      tr("admin.alert_rules.not_marked_for", missing=count_noun(missing, tr("admin.alert_rules.staff_member"), tr("admin.alert_rules.staff_members")), day=day), ((tr("admin.alert_rules.date"), f"{day:%d %b %Y}"), (tr("admin.alert_rules.not_marked"), str(missing))),
                      ("admin-attendance", tr("admin.alert_rules.mark_attendance")), day.isoformat(), missing, private=True)]  # fmt: skip

    def stale_advances(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        stale = payroll.stale_advances(ctx)
        if not stale:
            return []
        total = sum(b.balance_paise for b in stale)
        return [Alert("admin.advances_stale", "admin.advances_stale", "admin", Severity.INFO, lt("admin.alert_rules.advance_balance_unrecovered_for_3_months"),
                      tr("admin.alert_rules.nothing_has_been_recovered_from_these"), tuple((b.name, format_inr(b.balance_paise)) for b in stale[:5]),
                      ("admin-payroll", tr("admin.alert_rules.open_payroll")), ",".join(str(b.staff_id) for b in stale), total, private=True)]  # fmt: skip

    view = Permission.ADMIN_VIEW
    pay = Permission.PAYROLL_VIEW
    return AlertManifest("admin", lt("admin.alert_rules.admin"), (
        AlertRule("admin.overdue_tasks", lt("admin.alert_rules.overdue_tasks"), lt("admin.alert_rules.when_an_open_task_is_past"), view, overdue_tasks),
        AlertRule("admin.reminders_today", lt("admin.alert_rules.reminders_due_today"), lt("admin.alert_rules.when_a_reminder_is_due_today"), view, reminders_today),
        AlertRule("admin.salaries_due", lt("admin.alert_rules.salaries_due_in_3_days"), lt("admin.alert_rules.when_salaries_from_payroll_are_due"), pay, salaries_due),
        AlertRule("admin.attendance_unmarked", lt("admin.alert_rules.attendance_not_marked_for_yesterday"), lt("admin.alert_rules.when_an_active_staff_member_was"), view, attendance_unmarked),
        AlertRule("admin.advances_stale", lt("admin.alert_rules.advance_balance_unrecovered_for_3_months"), lt("admin.alert_rules.when_nothing_has_been_recovered_from"),
                  pay, stale_advances),
    ))  # fmt: skip


__all__ = ["admin_alerts"]
