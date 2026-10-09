"""Design tokens and global stylesheet.

Base colours (background, text, primary) are also set in `.streamlit/config.toml` so that
Streamlit's own widgets match. Change a colour in both places.
"""

from __future__ import annotations

import streamlit as st

TOKENS: dict[str, str] = {
    "primary": "#4F46E5",
    "primary-strong": "#4338CA",
    "primary-soft": "#EEF2FF",
    "primary-border": "#C7D2FE",
    "ink": "#0F172A",
    "muted": "#64748B",
    "border": "#E2E8F0",
    "surface": "#FFFFFF",
    "canvas": "#F8FAFC",
    "neutral-soft": "#F1F5F9",
    "success": "#047857",
    "success-soft": "#ECFDF5",
    "success-border": "#A7F3D0",
    "warning": "#B45309",
    "warning-soft": "#FFFBEB",
    "warning-border": "#FDE68A",
    "danger": "#B91C1C",
    "danger-soft": "#FEF2F2",
    "danger-border": "#FECACA",
}

CHART_SERIES = {"Revenue": TOKENS["primary"], "Expenses": "#94A3B8"}
CHART_PROFIT = TOKENS["success"]
CHART_LOSS = TOKENS["danger"]

_CSS = """
:root { %(variables)s }

.block-container { padding-top: 2.5rem; padding-bottom: 4rem; max-width: 1240px; }
section[data-testid="stSidebar"] { border-right: 1px solid var(--fq-border); }

/* Page header */
.fq-header { margin-bottom: 1.25rem; }
.fq-eyebrow { font-size: .75rem; font-weight: 600; letter-spacing: .07em; text-transform: uppercase;
  color: var(--fq-primary); margin: 0 0 6px; }
.fq-title-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.fq-title { font-size: 1.85rem; font-weight: 700; line-height: 1.2; color: var(--fq-ink); margin: 0;
  letter-spacing: -.015em; }
.fq-subtitle { color: var(--fq-muted); font-size: 1rem; line-height: 1.5; margin: 8px 0 0; max-width: 760px; }

/* Notices */
.fq-notice { display: flex; gap: 8px; border: 1px solid; border-radius: 10px; padding: 10px 14px;
  font-size: .9rem; line-height: 1.45; margin: 0 0 1.25rem; }
.fq-notice.warning { background: var(--fq-warning-soft); color: var(--fq-warning); border-color: var(--fq-warning-border); }
.fq-notice.info { background: var(--fq-primary-soft); color: var(--fq-primary-strong); border-color: var(--fq-primary-border); }
.fq-notice.neutral { background: var(--fq-neutral-soft); color: #334155; border-color: var(--fq-border); }

/* Section titles */
.fq-section { display: flex; align-items: center; gap: 10px; font-size: 1.05rem; font-weight: 600;
  color: var(--fq-ink); margin: 2rem 0 .75rem; }

/* Badges */
.fq-badge { display: inline-flex; align-items: center; gap: 6px; font-size: .72rem; font-weight: 600;
  padding: 3px 10px; border-radius: 999px; white-space: nowrap; border: 1px solid transparent; }
.fq-badge .dot { width: 6px; height: 6px; border-radius: 50%%; background: currentColor; }
.fq-badge.success { background: var(--fq-success-soft); color: var(--fq-success); border-color: var(--fq-success-border); }
.fq-badge.warning { background: var(--fq-warning-soft); color: var(--fq-warning); border-color: var(--fq-warning-border); }
.fq-badge.primary { background: var(--fq-primary-soft); color: var(--fq-primary-strong); border-color: var(--fq-primary-border); }
.fq-badge.neutral { background: var(--fq-neutral-soft); color: var(--fq-muted); border-color: var(--fq-border); }

/* Module cards */
.fq-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 16px; }
.fq-card { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 14px;
  padding: 18px; height: 100%%; min-height: 196px; display: flex; flex-direction: column; gap: 10px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04); }
.fq-card.featured { border-color: var(--fq-primary);
  box-shadow: 0 0 0 1px var(--fq-primary), 0 10px 24px rgba(79, 70, 229, .12); }
.fq-card-icon { flex: none; width: 38px; height: 38px; border-radius: 10px; display: flex; align-items: center;
  justify-content: center; font-weight: 700; font-size: 1.1rem; background: var(--fq-neutral-soft); color: var(--fq-muted); }
.fq-card.featured .fq-card-icon { background: var(--fq-primary-soft); color: var(--fq-primary); }
.fq-card-title { font-weight: 600; font-size: 1rem; color: var(--fq-ink); margin: 0; }
.fq-card-body { font-size: .86rem; color: var(--fq-muted); line-height: 1.5; margin: 0; flex: 1; }
.fq-card-meta { font-size: .75rem; color: var(--fq-muted); margin: 0; }

/* Key/value lists */
.fq-kv { display: flex; flex-direction: column; gap: 8px; font-size: .9rem; margin: 0; }
.fq-kv-row { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; }
.fq-kv dt { color: var(--fq-muted); flex: none; }
.fq-kv dd { margin: 0; color: var(--fq-ink); font-weight: 500; text-align: right; min-width: 0;
  overflow-wrap: break-word; }

/* Metric row: wraps to 2x2 or 1 column when space is tight */
[class*="st-key-fq-metrics"] > div { flex: 1 1 200px; min-width: 200px; }

/* Lists (checklists, activity) */
.fq-list { list-style: none; padding: 0; margin: 0; }
.fq-list li { display: flex; gap: 10px; align-items: baseline; padding: 9px 0; font-size: .92rem;
  color: var(--fq-ink); border-bottom: 1px solid var(--fq-border); }
.fq-list li:last-child { border-bottom: 0; }
.fq-list .marker { color: var(--fq-muted); flex: none; width: 1em; text-align: center; }
.fq-list .marker.done { color: var(--fq-success); }
.fq-list .meta { margin-left: auto; color: var(--fq-muted); font-size: .8rem; white-space: nowrap; padding-left: 12px; }
.fq-list .sub { display: block; color: var(--fq-muted); font-size: .82rem; }

/* Empty state */
.fq-empty { text-align: center; padding: 48px 24px; border: 1px dashed var(--fq-border); border-radius: 14px;
  color: var(--fq-muted); background: var(--fq-surface); }
.fq-empty .glyph { font-size: 1.6rem; color: var(--fq-primary); }
.fq-empty h3 { color: var(--fq-ink); font-size: 1.1rem; margin: 8px 0 4px; padding: 0; }

/* Insight cards */
.fq-insight { border: 1px solid var(--fq-border); border-left-width: 4px; border-radius: 10px;
  background: var(--fq-surface); padding: 12px 16px; margin-bottom: 10px; }
.fq-insight.warning { border-left-color: var(--fq-warning); }
.fq-insight.positive { border-left-color: var(--fq-success); }
.fq-insight.info { border-left-color: var(--fq-primary); }
.fq-insight-title { font-weight: 600; color: var(--fq-ink); margin: 0 0 4px; font-size: .95rem; }
.fq-insight-body { color: var(--fq-muted); margin: 0; font-size: .86rem; line-height: 1.5; }
.fq-insight-kind { font-size: .7rem; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; margin: 0 0 4px; }
.fq-insight.warning .fq-insight-kind { color: var(--fq-warning); }
.fq-insight.positive .fq-insight-kind { color: var(--fq-success); }
.fq-insight.info .fq-insight-kind { color: var(--fq-primary); }

.fq-badge.danger { background: var(--fq-danger-soft); color: var(--fq-danger); border-color: var(--fq-danger-border); }

/* Metrics Center */
.fq-formula { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: .85rem; color: var(--fq-ink);
  background: var(--fq-neutral-soft); border: 1px solid var(--fq-border); border-radius: 8px; padding: 10px 12px;
  margin: 4px 0 8px; line-height: 1.5; overflow-wrap: anywhere; }
.fq-formula .tag { font-family: inherit; font-size: .68rem; font-weight: 600; letter-spacing: .06em;
  text-transform: uppercase; color: var(--fq-muted); display: block; margin-bottom: 2px; }
.fq-result { border-radius: 12px; padding: 14px 16px; border: 1px solid var(--fq-border); background: var(--fq-surface); }
.fq-result.ok { border-color: var(--fq-primary-border); background: var(--fq-primary-soft); }
.fq-result.warn { border-color: var(--fq-warning-border); background: var(--fq-warning-soft); }
.fq-result.bad { border-color: var(--fq-danger-border); background: var(--fq-danger-soft); }
.fq-result .label { font-size: .75rem; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color: var(--fq-muted); }
.fq-result .value { font-size: 1.9rem; font-weight: 700; color: var(--fq-ink); line-height: 1.25; margin: 2px 0 6px; }
.fq-result .value.negative { color: var(--fq-danger); }
.fq-result .message { color: var(--fq-ink); font-size: .92rem; margin: 2px 0 6px; }
.fq-result .badges { display: flex; gap: 6px; flex-wrap: wrap; }

/* Sidebar */
.fq-sidebar-label { font-size: .7rem; font-weight: 600; letter-spacing: .07em; text-transform: uppercase;
  color: var(--fq-muted); margin: 0 0 2px; }
"""


def stylesheet() -> str:
    variables = " ".join(f"--fq-{name}: {value};" for name, value in TOKENS.items())
    return _CSS % {"variables": variables}


def apply_theme() -> None:
    st.html(f"<style>{stylesheet()}</style>")
