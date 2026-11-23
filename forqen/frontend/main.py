"""Streamlit application shell: page config, theme, sidebar and navigation."""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, lt, set_language, tr

import logging

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.services.auth import BusinessContext, Principal

from html import escape

from .design.brand import MARK_LIGHT
from .design.components import badge
from .design.formatting import md
from .design.theme import apply_theme, choose_native_mode
from forqen.assistant.core.periods import financial_year
from forqen.models.identity import Permission

from .pages import account, google_sign_in, welcome as welcome_page
from .pages import build_navigation, is_unknown_address, known_page_paths, not_found, not_found_page, setup
from .pages.alerts_panel import bell, open_if_asked
from .pages.sample_ui import SAMPLE_BANNER
from .pages.shell import bottom_bar, draw_sidebar
from .state import SESSION_BUSINESS_ID, SESSION_PAGES, SESSION_REMEMBERED, SESSION_SWITCH_TO, SESSION_TOKEN, SESSION_USER_ID, get_services

DEMO_BANNER = lt("main.demo_mode_not_secure_synthetic_data")

MARK = MARK_LIGHT  # the ForQen mark (design/brand.py): the browser tab and Streamlit's own header; the stylesheet swaps it in dark mode
SESSION_RAIL = "fq_sidebar_rail"  # the sidebar folded to icons only (desktop)
logger = logging.getLogger("forqen.frontend")


def _sidebar_identity(container, services: AppServices) -> Principal:
    users = services.auth.available_users()
    if not users:
        st.error(tr("main.no_demo_users_exist_set_forqen"))
        st.stop()
    by_id = {user.id: user for user in users}
    if st.session_state.get(SESSION_USER_ID) not in by_id:
        st.session_state[SESSION_USER_ID] = users[0].id

    with container:
        st.html(badge(tr("main.demo_mode_not_secure"), "warning", dot=True))
        st.selectbox(
            tr("main.view_as_demo_user"),
            list(by_id),
            key=SESSION_USER_ID,
            format_func=lambda uid: str(by_id[uid].display_name),
            help=tr("main.switches_between_synthetic_users_to_show"),
        )
        st.caption(md(by_id[st.session_state[SESSION_USER_ID]].email))
    return services.auth.sign_in(st.session_state[SESSION_USER_ID])


def _sidebar_business(container, services: AppServices, principal: Principal) -> BusinessContext | None:
    """The business switcher (Shell.dc.html): a real button with the business's initials, name and "city · role"; it opens
    a menu with every business (a tick on the current one) and "Join a business with a code". Escape closes the menu."""
    options = services.access.accessible_businesses(principal)
    with container:
        if not options:
            st.caption(tr("main.no_businesses_available"))
            return None
        names = {business.id: business.name for business, _ in options}
        if (pending := st.session_state.pop(SESSION_SWITCH_TO, None)) in names:
            st.session_state[SESSION_BUSINESS_ID] = pending  # set by a page (a new sample business, an accepted invite) or the menu
        if st.session_state.get(SESSION_BUSINESS_ID) not in names:
            # New session (e.g. after a restart) or a business the user can no longer access:
            # reopen the business they last used rather than whichever sorts first.
            preferred = services.access.preferred_business(principal)
            st.session_state[SESSION_BUSINESS_ID] = preferred if preferred in names else options[0][0].id
        ctx = services.access.open_business(principal, st.session_state[SESSION_BUSINESS_ID])
        remembered_key = f"{SESSION_REMEMBERED}_{principal.user.id}"
        if st.session_state.get(remembered_key) != ctx.business.id:
            services.access.remember_business(principal, ctx.business.id)
            st.session_state[remembered_key] = ctx.business.id
        business = ctx.business
        sub = " · ".join(x for x in (business.location, tr("main.sample_data") if business.is_sample else str(ctx.role.label)) if x)
        with st.container(key="fq-biz-switch"):
            st.html(f'<div class="fq-biz-card" aria-hidden="true"><span class="tile">{escape(initials(business.name))}</span>'
                    f'<span class="txt"><b>{escape(business.name)}</b><small>{escape(sub)}</small></span>'
                    '<span class="msr chev">unfold_more</span></div>')  # fmt: skip
            with st.popover(tr("main.switch_business", name=md(business.name)), key="fq_biz_menu"):
                for n, (other, _) in enumerate(options):
                    current = other.id == business.id
                    with st.container(key=f"fq-biz-{'on' if current else 'off'}-{n}"):
                        st.button(md(other.name), key=f"fq_biz_pick_{n}", width="stretch", on_click=_pick_business, args=(other.id,),
                                  help=tr("main.current_business") if current else None)  # fmt: skip
                st.html('<div class="fq-biz-rule" aria-hidden="true"></div>')
                with st.container(key="fq-biz-join"):
                    if st.button(tr("main.join_with_code"), key="fq_biz_join_open", width="stretch", icon=":material/group_add:"):
                        st.session_state["fq_biz_join"] = not st.session_state.get("fq_biz_join", False)
                    if st.session_state.get("fq_biz_join"):
                        _join_form(services, principal)
    return ctx


def _pick_business(business_id: str) -> None:
    st.session_state[SESSION_SWITCH_TO] = business_id


def _join_form(services: AppServices, principal: Principal) -> None:
    with st.form("fq_biz_join_form", border=False, clear_on_submit=True):
        code = st.text_input(tr("settings.invite_code"), placeholder=tr("settings.fq_xxxx_xxxx_xxxx"))
        joined = st.form_submit_button(tr("settings.join"), type="primary")
    if joined:
        try:
            business_id = services.accounts.join_with_invite(principal, code)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            st.session_state[SESSION_SWITCH_TO] = business_id
            st.session_state["fq_biz_join"] = False
            st.rerun()


FRIENDLY_ERROR = lt("main.something_unexpected_went_wrong_the_details")


def run() -> None:
    """The app, with a last-resort handler: an error outside a page (the sidebar, sign-in) shows a friendly message, and
    the details go only to the server log. Page errors are handled by `guarded` in pages/__init__.py."""
    try:
        _run()
    except Exception:  # st.rerun and st.stop raise BaseException subclasses and pass through
        logger.exception("Unhandled error in the app shell")
        from .pages.error_page import render as error_page

        try:
            apply_theme("system")
        except Exception:  # noqa: BLE001  (the stylesheet itself must never hide the message)
            pass
        error_page("error", on_retry=st.rerun)  # "Something went wrong", never the details


def _run() -> None:
    set_language(DEFAULT_LANGUAGE)  # before anyone is known: the sign-in page
    st.set_page_config(
        page_title=tr("main.forqen"),
        page_icon=str(MARK),
        layout="wide",
        initial_sidebar_state="auto",
    )
    try:
        services = get_services()
    except ForqenError as exc:
        apply_theme("system")
        st.error(tr("main.forqen_could_not_start", user_message=exc.user_message), icon=":material/error:")
        st.caption(tr("main.compare_your_env_file_with_env"))
        st.stop()
    # Streamlit's own error display (anything that still escapes): full details in development, nothing elsewhere.
    st.set_option("client.showErrorDetails", "full" if services.settings.shows_error_details else "none")

    st.logo(str(MARK), size="small", icon_image=str(MARK))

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
        set_language(principal.user.language or DEFAULT_LANGUAGE)
        _appearance(principal)
        if services.accounts.must_change_password(principal):
            st.navigation([st.Page(lambda: account.render_forced_change(services, principal), title=tr("main.choose_a_new_password"),
                                   icon=":material/key:", url_path="change-password", default=True)],
                          position="hidden").run()  # fmt: skip
            return

    # The sidebar (Shell.dc.html), top to bottom: the bell beside the logo, the business switcher, "New", the sections in two
    # groups (they scroll), then Settings and the person with the fold button (always visible at the bottom).
    rail = bool(st.session_state.get(SESSION_RAIL))
    head_box = st.sidebar.container(horizontal=True, gap="small", vertical_alignment="center", key="fq-side-head")
    business_box = st.sidebar.container(key="fq-side-business")
    new_box = st.sidebar.container(key="fq-side-new")
    nav_box = st.sidebar.container(key="fq-nav")
    foot_box = st.sidebar.container(key="fq-side-foot")
    settings_box = foot_box.container(key="fq-nav-foot")
    identity_box = foot_box.container(key="fq-side-identity")
    if rail:
        st.sidebar.html('<span class="fq-rail-on" aria-hidden="true"></span>')

    try:
        if principal is None:
            principal = _sidebar_identity(identity_box, services)
            _appearance(principal)
        ctx = _sidebar_business(business_box, services, principal)
        if ctx is not None:
            st.session_state["fq_business_language"] = ctx.business.default_language
            set_language(principal.user.language or ctx.business.default_language)
        if principal.authenticated:
            _sidebar_user(identity_box, services, principal, ctx, rail=rail)
        else:
            with identity_box:
                _rail_button(rail)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        st.stop()

    if ctx is not None and ctx.business.is_sample:
        st.html(f'<div class="fq-demo-banner fq-sample-banner" role="note">{SAMPLE_BANNER}</div>')  # on every page
    if (not services.settings.demo_mode and ctx is not None and not ctx.business.setup_done
            and ctx.can(Permission.DATA_CONTROL)):  # fmt: skip
        # A new business: its Owner sets it up first (name, type, financial year, the AI choice). Settings is not open yet,
        # so Log out sits in the sidebar until then.
        with identity_box:
            _log_out_button(services)
        st.navigation([st.Page(lambda: setup.render(services, ctx), title=tr("main.set_up_your_business"), icon=":material/storefront:",
                               url_path="setup", default=True)], position="hidden").run()  # fmt: skip
        return
    with financial_year(ctx.business.fy_start_month if ctx else 4):
        nav = build_navigation(services, ctx, principal)
        known = set(nav.pages)
        missing = not_found_page(known, not_found)  # an address the app does not have: "Page not found" at that address
        current = st.navigation([*nav.pages.values(), *([missing] if missing else [])], position="hidden")
        draw_sidebar(nav_box, settings_box, nav, current.url_path, rail=rail)
        if ctx is not None:
            from .pages.shell import new_menu

            with new_box:
                new_menu(ctx, key="fq-side-newmenu")
        bottom_bar(nav, current.url_path)
        with head_box:
            if ctx is not None:
                bell(services, ctx)
        if ctx is not None:
            open_if_asked(services, ctx)
        if missing is None and is_unknown_address(known):
            not_found()  # an address that cannot be a page name at all
        else:
            current.run()


def _appearance(principal: Principal) -> None:
    """The person's own appearance on every page, remembered by the browser for Streamlit's own widgets next time."""
    apply_theme(principal.user.appearance)
    choose_native_mode(principal.user.appearance)  # Streamlit's own tables and menus in the same mode


def _signed_out_navigation(services: AppServices) -> None:
    """Without a session: Welcome at the root, Log in, Sign up (and join). Any page of the signed-in app shows Log in;
    an address the app does not have shows "Page not found"."""
    st.session_state.pop(SESSION_PAGES, None)  # a session that ended without Log out leaves the app's pages behind
    language = account.signed_out_language()
    set_language(language)
    apply_theme("system")  # before sign-in: the browser's own preference
    choose_native_mode("system")
    google_sign_in.handle_return(services, lambda token: account.start_session(services, token))  # back from Google
    welcome = st.Page(lambda: welcome_page.render(services, language=language, on_language=account.choose_language), title=tr("main.forqen"),
                      icon=":material/wb_twilight:", url_path="welcome", default=True)  # fmt: skip
    login = st.Page(lambda: account.render_sign_in(services), title=tr("main.sign_in"), icon=":material/login:", url_path="login")
    signup = st.Page(lambda: account.render_sign_up(services), title=tr("main.create_account"), icon=":material/person_add:",
                     url_path="signup")  # fmt: skip
    from .pages import PUBLIC_PATHS, public_pages

    public = public_pages(lambda render, title, icon, path: st.Page(render, title=str(title), icon=f":material/{icon}:", url_path=path),
                          services, signed_in=False)  # fmt: skip
    st.session_state["fq_auth_pages"] = {"welcome": welcome, "login": login, "signup": signup, **{p.url_path: p for p in public}}
    deep = [st.Page(lambda: account.render_sign_in(services, deep_link=True), title=tr("main.sign_in"), icon=":material/login:", url_path=path)
            for path in known_page_paths() if path not in ("login", "signup", "welcome", *PUBLIC_PATHS)]  # fmt: skip
    from .pages.error_page import render as error_page

    known = {"welcome", "login", "signup", *PUBLIC_PATHS, *known_page_paths()}
    missing = not_found_page(known, lambda: error_page("not_found", on_home=lambda: st.switch_page(welcome)))
    current = st.navigation([welcome, login, signup, *public, *deep, *([missing] if missing else [])], position="hidden")
    if missing is None and is_unknown_address(known):
        error_page("not_found", on_home=lambda: st.switch_page(welcome))
    else:
        current.run()


def _rail_button(rail: bool) -> None:
    """The small, quiet button that folds the sidebar to icons and opens it again (desktop; phones use the bottom bar)."""
    def flip() -> None:
        st.session_state[SESSION_RAIL] = not rail

    with st.container(width="content", key="fq-rail-toggle"):
        st.button("", icon=":material/left_panel_open:" if rail else ":material/left_panel_close:", key="fq_rail_button",
                  help=tr("main.open_sidebar") if rail else tr("main.fold_sidebar"), on_click=flip, type="tertiary")  # fmt: skip


def initials(name: str) -> str:
    words = [w for w in name.split() if w[:1].isalnum()]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def _log_out_button(services: AppServices) -> None:
    if st.button(tr("main.log_out"), icon=":material/logout:", key="fq_log_out", width="stretch", type="tertiary"):
        services.accounts.sign_out(st.session_state.get(SESSION_TOKEN))
        for key in list(st.session_state):
            if str(key).startswith("fq_"):
                del st.session_state[key]
        st.rerun()


def _sidebar_user(container, services: AppServices, principal: Principal, ctx: BusinessContext | None, *, rail: bool = False) -> None:
    """The person at the bottom of the sidebar: photo or initials, name and role, and the fold button on the right.
    Log out is in Settings → Account."""
    name = principal.user.display_name
    photo = services.accounts.photo(principal) if principal.authenticated else None
    if photo:
        import base64

        avatar = f'<img class="fq-side-avatar" src="data:image/png;base64,{base64.b64encode(photo).decode("ascii")}" alt="">'
    else:
        avatar = f'<span class="fq-side-avatar" aria-hidden="true">{escape(initials(name))}</span>'
    role = str(ctx.role.label) if ctx else ""
    with container, st.container(horizontal=True, vertical_alignment="center", gap="small", key="fq-side-user"):
        st.html(f'<div class="fq-side-person">{avatar}<span class="fq-side-who"><b class="fq-side-name">{escape(name)}</b>'
                f'<small>{escape(role)}</small></span></div>', width="stretch")  # fmt: skip
        _rail_button(rail)
