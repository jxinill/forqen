"""Port: create a follow-up task for an overdue customer.

Finance knows who to chase; Admin owns tasks. The shared core defines this interface, the Admin module implements it,
and `app_factory` hands that implementation to Finance, so Finance never imports Admin code or writes an Admin table.
The task goes through Admin's own service, with its permission check and activity log.
"""

from __future__ import annotations

from forqen.i18n import tr

from datetime import date
from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


class FollowUpTasks(Protocol):
    """Implemented by the Admin module."""

    def create_followup_task(self, ctx: BusinessContext, *, title: str, notes: str, due_date: date | None,
                             customer_id: int | None) -> int:  # fmt: skip
        """Creates the task (linked to the customer when there is a customer record); returns its id."""
        ...


class NoFollowUpTasks:
    """Used when no module keeps tasks."""

    def create_followup_task(self, ctx: BusinessContext, *, title: str, notes: str, due_date: date | None,
                             customer_id: int | None) -> int:  # fmt: skip
        raise ValidationError(tr("services.followup_tasks.tasks_are_not_available_in_this"))


__all__ = ["FollowUpTasks", "NoFollowUpTasks"]
