"""Sign in, sign up, change password, join a business with an invite code, and My account.

Sessions are tab-scoped: the session token lives only in this browser tab's server-side session state (never in the
URL, a cookie or the browser's storage). Reloading or opening a new tab asks the user to sign in again.
"""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services.auth import BusinessContext, Principal

from ..design.components import notice, page_header
from ..design.formatting import md
from ..state import SESSION_BUSINESS_ID, SESSION_TOKEN, flash, show_flash, switch_business

RESET_HELP = ("Forgot your password? Ask the Owner of your business to reset it from the Members page. They will give "
              "you a one-time password that you change when you sign in. An Owner who is locked out can have it reset "
              "on the server (see the README).")  # fmt: skip


def _start(services: AppServices, token: str) -> None:
    for key in (SESSION_TOKEN, SESSION_BUSINESS_ID):
        st.session_state.pop(key, None)
    st.session_state[SESSION_TOKEN] = token
    st.rerun()


def render_sign_in(services: AppServices, ctx: BusinessContext | None = None) -> None:
    page_header("Sign in to Forqen", "Your business records, protected by your own account.", eyebrow="Welcome back")
    show_flash()
    with st.form("fq_sign_in", border=True):
        email = st.text_input("Email", autocomplete="email")
        password = st.text_input("Password", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
    if submitted:
        try:
            signed_in = services.accounts.sign_in(email, password)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/lock:")
        else:
            _start(services, signed_in.token)
    st.caption(RESET_HELP)
    pages = st.session_state.get("fq_auth_pages", {})
    if pages.get("signup"):
        st.page_link(pages["signup"], label="New here? Create an account", icon=":material/person_add:")


def render_sign_up(services: AppServices, ctx: BusinessContext | None = None) -> None:
    page_header("Create your Forqen account", "Start your own business on Forqen, or join one with an invite code.",
                eyebrow="Get started")  # fmt: skip
    choice = st.radio("How are you joining?", ["Start a new business", "Join with an invite code"], horizontal=True)
    with st.form("fq_sign_up", border=True):
        name = st.text_input("Your name", autocomplete="name")
        email = st.text_input("Email", autocomplete="email")
        password = st.text_input("Password", type="password", autocomplete="new-password",
                                 help="At least 10 characters. Common passwords and your email are not allowed.")  # fmt: skip
        confirm = st.text_input("Confirm password", type="password", autocomplete="new-password")
        business = code = None
        if choice == "Start a new business":
            business_name = st.text_input("Business name")
            business_type = st.selectbox("Business type", list(BusinessType), format_func=lambda t: t.label)
            left, right = st.columns(2)
            state, city = left.text_input("State"), right.text_input("City")
            business = BusinessProfileInput(business_name, "IN", "INR", business_type, state, city)
        else:
            code = st.text_input("Invite code", placeholder="FQ-XXXX-XXXX-XXXX", help="The code the business Owner shared with you.")
        submitted = st.form_submit_button("Create account", type="primary", width="stretch")
    if submitted:
        if password != confirm:
            st.error("The two passwords do not match.", icon=":material/error:")
            return
        try:
            signed_in = services.accounts.sign_up(email, name, password, business=business, invite_code=code or "")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash("Welcome to Forqen.")
            _start(services, signed_in.token)
    pages = st.session_state.get("fq_auth_pages", {})
    if pages.get("login"):
        st.page_link(pages["login"], label="Already have an account? Sign in", icon=":material/login:")


def render_forced_change(services: AppServices, principal: Principal) -> None:
    page_header("Choose a new password", "You signed in with a one-time password. Choose your own to continue.",
                eyebrow="Security")  # fmt: skip
    _change_password_form(services, principal, current_label="One-time password")


def _change_password_form(services: AppServices, principal: Principal, *, current_label: str = "Current password") -> None:
    with st.form("fq_change_password", border=True, clear_on_submit=True):
        current = st.text_input(current_label, type="password", autocomplete="current-password")
        new = st.text_input("New password", type="password", autocomplete="new-password",
                            help="At least 10 characters. Common passwords and your email are not allowed.")  # fmt: skip
        confirm = st.text_input("Confirm new password", type="password", autocomplete="new-password")
        submitted = st.form_submit_button("Change password", type="primary")
    if submitted:
        if new != confirm:
            st.error("The two new passwords do not match.", icon=":material/error:")
            return
        try:
            services.accounts.change_password(principal, current, new, st.session_state.get(SESSION_TOKEN))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash("Password changed. You were signed out everywhere else.")
            st.rerun()


def render_account(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    principal = principal or (ctx.principal if ctx else None)
    page_header("My account", "Your sign-in details and the businesses you belong to.", eyebrow="Workspace")
    show_flash()
    if principal is None or not principal.authenticated:
        notice("Demo mode has no accounts: switch demo users in the sidebar instead.", tone="neutral")
        return
    st.markdown(f"**{md(principal.user.display_name)}** · {md(principal.user.email)}")
    with st.container(border=True):
        st.markdown("**Change password**")
        st.caption("Changing your password signs you out on every other device and browser tab.")
        _change_password_form(services, principal)
    with st.container(border=True):
        st.markdown("**Join a business**")
        st.caption("Enter the invite code a business Owner shared with you.")
        with st.form("fq_join", border=False, clear_on_submit=True):
            code = st.text_input("Invite code", placeholder="FQ-XXXX-XXXX-XXXX")
            joined = st.form_submit_button("Join")
        if joined:
            try:
                business_id = services.accounts.join_with_invite(principal, code)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                switch_business(business_id)
                flash("You joined the business. It is now selected in the sidebar.")
                st.rerun()


__all__ = ["RESET_HELP", "render_account", "render_forced_change", "render_sign_in", "render_sign_up"]
