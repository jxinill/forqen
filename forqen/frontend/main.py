"""Streamlit application shell: page config, theme, sidebar and navigation."""

from __future__ import annotations

import logging

import streamlit as st

from forqen.app_factory import AppServices
from forqen.config import PROJECT_ROOT
from forqen.errors import ForqenError
from forqen.services.auth import BusinessContext, Principal

from .design.components import badge, sidebar_label
from .design.formatting import md
from .design.theme import apply_theme
from forqen.assistant.core.periods import financial_year
from forqen.models.identity import Permission

from .pages import account, build_navigation, setup
from .pages.sample_ui import SAMPLE_BANNER
from .state import SESSION_BUSINESS_ID, SESSION_REMEMBERED, SESSION_SWITCH_TO, SESSION_TOKEN, SESSION_USER_ID, get_services

DEMO_BANNER = "Demo mode, not secure, synthetic data only"

BRAND = PROJECT_ROOT / "assets" / "brand"
LOGO = BRAND / "forqen-logo-white.png"  # derived from the provided Forqen logo (tools/make_brand_assets.py)
MARK = BRAND / "forqen-mark-white.png"
ICON = BRAND / "forqen-icon.png"
logger = logging.getLogger("forqen.frontend")


def _sidebar_identity(container, services: AppServices) -> Principal:
    users = services.auth.available_users()
    if not users:
        st.error("No demo users exist. Set FORQEN_SEED_DEMO_DATA=true in .env, delete data/forqen.db and restart.")
        st.stop()
    by_id = {user.id: user for user in users}
    if st.session_state.get(SESSION_USER_ID) not in by_id:
        st.session_state[SESSION_USER_ID] = users[0].id

    with container:
        st.html(badge("Demo mode · not secure", "warning", dot=True))
        st.selectbox(
            "View as demo user",
            list(by_id),
            key=SESSION_USER_ID,
            format_func=lambda uid: by_id[uid].display_name,
            help="Switches between synthetic users to show roles and data separation. This is not authentication.",
        )
        st.caption(md(by_id[st.session_state[SESSION_USER_ID]].email))
    return services.auth.sign_in(st.session_state[SESSION_USER_ID])


def _sidebar_business(container, services: AppServices, principal: Principal) -> BusinessContext | None:
    options = services.access.accessible_businesses(principal)
    with container:
        sidebar_label("Business")
        if not options:
            st.caption("No businesses available.")
            return None
        names = {business.id: business.name for business, _ in options}
        if (pending := st.session_state.pop(SESSION_SWITCH_TO, None)) in names:
            st.session_state[SESSION_BUSINESS_ID] = pending  # set by a page (a new sample business, an accepted invite)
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
        st.caption(f"{md(ctx.business.location)} · {ctx.role.label}")
    return ctx


FRIENDLY_ERROR = "Something unexpected went wrong. The details have been logged. Reload the page to continue."


def run() -> None:
    """The app, with a last-resort handler: an error outside a page (the sidebar, sign-in) shows a friendly message, and
    the details go only to the server log. Page errors are handled by `guarded` in pages/__init__.py."""
    try:
        _run()
    except Exception:  # st.rerun and st.stop raise BaseException subclasses and pass through
        logger.exception("Unhandled error in the app shell")
        st.error(FRIENDLY_ERROR, icon=":material/error:")


def _run() -> None:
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
    # Streamlit's own error display (anything that still escapes): full details in development, nothing elsewhere.
    st.set_option("client.showErrorDetails", "full" if services.settings.shows_error_details else "none")

    st.logo(str(LOGO), size="large", icon_image=str(MARK))

    if services.settings.demo_mode:
        st.html(f'<div class="fq-demo-banner" role="alert">{DEMO_BANNER}</div>')  # on every page
        principal = None
    else:
        # Every page run checks the session server-side (idle timeout, absolute expiry, logout elsewhere).
        principal = services.accounts.principal_for(st.session_state.get(SESSION_TOKEN))
        if principal is None:
            st.session_state.pop(SESSION_TOKEN, None)
            _signed_out_navigation(services)
            return
        if services.accounts.must_change_password(principal):
            st.navigation([st.Page(lambda: account.render_forced_change(services, principal), title="Choose a new password",
                                   icon=":material/key:", url_path="change-password", default=True)],
                          position="hidden").run()  # fmt: skip
            return

    side_card = st.sidebar.container(key="fq-side-card")
    business_box = side_card.container()
    identity_box = side_card.container()

    try:
        if principal is None:
            principal = _sidebar_identity(identity_box, services)
        ctx = _sidebar_business(business_box, services, principal)
        if principal.authenticated:
            _sidebar_user(identity_box, services, principal, ctx)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        st.stop()

    if ctx is not None and ctx.business.is_sample:
        st.html(f'<div class="fq-demo-banner fq-sample-banner" role="note">{SAMPLE_BANNER}</div>')  # on every page
    if (not services.settings.demo_mode and ctx is not None and not ctx.business.setup_done
            and ctx.can(Permission.DATA_CONTROL)):  # fmt: skip
        # A new business: its Owner sets it up first (name, type, financial year, the AI choice).
        st.navigation([st.Page(lambda: setup.render(services, ctx), title="Set up your business", icon=":material/storefront:",
                               url_path="setup", default=True)], position="hidden").run()  # fmt: skip
        return
    with financial_year(ctx.business.fy_start_month if ctx else 4):
        st.navigation(build_navigation(services, ctx, principal), expanded=True).run()


def _signed_out_navigation(services: AppServices) -> None:
    """Only Sign in and Sign up exist without a session: any other page address shows Sign in."""
    login = st.Page(lambda: account.render_sign_in(services), title="Sign in", icon=":material/login:",
                    url_path="login", default=True)  # fmt: skip
    signup = st.Page(lambda: account.render_sign_up(services), title="Create account", icon=":material/person_add:",
                     url_path="signup")  # fmt: skip
    st.session_state["fq_auth_pages"] = {"login": login, "signup": signup}
    st.navigation([login, signup], position="hidden").run()


def _sidebar_user(container, services: AppServices, principal: Principal, ctx: BusinessContext | None) -> None:
    with container:
        st.markdown(f"**{md(principal.user.display_name)}**")
        st.caption(md(principal.user.email) + (f" · {ctx.role.label} in this business" if ctx else ""))
        if st.button("Log out", icon=":material/logout:", key="fq_log_out", width="stretch"):
            services.accounts.sign_out(st.session_state.get(SESSION_TOKEN))
            for key in list(st.session_state):
                if str(key).startswith("fq_"):
                    del st.session_state[key]
            st.rerun()
