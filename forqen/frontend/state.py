"""Process-wide services (cached once per server) and per-session UI keys."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices, build_services

SESSION_USER_ID = "fq_demo_user_id"
SESSION_BUSINESS_ID = "fq_business_id"
SESSION_FLASH = "fq_flash"


@st.cache_resource(show_spinner="Starting Forqen…")
def get_services() -> AppServices:
    return build_services()


def flash(message: str) -> None:
    """Queue a success message to show after the next rerun."""
    st.session_state[SESSION_FLASH] = message


def show_flash() -> None:
    message = st.session_state.pop(SESSION_FLASH, None)
    if message:
        st.toast(message, icon=":material/check_circle:")
