"""Appearance: Light, Dark or Follow my device, saved per person (Settings → Account) and applied on every page.

Light is the default (docs/design/DESIGN.md). Home and the Assistant also have a quick switch between light and dark.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import APPEARANCES
from forqen.services.auth import Principal

from ..design.theme import SHOWN_MODE, choose_native_mode

LABELS = {"light": lt("appearance.light"), "dark": lt("appearance.dark"), "system": lt("appearance.system")}


def save(services: AppServices, principal: Principal, appearance: str) -> None:
    """Save the choice and show it at once (the page is drawn again in the new appearance)."""
    if not principal.authenticated:
        return  # demo mode: the synthetic users keep the default
    try:
        services.accounts.set_appearance(principal, appearance)
    except ForqenError as exc:
        st.toast(exc.user_message, icon=":material/error:")
        return
    choose_native_mode(appearance)  # the next page run brings Streamlit's own widgets along
    st.rerun()


def setting(services: AppServices, principal: Principal) -> None:
    """Settings → Account: Light, Dark, Follow my device."""
    current = principal.user.appearance if principal.user.appearance in APPEARANCES else "light"
    chosen = st.segmented_control(tr("appearance.appearance"), list(APPEARANCES), default=current, format_func=lambda a: str(LABELS[a]),
                                  key="fq_settings_appearance", help=tr("appearance.help"), disabled=not principal.authenticated)  # fmt: skip
    if chosen and chosen != current:
        save(services, principal, chosen)


def switch_button(services: AppServices, principal: Principal, *, key: str) -> None:
    """A quick switch between light and dark (Home and the Assistant); "Follow my device" becomes an explicit choice."""
    dark_now = st.session_state.get(SHOWN_MODE, "light") == "dark"
    label = tr("appearance.light_mode") if dark_now else tr("appearance.dark_mode")
    icon = ":material/light_mode:" if dark_now else ":material/dark_mode:"
    if st.button(label, icon=icon, key=key, help=tr("appearance.switch_help"), disabled=not principal.authenticated):
        save(services, principal, "light" if dark_now else "dark")


__all__ = ["LABELS", "save", "setting", "switch_button"]
