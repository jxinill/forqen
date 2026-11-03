"""Admin pages, registered in forqen/frontend/pages/__init__.py under the "admin" module key."""

from __future__ import annotations

from forqen.i18n import lt

from ..finance import SubPage
from forqen.models.identity import Permission

from . import attendance, payroll, reminders, staff, tasks

ADMIN_PAGES: tuple[SubPage, ...] = (
    SubPage(lt("admin.tasks"), "task_alt", "admin-tasks", tasks.render),
    SubPage(lt("admin.reminders"), "event", "admin-reminders", reminders.render),
    SubPage(lt("admin.staff"), "badge", "admin-staff", staff.render),
    SubPage(lt("admin.attendance"), "how_to_reg", "admin-attendance", attendance.render),
    SubPage(lt("admin.payroll"), "payments", "admin-payroll", payroll.render, Permission.PAYROLL_VIEW),
)
