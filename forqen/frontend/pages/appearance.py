"""Appearance: Light, Dark or Follow my device, saved per person and applied on every page.

Light is the default (docs/design/DESIGN.md). The only control is Settings → Preferences → Theme (Phase 8.3); pages
before sign-in follow the device.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import APPEARANCES
from forqen.services.auth import Principal

from ..design.theme import choose_native_mode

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


__all__ = ["LABELS", "save", "setting"]
