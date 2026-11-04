"""Alerts: what needs attention, worked out from the business's own records by fixed rules (forqen/services/alerts.py).

The Alerts page lists every active alert by severity, with snooze and dismiss, filters by module and the alerts that
resolved in the last 30 days. Home shows the top three in a compact panel; Settings turns rules on or off and edits
their thresholds. Alerts are shown in the app only: Forqen never sends them anywhere.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.modules.inventory.service import PRICE_RULE
from forqen.services.alerts import SNOOZE_DAYS, Alert, Severity
from forqen.services.auth import BusinessContext

from ..design.components import empty_state, page_header, section_title
from ..design.formatting import md
from ..state import flash, page_link, show_flash
from .inventory.common import price_alert_form

KEY = "fq_alerts"
BADGE = {Severity.URGENT: lt("alerts.red_badge_urgent"), Severity.IMPORTANT: lt("alerts.orange_badge_important"),
         Severity.INFO: lt("alerts.blue_badge_for_your_information")}  # fmt: skip
IN_APP_ONLY = lt("alerts.alerts_are_shown_here_in_forqen")


def _figures(alert: Alert) -> str:
    return " · ".join(f"{md(label)}: **{md(value)}**" for label, value in alert.figures)


def _card(services: AppServices, ctx: BusinessContext, alert: Alert, *, compact: bool, names: dict[str, str]) -> None:
    with st.container(border=True, key=f"{KEY}_card_{abs(hash(alert.key))}_{'c' if compact else 'f'}"):
        st.markdown(tr("alerts.nbsp_nbsp_gray", BADGE=str(BADGE[alert.severity]), title=md(alert.title), module=md(names.get(alert.module, alert.module))))
        if not compact:
            st.markdown(md(alert.detail))
        st.caption(_figures(alert))
        if not compact:
            st.caption(tr("alerts.rule", statement=md(alert.statement)))
        url_path, label = alert.link
        if compact:
            page_link(url_path, label, ":material/arrow_forward:")
            return
        act, a, b, c = st.columns([2.2, 1, 1, 1.4], vertical_alignment="center")
        with act:
            page_link(url_path, label, ":material/arrow_forward:")
            _price_settings(services, ctx, alert)
        for col, (_, days) in zip((a, b), SNOOZE_DAYS.items(), strict=True):
            text = tr("alerts.snooze_1_day") if days == 1 else tr("alerts.snooze_1_week")
            if col.button(tr("alerts.snooze", text=text), key=f"{KEY}_snooze{days}_{alert.key}", icon=":material/snooze:"):
                _act(lambda d=days: services.alerts.snooze(ctx, alert.key, d), tr("alerts.snoozed_for", text=text))
        if c.button(tr("alerts.dismiss_until_it_changes"), key=f"{KEY}_dismiss_{alert.key}", icon=":material/notifications_off:",
                    help=tr("alerts.hidden_until_it_gets_worse_another")):  # fmt: skip
            _act(lambda: services.alerts.dismiss(ctx, alert.key), tr("alerts.dismissed_until_it_changes"))


def _price_settings(services: AppServices, ctx: BusinessContext, alert: Alert) -> None:
    """A supplier price alert can be changed or muted for its product right here."""
    if alert.rule_id != PRICE_RULE or not ctx.can(Permission.INVENTORY_EDIT):
        return
    product_id = int(alert.key.split(":", 1)[1])
    product = next((p for p in services.parties.products(ctx) if p.id == product_id), None)
    if product is not None:
        with st.popover(tr("alerts.this_product_s_price_alert"), icon=":material/tune:"):
            price_alert_form(services, ctx, product, f"{KEY}_price")


def _act(action, message: str) -> None:
    try:
        action()
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    else:
        flash(message)
        st.rerun()


def _names(services: AppServices) -> dict[str, str]:
    return {m.module: m.name for m in services.alerts.manifests()}


def needs_attention_panel(services: AppServices, ctx: BusinessContext) -> None:
    """Home: the three most severe active alerts, each with its figures and a link to act, and "See all"."""
    view = services.alerts.view(ctx)
    with st.container(border=True, key="fq-needs-attention"):
        head, more = st.columns([3, 1], vertical_alignment="center")
        head.markdown(tr("alerts.needs_attention") + (f" · {len(view.active)}" if view.active else ""))
        with more:
            page_link("alerts", tr("alerts.see_all"), ":material/notifications:")
        if not view.active:
            st.caption(tr("alerts.nothing_needs_your_attention_right_now"))
            return
        names = _names(services)
        for alert in view.active[:3]:
            _card(services, ctx, alert, compact=True, names=names)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("alerts.alerts"), tr("alerts.what_needs_attention_found_by_fixed"),
                eyebrow=tr("alerts.forqen"))  # fmt: skip
    if ctx is None:
        empty_state(tr("alerts.no_business_selected"), tr("alerts.you_are_not_a_member_of"))
        return
    show_flash()
    names = _names(services)
    visible = sorted({s.rule.module for s in services.alerts.settings(ctx) if ctx.can(s.rule.view_permission)},
                     key=lambda m: list(names).index(m))  # fmt: skip
    chosen = st.pills(tr("alerts.modules"), visible, selection_mode="multi", default=visible, format_func=lambda m: str(names.get(m, m)),
                      key=f"{KEY}_modules")  # fmt: skip
    view = services.alerts.view(ctx, set(chosen or visible))
    hidden = [f"{view.snoozed} snoozed" if view.snoozed else "", f"{view.dismissed} dismissed" if view.dismissed else ""]
    st.caption(f"{len(view.active)} active" + "".join(f" · {h}" for h in hidden if h) + f". {IN_APP_ONLY}")
    if not view.active:
        empty_state(tr("alerts.nothing_needs_attention"), tr("alerts.when_something_in_your_records_needs"), glyph="✓")
    for severity in Severity:
        alerts = [a for a in view.active if a.severity is severity]
        if alerts:
            section_title(f"{severity.label} ({len(alerts)})")
            for alert in alerts:
                _card(services, ctx, alert, compact=False, names=names)

    section_title(tr("alerts.resolved_in_the_last_30_days"))
    history = services.alerts.history(ctx)
    if not history:
        st.caption(tr("alerts.no_alert_has_resolved_in_the"))
    for h in history[:50]:
        title = h.title if h.module != "admin" else tr("alerts.admin_item")  # task and reminder titles are not kept in the history view
        st.markdown(tr("alerts.gray_resolved", title=md(title), module=md(names.get(h.module, h.module)), resolved_at=h.resolved_at[:10]))
    if ctx.can(Permission.BUSINESS_EDIT):
        page_link("settings", tr("alerts.turn_alerts_on_or_off_and"), ":material/tune:")


def settings_section(services: AppServices, ctx: BusinessContext) -> None:
    """Settings → Alerts: each rule on or off, and its thresholds, with the defaults shown."""
    if not ctx.can(Permission.BUSINESS_EDIT):
        return
    section_title(tr("alerts.alerts"))
    st.caption(tr("alerts.forqen_checks_your_records_with_these")
               + str(IN_APP_ONLY))  # fmt: skip
    names = _names(services)
    settings = services.alerts.settings(ctx)
    for module in names:
        rules = [s for s in settings if s.rule.module == module]
        if not rules:
            continue
        with st.expander(tr("alerts.module_alerts", module=names[module]), icon=":material/notifications:"):
            for s in rules:
                with st.form(f"{KEY}_rule_{s.rule.id}", border=False):
                    on = st.toggle(f"**{s.rule.name}**", value=s.enabled, help=None)
                    st.caption(md(s.rule.describe(s.values)))
                    values = {}
                    cols = st.columns(max(1, len(s.rule.thresholds))) if s.rule.thresholds else []
                    for col, t in zip(cols, s.rule.thresholds, strict=True):
                        values[t.key] = col.number_input(tr("alerts.default", label=t.label, default=t.default), min_value=t.minimum, max_value=t.maximum,
                                                         value=s.values[t.key], step=1, key=f"{KEY}_{s.rule.id}_{t.key}")  # fmt: skip
                    if st.form_submit_button(tr("alerts.save")):
                        try:
                            services.alerts.save_setting(ctx, s.rule.id, enabled=on, thresholds=values)
                        except ForqenError as exc:
                            st.error(exc.user_message, icon=":material/error:")
                        else:
                            flash(tr("alerts.alert_saved", name=s.rule.name))
                            st.rerun()
                st.divider()


__all__ = ["needs_attention_panel", "render", "settings_section"]
