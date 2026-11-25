"""The night scene shared by the pages before sign in (Welcome, Log in, Sign up and join): night navy with the coral
sunset from below and dusk blue from the top, fluted glass stripes and a fine grain (Welcome.dc.html, Login.dc.html).
These pages are the same night scene in light and dark mode: the sunset is the brand's first impression.
"""

from __future__ import annotations


from html import escape

import streamlit as st

from ..design.brand import logo_html

LOGO = f'<div class="fq-night-logo">{logo_html(size=32)}</div>'  # the shared logo (design/brand.py)


def scene(variant: str = "welcome") -> None:
    """Mark the page as a night page; the stylesheet paints the sky ("welcome" or "login" variant)."""
    st.html(f'<span class="fq-night-page fq-night-{escape(variant)}" aria-hidden="true"></span>')


def header(*, actions=None, key: str = "fq-night-header") -> None:
    """The logo and (on Welcome) Log in and Create account. ForQen is in English: there is no language switch (Phase 8.4)."""
    with st.container(horizontal=True, vertical_alignment="center", key=key, gap="small"):
        st.html(LOGO, width="content")
        st.space("stretch")
        if actions is not None:
            actions()


__all__ = ["LOGO", "header", "scene"]
