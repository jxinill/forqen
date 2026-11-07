"""Process-wide services (cached once per server) and per-session UI keys."""

from __future__ import annotations

from forqen.i18n import lt

from contextvars import ContextVar

import streamlit as st

from forqen.app_factory import AppServices, build_services

SESSION_USER_ID = "fq_demo_user_id"
# The sign-in session token. Tab-scoped: only in this tab's server-side session state, never in the URL or a cookie.
SESSION_TOKEN = "fq_session_token"
SESSION_BUSINESS_ID = "fq_business_id"
SESSION_FLASH = "fq_flash"
SESSION_REMEMBERED = "fq_remembered_business"  # avoids re-saving the same preference on every rerun
SESSION_SWITCH_TO = "fq_switch_to_business"  # a business to select on the next run, before the switcher is drawn


def switch_business(business_id: str) -> None:
    """Select a business on the next run. The sidebar switcher owns SESSION_BUSINESS_ID once it is drawn, so a page
    cannot set it directly; the shell applies this before drawing the switcher."""
    st.session_state[SESSION_SWITCH_TO] = business_id


@st.cache_resource(show_spinner=lt("state.starting_forqen"))
def get_services() -> AppServices:
    return build_services()


SESSION_PAGES = "fq_pages"
# The signed-in person of this page run (set while the navigation is built), for pages that show their own choices.
CURRENT_PRINCIPAL: ContextVar = ContextVar("fq_current_principal", default=None)


def register_pages(pages: dict[str, st.Page]) -> None:
    """Remember this run's navigation pages by url path, for in-app links."""
    st.session_state[SESSION_PAGES] = pages


def page_link(url_path: str, label: str, icon: str | None = None, query_params: dict[str, str] | None = None) -> None:
    """Link to another page, keeping the session (demo user, business) intact."""
    page = st.session_state.get(SESSION_PAGES, {}).get(url_path)
    if page is not None:
        st.page_link(page, label=label, icon=icon, query_params=query_params)


def switch_to(url_path: str) -> None:
    """Go to another page in the same session (keeps the chosen business, chat and uploads)."""
    page = st.session_state.get(SESSION_PAGES, {}).get(url_path)
    if page is not None:
        st.switch_page(page)


def flash(message: str) -> None:
    """Queue a success message to show after the next rerun."""
    st.session_state[SESSION_FLASH] = message


def show_flash() -> None:
    message = st.session_state.pop(SESSION_FLASH, None)
    if message:
        st.toast(message, icon=":material/check_circle:")


def scoped_key(prefix: str, ctx) -> str:
    """A session key for something kept between page runs that holds records or answers: one per business, person and
    role, so switching business, demo user or role in the same browser tab never shows what another one saw."""
    if ctx is None:
        return prefix
    return f"{prefix}_{ctx.business.id}_{ctx.principal.user.id}_{ctx.role.value}"
