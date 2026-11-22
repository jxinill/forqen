"""Sign in, sign up, change password, join a business with an invite code, and My account.

Sessions are tab-scoped: the session token lives only in this browser tab's server-side session state (never in the
URL, a cookie or the browser's storage). Reloading or opening a new tab asks the user to sign in again.
"""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, LANGUAGES, lt, set_language, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services.auth import BusinessContext, Principal

from html import escape

from ..design.components import notice, page_header
from ..design.theme import choose_native_mode
from . import night
from .google_sign_in import google_button, render_link
from .google_sign_in import message as google_message
from ..design.formatting import md
from ..state import SESSION_BUSINESS_ID, SESSION_TOKEN, flash, show_flash, switch_business

SIGNED_OUT_LANGUAGE = "fq_signed_out_language"
RESET_HELP = (lt("account.forgot_your_password_ask_the_owner"))  # fmt: skip


def browser_language(accept_language: str) -> str:
    """Hindi or Gujarati when the browser's own first preference among the languages ForQen has is one of them, else English."""
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip().lower().split("-")[0]
        if code in LANGUAGES:
            return code
    return DEFAULT_LANGUAGE


def signed_out_language() -> str:
    """The language chosen before signing in: this tab's choice, kept in the address so a reload keeps it; else the browser's."""
    chosen = st.session_state.get(SIGNED_OUT_LANGUAGE) or st.query_params.get("lang", "")
    if chosen in LANGUAGES:
        st.session_state[SIGNED_OUT_LANGUAGE] = chosen  # kept for the tab: moving to Log in or Sign up drops the address's ?lang
        return chosen
    return browser_language(st.context.headers.get("Accept-Language", ""))


def choose_language(chosen: str) -> None:
    """A language picked before signing in: kept for this tab (and in the address, so a reload keeps it)."""
    if chosen in LANGUAGES:
        st.session_state[SIGNED_OUT_LANGUAGE] = chosen
        st.query_params["lang"] = chosen
        st.rerun()


def language_picker() -> None:
    """English, हिन्दी, ગુજરાતી in the night header of the sign in and sign up pages."""
    current = signed_out_language()
    set_language(current)
    night.header(current, on_language=choose_language, key="fq-night-header-auth")


def _auth_page_link(name: str, label: str, *, query: dict[str, str] | None = None) -> None:
    pages = st.session_state.get("fq_auth_pages", {})
    if pages.get(name):
        st.page_link(pages[name], label=label, query_params=query)


def _night_intro(first: str, second: str, sub: str, *, pills: bool = False) -> None:
    pill_html = ""
    if pills:  # the questions people ask (decorative: the same questions work on Home and the Assistant)
        pill_html = ('<div class="fq-pills" aria-hidden="true">'
                     f'<span class="p1">{escape(tr("login.pill_1"))}</span><span class="p2">{escape(tr("login.pill_2"))}</span>'
                     f'<span class="p3">{escape(tr("login.pill_3"))}</span></div>')  # fmt: skip
    st.html(f'<h1 class="fq-headline fq-night-headline login">{escape(first)}<br><span class="two">{escape(second)}</span></h1>'
            f'<p class="fq-night-sub">{escape(sub)}</p>{pill_html}')  # fmt: skip


def start_session(services: AppServices, token: str) -> None:
    """Sign this tab in with a new session token (password, sign-up or Google)."""
    _start(services, token)


def _start(services: AppServices, token: str) -> None:
    for key in (SESSION_TOKEN, SESSION_BUSINESS_ID):
        st.session_state.pop(key, None)
    st.session_state[SESSION_TOKEN] = token
    from forqen.services.security.devices import device_name

    services.accounts.label_session(token, device_name(st.context.headers.get("User-Agent")))  # "Edge on Windows", for Settings
    principal = services.accounts.principal_for(token)
    choose_native_mode(principal.user.appearance if principal else None)  # the first signed-in page already in their mode
    st.query_params.pop("lang", None)
    st.rerun()


def render_sign_in(services: AppServices, ctx: BusinessContext | None = None, *, deep_link: bool = False) -> None:
    """Log in (Login.dc.html): the questions people ask on the left, the cream card on the right."""
    night.scene("login")
    language_picker()
    left, right = st.columns([1.15, 1], gap="large", vertical_alignment="center")
    with left:
        _night_intro(tr("login.headline_1"), tr("login.headline_2"), tr("login.sub"), pills=True)
    with right, st.container(key="fq-login-card"):
        if render_link(services, lambda token: _start(services, token)):  # back from Google with an email that has an account
            return
        st.html(f'<h2 class="fq-login-title">{escape(tr("login.title"))}</h2>')
        show_flash()
        google_message()
        if deep_link:
            st.info(tr("account.sign_in_to_open_that_page"), icon=":material/login:")
        failed = st.empty()
        with st.form("fq_sign_in", border=False):
            email = st.text_input(tr("login.email"), autocomplete="email")
            password = st.text_input(tr("login.password"), type="password", autocomplete="current-password")
            submitted = st.form_submit_button(tr("login.submit"), width="stretch")
        if submitted:
            try:
                signed_in = services.accounts.sign_in(email, password)
            except ForqenError as exc:
                failed.error(exc.user_message, icon=":material/lock:")  # the same words whether or not the email exists
            else:
                _start(services, signed_in.token)
        google_button(services, mode="login")
        with st.container(horizontal=True, horizontal_alignment="center", key="fq-login-forgot"):
            _auth_page_link("forgot-password", tr("login.forgot_link"))
        st.html('<div class="fq-login-rule"></div>')
        with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap="small", key="fq-login-links-1"):
            st.html(f'<span class="fq-login-q">{escape(tr("login.new_here"))}</span>', width="content")
            _auth_page_link("signup", tr("login.create"))
        with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap="small", key="fq-login-links-2"):
            st.html(f'<span class="fq-login-q muted">{escape(tr("login.invite"))}</span>', width="content")
            _auth_page_link("signup", tr("login.join_team"), query={"join": "1"})


def render_sign_up(services: AppServices, ctx: BusinessContext | None = None) -> None:
    """Create an account, or join a team with an invite code, in the same night style as Log in."""
    night.scene("login")
    language_picker()
    left, right = st.columns([1, 1.15], gap="large", vertical_alignment="top")
    joining = st.query_params.get("join") == "1"
    with left:
        _night_intro(tr("signup.headline_1"), tr("signup.headline_2_join") if joining else tr("signup.headline_2"), tr("signup.sub"))
    with right, st.container(key="fq-login-card"):
        st.html(f'<h2 class="fq-login-title">{escape(tr("signup.title_join") if joining else tr("signup.title"))}</h2>')
        _sign_up_form(services, joining)
        google_button(services, mode="signup")
        st.html('<div class="fq-login-rule"></div>')
        with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap="small", key="fq-login-links-1"):
            st.html(f'<span class="fq-login-q">{escape(tr("signup.have_account"))}</span>', width="content")
            _auth_page_link("login", tr("signup.log_in"))


def _sign_up_form(services: AppServices, joining: bool) -> None:
    options = [tr("account.start_a_new_business"), tr("account.join_with_an_invite_code")]
    choice = st.radio(tr("account.how_are_you_joining"), options, index=1 if joining else 0, horizontal=True)
    with st.form("fq_sign_up", border=False):
        name = st.text_input(tr("account.your_name"), autocomplete="name")
        email = st.text_input(tr("account.email"), autocomplete="email")
        password = st.text_input(tr("account.password"), type="password", autocomplete="new-password",
                                 help=tr("account.at_least_10_characters_common_passwords"))  # fmt: skip
        confirm = st.text_input(tr("account.confirm_password"), type="password", autocomplete="new-password")
        business = code = None
        if choice == tr("account.start_a_new_business"):
            business_name = st.text_input(tr("account.business_name"))
            business_type = st.selectbox(tr("account.business_type"), list(BusinessType), format_func=lambda t: str(t.label))
            left, right = st.columns(2)
            state, city = left.text_input(tr("account.state")), right.text_input(tr("account.city"))
            business = BusinessProfileInput(business_name, "IN", "INR", business_type, state, city)
        else:
            code = st.text_input(tr("account.invite_code"), placeholder=tr("account.fq_xxxx_xxxx_xxxx"), help=tr("account.the_code_the_business_owner_shared"))
        submitted = st.form_submit_button(tr("account.create_account"), width="stretch")
    if submitted:
        if password != confirm:
            st.error(tr("account.the_two_passwords_do_not_match"), icon=":material/error:")
            return
        try:
            signed_in = services.accounts.sign_up(email, name, password, business=business, invite_code=code or "")
            if st.session_state.get(SIGNED_OUT_LANGUAGE) in LANGUAGES:  # the language they chose before signing up stays theirs
                services.accounts.set_language(signed_in.principal, st.session_state[SIGNED_OUT_LANGUAGE])
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("account.welcome_to_forqen"))
            _start(services, signed_in.token)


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
