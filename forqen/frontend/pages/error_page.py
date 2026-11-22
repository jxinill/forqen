"""Error pages (Error.dc.html): "Page not found" for an address the app does not have, and "Something went wrong" for an
error while drawing a page. A pixel block sunset in the brand colours, a two tone headline, and the way back: Go to Home,
Ask the assistant, or Try again. Never a technical detail: those go only to the server log.
"""

from __future__ import annotations

from forqen.i18n import tr

import math
from html import escape
from typing import Literal

import streamlit as st

from ..design.brand import logo_html

Kind = Literal["not_found", "error"]
COLUMNS, ROWS = 26, 16


def _cell(c: int, r: int) -> str:
    """The class of one block of the sunset (the same deterministic pattern as the mockup)."""
    h = math.modf(math.sin(c * 12.9898 + r * 78.233) * 43758.5453)[0]
    h = h if h >= 0 else h + 1
    text_zone = c < 13 and 3 <= r <= 12
    edge = c + (15 - r) * 0.55
    filled = not text_zone and (h > 0.18 if edge > 17 else h > 0.62 if edge > 12 else h > 0.93)
    if not filled:
        return ""
    d = math.hypot(c - 19, r - 8)
    if d < 2.6:
        return "core"
    if d < 4.6:
        return "ring-a" if h > 0.5 else "ring-b"
    if r < 6:
        return "sky-a" if h > 0.5 else "sky-b"
    if r > 12 and c < 16:
        return "ground-a" if h > 0.5 else "ground-b"
    return "deep-a" if h > 0.45 else "deep-b"


def pixel_sunset() -> str:
    cells = "".join(f'<i class="fq-px {cls}"></i>' if (cls := _cell(c, r)) else "<i></i>" for r in range(ROWS) for c in range(COLUMNS))
    return f'<div class="fq-pixels" aria-hidden="true">{cells}</div>'


def render(kind: Kind, *, on_home=None, on_assistant=None, on_retry=None) -> None:
    """The error page. The callbacks move the person on; a missing one hides its button."""
    first = "not_found" if kind == "not_found" else "error"
    st.html(f'<div class="fq-error-logo">{logo_html(size=28)}</div>')  # the shared logo (design/brand.py)
    st.html(pixel_sunset())
    with st.container(key="fq-error-card"):
        st.html(f'<div class="fq-error-code">{escape(tr(f"error_page.{first}_code"))}</div>'
                f'<h1 class="fq-headline fq-error-headline">{escape(tr(f"error_page.{first}_title"))}</h1>'
                f'<p class="fq-error-sub">{escape(tr(f"error_page.{first}_sub"))}</p>')  # fmt: skip
        with st.container(horizontal=True, gap="small", key="fq-error-actions"):
            if kind == "not_found":
                if on_home and st.button(tr("error_page.go_home"), key="fq-strong-btn-error-home"):
                    on_home()
                if on_assistant and st.button(tr("error_page.ask_assistant"), key="fq_error_assistant", type="primary"):
                    on_assistant()
            else:
                if on_retry and st.button(tr("error_page.try_again"), key="fq-strong-btn-error-retry"):
                    on_retry()
                if on_home and st.button(tr("error_page.go_home"), key="fq_error_home", type="primary"):
                    on_home()
        st.html(f'<p class="fq-error-note">{escape(tr(f"error_page.{first}_note"))}</p>')


__all__ = ["pixel_sunset", "render"]
