"""Shared pieces of the Admin pages (tasks, reminders, staff)."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

from datetime import date

import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.modules.admin.models import Task
from forqen.services.auth import BusinessContext

from ...design.components import notice

REMINDERS_STAY_HERE = (lt("admin.common.reminders_appear_only_in_forqen_here"))  # fmt: skip
NOT_ASSIGNED = lt("admin.common.not_assigned")


def admin_eyebrow(ctx: BusinessContext | None) -> str:
    return tr("admin.common.admin", name=ctx.business.name) if ctx else tr("admin.common.admin_2")


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.ADMIN_EDIT)


def day(d: date | None) -> str:
    return f"{d:%a %d %b %Y}" if d else "—"


def assignee(task: Task, staff: dict[int, str], members: dict[str, str]) -> str:
    if task.assignee_staff_id is not None:
        return staff.get(task.assignee_staff_id, str(NOT_ASSIGNED))
    if task.assignee_user_id is not None:
        name = members.get(task.assignee_user_id)
        return tr("admin.common.app_member", name=name) if name else str(NOT_ASSIGNED)
    return str(NOT_ASSIGNED)


def view_only(ctx: BusinessContext, what: str) -> None:
    st.info(tr("admin.common.you_have_view_only_access_to", what=what, label=ctx.role.label), icon=":material/lock:")


def demo_notice(services: AppServices, ctx: BusinessContext) -> None:
    if services.admin.data_state(ctx).has_demo:
        notice(tr("admin.common.the_staff_tasks_and_reminders_here"), title=tr("admin.common.demo_data"), tone="warning")


__all__ = ["NOT_ASSIGNED", "REMINDERS_STAY_HERE", "admin_eyebrow", "assignee", "can_edit", "day", "demo_notice", "view_only"]
