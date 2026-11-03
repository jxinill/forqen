"""Mark attendance: every active staff member for a chosen date, one tap per status. A day nobody marked stays "not marked",
never "present". No amounts, so anyone who may view Admin sees it; ADMIN_EDIT or PAYROLL_EDIT may mark it. Built for a phone."""

from __future__ import annotations

from forqen.i18n import tr

from datetime import timedelta

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.models.wording import count_noun
from forqen.modules.admin.payroll import NOT_MARKED, Attendance
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header
from ...design.formatting import md
from .common import admin_eyebrow

KEY = "adm_att"
STATUSES = tuple(Attendance)


def _can_mark(ctx: BusinessContext) -> bool:
    return not ctx.business.is_sample and (ctx.can(Permission.ADMIN_EDIT) or ctx.can(Permission.PAYROLL_EDIT))


def _save(services: AppServices, ctx: BusinessContext, staff_id: int, day, key: str) -> None:
    try:
        services.payroll.mark(ctx, staff_id, day, st.session_state.get(key))
    except ForqenError as exc:
        st.session_state[f"{KEY}_error"] = exc.user_message


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("admin.attendance.attendance"), tr("admin.attendance.tap_one_status_per_person_a"), eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    ctx.require(Permission.ADMIN_VIEW)
    today = services.payroll.today()
    day = st.date_input(tr("admin.attendance.date"), value=today - timedelta(days=0), max_value=today, format="DD/MM/YYYY", key=f"{KEY}_day")
    if message := st.session_state.pop(f"{KEY}_error", None):
        st.error(message, icon=":material/error:")
    rows = services.payroll.attendance_sheet(ctx, day)
    if not rows:
        empty_state(tr("admin.attendance.no_active_staff"), tr("admin.attendance.add_people_on_the_staff_page"), glyph="☺")
        return
    missing = sum(1 for r in rows if r.status is None and not r.weekly_off and not r.optional)
    st.caption(f"{day:%A %d %b %Y}: " + (tr("admin.attendance.not_marked", missing=count_noun(missing, 'person', 'people')) if missing else tr("admin.attendance.no_one_is_left_to_mark")))
    editable = _can_mark(ctx) and not rows[0].locked
    if rows[0].locked:
        st.info("This month's payroll is finalised, so its attendance is locked. Reopening the month on the Payroll page unlocks it.", icon=":material/lock:")
    elif ctx.business.is_sample:
        st.info("This is a sample business: its attendance stays as it is.", icon=":material/info:")
    elif not editable:
        st.info(f"You have view-only access as **{ctx.role.label}**.", icon=":material/visibility:")
    for r in rows:
        with st.container(border=True, key=f"{KEY}_card_{r.staff_id}"):
            state = f":blue[{r.label}]" if r.status is not None else (tr("admin.attendance.gray_from_pay_setup", label=r.label) if r.weekly_off else f":orange[{NOT_MARKED}]")
            st.markdown(f"**{md(r.name)}** {tr("admin.attendance.gray", job_title=md(r.job_title)) if r.job_title else ''}  \n{state}")
            if editable:
                key = f"{KEY}_{r.staff_id}_{day.isoformat()}"
                st.pills(tr("admin.attendance.attendance_status"), STATUSES, default=r.status, format_func=lambda a: a.label, key=key, label_visibility="collapsed",
                         on_change=_save, args=(services, ctx, r.staff_id, day, key))  # fmt: skip
    if editable:
        st.caption(tr("admin.attendance.tap_the_chosen_status_again_to"))
