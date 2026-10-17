"""Shared pieces of the Admin pages (tasks, reminders, staff)."""

from __future__ import annotations

from datetime import date

import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.modules.admin.models import Task
from forqen.services.auth import BusinessContext

from ...design.components import notice

REMINDERS_STAY_HERE = ("Reminders appear only in Forqen (here and in “Due today” on Home). Forqen does not send messages, "
                       "emails or notifications.")  # fmt: skip
NOT_ASSIGNED = "Not assigned"


def admin_eyebrow(ctx: BusinessContext | None) -> str:
    return f"Admin · {ctx.business.name}" if ctx else "Admin"


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.ADMIN_EDIT)


def day(d: date | None) -> str:
    return f"{d:%a %d %b %Y}" if d else "—"


def assignee(task: Task, staff: dict[int, str], members: dict[str, str]) -> str:
    if task.assignee_staff_id is not None:
        return staff.get(task.assignee_staff_id, NOT_ASSIGNED)
    if task.assignee_user_id is not None:
        name = members.get(task.assignee_user_id)
        return f"{name} (app member)" if name else NOT_ASSIGNED
    return NOT_ASSIGNED


def view_only(ctx: BusinessContext, what: str) -> None:
    st.info(f"You have view-only access to {what} as **{ctx.role.label}**. Owners and Admins can make changes.", icon=":material/lock:")


def demo_notice(services: AppServices, ctx: BusinessContext) -> None:
    if services.admin.data_state(ctx).has_demo:
        notice("The staff, tasks and reminders here are synthetic DEMO DATA for a fictional business.", title="DEMO DATA", tone="warning")


__all__ = ["NOT_ASSIGNED", "REMINDERS_STAY_HERE", "admin_eyebrow", "assignee", "can_edit", "day", "demo_notice", "view_only"]
