"""Reusable interface components.

All text is HTML-escaped before rendering, so business names and other user-entered values
cannot inject markup. Functions returning `str` produce HTML fragments to compose into
other components; the rest render directly.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Iterable, Sequence
from contextvars import ContextVar
from html import escape
from typing import Literal

import streamlit as st

from forqen.models.audit import AuditEntry
from forqen.modules.registry import ModuleSpec, ModuleStatus

from .formatting import timestamp

Tone = Literal["success", "warning", "primary", "neutral", "info", "danger"]


def _render(markup: str) -> None:
    st.html(markup)


def badge(text: str, tone: Tone = "neutral", *, dot: bool = False) -> str:
    marker = '<span class="dot"></span>' if dot else ""
    return f'<span class="fq-badge {tone}">{marker}{escape(text)}</span>'


def module_status_badge(spec: ModuleSpec) -> str:
    if spec.status is ModuleStatus.IN_DEVELOPMENT:
        return badge(tr("design.components.coming_first_in_development"), "success", dot=True)
    if spec.status is ModuleStatus.PLANNED:
        return badge(tr("design.components.planned_phase", phase=spec.phase), "neutral")
    return badge(tr("design.components.available"), "primary", dot=True)


def demo_badge() -> str:
    return badge(tr("design.components.demo_data"), "warning")


def brand_safe(text: str) -> str:
    """Escaped text in which the product name keeps its spelling, ForQen, even inside an uppercase label."""
    return escape(text).replace("ForQen", '<span class="fq-brand-word">ForQen</span>')


def headline(first: str, second: str = "", *, level: int = 1, size: str = "") -> str:
    """The two tone headline (DESIGN.md): first line in the text colour, the follow up in the secondary colour. At most
    one per screen, only where DESIGN.md lists it."""
    tail = f'<br><span class="two">{escape(second)}</span>' if second else ""
    return f'<h{level} class="fq-headline{" " + size if size else ""}">{escape(first)}{tail}</h{level}>'


SECTION_HEADING: ContextVar[bool] = ContextVar("fq_section_heading", default=False)


def page_header(title: str, subtitle: str | None = None, *, eyebrow: str | None = None, badge_html: str = "", info: str = "") -> None:
    """A page's own heading. Inside a section (Phase 8.1) the section's heading and tabs stand in for it. `info` is the page's
    explanation: a small (i) beside the title (inside a section, at the right of the tab's first line), never a caption at the
    bottom of the page (Phase 8.4)."""
    if SECTION_HEADING.get():
        if info:
            _render(f'<div class="fq-page-info">{info_tip(info)}</div>')
        return
    badge_html += info_tip(info) if info else ""
    parts = ['<div class="fq-header">']
    if eyebrow:
        parts.append(f'<p class="fq-eyebrow">{brand_safe(eyebrow)}</p>')
    parts.append(f'<div class="fq-title-row"><h1 class="fq-title">{escape(title)}</h1>{badge_html}</div>')
    if subtitle:
        parts.append(f'<p class="fq-subtitle">{escape(subtitle)}</p>')
    parts.append("</div>")
    _render("".join(parts))


def notice(message: str, *, title: str | None = None, tone: Literal["warning", "info", "neutral"] = "info") -> None:
    heading = f"<strong>{escape(title)}:</strong>&nbsp;" if title else ""
    _render(f'<div class="fq-notice {tone}"><div>{heading}{escape(message)}</div></div>')


def info_tip(text: str) -> str:
    """A small (i) whose tooltip carries an explanation (keyboard focus shows it too)."""
    return (f'<span class="fq-info" tabindex="0" role="note" aria-label="{escape(text)}" data-tip="{escape(text)}">'
            '<span class="msr fq-thin" aria-hidden="true">info</span></span>')  # fmt: skip


def section_title(text: str, *, badge_html: str = "", info: str = "") -> None:
    """A section's title; `info` goes in a small (i) beside it rather than in a caption under it."""
    _render(f'<div class="fq-section">{escape(text)}{badge_html}{info_tip(info) if info else ""}</div>')


def _module_card(spec: ModuleSpec) -> str:
    featured = spec.status is not ModuleStatus.PLANNED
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
    "business.created": lt("design.components.business_created"),
    "business.profile_updated": lt("design.components.business_profile_updated"),
    "finance.import": lt("design.components.transactions_imported"),
    "finance.import_deleted": lt("design.components.import_deleted"),
    "finance.demo_loaded": lt("design.components.demo_data_loaded"),
    "finance.demo_removed": lt("design.components.demo_data_removed"),
    "finance.invoice_created": lt("design.components.invoice_added"),
    "finance.invoice_updated": lt("design.components.invoice_updated"),
    "finance.invoice_deleted": lt("design.components.invoice_deleted"),
    "finance.payment_recorded": lt("design.components.payment_recorded"),
    "finance.payment_deleted": lt("design.components.payment_deleted"),
    "finance.metric_saved": lt("design.components.calculation_saved"),
    "finance.metric_deleted": lt("design.components.saved_calculation_deleted"),
    "finance.document_imported": lt("design.components.document_imported"),
    "finance.document_saved": lt("design.components.document_saved_for_reference"),
    "finance.transaction_classified": lt("design.components.transaction_classified"),
}


def activity_list(entries: Sequence[AuditEntry]) -> None:
    if not entries:
        st.caption(tr("design.components.no_activity_recorded_yet"))
        return
    rows = []
    for entry in entries:
        title = str(_ACTION_LABELS.get(entry.action, entry.action))
        actor = entry.actor_name or tr("design.components.system")
        rows.append(
            f'<li><span class="marker">•</span><span>{escape(title)}'
            f'<span class="sub">{escape(actor)} · {escape(entry.details)}</span></span>'
            f'<span class="meta">{escape(timestamp(entry.created_at))}</span></li>'
        )
    _render(f'<ul class="fq-list">{"".join(rows)}</ul>')


_INSIGHT_KIND_LABELS = {"warning": lt("design.components.needs_attention"), "positive": lt("design.components.good_news"), "info": lt("design.components.observation")}


def insight_card(kind: str, title: str, explanation: str) -> None:
    label = str(_INSIGHT_KIND_LABELS.get(kind, tr("design.components.observation")))
    _render(
        f'<div class="fq-insight {escape(kind)}"><p class="fq-insight-kind">{label}</p>'
        f'<p class="fq-insight-title">{escape(title)}</p>'
        f'<p class="fq-insight-body">{escape(explanation)}</p></div>'
    )


def empty_state(title: str, body: str, *, glyph: str = "◇") -> None:
    _render(
        f'<div class="fq-empty"><div class="glyph">{escape(glyph)}</div>'
        f"<h3>{escape(title)}</h3><p>{escape(body)}</p></div>"
    )


def empty_actions(key: str):
    """The row under an empty state: the buttons that fill the page in, then a sample business as the secondary choice.
    Every empty page uses it, so the pattern reads the same everywhere (Phase 8.2)."""
    return st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key=f"fq-empty-actions-{key}")


def plain_page() -> None:
    """Table heavy pages (transactions, registers, the CA pack) keep a calm, plain background: no page glow."""
    st.html('<span class="fq-plain-page" aria-hidden="true"></span>')


def sidebar_label(text: str) -> None:
    st.html(f'<p class="fq-sidebar-label">{escape(text)}</p>')
