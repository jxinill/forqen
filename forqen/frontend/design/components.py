"""Reusable interface components.

All text is HTML-escaped before rendering, so business names and other user-entered values
cannot inject markup. Functions returning `str` produce HTML fragments to compose into
other components; the rest render directly.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape
from typing import Literal

import streamlit as st

from forqen.models.audit import AuditEntry
from forqen.modules.registry import ModuleSpec, ModuleStatus

from .formatting import timestamp

Tone = Literal["success", "warning", "primary", "neutral", "info"]


def _render(markup: str) -> None:
    st.html(markup)


def badge(text: str, tone: Tone = "neutral", *, dot: bool = False) -> str:
    marker = '<span class="dot"></span>' if dot else ""
    return f'<span class="fq-badge {tone}">{marker}{escape(text)}</span>'


def module_status_badge(spec: ModuleSpec) -> str:
    if spec.status is ModuleStatus.IN_DEVELOPMENT:
        return badge("Coming first · In development", "success", dot=True)
    if spec.status is ModuleStatus.PLANNED:
        return badge(f"Planned · Phase {spec.phase}", "neutral")
    return badge("Available", "primary", dot=True)


def demo_badge() -> str:
    return badge("Demo data", "warning")


def page_header(title: str, subtitle: str | None = None, *, eyebrow: str | None = None, badge_html: str = "") -> None:
    parts = ['<div class="fq-header">']
    if eyebrow:
        parts.append(f'<p class="fq-eyebrow">{escape(eyebrow)}</p>')
    parts.append(f'<div class="fq-title-row"><h1 class="fq-title">{escape(title)}</h1>{badge_html}</div>')
    if subtitle:
        parts.append(f'<p class="fq-subtitle">{escape(subtitle)}</p>')
    parts.append("</div>")
    _render("".join(parts))


def notice(message: str, *, title: str | None = None, tone: Literal["warning", "info", "neutral"] = "info") -> None:
    heading = f"<strong>{escape(title)}:</strong>&nbsp;" if title else ""
    _render(f'<div class="fq-notice {tone}"><div>{heading}{escape(message)}</div></div>')


def demo_data_notice() -> None:
    notice(
        "Every figure on this page is synthetic, generated for a fictional business. "
        "No real financial data is connected.",
        title="Demo data",
        tone="warning",
    )


def section_title(text: str, *, badge_html: str = "") -> None:
    _render(f'<div class="fq-section">{escape(text)}{badge_html}</div>')


def _module_card(spec: ModuleSpec) -> str:
    featured = spec.status is ModuleStatus.IN_DEVELOPMENT
    return (
        f'<div class="fq-card{" featured" if featured else ""}">'
        f'<div class="fq-card-icon">{escape(spec.card_icon)}</div>'
        f'<p class="fq-card-title">{escape(spec.name)}</p>'
        f'<p class="fq-card-body">{escape(spec.summary)}</p>'
        f"<div>{module_status_badge(spec)}</div>"
        "</div>"
    )


def module_grid(specs: Sequence[ModuleSpec]) -> None:
    """Responsive card grid: 4 across on wide screens, reflowing down to 1 on phones."""
    _render(f'<div class="fq-grid">{"".join(_module_card(s) for s in specs)}</div>')


def key_value_list(rows: Iterable[tuple[str, str]]) -> None:
    items = "".join(f'<div class="fq-kv-row"><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>' for k, v in rows)
    _render(f'<dl class="fq-kv">{items}</dl>')


def checklist(items: Sequence[str], *, done: bool = False) -> None:
    marker = '<span class="marker done">✓</span>' if done else '<span class="marker">○</span>'
    rows = "".join(f"<li>{marker}<span>{escape(item)}</span></li>" for item in items)
    _render(f'<ul class="fq-list">{rows}</ul>')


_ACTION_LABELS = {
    "business.created": "Business created",
    "business.profile_updated": "Business profile updated",
}


def activity_list(entries: Sequence[AuditEntry]) -> None:
    if not entries:
        st.caption("No activity recorded yet.")
        return
    rows = []
    for entry in entries:
        title = _ACTION_LABELS.get(entry.action, entry.action)
        actor = entry.actor_name or "System"
        rows.append(
            f'<li><span class="marker">•</span><span>{escape(title)}'
            f'<span class="sub">{escape(actor)} · {escape(entry.details)}</span></span>'
            f'<span class="meta">{escape(timestamp(entry.created_at))}</span></li>'
        )
    _render(f'<ul class="fq-list">{"".join(rows)}</ul>')


def empty_state(title: str, body: str, *, glyph: str = "◇") -> None:
    _render(
        f'<div class="fq-empty"><div class="glyph">{escape(glyph)}</div>'
        f"<h3>{escape(title)}</h3><p>{escape(body)}</p></div>"
    )


def sidebar_label(text: str) -> None:
    st.html(f'<p class="fq-sidebar-label">{escape(text)}</p>')
