"""The public pages (Phase 8.3): About (About.dc.html), Legal and each legal document (Legal.dc.html), Contact
(Contact.dc.html) and a short Help page. They open without signing in, and inside the app from Settings → ForQen.

Every page has the same top bar and footer (About, Help, Contact, Privacy, Terms, Open source notices, and Log in, or
"Back to ForQen" when signed in), with the current page marked. Links are Streamlit page links, so moving between pages
keeps a signed-in tab signed in. The legal wording is the mockup's, dated the day it was written; docs/LEGAL_REVIEW.md
says it must be reviewed by a qualified person before a public launch.
"""

from __future__ import annotations

from collections.abc import Callable
from html import escape

import streamlit as st

from forqen.i18n import tr

from ..design.brand import WORD
from ..state import SESSION_PAGES
from .assistant import copy_button, copy_script

CONTACT_EMAIL = "contact.jainilm@gmail.com"
LINKEDIN = "https://www.linkedin.com/in/jainilmajmundar"
LEGAL_UPDATED = "22 November 2026"  # the date this wording was written (see docs/LEGAL_REVIEW.md)

DOCS: dict[str, list[str]] = {  # each document: its sections, in order (the words are in the catalogs, public.legal_<doc>_<n>_h/_p)
    "terms": ["who", "account", "data", "advice", "fair", "changes"],
    "privacy": ["collect", "use", "ai", "who", "keep", "rights"],
    "aup": ["not", "wrong"],
    "contact": ["reach", "next"],
    "ai": ["maths", "checked", "off", "limits"],
    "opensource": ["software", "fonts"],
}
INDEX = (  # the Legal index: (card, its links as (label, document))
    ("terms", (("view_terms", "terms"),)),
    ("privacy", (("view_privacy", "privacy"), ("export_delete", "privacy"))),
    ("aup", (("view_aup", "aup"), ("report_misuse", "contact"))),
    ("ai", (("how_checked", "ai"),)),
    ("opensource", (("view_opensource", "opensource"),)),
    ("contact", (("contact_email", "contact"),)),
)


def U(key: str, **values: object) -> str:  # noqa: N802  (the pages' own strings)
    return tr(f"public.{key}", **values)


def _page(name: str):
    """A page by its address: the signed-in app's pages, or the pages before sign-in."""
    return st.session_state.get(SESSION_PAGES, {}).get(name) or st.session_state.get("fq_auth_pages", {}).get(name)


def link(name: str, label: str, *, key: str, query: dict[str, str] | None = None, icon: str | None = None, wide: bool = False) -> None:
    page = _page(name)
    if page is not None:
        with st.container(width="stretch" if wide else "content", key=key):
            st.page_link(page, label=label, query_params=query, icon=icon)


def _signed_in() -> bool:
    return bool(st.session_state.get(SESSION_PAGES)) and "home" in st.session_state.get(SESSION_PAGES, {})


def top_bar(current: str) -> None:
    """The ForQen logo, then About, Help, Contact and Log in (or Back to ForQen), the current page marked."""
    from ..design.brand import logo_html

    bar = st.container(horizontal=True, vertical_alignment="center", gap="medium", key="fq-pub-top")
    with bar:
        st.html(f'<div class="fq-pub-logo">{logo_html(size=30)}</div>', width="content")
        bar.space("stretch")
        for name, label in (("about", U("about")), ("help", U("help")), ("contact", U("contact"))):
            link(name, label, key=f"fq-pub-nav-{'on' if name == current else 'off'}-{name}")
        if _signed_in():
            link("home", U("back_to_forqen"), key="fq-pub-login", icon=":material/arrow_back:")
        else:
            link("login", U("log_in"), key="fq-pub-login")


def footer(current: str, *, dark: bool = False) -> None:
    with st.container(key=f"fq-pub-foot{'-dark' if dark else ''}"):
        row = st.container(horizontal=True, wrap=True, vertical_alignment="center", gap="medium", key="fq-pub-foot-links")
        with row:
            items = (("about", U("about"), None), ("help", U("help"), None), ("contact", U("contact"), None),
                     ("legal", U("privacy"), {"doc": "privacy"}), ("legal", U("terms"), {"doc": "terms"}),
                     ("legal", U("open_source"), {"doc": "opensource"}))  # fmt: skip
            for n, (name, label, query) in enumerate(items):
                on = name == current and (query is None or st.query_params.get("doc") == query.get("doc"))
                link(name, label, key=f"fq-pub-f-{'on' if on else 'off'}-{n}", query=query)
            if not _signed_in():
                link("login", U("log_in"), key="fq-pub-f-off-login")
            row.space("stretch")
            st.html(f'<span class="fq-pub-copy">{escape(U("copyright"))}</span>', width="content")


def _page_shell(current: str, body: Callable[[], None], *, dark_footer: bool = False) -> None:
    with st.container(key=f"fq-public-{current}"):
        top_bar(current)
        body()
        footer(current, dark=dark_footer)


# ------------------------------------------------------------------------------------------------------------------ About


BELIEFS = (("insights", "honest"), ("shield", "private"), ("translate", "plain"), ("savings", "fair"))


def render_about() -> None:
    def body() -> None:
        st.html(f'<section class="fq-pub-hero"><h1 class="fq-headline">{escape(U("about_h1"))}<br><span class="two">{escape(U("about_h2"))}</span></h1>'
                '<div class="fq-pub-lines" aria-hidden="true"><i></i><i></i><i></i><b></b></div></section>')  # fmt: skip
        with st.container(horizontal=True, wrap=True, gap="small", key="fq-pub-cta-top"):
            if _signed_in():
                link("home", U("back_to_forqen"), key="fq-accent-btn-pub-try")
            else:
                link("signup", U("try_free"), key="fq-accent-btn-pub-try")
                link("signup", U("explore_sample"), key="fq-pub-plain-sample")  # a sample needs an account: sign up first
        st.html(f'<section class="fq-pub-band"><p class="eyebrow">{escape(U("mission"))}</p><p class="mission">{escape(U("mission_text"))}</p></section>')
        story = "".join(f"<p>{escape(U(f'story_{n}'))}</p>" for n in (1, 2, 3))
        st.html(f'<section class="fq-pub-story"><div class="txt"><h2>{escape(U("our_story"))}</h2>{story}</div>'
                f'<div class="mock" aria-hidden="true"><div class="tilt"><div class="mh"><span class="dot"></span><b>{escape(WORD)}</b><small>{escape(U("sample_business"))}</small></div>'
                f'<div class="mg">{escape(U("mock_greeting"))}<span>{escape(U("mock_follow"))}</span></div>'
                f'<div class="mrow two"><div><small>{escape(U("mock_cash"))}</small><b>{escape(U("mock_cash_value"))}</b></div>'
                f'<div><small>{escape(U("mock_owed"))}</small><b>{escape(U("mock_owed_value"))}</b></div></div>'
                f'<div class="mrow"><span>{escape(U("mock_late"))}</span><b class="urgent">{escape(U("mock_late_value"))}</b></div>'
                f'<div class="mrow"><span>{escape(U("mock_low"))}</span><b class="important">{escape(U("mock_left"))}</b></div>'
                f'<div class="mask">{escape(U("mock_ask"))}</div></div></div></section>')  # fmt: skip
        cards = "".join(f'<div class="belief"><span class="tile {name}"><span class="msr">{icon}</span></span><h3>{escape(U(f"belief_{name}"))}</h3>'
                        f'<p>{escape(U(f"belief_{name}_text"))}</p></div>' for icon, name in BELIEFS)  # fmt: skip
        st.html(f'<section class="fq-pub-band beliefs"><h2>{escape(U("what_we_believe"))}</h2><div class="grid">{cards}</div></section>')
        st.html(f'<section class="fq-pub-cta"><h2>{escape(U("see_it"))}</h2><p>{escape(U("see_it_text"))}</p></section>')
        with st.container(horizontal=True, wrap=True, gap="small", horizontal_alignment="center", key="fq-pub-cta-bottom"):
            if _signed_in():
                link("home", U("back_to_forqen"), key="fq-accent-btn-pub-home")
            else:
                link("signup", U("create_free"), key="fq-accent-btn-pub-create")
                link("signup", U("open_sample"), key="fq-pub-ghost-open")
        with st.container(horizontal=True, wrap=True, gap="medium", horizontal_alignment="center", vertical_alignment="center", key="fq-pub-question"):
            st.html(f'<p class="fq-pub-q"><strong>{escape(U("have_a_question"))}</strong> <span>{escape(U("love_to_hear"))}</span></p>', width="content")
            link("contact", U("contact_us"), key="fq-pub-ghost-contact")

    _page_shell("about", body)


# ------------------------------------------------------------------------------------------------------------------ Legal


def render_legal() -> None:
    doc = st.query_params.get("doc", "")
    if doc not in DOCS:
        doc = ""

    def body() -> None:
        title = U(f"legal_{doc}_title") if doc else U("legal")
        sub = U("legal_doc_sub") if doc else U("legal_sub")
        st.html(f'<section class="fq-pub-legal-hero"><h1>{escape(title)}</h1><p>{escape(sub)}</p></section>')
        if not doc:
            grid = st.container(horizontal=True, wrap=True, gap="large", key="fq-pub-legal-index")
            for card, links in INDEX:
                with grid.container(key=f"fq-pub-legal-card-{card}"):
                    st.html(f'<h2>{escape(U(f"legal_{card}_title"))}</h2><p>{escape(U(f"legal_{card}_desc"))}</p>')
                    for n, (label, target) in enumerate(links):
                        text = CONTACT_EMAIL if label == "contact_email" else U(label)
                        link("legal", text, key=f"fq-pub-lk-{card}-{n}", query={"doc": target})
            return
        sections = DOCS[doc]
        left, right = st.columns([1, 3], gap="large")
        with left, st.container(key="fq-pub-legal-aside"):
            link("legal", U("all_legal_pages"), key="fq-pub-lk-back", icon=":material/arrow_back:")
            anchors = "".join(f'<a href="#doc-{doc}-{s}">{escape(U(f"legal_{doc}_{s}_h"))}</a>' for s in sections)
            st.html(f'<nav class="fq-pub-toc" aria-label="{escape(U("on_this_page"))}"><b>{escape(U("on_this_page"))}</b>{anchors}</nav>')
        with right:
            parts = "".join(f'<h2 id="doc-{doc}-{s}">{escape(U(f"legal_{doc}_{s}_h"))}</h2><p>{escape(U(f"legal_{doc}_{s}_p"))}</p>' for s in sections)
            st.html(f'<article class="fq-pub-doc"><p class="updated">{escape(U("last_updated", day=LEGAL_UPDATED))}</p>'
                    f'<div class="short"><b>{escape(U("in_short"))}</b><p>{escape(U(f"legal_{doc}_short"))}</p></div>{parts}'
                    f'<p class="ask">{escape(U("questions_about_page", email=CONTACT_EMAIL))}</p></article>')  # fmt: skip

    _page_shell("legal", body, dark_footer=True)


# ---------------------------------------------------------------------------------------------------------------- Contact


QUICK = (("forgot-password", "lock", "quick_password", None), ("settings-data", "download", "quick_data", None),
         ("help", "help", "quick_help", None), ("legal", "description", "quick_legal", None))  # fmt: skip


def render_contact() -> None:
    def body() -> None:
        left, right = st.columns([1.1, 1], gap="large")
        with left:
            st.html(f'<h1 class="fq-headline fq-pub-h1">{escape(U("contact_h1"))}<br><span class="two">{escape(U("contact_h2"))}</span></h1>'
                    f'<p class="fq-pub-lead">{escape(U("contact_lead"))}</p>')  # fmt: skip
            with st.container(key="fq-pub-mail"):
                st.html(f'<div class="lbl">{escape(U("email_us"))}</div><a class="addr" href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>')
                with st.container(horizontal=True, wrap=True, gap="small", key="fq-pub-mail-actions"):
                    st.html(copy_button(CONTACT_EMAIL, label=U("copy_email"), copied=U("copied"), show_label=True), width="content")
                    st.html(f'<a class="fq-pub-mailto" href="mailto:{CONTACT_EMAIL}">{escape(U("open_email_app"))}</a>', width="content")
            st.html(f'<div class="fq-pub-linkedin"><span class="tile" aria-hidden="true">in</span><span class="txt"><b>{escape(U("built_by"))}</b>'
                    f'<small>{escape(U("founder"))}</small></span><a href="{LINKEDIN}" target="_blank" rel="noopener noreferrer">{escape(U("connect_linkedin"))} ↗</a></div>')  # fmt: skip
        with right:
            st.html(f'<h2 class="fq-pub-h2">{escape(U("faster_here"))}</h2>')
            with st.container(key="fq-pub-quick"):
                for name, icon, key, query in QUICK:
                    target = name if _page(name) is not None else "login"
                    link(target, U(key), key=f"fq-pub-quick-{key}", query=query, icon=f":material/{icon}:", wide=True)
            tips = "".join(f"<li>{escape(U(f'tip_{n}'))}</li>" for n in (1, 2, 3))
            st.html(f'<div class="fq-pub-tips"><b>{escape(U("when_you_write"))}</b><ul>{tips}</ul><p>{escape(U("never_password"))}</p></div>')

    copy_script()
    _page_shell("contact", body)


# ------------------------------------------------------------------------------------------------------------------- Help


GUIDES = (("home", "home"), ("forum", "assistant"), ("account_balance_wallet", "money"), ("payments", "payments"), ("trending_up", "sales"),
          ("inventory_2", "stock"), ("badge", "team"), ("upload_file", "add_data"), ("settings", "settings"))  # fmt: skip


def render_help() -> None:
    def body() -> None:
        st.html(f'<h1 class="fq-headline fq-pub-h1">{escape(U("help_h1"))}<br><span class="two">{escape(U("help_h2"))}</span></h1>')
        cards = "".join(f'<div class="guide"><span class="msr" aria-hidden="true">{icon}</span><h3>{escape(U(f"guide_{name}"))}</h3>'
                        f'<p>{escape(U(f"guide_{name}_text"))}</p></div>' for icon, name in GUIDES)  # fmt: skip
        st.html(f'<section class="fq-pub-guides">{cards}</section>')
        with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key="fq-pub-help-more"):
            st.html(f'<p class="fq-pub-q"><strong>{escape(U("still_stuck"))}</strong></p>', width="content")
            link("contact", U("contact_us"), key="fq-pub-ghost-help-contact")

    _page_shell("help", body)


__all__ = ["CONTACT_EMAIL", "DOCS", "LEGAL_UPDATED", "LINKEDIN", "footer", "render_about", "render_contact", "render_help", "render_legal", "top_bar"]
