"""Reminders: upcoming, overdue and repeating; add, edit, mark done (a repeating reminder then gets its next date) and
delete. Reminders appear only in Forqen."""

from __future__ import annotations

from datetime import timedelta

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.admin.models import Reminder, ReminderDraft, Repeat
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, section_title
from ...design.formatting import md, md_html
from ...state import flash, show_flash
from .common import REMINDERS_STAY_HERE, admin_eyebrow, can_edit, day, demo_notice, view_only

FILTERS = ("Upcoming", "Overdue", "Repeating", "Done", "All")
UPCOMING_DAYS = 30


def _form(services: AppServices, ctx: BusinessContext, key: str, reminder: Reminder | None = None) -> None:
    with st.form(key, border=True, clear_on_submit=reminder is None):
        title = st.text_input("Title", value=reminder.title if reminder else "", max_chars=120, placeholder="e.g. Pay shop rent")
        left, right = st.columns(2)
        due = left.date_input("Due date", value=reminder.due_date if reminder else services.admin.today(), format="DD/MM/YYYY")
        repeat = right.selectbox("Repeats", list(Repeat), index=list(Repeat).index(reminder.repeat) if reminder else 0,
                                 format_func=lambda r: r.label,
                                 help="Monthly repeats on the due date's day (the month's last day when shorter); yearly on its "
                                      "day and month. Marking it done adds the next date.")  # fmt: skip
        notes = st.text_area("Notes (optional)", value=reminder.notes if reminder else "", max_chars=500, height=70)
        submitted = st.form_submit_button("Save reminder" if reminder else "Add reminder", type="primary")
    if submitted:
        try:
            draft = ReminderDraft(title, due, repeat, notes)
            if reminder is None:
                services.admin.add_reminder(ctx, draft)
            else:
                services.admin.update_reminder(ctx, reminder.id, draft)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash("Reminder saved. It is recorded in the activity log.")
        st.rerun()


def _card(services: AppServices, ctx: BusinessContext, r: Reminder) -> None:
    today = services.admin.today()
    tags = []
    if r.repeat is not Repeat.NONE:
        tags.append(badge(r.repeat.label, "info"))
    if r.is_open and r.due_date < today:
        tags.append(badge(f"Overdue · {(today - r.due_date).days} days", "warning", dot=True))
    elif r.is_open and r.due_date == today:
        tags.append(badge("Due today", "info", dot=True))
    if not r.is_open:
        tags.append(badge("Done", "success"))
    with st.container(border=True, key=f"adm_rem_{r.id}"):
        st.markdown(f"**{md_html(r.title)}** " + " ".join(tags), unsafe_allow_html=True)  # the title is escaped; badges are HTML
        meta = [f"Due: {day(r.due_date)}"]
        if not r.is_open:
            meta.append(f"Done {day(r.completed_on)} by {md(r.completed_by_name or '—')}")
        st.caption(" · ".join(meta))
        if r.notes:
            st.caption(md(r.notes))
        if can_edit(ctx):
            cols = st.columns([1.2, 1, 1, 3])
            if r.is_open and cols[0].button("Mark done", key=f"adm_rdone_{r.id}", icon=":material/check:"):
                nxt = services.admin.complete_reminder(ctx, r.id)
                flash("Reminder done." + (" The next one has been added." if nxt else ""))
                st.rerun()
            with cols[1].popover("Edit", icon=":material/edit:"):
                _form(services, ctx, f"adm_redit_{r.id}", r)
            with cols[2].popover("Delete", icon=":material/delete:"):
                st.write("Delete this reminder? Only this date is deleted; it is recorded in the activity log.")
                if st.button("Yes, delete", key=f"adm_rdel_{r.id}", type="primary"):
                    services.admin.delete_reminder(ctx, r.id)
                    flash("Reminder deleted.")
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Reminders", "Bills, renewals and anything that comes round again.", eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_notice(services, ctx)
    st.caption(REMINDERS_STAY_HERE)
    if can_edit(ctx):
        with st.expander("Add a reminder", icon=":material/event:"):
            _form(services, ctx, "adm_new_reminder")
    else:
        view_only(ctx, "reminders")
    reminders = services.admin.reminders(ctx)
    if not reminders:
        empty_state("No reminders yet", "Add reminders such as rent, the electricity bill or a licence renewal; repeating ones "
                    "come back automatically when you mark them done.", glyph="◷")  # fmt: skip
        return
    today = services.admin.today()
    choice = st.segmented_control("Show", FILTERS, default="Upcoming", key="adm_rem_filter") or "Upcoming"
    keep = {
        "Upcoming": lambda r: r.is_open and today <= r.due_date <= today + timedelta(days=UPCOMING_DAYS),
        "Overdue": lambda r: r.is_open and r.due_date < today,
        "Repeating": lambda r: r.is_open and r.repeat is not Repeat.NONE,
        "Done": lambda r: not r.is_open,
        "All": lambda r: True,
    }[choice]
    shown = [r for r in reminders if keep(r)]
    if choice == "Done":
        shown.sort(key=lambda r: r.completed_on or r.due_date, reverse=True)
    section_title(f"{choice} · {len(shown)}" + (f" (next {UPCOMING_DAYS} days)" if choice == "Upcoming" else ""))
    if not shown:
        empty_state("Nothing here", "No reminders match this filter.", glyph="◷")
        return
    for r in shown[:60]:
        _card(services, ctx, r)
    if len(shown) > 60:
        st.caption(f"Showing 60 of {len(shown)}.")
