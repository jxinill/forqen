"""Team (Team.dc.html): People, Attendance and Payroll.

People: a card per person with today's status and this month's attendance, today's count in the dark card with "Mark
attendance", and the next salary day for people who may see pay. Attendance: one tap per person, day by day, and "Mark
everyone not marked as present". Payroll stays as it is (owners and accountants only). Every figure comes from the
existing attendance and payroll calculations; a day nobody marks stays "not marked", never assumed present."""

from __future__ import annotations

from forqen.i18n import tr

from datetime import date, timedelta
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.dates import long_date, short_date
from forqen.models.identity import Permission
from forqen.models.money import format_number, money_view
from forqen.modules.admin.payroll import Attendance
from forqen.services.auth import BusinessContext

from ..design.components import empty_state
from ..state import SESSION_PAGES, flash, show_flash
from .admin import staff as staff_page
from .admin.attendance import _can_mark
from .finance.common import money
from .product_photo import initials

KEY = "fq_team"
DAY_KEY = f"{KEY}_day"
TODAY_TONE = {Attendance.PRESENT: "success", Attendance.HALF_DAY: "warning", Attendance.ABSENT: "danger", Attendance.PAID_LEAVE: "info",
              Attendance.UNPAID_LEAVE: "warning", Attendance.HOLIDAY: "neutral", Attendance.WEEKLY_OFF: "neutral"}  # fmt: skip


def _today(services: AppServices, ctx: BusinessContext):
    rows = services.payroll.attendance_sheet(ctx, services.payroll.today())
    here = sum(1 for r in rows if r.status in (Attendance.PRESENT, Attendance.HALF_DAY))
    leave = sum(1 for r in rows if r.status in (Attendance.PAID_LEAVE, Attendance.UNPAID_LEAVE))
    unmarked = sum(1 for r in rows if r.status is None and not r.weekly_off)
    return rows, here, leave, unmarked


def people_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    rows, here, _, _ = _today(services, ctx)
    if not rows:
        return tr("team.no_one_yet")
    return tr("team.people_here_today", people=len(rows), here=here)


def _go(url_path: str) -> None:
    page = st.session_state.get(SESSION_PAGES, {}).get(url_path)
    if page is not None:
        st.switch_page(page)


# -------------------------------------------------------------------------------------------------------------- People


def people(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        staff_page.render(services, ctx)
        return
    show_flash()
    rows, here, leave, unmarked = _today(services, ctx)
    if not rows:
        staff_page.render(services, ctx)
        return
    today = services.payroll.today()
    month = services.payroll.attendance_by_person(ctx, today.replace(day=1), today)
    left, right = st.columns([3, 1.3], gap="large")
    with left, st.container(horizontal=True, wrap=True, gap="medium", key="fq-team-cards"):
        for r in rows:
            attended, marked = month.get(r.staff_id, (0, 0))
            pct = int(attended * 100 / marked) if marked else 0
            status = r.label if r.status is not None or r.weekly_off else tr("team.not_marked")
            tone = TODAY_TONE.get(r.status, "neutral") if r.status is not None else "neutral"
            att = tr("team.days_of", attended=format_number(attended, 0 if attended == int(attended) else 1), marked=marked) if marked else tr("team.no_days_marked")
            st.html(f'<div class="fq-person"><div class="top"><span class="fq-chip">{escape(r.job_title or tr("team.team"))}</span>'
                    f'<span class="fq-badge {tone}">{escape(status)}</span></div>'
                    f'<div class="who"><span class="fq-avatar">{escape(initials(r.name))}</span><b>{escape(r.name)}</b></div>'
                    f'<div class="month"><span>{escape(tr("team.this_month_attendance"))}</span><span>{escape(att)}</span></div>'
                    f'<div class="bar"><span style="width:{pct}%"></span></div></div>')  # fmt: skip
    with right:
        with st.container(key="fq-hero-team"):
            st.html(f'<p class="fq-hero-eyebrow">{escape(tr("team.today", day=long_date(today)))}</p>'
                    f'<p class="fq-hero-figure">{escape(tr("team.here_of", here=here, people=len(rows)))}</p>'
                    f'<p class="fq-hero-note">{escape(tr("team.on_leave_not_marked", leave=leave, unmarked=unmarked))}</p>')  # fmt: skip
            with st.container(width="content", key="fq-accent-btn-attendance"):
                if st.button(tr("team.mark_attendance"), key=f"{KEY}_mark", icon=":material/how_to_reg:"):
                    _go("team-attendance")
        if ctx.can(Permission.PAYROLL_VIEW) and ctx.can(Permission.FINANCE_VIEW):
            _salary_card(services, ctx, today)
    with st.expander(tr("team.add_or_edit_people"), icon=":material/badge:"):
        staff_page.render(services, ctx)


def _salary_card(services: AppServices, ctx: BusinessContext, today: date) -> None:
    try:
        outlook = services.payroll.outlook(ctx, today, today + timedelta(days=45))
    except ForqenError:
        return
    if not outlook.set_up:
        return
    with st.container(key="fq-card-salary"):
        if outlook.due:
            due = outlook.due[0]
            with money_view((due.amount_paise,)):
                amount = money(due.amount_paise)
            st.html(f'<p class="fq-kpi-label">{escape(tr("team.next_salary_day"))}</p><p class="fq-kpi-value">{escape(long_date(due.day))}</p>'
                    f'<p class="fq-panel-empty">{escape(tr("team.to_pay_only_you", amount=amount))}</p>')  # fmt: skip
        else:
            st.html(f'<p class="fq-kpi-label">{escape(tr("team.next_salary_day"))}</p><p class="fq-panel-empty">{escape(tr("team.nothing_due"))}</p>')
        if st.button(tr("team.open_payroll"), key=f"{KEY}_payroll"):
            _go("team-payroll")


# ---------------------------------------------------------------------------------------------------------- Attendance


def _save(services: AppServices, ctx: BusinessContext, staff_id: int, day: date, key: str) -> None:
    try:
        services.payroll.mark(ctx, staff_id, day, st.session_state.get(key))
    except ForqenError as exc:
        st.session_state[f"{KEY}_error"] = exc.user_message


def attendance(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        st.info(tr("admin.attendance.you_are_not_a_member_of"), icon=":material/info:")
        return
    ctx.require(Permission.ADMIN_VIEW)
    today = services.payroll.today()
    day = min(st.session_state.get(DAY_KEY, today), today)
    rows = services.payroll.attendance_sheet(ctx, day)
    if message := st.session_state.pop(f"{KEY}_error", None):
        st.error(message, icon=":material/error:")
    editable = bool(rows) and _can_mark(ctx) and not rows[0].locked
    with st.container(horizontal=True, wrap=True, vertical_alignment="center", gap="small", key="fq-att-bar"):
        if st.button("", icon=":material/chevron_left:", key=f"{KEY}_prev", help=tr("team.previous_day")):
            st.session_state[DAY_KEY] = day - timedelta(days=1)
            st.rerun()
        st.html(f'<span class="fq-att-day">{escape(long_date(day))}</span>', width="content")
        if st.button("", icon=":material/chevron_right:", key=f"{KEY}_next", help=tr("team.next_day"), disabled=day >= today):
            st.session_state[DAY_KEY] = day + timedelta(days=1)
            st.rerun()
        st.space("stretch")
        missing = [r for r in rows if r.status is None and not r.weekly_off]
        if editable and missing and st.button(tr("team.mark_rest_present"), key=f"{KEY}_all_present", icon=":material/done_all:"):
            try:
                for r in missing:
                    services.payroll.mark(ctx, r.staff_id, day, Attendance.PRESENT)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("team.marked_present", count=len(missing)))
                st.rerun()
    show_flash()
    if not rows:
        empty_state(tr("admin.attendance.no_active_staff"), tr("admin.attendance.add_people_on_the_staff_page"), glyph="☺")
        return
    if rows[0].locked:
        st.info(tr("admin.attendance.this_month_s_payroll_is_finalised"), icon=":material/lock:")
    elif ctx.business.is_sample:
        st.info(tr("admin.attendance.this_is_a_sample_business_its"), icon=":material/info:")
    elif not editable:
        st.info(tr("admin.attendance.you_have_view_only_access_as", label=ctx.role.label), icon=":material/visibility:")
    with st.container(key="fq-card-attendance"):
        for r in rows:
            with st.container(horizontal=True, wrap=True, vertical_alignment="center", gap="medium", key=f"fq-att-row-{r.staff_id}"):
                state = r.label if r.status is not None or r.weekly_off else tr("team.not_marked")
                st.html(f'<div class="fq-att-who"><span class="fq-avatar">{escape(initials(r.name))}</span><span><b>{escape(r.name)}</b>'
                        f'<small>{escape(r.job_title or "")}{" · " if r.job_title else ""}{escape(state)}</small></span></div>', width="stretch")  # fmt: skip
                if editable:
                    key = f"{KEY}_{r.staff_id}_{day.isoformat()}"
                    st.pills(tr("admin.attendance.attendance_status"), tuple(Attendance), default=r.status, format_func=lambda a: str(a.label), key=key,
                             label_visibility="collapsed", on_change=_save, args=(services, ctx, r.staff_id, day, key))  # fmt: skip
    st.caption(tr("team.never_assumed"))
    _ = short_date


__all__ = ["attendance", "people", "people_subtitle"]
