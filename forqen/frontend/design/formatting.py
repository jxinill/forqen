"""Display formatting helpers (Indian conventions)."""

from __future__ import annotations

from forqen.i18n import lt, tr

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
    """Markdown written by ForQen or the AI that may contain user text (names in answers): keeps bold and lists,
    but no images, links or HTML, so an answer can never make the browser load anything."""
    return (text or "").replace("<", "&lt;").replace("![", "!\\[").replace("](", "]\\(")


def timestamp(iso_value: str) -> str:
    """'2026-10-09T06:05:13+00:00' -> '09 Oct 2026, 06:05 UTC'. Falls back to the raw value."""
    try:
        moment = datetime.fromisoformat(iso_value)
    except (TypeError, ValueError):
        return iso_value
    zone = moment.tzname() or ""
    return f"{moment:%d %b %Y, %H:%M} {tr("design.formatting.utc") if zone in (tr("design.formatting.utc"), '+00:00') else zone}".strip()


_PROVIDER_WORDS = ("gemini", "google")
NEUTRAL_AI_ERROR = lt("design.formatting.the_ai_service_could_not_answer")


def neutral_ai_text(text: str) -> str:
    """Messages from the AI layer can name the provider or a model (they are kept as they are in the logs and in the
    assistant's records). On screen, a message that names one becomes a neutral one."""
    if not text or not any(word in text.lower() for word in _PROVIDER_WORDS):
        return text
    return str(NEUTRAL_AI_ERROR) + "."


def neutral_answer_text(text: str, error: str) -> str:
    """An answer's text with its provider-specific error reason (if any) replaced by the neutral one."""
    if error and error in text and neutral_ai_text(error) != error:
        return text.replace(error, str(NEUTRAL_AI_ERROR))
    return text
