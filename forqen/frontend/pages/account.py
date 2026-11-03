"""Sign in, sign up, change password, join a business with an invite code, and My account.

Sessions are tab-scoped: the session token lives only in this browser tab's server-side session state (never in the
URL, a cookie or the browser's storage). Reloading or opening a new tab asks the user to sign in again.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services.auth import BusinessContext, Principal

from ..design.components import notice, page_header
from ..design.formatting import md
from ..state import SESSION_BUSINESS_ID, SESSION_TOKEN, flash, show_flash, switch_business

RESET_HELP = (lt("account.forgot_your_password_ask_the_owner"))  # fmt: skip


def _start(services: AppServices, token: str) -> None:
    for key in (SESSION_TOKEN, SESSION_BUSINESS_ID):
        st.session_state.pop(key, None)
    st.session_state[SESSION_TOKEN] = token
    st.rerun()


def render_sign_in(services: AppServices, ctx: BusinessContext | None = None) -> None:
    page_header(tr("account.sign_in_to_forqen"), tr("account.your_business_records_protected_by_your"), eyebrow=tr("account.welcome_back"))
    show_flash()
    with st.form("fq_sign_in", border=True):
        email = st.text_input(tr("account.email"), autocomplete="email")
        password = st.text_input(tr("account.password"), type="password", autocomplete="current-password")
        submitted = st.form_submit_button(tr("account.sign_in"), type="primary", width="stretch")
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
        st.page_link(pages["signup"], label=tr("account.new_here_create_an_account"), icon=":material/person_add:")


def render_sign_up(services: AppServices, ctx: BusinessContext | None = None) -> None:
    page_header(tr("account.create_your_forqen_account"), tr("account.start_your_own_business_on_forqen"),
                eyebrow=tr("account.get_started"))  # fmt: skip
    choice = st.radio(tr("account.how_are_you_joining"), [tr("account.start_a_new_business"), tr("account.join_with_an_invite_code")], horizontal=True)
    with st.form("fq_sign_up", border=True):
        name = st.text_input(tr("account.your_name"), autocomplete="name")
        email = st.text_input(tr("account.email"), autocomplete="email")
        password = st.text_input(tr("account.password"), type="password", autocomplete="new-password",
                                 help=tr("account.at_least_10_characters_common_passwords"))  # fmt: skip
        confirm = st.text_input(tr("account.confirm_password"), type="password", autocomplete="new-password")
        business = code = None
        if choice == tr("account.start_a_new_business"):
            business_name = st.text_input(tr("account.business_name"))
            business_type = st.selectbox(tr("account.business_type"), list(BusinessType), format_func=lambda t: t.label)
            left, right = st.columns(2)
            state, city = left.text_input(tr("account.state")), right.text_input(tr("account.city"))
            business = BusinessProfileInput(business_name, tr("account.in"), tr("account.inr"), business_type, state, city)
        else:
            code = st.text_input(tr("account.invite_code"), placeholder=tr("account.fq_xxxx_xxxx_xxxx"), help=tr("account.the_code_the_business_owner_shared"))
        submitted = st.form_submit_button(tr("account.create_account"), type="primary", width="stretch")
    if submitted:
        if password != confirm:
            st.error(tr("account.the_two_passwords_do_not_match"), icon=":material/error:")
            return
        try:
            signed_in = services.accounts.sign_up(email, name, password, business=business, invite_code=code or "")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("account.welcome_to_forqen"))
            _start(services, signed_in.token)
    pages = st.session_state.get("fq_auth_pages", {})
    if pages.get("login"):
        st.page_link(pages["login"], label=tr("account.already_have_an_account_sign_in"), icon=":material/login:")


def render_forced_change(services: AppServices, principal: Principal) -> None:
    page_header(tr("account.choose_a_new_password"), tr("account.you_signed_in_with_a_one"),
                eyebrow=tr("account.security"))  # fmt: skip
    _change_password_form(services, principal, current_label=tr("account.one_time_password"))


def _change_password_form(services: AppServices, principal: Principal, *, current_label: str = lt("account.current_password")) -> None:
    with st.form("fq_change_password", border=True, clear_on_submit=True):
        current = st.text_input(current_label, type="password", autocomplete="current-password")
        new = st.text_input(tr("account.new_password"), type="password", autocomplete="new-password",
                            help=tr("account.at_least_10_characters_common_passwords"))  # fmt: skip
        confirm = st.text_input(tr("account.confirm_new_password"), type="password", autocomplete="new-password")
        submitted = st.form_submit_button(tr("account.change_password"), type="primary")
    if submitted:
        if new != confirm:
            st.error(tr("account.the_two_new_passwords_do_not"), icon=":material/error:")
            return
        try:
            services.accounts.change_password(principal, current, new, st.session_state.get(SESSION_TOKEN))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("account.password_changed_you_were_signed_out"))
            st.rerun()


def render_account(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    principal = principal or (ctx.principal if ctx else None)
    page_header(tr("account.my_account"), tr("account.your_sign_in_details_and_the"), eyebrow=tr("account.workspace"))
    show_flash()
    if principal is None or not principal.authenticated:
        notice(tr("account.demo_mode_has_no_accounts_switch"), tone="neutral")
        return
    st.markdown(f"**{md(principal.user.display_name)}** · {md(principal.user.email)}")
    with st.container(border=True):
        st.markdown(tr("account.change_password_2"))
        st.caption(tr("account.changing_your_password_signs_you_out"))
        _change_password_form(services, principal)
    with st.container(border=True):
        st.markdown(tr("account.join_a_business"))
        st.caption(tr("account.enter_the_invite_code_a_business"))
        with st.form("fq_join", border=False, clear_on_submit=True):
            code = st.text_input(tr("account.invite_code"), placeholder=tr("account.fq_xxxx_xxxx_xxxx"))
            joined = st.form_submit_button(tr("account.join"))
        if joined:
            try:
                business_id = services.accounts.join_with_invite(principal, code)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                switch_business(business_id)
                flash(tr("account.you_joined_the_business_it_is"))
                st.rerun()


__all__ = ["RESET_HELP", "render_account", "render_forced_change", "render_sign_in", "render_sign_up"]
