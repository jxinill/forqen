"""The alerts panel (Notifications.dc.html): a bell with the unread count beside the logo opens a panel that slides out
from the left, with All and Unread, alerts grouped by date, each with its severity, what holds and since when, one main
action, Snooze and Mark as read; Alert settings, Resolved in the last 30 days and Mark all as read at the bottom.

"Read" only clears the dot and the badge, for this person: an alert stays until its condition clears, or it is snoozed
or dismissed, exactly as before (forqen/services/alerts.py). Alerts are shown in the app only: ForQen never sends them.
"""

from __future__ import annotations

from forqen.i18n import tr

from datetime import timedelta
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.dates import short_date
from forqen.services.alerts import SNOOZE_DAYS, InboxEntry, Severity
from forqen.services.auth import BusinessContext

from ..state import page_link, scoped_key

KEY = "fq_alerts_panel"
SESSION_OPEN = "fq_open_alerts"
_LEVEL = {Severity.URGENT: "urgent", Severity.IMPORTANT: "important", Severity.INFO: "info"}


def _inbox(services: AppServices, ctx: BusinessContext):
    try:
        return services.alerts.inbox(ctx)
    except ForqenError:
        return None


def bell(services: AppServices, ctx: BusinessContext, *, key: str = "fq-bell") -> None:
    """The bell with this person's unread count; it opens the panel."""
    inbox = _inbox(services, ctx)
    unread = inbox.unread if inbox else 0
    with st.container(width="content", key=f"{key}{'-unread' if unread else ''}"):
        label = str(unread) if unread else ""
        helptext = tr("alerts_panel.bell_unread", count=unread) if unread else tr("alerts_panel.bell")
        if st.button(label or " ", icon=":material/notifications:", key=f"{key}_button", help=helptext):
            open_panel(services, ctx)


def open_panel(services: AppServices, ctx: BusinessContext) -> None:
    st.dialog(tr("alerts_panel.alerts"), width="medium", position="left")(_panel)(services, ctx)


def open_if_asked(services: AppServices, ctx: BusinessContext | None) -> None:
    """Open the panel when the last action asked for it (Mark as read keeps it open; the old Alerts address opens it)."""
    if ctx is not None and st.session_state.pop(SESSION_OPEN, False):
        open_panel(services, ctx)


def _again() -> None:
    st.session_state[SESSION_OPEN] = True
    st.rerun()


def _group(entry: InboxEntry, today) -> str:
    if entry.since >= today:
        return tr("alerts_panel.today")
    if entry.since >= today - timedelta(days=6):
        return tr("alerts_panel.earlier_this_week")
    return tr("alerts_panel.earlier")


def _panel(services: AppServices, ctx: BusinessContext) -> None:
    st.html('<span class="fq-alerts-panel" aria-hidden="true"></span>')
    inbox = _inbox(services, ctx)
    if inbox is None:
        st.caption(tr("alerts_panel.could_not_load"))
        return
    entries = list(inbox.entries)
    views = {"all": tr("alerts_panel.all", count=len(entries)), "unread": tr("alerts_panel.unread", count=inbox.unread)}
    view_key = scoped_key(f"{KEY}_view", ctx)
    choice = st.segmented_control(tr("alerts_panel.show"), list(views), format_func=views.__getitem__, default="all",
                                  key=view_key, label_visibility="collapsed") or "all"  # fmt: skip
    shown = [e for e in entries if choice == "all" or not e.read]
    if not shown:
        st.html(f'<div class="fq-alerts-empty"><strong>{escape(tr("alerts_panel.all_caught_up"))}</strong>'
                f'<span>{escape(tr("alerts_panel.nothing_new"))}</span></div>')  # fmt: skip
    today = services.alerts.today()
    group = ""
    for i, entry in enumerate(shown):
        if (name := _group(entry, today)) != group:
            group = name
            st.html(f'<p class="fq-alerts-group">{escape(name)}</p>')
        _row(services, ctx, entry, i)
    with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key="fq-alerts-foot"):
        page_link("settings-alerts", tr("alerts_panel.alert_settings"), ":material/tune:")
        page_link("settings-alerts", tr("alerts_panel.resolved_30_days"), ":material/history:", query_params={"show": "resolved"})
        if inbox.unread and st.button(tr("alerts_panel.mark_all_read"), key=f"{KEY}_all_read", icon=":material/done_all:"):
            services.alerts.mark_all_read(ctx)
            _again()


def _row(services: AppServices, ctx: BusinessContext, entry: InboxEntry, i: int) -> None:
    alert = entry.alert
    level = _LEVEL[alert.severity]
    state = "read" if entry.read else "unread"
    with st.container(key=f"fq-alert-{level}-{state}-{i}"):
        dot = "" if entry.read else f'<span class="fq-alert-unread" aria-label="{escape(tr("alerts_panel.unread_label"))}"></span>'
        st.html(f'<div class="fq-alert-row"><span class="fq-alert-tile {level}"><span class="fq-alert-dot"></span>{dot}</span>'
                f'<div class="fq-alert-text"><p class="fq-alert-title">{escape(alert.title)}</p>'
                f'<p class="fq-alert-meta"><span class="fq-alert-level {level}">{escape(alert.severity.label)}</span> · '
                f'{escape(tr("alerts_panel.since", day=short_date(entry.since)))}</p>'
                f'<p class="fq-alert-detail">{escape(alert.detail)}</p></div></div>')  # fmt: skip
        with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key=f"fq-alert-actions-{i}"):
            url_path, label = alert.link
            with st.container(width="content", key=f"fq-alert-main-{i}"):
                page_link(url_path, label)
            with st.popover(tr("alerts_panel.snooze"), icon=":material/snooze:"):
                for days in SNOOZE_DAYS.values():
                    text = tr("alerts.snooze_1_day") if days == 1 else tr("alerts.snooze_1_week")
                    if st.button(text, key=f"{KEY}_snooze_{days}_{i}"):
                        _act(lambda d=days: services.alerts.snooze(ctx, alert.key, d))
                if st.button(tr("alerts.dismiss_until_it_changes"), key=f"{KEY}_dismiss_{i}", help=tr("alerts.hidden_until_it_gets_worse_another")):
                    _act(lambda: services.alerts.dismiss(ctx, alert.key))
            if not entry.read and st.button(tr("alerts_panel.mark_read"), key=f"{KEY}_read_{i}", type="tertiary"):
                services.alerts.mark_read(ctx, [alert.key])
                _again()


def _act(action) -> None:
    try:
        action()
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    else:
        _again()


__all__ = ["bell", "open_if_asked", "open_panel"]
