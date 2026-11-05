"""Staff directory: the people who work in the business (most never sign in). Pay is on the Payroll page, for those allowed to see it."""

from __future__ import annotations

from forqen.i18n import LANGUAGES, tr

from forqen.i18n import lt

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.admin.models import Staff, StaffDraft
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header, section_title
from ...state import flash, show_flash
from .common import admin_eyebrow, can_edit, day, demo_notice, view_only

FILTERS = (lt("admin.staff.active"), lt("admin.staff.inactive"), lt("admin.staff.all"))


def _form(services: AppServices, ctx: BusinessContext, key: str, person: Staff | None = None) -> None:
    members = {"": tr("admin.staff.not_an_app_member"), **dict(services.admin.members(ctx))}
    with st.form(key, border=True, clear_on_submit=person is None):
        left, right = st.columns(2)
        name = left.text_input(tr("admin.staff.name"), value=person.name if person else "", max_chars=80)
        job = right.text_input(tr("admin.staff.job_title"), value=person.job_title if person else "", max_chars=60, placeholder=tr("admin.staff.e_g_cashier"))
        phone = left.text_input(tr("admin.staff.phone_optional"), value=person.phone if person else "", max_chars=20)
        has_joined = right.checkbox(tr("admin.staff.joining_date_known"), value=bool(person and person.joined_on) if person else True)
        joined = right.date_input(tr("admin.staff.joining_date"), value=(person.joined_on if person and person.joined_on else services.admin.today()),
                                  max_value=services.admin.today(), format="DD/MM/YYYY")  # fmt: skip
        current = person.member_user_id if person and person.member_user_id in members else ""
        member = left.selectbox(tr("admin.staff.app_member_optional"), list(members), index=list(members).index(current), format_func=members.get,
                                help=tr("admin.staff.link_this_person_to_their_forqen"))  # fmt: skip
        active = st.checkbox(tr("admin.staff.works_here_now_active"), value=person.active if person else True)
        unpaid = st.checkbox(tr("admin.staff.not_paid_through_payroll_for_example"), value=person.not_on_payroll if person else False,
                             help=tr("admin.staff.they_stay_in_attendance_and_tasks"))  # fmt: skip
        choices = ["", *LANGUAGES]
        language = right.selectbox(tr("admin.staff.payslip_language"), choices, index=choices.index(person.language if person and person.language in LANGUAGES else ""),
                                   format_func=lambda code: str(LANGUAGES.get(code) or tr("admin.staff.business_default_language", name=LANGUAGES.get(ctx.business.default_language, "English"))))  # fmt: skip
        submitted = st.form_submit_button(tr("admin.staff.save") if person else tr("admin.staff.add_staff_member"), type="primary")
    if submitted:
        try:
            draft = StaffDraft(name, job, phone, joined if has_joined else None, active, member or None, unpaid, language)
            if person is None:
                services.admin.add_staff(ctx, draft)
            else:
                services.admin.update_staff(ctx, person.id, draft)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("admin.staff.staff_record_saved_it_is_recorded"))
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("admin.staff.staff"), tr("admin.staff.the_people_who_work_in_your"), eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info(tr("admin.staff.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_notice(services, ctx)
    if can_edit(ctx):
        with st.expander(tr("admin.staff.add_a_staff_member"), icon=":material/person_add:"):
            _form(services, ctx, "adm_new_staff")
    else:
        view_only(ctx, tr("admin.staff.the_staff_directory"))
    staff = services.admin.staff(ctx)
    if not staff:
        empty_state(tr("admin.staff.no_staff_yet"), tr("admin.staff.add_the_people_who_work_in"), glyph="☺")  # fmt: skip
        return
    choice = st.segmented_control(tr("admin.staff.show"), [str(x) for x in FILTERS], default=tr("admin.staff.active"), key="adm_staff_filter") or tr("admin.staff.active")
    shown = [s for s in staff if choice == tr("admin.staff.all") or s.active == (choice == tr("admin.staff.active"))]
    open_tasks: dict[int, int] = {}
    for t in services.admin.tasks(ctx):
        if t.is_open and t.assignee_staff_id is not None:
            open_tasks[t.assignee_staff_id] = open_tasks.get(t.assignee_staff_id, 0) + 1
    members = dict(services.admin.members(ctx))
    section_title(f"{choice} · {len(shown)}")
    if not shown:
        empty_state(tr("admin.staff.nothing_here"), tr("admin.staff.no_staff_match_this_filter"), glyph="☺")
        return
    st.dataframe(pd.DataFrame([{tr("admin.staff.name"): s.name, tr("admin.staff.job_title"): s.job_title or "—", tr("admin.staff.phone"): s.phone or "—", tr("admin.staff.joined"): day(s.joined_on),
                                tr("admin.staff.status"): tr("admin.staff.active") if s.active else tr("admin.staff.inactive"), tr("admin.staff.app_member"): members.get(s.member_user_id or "", "—"),
                                tr("admin.staff.open_tasks"): open_tasks.get(s.id, 0)} for s in shown]), hide_index=True, width="stretch")  # fmt: skip
    if can_edit(ctx):
        section_title(tr("admin.staff.edit_a_staff_record"))
        by_id = {s.id: s for s in staff}
        pick = st.selectbox(tr("admin.staff.staff_member"), list(by_id), format_func=lambda i: str(by_id[i].name), key="adm_staff_pick")
        _form(services, ctx, f"adm_edit_staff_{pick}", by_id[pick])
        with st.popover(tr("admin.staff.delete_this_staff_record"), icon=":material/delete:"):
            st.write(tr("admin.staff.delete_this_record_their_tasks_stay"))
            if st.button(tr("admin.staff.yes_delete"), key=f"adm_staff_del_{pick}", type="primary"):
                services.admin.delete_staff(ctx, pick)
                flash(tr("admin.staff.staff_record_deleted"))
                st.rerun()
