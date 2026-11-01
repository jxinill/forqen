"""Alerts: what needs attention, worked out from the business's own records by fixed rules (forqen/services/alerts.py).

The Alerts page lists every active alert by severity, with snooze and dismiss, filters by module and the alerts that
resolved in the last 30 days. Home shows the top three in a compact panel; Settings turns rules on or off and edits
their thresholds. Alerts are shown in the app only: Forqen never sends them anywhere.
"""

from __future__ import annotations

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
BADGE = {Severity.URGENT: ":red-badge[Urgent]", Severity.IMPORTANT: ":orange-badge[Important]",
         Severity.INFO: ":blue-badge[For your information]"}  # fmt: skip
IN_APP_ONLY = "Alerts are shown here in Forqen only. Forqen does not send them by email, SMS, WhatsApp or notifications."


def _figures(alert: Alert) -> str:
    return " · ".join(f"{md(label)}: **{md(value)}**" for label, value in alert.figures)


def _card(services: AppServices, ctx: BusinessContext, alert: Alert, *, compact: bool, names: dict[str, str]) -> None:
    with st.container(border=True, key=f"{KEY}_card_{abs(hash(alert.key))}_{'c' if compact else 'f'}"):
        st.markdown(f"{BADGE[alert.severity]} &nbsp; **{md(alert.title)}** &nbsp; :gray[{md(names.get(alert.module, alert.module))}]")
        if not compact:
            st.markdown(md(alert.detail))
        st.caption(_figures(alert))
        if not compact:
            st.caption(f"Rule: {md(alert.statement)}")
        url_path, label = alert.link
        if compact:
            page_link(url_path, label, ":material/arrow_forward:")
            return
        act, a, b, c = st.columns([2.2, 1, 1, 1.4], vertical_alignment="center")
        with act:
            page_link(url_path, label, ":material/arrow_forward:")
            _price_settings(services, ctx, alert)
        for col, (text, days) in zip((a, b), SNOOZE_DAYS.items(), strict=True):
            if col.button(f"Snooze {text}", key=f"{KEY}_snooze{days}_{alert.key}", icon=":material/snooze:"):
                _act(lambda d=days: services.alerts.snooze(ctx, alert.key, d), f"Snoozed for {text}.")
        if c.button("Dismiss until it changes", key=f"{KEY}_dismiss_{alert.key}", icon=":material/notifications_off:",
                    help="Hidden until it gets worse: another invoice crosses a threshold, the shortfall deepens, or the amount "
                         "grows by more than 10%."):  # fmt: skip
            _act(lambda: services.alerts.dismiss(ctx, alert.key), "Dismissed until it changes.")


def _price_settings(services: AppServices, ctx: BusinessContext, alert: Alert) -> None:
    """A supplier price alert can be changed or muted for its product right here."""
    if alert.rule_id != PRICE_RULE or not ctx.can(Permission.INVENTORY_EDIT):
        return
    product_id = int(alert.key.split(":", 1)[1])
    product = next((p for p in services.parties.products(ctx) if p.id == product_id), None)
    if product is not None:
        with st.popover("This product's price alert", icon=":material/tune:"):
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
        head.markdown("**Needs attention**" + (f" · {len(view.active)}" if view.active else ""))
        with more:
            page_link("alerts", "See all", ":material/notifications:")
        if not view.active:
            st.caption("Nothing needs your attention right now. Forqen checks your records each time you open a page.")
            return
        names = _names(services)
        for alert in view.active[:3]:
            _card(services, ctx, alert, compact=True, names=names)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Alerts", "What needs attention, found by fixed rules in your own records. Nothing is sent anywhere.",
                eyebrow="Forqen")  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    names = _names(services)
    visible = sorted({s.rule.module for s in services.alerts.settings(ctx) if ctx.can(s.rule.view_permission)},
                     key=lambda m: list(names).index(m))  # fmt: skip
    chosen = st.pills("Modules", visible, selection_mode="multi", default=visible, format_func=lambda m: names.get(m, m),
                      key=f"{KEY}_modules")  # fmt: skip
    view = services.alerts.view(ctx, set(chosen or visible))
    hidden = [f"{view.snoozed} snoozed" if view.snoozed else "", f"{view.dismissed} dismissed" if view.dismissed else ""]
    st.caption(f"{len(view.active)} active" + "".join(f" · {h}" for h in hidden if h) + f". {IN_APP_ONLY}")
    if not view.active:
        empty_state("Nothing needs attention", "When something in your records needs a look, it will appear here.", glyph="✓")
    for severity in Severity:
        alerts = [a for a in view.active if a.severity is severity]
        if alerts:
            section_title(f"{severity.label} ({len(alerts)})")
            for alert in alerts:
                _card(services, ctx, alert, compact=False, names=names)

    section_title("Resolved in the last 30 days")
    history = services.alerts.history(ctx)
    if not history:
        st.caption("No alert has resolved in the last 30 days.")
    for h in history[:50]:
        title = h.title if h.module != "admin" else "Admin item"  # task and reminder titles are not kept in the history view
        st.markdown(f"{md(title)} :gray[· {md(names.get(h.module, h.module))} · resolved {h.resolved_at[:10]}]")
    if ctx.can(Permission.BUSINESS_EDIT):
        page_link("settings", "Turn alerts on or off and change thresholds in Settings", ":material/tune:")


def settings_section(services: AppServices, ctx: BusinessContext) -> None:
    """Settings → Alerts: each rule on or off, and its thresholds, with the defaults shown."""
    if not ctx.can(Permission.BUSINESS_EDIT):
        return
    section_title("Alerts")
    st.caption("Forqen checks your records with these rules and shows what needs attention on Home and the Alerts page. "
               + IN_APP_ONLY)  # fmt: skip
    names = _names(services)
    settings = services.alerts.settings(ctx)
    for module in names:
        rules = [s for s in settings if s.rule.module == module]
        if not rules:
            continue
        with st.expander(f"{names[module]} alerts", icon=":material/notifications:"):
            for s in rules:
                with st.form(f"{KEY}_rule_{s.rule.id}", border=False):
                    on = st.toggle(f"**{s.rule.name}**", value=s.enabled, help=None)
                    st.caption(md(s.rule.describe(s.values)))
                    values = {}
                    cols = st.columns(max(1, len(s.rule.thresholds))) if s.rule.thresholds else []
                    for col, t in zip(cols, s.rule.thresholds, strict=True):
                        values[t.key] = col.number_input(f"{t.label} (default {t.default:,})", min_value=t.minimum, max_value=t.maximum,
                                                         value=s.values[t.key], step=1, key=f"{KEY}_{s.rule.id}_{t.key}")  # fmt: skip
                    if st.form_submit_button("Save"):
                        try:
                            services.alerts.save_setting(ctx, s.rule.id, enabled=on, thresholds=values)
                        except ForqenError as exc:
                            st.error(exc.user_message, icon=":material/error:")
                        else:
                            flash(f"Alert “{s.rule.name}” saved.")
                            st.rerun()
                st.divider()


__all__ = ["needs_attention_panel", "render", "settings_section"]
