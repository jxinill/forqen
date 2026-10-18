"""Display formatting helpers (Indian conventions)."""

from __future__ import annotations

import re
from datetime import datetime
from html import escape

# Characters that Streamlit's markdown (st.markdown, captions, alerts, toasts and widget labels) would turn into
# formatting, links, images, HTML, maths ($) or colour and icon directives (:red[...], :material/...:).
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:])")


def md(text: object) -> str:
    """User-entered or imported text for any element that renders markdown: shown exactly as typed, never as an
    image, link, HTML or formatting. Use it for every name, title, note, file name or imported value."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", "" if text is None else str(text))


def md_html(text: object) -> str:
    """User text inside markdown rendered with unsafe_allow_html=True: HTML-escaped, then markdown-escaped."""
    return md(escape("" if text is None else str(text), quote=False))


def safe_markdown(text: str) -> str:
    """Markdown written by Forqen or the AI that may contain user text (names in answers): keeps bold and lists,
    but no images, links or HTML, so an answer can never make the browser load anything."""
    return (text or "").replace("<", "&lt;").replace("![", "!\\[").replace("](", "]\\(")


def timestamp(iso_value: str) -> str:
    """'2026-10-09T06:05:13+00:00' -> '09 Oct 2026, 06:05 UTC'. Falls back to the raw value."""
    try:
        moment = datetime.fromisoformat(iso_value)
    except (TypeError, ValueError):
        return iso_value
    zone = moment.tzname() or ""
    return f"{moment:%d %b %Y, %H:%M} {'UTC' if zone in ('UTC', '+00:00') else zone}".strip()
