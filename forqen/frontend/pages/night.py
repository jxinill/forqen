"""The night scene shared by the pages before sign in (Welcome, Log in, Sign up and join): night navy with the coral
sunset from below and dusk blue from the top, fluted glass stripes and a fine grain (Welcome.dc.html, Login.dc.html).
These pages are the same night scene in light and dark mode: the sunset is the brand's first impression.
"""

from __future__ import annotations

from forqen.i18n import LANGUAGES, set_language, tr

from html import escape

import streamlit as st

LOGO = ('<div class="fq-night-logo"><span class="fq-mark" aria-hidden="true"></span>'
        '<span class="fq-night-word">ForQen</span></div>')  # fmt: skip


def scene(variant: str = "welcome") -> None:
    """Mark the page as a night page; the stylesheet paints the sky ("welcome" or "login" variant)."""
    st.html(f'<span class="fq-night-page fq-night-{escape(variant)}" aria-hidden="true"></span>')


def language_switch(current: str, *, key: str) -> str | None:
    """English, हिन्दी, ગુજરાતી as pills; returns a newly chosen language."""
    chosen = st.segmented_control(tr("account.language"), list(LANGUAGES), default=current, format_func=lambda code: str(LANGUAGES[code]),
                                  key=key, label_visibility="collapsed", width="content")  # fmt: skip
    return chosen if chosen and chosen != current else None


def header(current_language: str, *, on_language, actions=None, key: str = "fq-night-header") -> None:
    """The logo, the language switch and (on Welcome) Log in and Create account."""
    with st.container(horizontal=True, vertical_alignment="center", key=key, gap="small"):
        st.html(LOGO, width="content")
        st.space("stretch")
        if (picked := language_switch(current_language, key=f"{key}-language")) is not None:
            set_language(picked)
            on_language(picked)
        if actions is not None:
            actions()


__all__ = ["LOGO", "header", "language_switch", "scene"]
