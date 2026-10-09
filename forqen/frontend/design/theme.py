"""Design tokens and global stylesheet.

Base colours (background, text, primary) are also set in `.streamlit/config.toml` so that
Streamlit's own widgets match. Change a colour in both places.
"""

from __future__ import annotations

import streamlit as st

TOKENS: dict[str, str] = {
    # Premium dark palette: near-black navy surfaces, electric-blue accent.
    "primary": "#4C7DFF",
    "primary-strong": "#8AA8FF",
    "primary-soft": "#141E38",
    "primary-border": "#2A3D70",
    "ink": "#EEF1F7",
    "muted": "#8A93A8",
    "border": "#222836",
    "surface": "#12151D",
    "surface-raised": "#171B25",
    "canvas": "#0A0C11",
    "neutral-soft": "#1A1F2A",
    "success": "#3DD68C",
    "success-soft": "#0E2A1F",
    "success-border": "#1D5038",
    "warning": "#F5B94A",
    "warning-soft": "#2A2112",
    "warning-border": "#5A4419",
    "danger": "#FF6B6B",
    "danger-soft": "#2C1416",
    "danger-border": "#5E2328",
}

CHART_SERIES = {"Revenue": TOKENS["primary"], "Expenses": "#5B647A"}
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
.fq-notice.neutral { background: var(--fq-neutral-soft); color: var(--fq-muted); border-color: var(--fq-border); }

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
.fq-card { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 18px;
  padding: 18px; height: 100%%; min-height: 196px; display: flex; flex-direction: column; gap: 10px;
  box-shadow: 0 1px 0 rgba(255, 255, 255, .03) inset; }
.fq-card.featured { border-color: var(--fq-primary-border);
  background: linear-gradient(160deg, #18213A 0%%, var(--fq-surface) 70%%); }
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

/* ---------- Premium shell ---------- */
.stApp { background: radial-gradient(1200px 600px at 70%% -10%%, #101a33 0%%, var(--fq-canvas) 55%%) fixed; }
section[data-testid="stSidebar"] { background: #0D1016; border-right: 1px solid var(--fq-border); }
[data-testid="stSidebarNav"] a { border-radius: 12px; padding: 6px 10px; margin: 1px 0; }
[data-testid="stSidebarNav"] a:hover { background: var(--fq-neutral-soft); }
[data-testid="stSidebarNav"] a[aria-current="page"] { background: var(--fq-primary-soft); box-shadow: inset 0 0 0 1px var(--fq-primary-border); }
[data-testid="stSidebarNav"] a[aria-current="page"] span { color: var(--fq-ink) !important; font-weight: 600; }
[data-testid="stSidebarNavSeparator"] { border-color: var(--fq-border); }
div[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 18px; }
div[data-testid="stMetric"] { background: var(--fq-surface); border-radius: 16px; }
div[data-testid="stMetricValue"] { letter-spacing: -.02em; }
.stButton > button, .stDownloadButton > button, [data-testid="stPopover"] button { border-radius: 12px; }

/* ---------- Home / AI assistant ---------- */
.fq-hero { text-align: center; padding: 3.5rem 1rem 1.25rem; }
.fq-hero img { height: 56px; width: auto; margin-bottom: 1.4rem; }
.fq-hero h1 { font-size: clamp(1.6rem, 3.2vw, 2.4rem); font-weight: 700; letter-spacing: -.025em; color: var(--fq-ink);
  margin: 0 auto .6rem; max-width: 720px; line-height: 1.15; padding: 0; }
.fq-hero p { color: var(--fq-muted); font-size: 1.02rem; max-width: 600px; margin: 0 auto; line-height: 1.55; }
.fq-hero .greeting { color: var(--fq-primary-strong); font-size: .85rem; font-weight: 600; letter-spacing: .06em;
  text-transform: uppercase; margin-bottom: .6rem; }
[class*="st-key-fq-chat-box"] { max-width: 760px; margin: 0 auto; }
[class*="st-key-fq-chat-box"] [data-testid="stChatInput"] { border-radius: 20px; border: 1px solid var(--fq-primary-border);
  background: var(--fq-surface); box-shadow: 0 0 0 4px rgba(76, 125, 255, .08), 0 18px 50px rgba(0, 0, 0, .35); }
[class*="st-key-fq-prompts"] { max-width: 760px; margin: 0 auto; justify-content: center; }
[class*="st-key-fq-prompts"] button { border-radius: 999px; border: 1px solid var(--fq-border); background: var(--fq-surface);
  color: var(--fq-muted); font-size: .85rem; }
[class*="st-key-fq-prompts"] button:hover { border-color: var(--fq-primary-border); color: var(--fq-ink); }
.fq-ai-status { display: flex; justify-content: center; gap: 8px; margin: .8rem auto 0; flex-wrap: wrap; }
.fq-tool-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }
.fq-tool { display: block; text-decoration: none !important; background: var(--fq-surface); border: 1px solid var(--fq-border);
  border-radius: 16px; padding: 14px 16px; color: var(--fq-ink) !important; transition: border-color .15s, transform .15s; }
.fq-tool:hover { border-color: var(--fq-primary-border); transform: translateY(-1px); }
.fq-tool .t { font-weight: 600; font-size: .92rem; margin: 6px 0 2px; }
.fq-tool .d { color: var(--fq-muted); font-size: .8rem; line-height: 1.4; }
.fq-tool .i { color: var(--fq-primary); font-size: 1.15rem; }
.fq-glance { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
.fq-glance .cell { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 16px; padding: 14px 16px; }
.fq-glance .k { color: var(--fq-muted); font-size: .78rem; }
.fq-glance .v { color: var(--fq-ink); font-size: 1.35rem; font-weight: 700; letter-spacing: -.02em; margin-top: 2px; }
.fq-glance .v.neg { color: var(--fq-danger); }
[data-testid="stChatMessage"] { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 18px; padding: 14px 16px; }
.fq-label-row { display: flex; gap: 6px; flex-wrap: wrap; margin: 2px 0 8px; }

/* Sidebar */
.fq-sidebar-label { font-size: .7rem; font-weight: 600; letter-spacing: .07em; text-transform: uppercase;
  color: var(--fq-muted); margin: 0 0 2px; }
"""


def stylesheet() -> str:
    variables = " ".join(f"--fq-{name}: {value};" for name, value in TOKENS.items())
    return _CSS % {"variables": variables}


def apply_theme() -> None:
    st.html(f"<style>{stylesheet()}</style>")
