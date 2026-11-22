"""Passwords (Password.dc.html, Phase 8.3): changing it in Settings, and "Forgot your password?" by email.

* Change password (Settings → Password and security): current, new and confirm, with the eye inside each box and a live
  checklist (at least 10 characters; a number or symbol, recommended; both match). On success every other session ends.
* Forgot your password: request → email sent → set a new password → done, or "this link has expired". The page never says
  whether an account uses the email, and shows the address masked. Links work once, for 30 minutes; a new one can be
  asked for after 60 seconds (forqen/services/accounts.py).
* Sending email needs an outside service, which the owner chooses. Until one is set up the page says to ask the business
  owner, who can reset a member's password from Settings → Members and roles.
"""

from __future__ import annotations

import re
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.i18n import tr
from forqen.services.auth import Principal
from forqen.services.security.passwords import MIN_LENGTH

from ..state import flash, show_flash

SENT = "fq_reset_sent"  # (masked email, when a new link may be asked for) after a request
SIDES = {"request": ("side_request_1", "side_request_2"), "sent": ("side_sent_1", "side_sent_2"), "reset": ("side_reset_1", "side_reset_2"),
         "done": ("side_done_1", "side_done_2"), "expired": ("side_expired_1", "side_expired_2")}  # fmt: skip


def P(key: str, **values: object) -> str:  # noqa: N802  (the page's own strings)
    return tr(f"password.{key}", **values)


def checks(new: str, confirm: str) -> list[tuple[bool, str]]:
    """The live checklist under a new password."""
    return [(len(new) >= MIN_LENGTH, P("check_length", n=MIN_LENGTH)),
            (bool(re.search(r"[0-9]", new) or re.search(r"[^A-Za-z0-9]", new)), P("check_mixed")),
            (bool(new) and new == confirm, P("check_match"))]  # fmt: skip


def checklist(new: str, confirm: str) -> None:
    items = "".join(f'<li class="{"ok" if ok else ""}"><span class="dot" aria-hidden="true">{"✓" if ok else ""}</span>{escape(label)}'
                    f'<span class="sr">{escape(P("done_word") if ok else P("not_yet"))}</span></li>' for ok, label in checks(new, confirm))  # fmt: skip
    st.html(f'<ul class="fq-pw-checks" aria-live="polite">{items}</ul>')


def change_password_form(services: AppServices, principal: Principal, token: str | None) -> None:
    """Settings → Password and security → Change password. Signs out every other session on success."""
    with st.container(key="fq-pw-change"):
        version = st.session_state.setdefault("fq_pw_change_v", 0)
        current = st.text_input(P("current"), type="password", autocomplete="current-password", key=f"fq_pw_current_{version}")
        new = st.text_input(P("new"), type="password", autocomplete="new-password", placeholder=P("new_placeholder", n=MIN_LENGTH), key=f"fq_pw_new_{version}")
        confirm = st.text_input(P("confirm"), type="password", autocomplete="new-password", placeholder=P("confirm_placeholder"), key=f"fq_pw_confirm_{version}")
        checklist(new, confirm)
        good = len(new) >= MIN_LENGTH and new == confirm and bool(current)
        if st.button(P("update"), type="primary", key=f"fq_pw_save_{version}", disabled=not good):
            try:
                services.accounts.change_password(principal, current, new, token)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.session_state["fq_pw_change_v"] = version + 1
                st.session_state["fq_set_pw_form"] = False
                flash(P("changed"))
                st.rerun()
        st.caption(P("signs_out_others"))


# --------------------------------------------------------------------------------------------------- Forgot your password


def _art(screen: str) -> None:
    """The night art panel on the left (decorative), with the screen's two line headline."""
    first, second = SIDES[screen]
    st.html(f'<section class="fq-pw-art" aria-hidden="true"><div class="sky"></div><div class="fq-pw-art-text">'
            f'<p class="big">{escape(P(first))}<br><span>{escape(P(second))}</span><i class="cursor"></i></p>'
            f'<p class="small">{escape(P("art_sub"))}</p></div></section>')  # fmt: skip


def _frame(screen: str):
    left, right = st.columns([1.05, 1], gap="large", vertical_alignment="center")
    with left:
        _art(screen)
    return right.container(key=f"fq-pw-card-{screen}")


def _head(title: str, sub: str = "", *, icon: str = "", tone: str = "") -> None:
    badge = f'<div class="fq-pw-icon {tone}"><span class="msr" aria-hidden="true">{icon}</span></div>' if icon else ""
    st.html(f'{badge}<h1 class="fq-pw-title">{escape(title)}</h1>' + (f'<p class="fq-pw-sub">{sub}</p>' if sub else ""))


def _links(go_login, go_signup) -> None:
    with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap="small", key="fq-pw-links"):
        go_login()
        st.html('<span class="fq-pw-bar" aria-hidden="true"></span>', width="content")
        go_signup()


def render_forgot(services: AppServices, *, go_login, go_signup, signed_in: bool = False) -> None:
    """Forgot your password: ask for a link (or, without an email service, ask the business owner)."""
    sent = st.session_state.get(SENT)
    with _frame("sent" if sent else "request"):
        show_flash()
        if sent:
            masked, _ = sent
            _head(P("sent_title"), P("sent_sub", email=f"<strong>{escape(masked)}</strong>"), icon="mail", tone="glow")
            st.caption(P("sent_spam"))
            if st.button(P("send_again"), key="fq_pw_again"):
                st.session_state.pop(SENT, None)
                st.rerun()
        elif not services.accounts.email_available:
            _head(P("request_title"), escape(P("request_sub_no_email")))
            st.html(f'<div class="fq-pw-note"><b>{escape(P("ask_owner_title"))}</b><span>{escape(P("ask_owner"))}</span></div>')
        else:
            _head(P("request_title"), escape(P("request_sub")))
            with st.form("fq_pw_request", border=False):
                email = st.text_input(P("email"), autocomplete="email", placeholder="you@business.in")
                asked = st.form_submit_button(P("send_link"), width="stretch")
            st.caption(P("no_access"))
            if asked and email.strip():
                base = str(st.context.url or "").split("/forgot-password")[0].rstrip("/")
                resend_at = services.accounts.request_reset(email, st.context.ip_address or "", base)
                from forqen.services.accounts import mask_email

                st.session_state[SENT] = (mask_email(email.strip().lower()), resend_at)
                st.rerun()
        if not signed_in:
            _links(go_login, go_signup)


def render_reset(services: AppServices, *, go_login, go_signup, go_forgot) -> None:
    """A reset link (reset-password?token=…): set a new password, or "this link has expired"."""
    token = st.query_params.get("token", "")
    if st.session_state.get("fq_pw_done"):
        with _frame("done"):
            _head(P("done_title"), escape(P("done_sub")), icon="check", tone="good")
            go_login()
        return
    masked = services.accounts.reset_link_email(token) if token else None
    if masked is None:
        with _frame("expired"):
            _head(P("expired_title"), escape(P("expired_sub")), icon="schedule", tone="important")
            go_forgot()
            _links(go_login, go_signup)
        return
    with _frame("reset"):
        _head(P("reset_title"), escape(P("reset_for", email=masked)))
        new = st.text_input(P("new"), type="password", autocomplete="new-password", placeholder=P("new_placeholder", n=MIN_LENGTH), key="fq_pw_reset_new")
        confirm = st.text_input(P("confirm"), type="password", autocomplete="new-password", placeholder=P("confirm_placeholder"), key="fq_pw_reset_confirm")
        checklist(new, confirm)
        if st.button(P("update"), type="primary", width="stretch", key="fq_pw_reset_save", disabled=not (len(new) >= MIN_LENGTH and new == confirm)):
            try:
                services.accounts.reset_with_link(token, new)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.query_params.pop("token", None)  # the link is used up: it leaves the address bar
                st.session_state["fq_pw_done"] = True
                st.rerun()
        st.caption(P("signs_out_everywhere"))
        _links(go_login, go_signup)


__all__ = ["change_password_form", "checklist", "checks", "render_forgot", "render_reset"]
