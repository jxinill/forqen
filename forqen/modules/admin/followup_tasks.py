"""Admin's implementation of the follow-up task port (forqen/services/followup_tasks.py)."""

from __future__ import annotations

from datetime import date

from forqen.services.auth import BusinessContext

from .models import LinkKind, Priority, TaskDraft
from .service import AdminService


class AdminFollowUpTasks:
    def __init__(self, admin: AdminService) -> None:
        self._admin = admin

    def create_followup_task(self, ctx: BusinessContext, *, title: str, notes: str, due_date: date | None,
                             customer_id: int | None) -> int:  # fmt: skip
        link = (LinkKind.CUSTOMER, customer_id) if customer_id is not None else (None, None)
        return self._admin.add_task(ctx, TaskDraft(title, notes, due_date=due_date, priority=Priority.HIGH,
                                                   link_kind=link[0], link_id=link[1]))  # fmt: skip


__all__ = ["AdminFollowUpTasks"]
