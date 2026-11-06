"""Welcome: the page before sign in, at the app's root (Welcome.dc.html).

A two tone headline, what ForQen does, Create account and Log in, and on the right a glimpse from a sample business
(labelled as such: the figures are the trader sample's, not the visitor's).
"""

from __future__ import annotations

from forqen.i18n import tr

from html import escape

import streamlit as st

from forqen.app_factory import AppServices

from . import night


def _go(name: str) -> None:
    pages = st.session_state.get("fq_auth_pages", {})
    if pages.get(name):
        st.switch_page(pages[name])


def _actions() -> None:
    if st.button(tr("welcome.log_in"), key="fq_welcome_login_top", type="tertiary"):
        _go("login")
    if st.button(tr("welcome.create_account") + " →", key="fq_welcome_create_top", type="primary"):
        _go("signup")


def _sample() -> str:
    """The sample business glimpse (illustrative, from the trader sample)."""
    rows = "".join(
        f'<div class="fq-sample-row"><span class="fq-dot danger" aria-hidden="true"></span><span class="t">{escape(text)}</span>'
        f'<span class="lvl danger">{escape(tr("welcome.urgent"))}</span></div>'
        for text in (tr("welcome.sample_cash_short"), tr("welcome.sample_bills_overdue"))
    )
    return (
        f'<div class="fq-sample">'
        f'<div class="fq-sample-label">{escape(tr("welcome.from_a_sample_business"))}</div>'
        f'<div class="fq-sample-panel"><div class="h">{escape(tr("welcome.needs_attention"))}</div>{rows}</div>'
        f'<div class="fq-sample-question">{escape(tr("welcome.sample_question"))}</div>'
        f'<div class="fq-sample-answer"><span class="fq-verified">{escape(tr("welcome.verified_answer"))}</span>'
        f'<div class="lead">{escape(tr("welcome.sample_answer_lead"))}</div>'
        f'<div class="fig">₹7,25,776</div><div class="good">{escape(tr("welcome.sample_margin"))}</div></div>'
        f"</div>"
    )


def render(services: AppServices, *, language: str, on_language) -> None:
    night.scene("welcome")
    night.header(language, on_language=on_language, actions=_actions, key="fq-night-header-welcome")
    left, right = st.columns([1.35, 1], gap="large", vertical_alignment="center")
    with left, st.container(key="fq-welcome-hero"):
        st.html(f'<div class="fq-night-eyebrow">{escape(tr("welcome.eyebrow"))}</div>'
                f'<h1 class="fq-headline fq-night-headline">{escape(tr("welcome.headline_1"))}<br>'
                f'<span class="two">{escape(tr("welcome.headline_2"))}</span></h1>'
                f'<p class="fq-night-sub">{escape(tr("welcome.sub"))}</p>')  # fmt: skip
        with st.container(horizontal=True, gap="small", key="fq-welcome-actions"):
            if st.button(tr("welcome.create_account") + " →", key="fq_welcome_create", type="primary"):
                _go("signup")
            if st.button(tr("welcome.log_in") + " →", key="fq_welcome_login"):
                _go("login")
        st.html(f'<p class="fq-night-note">{escape(tr("welcome.note"))}</p>')
    with right:
        st.html(_sample())


__all__ = ["render"]
