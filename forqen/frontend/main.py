"""Streamlit application shell: page config, theme, sidebar and navigation."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.config import PROJECT_ROOT
from forqen.errors import ForqenError
from forqen.services.auth import BusinessContext, Principal

from .design.components import badge, sidebar_label
from .design.theme import apply_theme
from .pages import build_navigation
from .state import SESSION_BUSINESS_ID, SESSION_REMEMBERED, SESSION_USER_ID, get_services

BRAND = PROJECT_ROOT / "assets" / "brand"
LOGO = BRAND / "forqen-logo-white.png"  # derived from the provided Forqen logo (tools/make_brand_assets.py)
MARK = BRAND / "forqen-mark-white.png"
ICON = BRAND / "forqen-icon.png"


def _sidebar_identity(container, services: AppServices) -> Principal:
    users = services.auth.available_users()
    if not users:
        st.error("No demo users exist. Set FORQEN_SEED_DEMO_DATA=true in .env, delete data/forqen.db and restart.")
        st.stop()
    by_id = {user.id: user for user in users}
    if st.session_state.get(SESSION_USER_ID) not in by_id:
        st.session_state[SESSION_USER_ID] = users[0].id

    with container:
        st.html(badge("Demo mode · no login", "warning", dot=True))
        st.selectbox(
            "View as demo user",
            list(by_id),
            key=SESSION_USER_ID,
            format_func=lambda uid: by_id[uid].display_name,
            help="Switches between synthetic users to show roles and data separation. This is not authentication.",
        )
        st.caption(by_id[st.session_state[SESSION_USER_ID]].email)
    return services.auth.sign_in(st.session_state[SESSION_USER_ID])


def _sidebar_business(container, services: AppServices, principal: Principal) -> BusinessContext | None:
    options = services.access.accessible_businesses(principal)
    with container:
        sidebar_label("Business")
        if not options:
            st.caption("No businesses available.")
            return None
        names = {business.id: business.name for business, _ in options}
        if st.session_state.get(SESSION_BUSINESS_ID) not in names:
            # New session (e.g. after a restart) or a business the user can no longer access:
            # reopen the business they last used rather than whichever sorts first.
            preferred = services.access.preferred_business(principal)
            st.session_state[SESSION_BUSINESS_ID] = preferred if preferred in names else options[0][0].id
        st.selectbox(
            "Business",
            list(names),
            key=SESSION_BUSINESS_ID,
            format_func=names.__getitem__,
            label_visibility="collapsed",
        )
        ctx = services.access.open_business(principal, st.session_state[SESSION_BUSINESS_ID])
        remembered_key = f"{SESSION_REMEMBERED}_{principal.user.id}"
        if st.session_state.get(remembered_key) != ctx.business.id:
            services.access.remember_business(principal, ctx.business.id)
            st.session_state[remembered_key] = ctx.business.id
        st.caption(f"{ctx.business.location} · {ctx.role.label}")
    return ctx


def run() -> None:
    st.set_page_config(
        page_title="Forqen",
        page_icon=str(ICON),
        layout="wide",
        initial_sidebar_state="auto",
    )
    apply_theme()

    try:
        services = get_services()
    except ForqenError as exc:
        st.error(f"**Forqen could not start.** {exc.user_message}", icon=":material/error:")
        st.caption("Compare your .env file with .env.example, fix the value, then restart the app.")
        st.stop()

    st.logo(str(LOGO), size="large", icon_image=str(MARK))
    side_card = st.sidebar.container(key="fq-side-card")
    business_box = side_card.container()
    identity_box = side_card.container()

    try:
        principal = _sidebar_identity(identity_box, services)
        ctx = _sidebar_business(business_box, services, principal)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        st.stop()

    st.navigation(build_navigation(services, ctx), expanded=True).run()
