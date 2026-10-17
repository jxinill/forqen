"""Admin pages, registered in forqen/frontend/pages/__init__.py under the "admin" module key."""

from __future__ import annotations

from ..finance import SubPage
from . import reminders, staff, tasks

ADMIN_PAGES: tuple[SubPage, ...] = (
    SubPage("Tasks", "task_alt", "admin-tasks", tasks.render),
    SubPage("Reminders", "event", "admin-reminders", reminders.render),
    SubPage("Staff", "badge", "admin-staff", staff.render),
)
