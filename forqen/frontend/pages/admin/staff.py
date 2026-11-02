"""Staff directory: the people who work in the business (most never sign in). Pay is on the Payroll page, for those allowed to see it."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.admin.models import Staff, StaffDraft
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, page_header, section_title
from ...state import flash, show_flash
from .common import admin_eyebrow, can_edit, day, demo_notice, view_only

FILTERS = ("Active", "Inactive", "All")


def _form(services: AppServices, ctx: BusinessContext, key: str, person: Staff | None = None) -> None:
    members = {"": "Not an app member", **dict(services.admin.members(ctx))}
    with st.form(key, border=True, clear_on_submit=person is None):
        left, right = st.columns(2)
        name = left.text_input("Name", value=person.name if person else "", max_chars=80)
        job = right.text_input("Job title", value=person.job_title if person else "", max_chars=60, placeholder="e.g. Cashier")
        phone = left.text_input("Phone (optional)", value=person.phone if person else "", max_chars=20)
        has_joined = right.checkbox("Joining date known", value=bool(person and person.joined_on) if person else True)
        joined = right.date_input("Joining date", value=(person.joined_on if person and person.joined_on else services.admin.today()),
                                  max_value=services.admin.today(), format="DD/MM/YYYY")  # fmt: skip
        current = person.member_user_id if person and person.member_user_id in members else ""
        member = left.selectbox("App member (optional)", list(members), index=list(members).index(current), format_func=members.get,
                                help="Link this person to their Forqen sign-in, so tasks assigned to them show as theirs.")  # fmt: skip
        active = st.checkbox("Works here now (active)", value=person.active if person else True)
        unpaid = st.checkbox("Not paid through payroll (for example a family member)", value=person.not_on_payroll if person else False,
                             help="They stay in attendance and tasks, but are left out of payroll and its alerts.")  # fmt: skip
        submitted = st.form_submit_button("Save" if person else "Add staff member", type="primary")
    if submitted:
        try:
            draft = StaffDraft(name, job, phone, joined if has_joined else None, active, member or None, unpaid)
            if person is None:
                services.admin.add_staff(ctx, draft)
            else:
                services.admin.update_staff(ctx, person.id, draft)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash("Staff record saved. It is recorded in the activity log.")
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Staff", "The people who work in your business. Most of them will never sign in to Forqen.", eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_notice(services, ctx)
    if can_edit(ctx):
        with st.expander("Add a staff member", icon=":material/person_add:"):
            _form(services, ctx, "adm_new_staff")
    else:
        view_only(ctx, "the staff directory")
    staff = services.admin.staff(ctx)
    if not staff:
        empty_state("No staff yet", "Add the people who work in your business (cooks, cashiers, delivery, accounts) so tasks can "
                    "be assigned to them. Pay is kept on the Payroll page, for those allowed to see it.", glyph="☺")  # fmt: skip
        return
    choice = st.segmented_control("Show", FILTERS, default="Active", key="adm_staff_filter") or "Active"
    shown = [s for s in staff if choice == "All" or s.active == (choice == "Active")]
    open_tasks: dict[int, int] = {}
    for t in services.admin.tasks(ctx):
        if t.is_open and t.assignee_staff_id is not None:
            open_tasks[t.assignee_staff_id] = open_tasks.get(t.assignee_staff_id, 0) + 1
    members = dict(services.admin.members(ctx))
    section_title(f"{choice} · {len(shown)}")
    if not shown:
        empty_state("Nothing here", "No staff match this filter.", glyph="☺")
        return
    st.dataframe(pd.DataFrame([{"Name": s.name, "Job title": s.job_title or "—", "Phone": s.phone or "—", "Joined": day(s.joined_on),
                                "Status": "Active" if s.active else "Inactive", "App member": members.get(s.member_user_id or "", "—"),
                                "Open tasks": open_tasks.get(s.id, 0)} for s in shown]), hide_index=True, width="stretch")  # fmt: skip
    if can_edit(ctx):
        section_title("Edit a staff record")
        by_id = {s.id: s for s in staff}
        pick = st.selectbox("Staff member", list(by_id), format_func=lambda i: by_id[i].name, key="adm_staff_pick")
        _form(services, ctx, f"adm_edit_staff_{pick}", by_id[pick])
        with st.popover("Delete this staff record", icon=":material/delete:"):
            st.write("Delete this record? Their tasks stay, unassigned. To keep the history, mark them inactive instead.")
            if st.button("Yes, delete", key=f"adm_staff_del_{pick}", type="primary"):
                services.admin.delete_staff(ctx, pick)
                flash("Staff record deleted.")
                st.rerun()
