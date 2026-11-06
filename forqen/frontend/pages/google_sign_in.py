"""Continue with Google on Log in and Sign up (forqen/services/google_sign_in.py has the flow).

The button appears only when Google sign-in is configured in .env. Pressing it keeps a random binding value in a short
lived cookie in this browser and opens Google's page; Google sends the person back to the app's root with a code, which
`handle_return` completes before any page is drawn. A verified email that already has a ForQen account is linked only
after the ForQen password is entered once (`render_link`).
"""

from __future__ import annotations

from forqen.i18n import tr

import json
from html import escape

import streamlit as st
import streamlit.components.v1 as components

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.services.accounts import ExternalIdentity, LinkNeeded, SignedIn

COOKIE = "fq_google"
PENDING_LINK = "fq_google_link"  # an identity waiting for the ForQen password (server-side session state only)
RETURN_PARAMS = ("code", "state", "scope", "authuser", "prompt", "hd", "error", "error_description", "iss")

_OPEN = """<script>
(function () {
  const secure = window.parent.location.protocol === "https:" ? "; Secure" : "";
  window.parent.document.cookie = "%(cookie)s=" + %(binding)s + "; Path=/; Max-Age=600; SameSite=Lax" + secure;
  window.parent.location.assign(%(url)s);
})();
</script>"""
_FORGET = """<script>
(function () { window.parent.document.cookie = "%(cookie)s=; Path=/; Max-Age=0; SameSite=Lax"; })();
</script>"""


def google_button(services: AppServices, *, mode: str) -> None:
    """"or" and Continue with Google, only when Google sign-in is configured."""
    google = getattr(services, "google", None)
    if google is None:
        return
    st.html(f'<div class="fq-or"><span>{escape(tr("google.or"))}</span></div>')
    if st.button(tr("google.continue"), key=f"fq_google_{mode}", width="stretch", icon=":material/account_circle:"):
        started = google.start(mode)
        st.caption(tr("google.opening"))
        components.html(_OPEN % {"cookie": COOKIE, "binding": json.dumps(started.binding), "url": json.dumps(started.url)}, height=0)


def _forget_cookie() -> None:
    components.html(_FORGET % {"cookie": COOKIE}, height=0)


def handle_return(services: AppServices, start_session) -> None:
    """Complete a sign-in when Google sends the person back (the code and state in the address). Runs before any page."""
    params = st.query_params
    if "state" not in params or ("code" not in params and "error" not in params):
        return
    google = getattr(services, "google", None)
    state, code, error = params.get("state", ""), params.get("code", ""), params.get("error", "")
    for name in RETURN_PARAMS:  # never left in the address bar or the browser history
        params.pop(name, None)
    if google is None:
        return
    try:
        binding = st.context.cookies.get(COOKIE)
    except Exception:  # noqa: BLE001
        binding = None
    _forget_cookie()
    if error:
        google.cancelled(state)
        st.session_state["fq_google_message"] = tr("google.cancelled")
        return
    try:
        outcome = google.finish(state=state, code=code, binding=binding)
    except ForqenError as exc:
        st.session_state["fq_google_message"] = exc.user_message
        return
    if isinstance(outcome, LinkNeeded):
        st.session_state[PENDING_LINK] = outcome.identity
        return
    if isinstance(outcome, SignedIn):
        start_session(outcome.token)


def message() -> None:
    """A Google sign-in problem, shown once on the log in card."""
    if text := st.session_state.pop("fq_google_message", None):
        st.error(text, icon=":material/error:")


def render_link(services: AppServices, start_session) -> bool:
    """The password confirmation that links Google to an existing account. True when it was shown."""
    identity: ExternalIdentity | None = st.session_state.get(PENDING_LINK)
    if identity is None:
        return False
    st.html(f'<h2 class="fq-login-title">{escape(tr("google.link_title"))}</h2>')
    st.html(f'<p class="fq-login-forgot">{escape(tr("google.link_body", email=identity.email))}</p>')
    failed = st.empty()
    with st.form("fq_google_link", border=False):
        password = st.text_input(tr("google.password"), type="password", autocomplete="current-password")
        submitted = st.form_submit_button(tr("google.link"), width="stretch")
    if submitted:
        try:
            signed_in = services.accounts.link_external(identity, password)
        except ForqenError as exc:
            failed.error(exc.user_message, icon=":material/lock:")  # the usual generic message and lockout
        else:
            st.session_state.pop(PENDING_LINK, None)
            start_session(signed_in.token)
    if st.button(tr("google.cancel"), key="fq_google_link_cancel", type="tertiary"):
        st.session_state.pop(PENDING_LINK, None)
        st.rerun()
    return True


__all__ = ["COOKIE", "PENDING_LINK", "google_button", "handle_return", "message", "render_link"]
