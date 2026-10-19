"""Tasks: filter open, overdue, due this week, assigned to me or by assignee; add, edit, mark done and delete. Anyone who
can view Admin may mark a task assigned to them as done."""

from __future__ import annotations

from datetime import date

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.admin import calculations as calc
from forqen.modules.admin.models import LinkKind, Priority, Task, TaskDraft
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, section_title
from ...design.formatting import md, md_html
from ...state import flash, show_flash
from .common import NOT_ASSIGNED, admin_eyebrow, assignee, can_edit, day, demo_notice, view_only

FILTERS = ("Open", "Overdue", "Due this week", "Assigned to me", "Done", "All")


def _assignee_choices(services: AppServices, ctx: BusinessContext) -> dict[str, str]:
    """{choice key: label}: "" = not assigned, "s:<id>" = a staff member, "u:<id>" = an app member."""
    choices = {"": NOT_ASSIGNED}
    choices |= {f"s:{s.id}": f"{s.name}" + (f" · {s.job_title}" if s.job_title else "") for s in services.admin.staff(ctx) if s.active}
    choices |= {f"u:{uid}": f"{name} (app member)" for uid, name in services.admin.members(ctx)}
    return choices


def _draft(title: str, notes: str, who: str, due: date | None, priority: Priority, kind: LinkKind | None, link: int | None) -> TaskDraft:
    staff_id = int(who[2:]) if who.startswith("s:") else None
    user_id = who[2:] if who.startswith("u:") else None
    return TaskDraft(title, notes, staff_id, user_id, due, priority, kind, link if kind else None)


def _task_form(services: AppServices, ctx: BusinessContext, key: str, task: Task | None = None) -> None:
    choices = _assignee_choices(services, ctx)
    current = "" if task is None else (f"s:{task.assignee_staff_id}" if task.assignee_staff_id else
                                       f"u:{task.assignee_user_id}" if task.assignee_user_id else "")  # fmt: skip
    kinds = [None, *LinkKind]
    kind = st.selectbox("Link to a record (optional)", kinds, index=kinds.index(task.link_kind) if task else 0, key=f"{key}_kind",
                        format_func=lambda k: "No link" if k is None else k.label)  # fmt: skip
    options = dict(services.admin.link_options(ctx, kind)) if kind else {}
    with st.form(key, border=True, clear_on_submit=task is None):
        title = st.text_input("Title", value=task.title if task else "", max_chars=120, placeholder="e.g. Follow up overdue invoice")
        notes = st.text_area("Notes (optional)", value=task.notes if task else "", max_chars=500, height=80)
        left, right = st.columns(2)
        who = left.selectbox("Assigned to", list(choices), index=list(choices).index(current) if current in choices else 0,
                             format_func=choices.get)  # fmt: skip
        priority = right.selectbox("Priority", list(Priority), index=list(Priority).index(task.priority) if task else 0,
                                   format_func=lambda p: p.label)  # fmt: skip
        has_due = left.checkbox("Has a due date", value=bool(task and task.due_date) if task else True)
        due = right.date_input("Due date", value=(task.due_date if task and task.due_date else services.admin.today()), format="DD/MM/YYYY")
        link = None
        if kind and options:
            ids = list(options)
            link = st.selectbox(f"{kind.label}", ids, index=ids.index(task.link_id) if task and task.link_id in ids else 0,
                                format_func=options.get)  # fmt: skip
        elif kind:
            st.caption(f"No {kind.value}s yet.")
        submitted = st.form_submit_button("Save task" if task else "Add task", type="primary")
    if submitted:
        try:
            draft = _draft(title, notes, who, due if has_due else None, priority, kind if link else None, link)
            if task is None:
                services.admin.add_task(ctx, draft)
            else:
                services.admin.update_task(ctx, task.id, draft)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash("Task saved. It is recorded in the activity log.")
        st.rerun()


def _filtered(services: AppServices, ctx: BusinessContext, tasks: list[Task], choice: str, who: str) -> list[Task]:
    today = services.admin.today()
    _, sunday = calc.week_bounds(today)
    keep = {
        "Open": lambda t: t.is_open,
        "Overdue": lambda t: calc.is_overdue(t.due_date, t.is_open, today),
        "Due this week": lambda t: t.is_open and t.due_date is not None and t.due_date <= sunday,
        "Assigned to me": lambda t: t.is_open and services.admin.is_mine(ctx, t),
        "Done": lambda t: not t.is_open,
        "All": lambda t: True,
    }[choice]
    out = [t for t in tasks if keep(t)]
    if who:
        out = [t for t in out if (f"s:{t.assignee_staff_id}" if t.assignee_staff_id else f"u:{t.assignee_user_id}" if t.assignee_user_id else "-") == who]
    if choice == "Done":
        return sorted(out, key=lambda t: t.completed_on or date.min, reverse=True)
    return out


def _task_card(services: AppServices, ctx: BusinessContext, task: Task, staff, members) -> None:
    today = services.admin.today()
    late = calc.is_overdue(task.due_date, task.is_open, today)
    tags = []
    if task.priority is Priority.HIGH:
        tags.append(badge("High priority", "danger" if task.is_open else "neutral"))
    if late:
        tags.append(badge(f"Overdue · {calc.days_late(task.due_date, today)} days", "warning", dot=True))
    if not task.is_open:
        tags.append(badge("Done", "success"))
    link = services.admin.link_name(ctx, task.link_kind, task.link_id)
    with st.container(border=True, key=f"adm_task_{task.id}"):
        st.markdown(f"**{md_html(task.title)}** " + " ".join(tags), unsafe_allow_html=True)  # the title is escaped; badges are HTML
        meta = [f"Assigned to: {md(assignee(task, staff, members))}", f"Due: {day(task.due_date)}"]
        if link:
            meta.append(f"{task.link_kind.label}: {md(link)}")
        if not task.is_open:
            meta.append(f"Done {day(task.completed_on)} by {md(task.completed_by_name or '—')}")
        st.caption(" · ".join(meta))
        if task.notes:
            st.caption(md(task.notes))
        cols = st.columns([1.2, 1, 1, 3])
        if services.admin.can_complete(ctx, task):
            label = "Mark done" if task.is_open else "Open again"
            if cols[0].button(label, key=f"adm_done_{task.id}", icon=":material/check:" if task.is_open else ":material/undo:"):
                services.admin.complete_task(ctx, task.id, done=task.is_open)
                flash(f"Task “{md(task.title)}” {'done' if task.is_open else 'opened again'}.")
                st.rerun()
        if can_edit(ctx):
            with cols[1].popover("Edit", icon=":material/edit:"):
                _task_form(services, ctx, f"adm_edit_{task.id}", task)
            with cols[2].popover("Delete", icon=":material/delete:"):
                st.write("Delete this task? This cannot be undone; it is recorded in the activity log.")
                if st.button("Yes, delete", key=f"adm_del_{task.id}", type="primary"):
                    services.admin.delete_task(ctx, task.id)
                    flash("Task deleted.")
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Tasks", "Who needs to do what, and by when.", eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_notice(services, ctx)
    tasks = services.admin.tasks(ctx)
    counts = calc.task_counts(tasks, services.admin.today())
    k = st.columns(4)
    k[0].metric("Open", counts.open)
    k[1].metric("Overdue", counts.overdue)
    k[2].metric("Due today", counts.due_today)
    k[3].metric("Done in the last 7 days", counts.done_last_7_days)
    if can_edit(ctx):
        with st.expander("Add a task", icon=":material/add_task:"):
            _task_form(services, ctx, "adm_new_task")
    else:
        view_only(ctx, "tasks (you can still mark tasks assigned to you as done)")
    if not tasks:
        empty_state("No tasks yet", "Add tasks such as following up an invoice or booking a delivery, assign them to staff and "
                    "track what is overdue.", glyph="✓")  # fmt: skip
        return
    staff = {s.id: s.name for s in services.admin.staff(ctx)}
    members = dict(services.admin.members(ctx))
    left, right = st.columns([3, 2])
    choice = left.segmented_control("Show", FILTERS, default="Open", key="adm_task_filter") or "Open"
    people = {"": "Everyone", "-": NOT_ASSIGNED} | {f"s:{i}": n for i, n in staff.items()} | {f"u:{i}": f"{n} (app member)" for i, n in members.items()}
    who = right.selectbox("Assigned to", list(people), format_func=people.get, key="adm_task_who")
    shown = _filtered(services, ctx, tasks, choice, who)
    section_title(f"{choice} · {len(shown)}")
    if not shown:
        empty_state("Nothing here", "No tasks match this filter.", glyph="✓")
        return
    for task in shown[:60]:
        _task_card(services, ctx, task, staff, members)
    if len(shown) > 60:
        st.caption(f"Showing 60 of {len(shown)}.")
