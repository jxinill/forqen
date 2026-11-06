"""Reminders: upcoming, overdue and repeating; add, edit, mark done (a repeating reminder then gets its next date) and
delete. Reminders appear only in ForQen."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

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

FILTERS = (lt("admin.reminders.upcoming"), lt("admin.reminders.overdue"), lt("admin.reminders.repeating"), lt("admin.reminders.done"), lt("admin.reminders.all"))
UPCOMING_DAYS = 30


def _form(services: AppServices, ctx: BusinessContext, key: str, reminder: Reminder | None = None) -> None:
    with st.form(key, border=True, clear_on_submit=reminder is None):
        title = st.text_input(tr("admin.reminders.title"), value=reminder.title if reminder else "", max_chars=120, placeholder=tr("admin.reminders.e_g_pay_shop_rent"))
        left, right = st.columns(2)
        due = left.date_input(tr("admin.reminders.due_date"), value=reminder.due_date if reminder else services.admin.today(), format="DD/MM/YYYY")
        repeat = right.selectbox(tr("admin.reminders.repeats"), list(Repeat), index=list(Repeat).index(reminder.repeat) if reminder else 0,
                                 format_func=lambda r: str(r.label),
                                 help=tr("admin.reminders.monthly_repeats_on_the_due_date"))  # fmt: skip
        notes = st.text_area(tr("admin.reminders.notes_optional"), value=reminder.notes if reminder else "", max_chars=500, height=70)
        submitted = st.form_submit_button(tr("admin.reminders.save_reminder") if reminder else tr("admin.reminders.add_reminder"), type="primary")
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
        flash(tr("admin.reminders.reminder_saved_it_is_recorded_in"))
        st.rerun()


def _card(services: AppServices, ctx: BusinessContext, r: Reminder) -> None:
    today = services.admin.today()
    tags = []
    if r.repeat is not Repeat.NONE:
        tags.append(badge(r.repeat.label, "info"))
    if r.is_open and r.due_date < today:
        tags.append(badge(tr("admin.reminders.overdue_days", days=(today - r.due_date).days), "warning", dot=True))
    elif r.is_open and r.due_date == today:
        tags.append(badge(tr("admin.reminders.due_today"), "info", dot=True))
    if not r.is_open:
        tags.append(badge(tr("admin.reminders.done"), "success"))
    with st.container(border=True, key=f"adm_rem_{r.id}"):
        st.markdown(f"**{md_html(r.title)}** " + " ".join(tags), unsafe_allow_html=True)  # the title is escaped; badges are HTML
        meta = [tr("admin.reminders.due", due_date=day(r.due_date))]
        if not r.is_open:
            meta.append(tr("admin.reminders.done_by", completed_on=day(r.completed_on), value=md(r.completed_by_name or '—')))
        st.caption(" · ".join(meta))
        if r.notes:
            st.caption(md(r.notes))
        if can_edit(ctx):
            cols = st.columns([1.2, 1, 1, 3])
            if r.is_open and cols[0].button(tr("admin.reminders.mark_done"), key=f"adm_rdone_{r.id}", icon=":material/check:"):
                nxt = services.admin.complete_reminder(ctx, r.id)
                flash(tr("admin.reminders.reminder_done") + (tr("admin.reminders.the_next_one_has_been_added") if nxt else ""))
                st.rerun()
            with cols[1].popover(tr("admin.reminders.edit"), icon=":material/edit:"):
                _form(services, ctx, f"adm_redit_{r.id}", r)
            with cols[2].popover(tr("admin.reminders.delete"), icon=":material/delete:"):
                st.write(tr("admin.reminders.delete_this_reminder_only_this_date"))
                if st.button(tr("admin.reminders.yes_delete"), key=f"adm_rdel_{r.id}", type="primary"):
                    services.admin.delete_reminder(ctx, r.id)
                    flash(tr("admin.reminders.reminder_deleted"))
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("admin.reminders.reminders"), tr("admin.reminders.bills_renewals_and_anything_that_comes"), eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info(tr("admin.reminders.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_notice(services, ctx)
    st.caption(str(REMINDERS_STAY_HERE))
    if can_edit(ctx):
        with st.expander(tr("admin.reminders.add_a_reminder"), icon=":material/event:"):
            _form(services, ctx, "adm_new_reminder")
    else:
        view_only(ctx, tr("admin.reminders.reminders_lower"))
    reminders = services.admin.reminders(ctx)
    if not reminders:
        empty_state(tr("admin.reminders.no_reminders_yet"), tr("admin.reminders.add_reminders_such_as_rent_the"), glyph="◷")  # fmt: skip
        return
    today = services.admin.today()
    choice = st.segmented_control(tr("admin.reminders.show"), [str(x) for x in FILTERS], default=tr("admin.reminders.upcoming"), key="adm_rem_filter") or tr("admin.reminders.upcoming")
    keep = {
        tr("admin.reminders.upcoming"): lambda r: r.is_open and today <= r.due_date <= today + timedelta(days=UPCOMING_DAYS),
        tr("admin.reminders.overdue"): lambda r: r.is_open and r.due_date < today,
        tr("admin.reminders.repeating"): lambda r: r.is_open and r.repeat is not Repeat.NONE,
        tr("admin.reminders.done"): lambda r: not r.is_open,
        tr("admin.reminders.all"): lambda r: True,
    }[choice]
    shown = [r for r in reminders if keep(r)]
    if choice == tr("admin.reminders.done"):
        shown.sort(key=lambda r: r.completed_on or r.due_date, reverse=True)
    section_title(f"{choice} · {len(shown)}" + (tr("admin.reminders.next_days", UPCOMING_DAYS=UPCOMING_DAYS) if choice == tr("admin.reminders.upcoming") else ""))
    if not shown:
        empty_state(tr("admin.reminders.nothing_here"), tr("admin.reminders.no_reminders_match_this_filter"), glyph="◷")
        return
    for r in shown[:60]:
        _card(services, ctx, r)
    if len(shown) > 60:
        st.caption(tr("admin.reminders.showing_60_of", shown=len(shown)))
