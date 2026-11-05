"""Design tokens and global stylesheet.

Palette and type follow the Forqen style guide (dark fintech): near-black background, charcoal
navy surfaces, indigo primary with purple gradients for AI, green for positive values.
Base colours are also set in `.streamlit/config.toml` so Streamlit's own widgets match.
"""

from __future__ import annotations

import streamlit as st

TOKENS: dict[str, str] = {
    "primary": "#6366F1",
    "primary-strong": "#A5B4FC",
    "primary-soft": "#1B1D3F",
    "primary-border": "#3B3F8F",
    "violet": "#8B5CF6",
    "ink": "#F8FAFB",
    "muted": "#94A3B8",
    "subtle": "#64748B",
    "border": "#1F2733",
    "border-strong": "#2D3748",
    "surface": "#111827",
    "surface-raised": "#1F2937",
    "canvas": "#0B0F14",
    "sidebar": "#0E131B",
    "neutral-soft": "#1A2230",
    "success": "#10B981",
    "success-soft": "#0C2A22",
    "success-border": "#155E48",
    "warning": "#F59E0B",
    "warning-soft": "#2A200C",
    "warning-border": "#5C4514",
    "danger": "#EF4444",
    "danger-soft": "#2A1215",
    "danger-border": "#5F1D24",
}

CHART_SERIES = {"Revenue": "#34D399", "Expenses": "#818CF8"}
CHART_PROFIT = "#818CF8"
CHART_LOSS = "#F87171"
CATEGORY_COLOURS = ("#818CF8", "#34D399", "#FBBF24", "#F472B6", "#38BDF8", "#C4B5FD", "#FB923C", "#94A3B8")  # = design.charts.PALETTE

_CSS = """
:root { %(variables)s }

/* ---------- Base ---------- */
html, body, .stApp, [data-testid="stSidebar"], button, input, textarea, select {
  font-family: 'Inter', 'Noto Sans Devanagari', 'Noto Sans Gujarati', 'Segoe UI', system-ui, -apple-system, sans-serif; }
.stApp { background: var(--fq-canvas); }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1320px; }
h1, h2, h3, h4 { letter-spacing: -.015em; }
.msr { font-family: 'Material Symbols Rounded'; font-weight: 400; font-style: normal; font-size: 18px; line-height: 1;
  display: inline-block; vertical-align: middle; -webkit-font-feature-settings: 'liga'; font-feature-settings: 'liga'; }

/* ---------- Sidebar ---------- */
section[data-testid="stSidebar"] { background: var(--fq-sidebar); border-right: 1px solid var(--fq-border); }
@media (min-width: 768px) {
  section[data-testid="stSidebar"][aria-expanded="true"] { width: 248px !important; min-width: 248px !important; }
}
[data-testid="stSidebarNav"] a span { white-space: nowrap; }
[data-testid="stSidebarNav"] a { border-radius: 10px; padding: 7px 12px; margin: 2px 4px; }
[data-testid="stSidebarNav"] a span { color: var(--fq-muted); font-size: .88rem; }
[data-testid="stSidebarNav"] a:hover { background: var(--fq-neutral-soft); }
[data-testid="stSidebarNav"] a[aria-current="page"] {
  background: linear-gradient(90deg, #3730A3 0%%, #4338CA 100%%); box-shadow: 0 6px 18px rgba(67, 56, 202, .25); }
[data-testid="stSidebarNav"] a[aria-current="page"] span { color: #FFFFFF !important; font-weight: 600; }
[data-testid="stNavSectionHeader"] { color: var(--fq-subtle); font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; }
[data-testid="stSidebarNavSeparator"] { border-color: var(--fq-border); }
.st-key-fq-side-card { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 16px; padding: 12px 14px 6px; }

/* ---------- Generic widgets ---------- */
div[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 16px; }
div[data-testid="stMetric"] { background: var(--fq-surface); border-radius: 16px; padding: 12px 16px; }
div[data-testid="stMetricValue"] { letter-spacing: -.02em; font-weight: 600; }
div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] * { white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere; }  /* a figure is never cut off */
div[data-testid="stMetricLabel"] p { color: var(--fq-muted); font-size: .8rem; }
.stButton > button, .stDownloadButton > button, [data-testid="stPopover"] button, [data-testid="stFormSubmitButton"] button {
  border-radius: 10px; font-size: .86rem; }
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] {
  background: linear-gradient(135deg, #6366F1 0%%, #7C3AED 100%%); border: 0; }
[data-baseweb="tab-list"] { gap: 4px; border-bottom: 1px solid var(--fq-border); }
[data-testid="stFileUploaderDropzone"] { background: var(--fq-surface); border: 1px dashed var(--fq-border-strong); border-radius: 14px; }
[data-testid="stExpander"] details { border-radius: 14px; border-color: var(--fq-border); background: var(--fq-surface); }
[data-testid="stAlert"] { border-radius: 12px; }

/* ---------- Page header ---------- */
.fq-header { margin-bottom: 1rem; }
.fq-eyebrow { font-size: .72rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
  color: var(--fq-primary-strong); margin: 0 0 6px; }
.fq-title-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.fq-title { font-size: 1.55rem; font-weight: 700; line-height: 1.2; color: var(--fq-ink); margin: 0; letter-spacing: -.02em; }
.fq-subtitle { color: var(--fq-muted); font-size: .92rem; line-height: 1.5; margin: 6px 0 0; max-width: 760px; }

/* ---------- Notices ---------- */
.fq-notice { display: flex; gap: 8px; border: 1px solid; border-radius: 12px; padding: 10px 14px;
  font-size: .86rem; line-height: 1.45; margin: 0 0 1rem; }
.fq-notice.warning { background: var(--fq-warning-soft); color: #FCD34D; border-color: var(--fq-warning-border); }
.fq-notice.info { background: var(--fq-primary-soft); color: var(--fq-primary-strong); border-color: var(--fq-primary-border); }
.fq-notice.neutral { background: var(--fq-surface); color: var(--fq-muted); border-color: var(--fq-border); }

/* ---------- Section titles ---------- */
.fq-section { display: flex; align-items: center; gap: 10px; font-size: .98rem; font-weight: 600;
  color: var(--fq-ink); margin: 1.5rem 0 .7rem; }

/* ---------- Badges ---------- */
.fq-badge { display: inline-flex; align-items: center; gap: 6px; font-size: .7rem; font-weight: 600;
  padding: 3px 9px; border-radius: 999px; white-space: nowrap; border: 1px solid transparent; }
.fq-badge .dot { width: 6px; height: 6px; border-radius: 50%%; background: currentColor; }
.fq-badge.success { background: var(--fq-success-soft); color: #34D399; border-color: var(--fq-success-border); }
.fq-badge.warning { background: var(--fq-warning-soft); color: #FBBF24; border-color: var(--fq-warning-border); }
.fq-demo-banner { background: var(--fq-warning-soft); color: #FCD34D; border: 1px solid var(--fq-warning-border); border-radius: 10px; padding: 8px 14px; margin-bottom: 10px; font-weight: 600; font-size: .85rem; text-align: center; }
.fq-badge.primary { background: var(--fq-primary-soft); color: var(--fq-primary-strong); border-color: var(--fq-primary-border); }
.fq-badge.neutral { background: var(--fq-neutral-soft); color: var(--fq-muted); border-color: var(--fq-border); }
.fq-badge.danger { background: var(--fq-danger-soft); color: #F87171; border-color: var(--fq-danger-border); }

/* ---------- Module cards ---------- */
.fq-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; }
.fq-card { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 16px;
  padding: 18px; height: 100%%; min-height: 180px; display: flex; flex-direction: column; gap: 10px; }
.fq-card.featured { border-color: var(--fq-primary-border);
  background: linear-gradient(160deg, #1E1B4B 0%%, var(--fq-surface) 75%%); }
.fq-card-icon { flex: none; width: 36px; height: 36px; border-radius: 10px; display: flex; align-items: center;
  justify-content: center; font-weight: 700; font-size: 1.05rem; background: var(--fq-neutral-soft); color: var(--fq-muted); }
.fq-card.featured .fq-card-icon { background: var(--fq-primary-soft); color: var(--fq-primary-strong); }
.fq-card-title { font-weight: 600; font-size: .95rem; color: var(--fq-ink); margin: 0; }
.fq-card-body { font-size: .84rem; color: var(--fq-muted); line-height: 1.5; margin: 0; flex: 1; }
.fq-card-meta { font-size: .75rem; color: var(--fq-muted); margin: 0; }

/* ---------- Key/value lists ---------- */
.fq-kv { display: flex; flex-direction: column; gap: 8px; font-size: .88rem; margin: 0; }
.fq-kv-row { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; }
.fq-kv dt { color: var(--fq-muted); flex: none; }
.fq-kv dd { margin: 0; color: var(--fq-ink); font-weight: 500; text-align: right; min-width: 0; overflow-wrap: break-word; }

/* Metric rows wrap to 2x2 or 1 column when space is tight */
[class*="st-key-fq-metrics"] > div { flex: 1 1 200px; min-width: 200px; }

/* ---------- Lists ---------- */
.fq-list { list-style: none; padding: 0; margin: 0; }
.fq-list li { display: flex; gap: 10px; align-items: baseline; padding: 9px 0; font-size: .9rem;
  color: var(--fq-ink); border-bottom: 1px solid var(--fq-border); }
.fq-list li:last-child { border-bottom: 0; }
.fq-list .marker { color: var(--fq-muted); flex: none; width: 1em; text-align: center; }
.fq-list .marker.done { color: var(--fq-success); }
.fq-list .meta { margin-left: auto; color: var(--fq-muted); font-size: .78rem; white-space: nowrap; padding-left: 12px; }
.fq-list .sub { display: block; color: var(--fq-muted); font-size: .8rem; }

/* ---------- Empty states ---------- */
.fq-empty { text-align: center; padding: 32px 20px; border: 1px dashed var(--fq-border-strong); border-radius: 16px;
  color: var(--fq-muted); background: var(--fq-surface); }
.fq-empty .glyph { font-size: 1.5rem; color: var(--fq-primary-strong); }
.fq-empty h3 { color: var(--fq-ink); font-size: 1rem; margin: 8px 0 4px; padding: 0; }
.fq-empty p { font-size: .86rem; margin: 0; }

/* ---------- Insight cards ---------- */
.fq-insight { border: 1px solid var(--fq-border); border-left-width: 3px; border-radius: 12px;
  background: var(--fq-surface); padding: 12px 16px; margin-bottom: 10px; }
.fq-insight.warning { border-left-color: var(--fq-warning); }
.fq-insight.positive { border-left-color: var(--fq-success); }
.fq-insight.info { border-left-color: var(--fq-primary); }
.fq-insight-title { font-weight: 600; color: var(--fq-ink); margin: 0 0 4px; font-size: .92rem; }
.fq-insight-body { color: var(--fq-muted); margin: 0; font-size: .84rem; line-height: 1.5; }
.fq-insight-kind { font-size: .68rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; margin: 0 0 4px; }
.fq-insight.warning .fq-insight-kind { color: #FBBF24; }
.fq-insight.positive .fq-insight-kind { color: #34D399; }
.fq-insight.info .fq-insight-kind { color: var(--fq-primary-strong); }

/* ---------- Metrics Center ---------- */
.fq-formula { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: .83rem; color: var(--fq-ink);
  background: var(--fq-canvas); border: 1px solid var(--fq-border); border-radius: 10px; padding: 10px 12px;
  margin: 4px 0 8px; line-height: 1.5; overflow-wrap: anywhere; }
.fq-formula .tag { font-family: inherit; font-size: .66rem; font-weight: 600; letter-spacing: .06em;
  text-transform: uppercase; color: var(--fq-muted); display: block; margin-bottom: 2px; }
.fq-result { border-radius: 14px; padding: 14px 16px; border: 1px solid var(--fq-border); background: var(--fq-surface); }
.fq-result.ok { border-color: var(--fq-primary-border); background: linear-gradient(160deg, #1E1B4B 0%%, var(--fq-surface) 80%%); }
.fq-result.warn { border-color: var(--fq-warning-border); background: var(--fq-warning-soft); }
.fq-result.bad { border-color: var(--fq-danger-border); background: var(--fq-danger-soft); }
.fq-result .label { font-size: .72rem; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color: var(--fq-muted); }
.fq-result .value { font-size: 1.75rem; font-weight: 700; color: var(--fq-ink); line-height: 1.25; margin: 2px 0 6px; }
.fq-result .value.negative { color: var(--fq-danger); }
.fq-result .message { color: var(--fq-ink); font-size: .9rem; margin: 2px 0 6px; }
.fq-result .badges { display: flex; gap: 6px; flex-wrap: wrap; }

/* ---------- Home dashboard ---------- */
.fq-hello h1 { font-size: 1.6rem; font-weight: 700; color: var(--fq-ink); margin: 0; padding: 0; letter-spacing: -.02em; }
.fq-hello p { color: var(--fq-muted); font-size: .9rem; margin: 4px 0 0; }
.fq-avatar { display: flex; align-items: center; justify-content: flex-end; gap: 10px; color: var(--fq-muted); font-size: .85rem;
  white-space: nowrap; }
.fq-avatar .pic { width: 34px; height: 34px; border-radius: 50%%; display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, #6366F1, #8B5CF6); color: #fff; font-weight: 600; font-size: .8rem; }
.st-key-fq-search input { border-radius: 999px !important; }

.st-key-fq-ai-card { position: relative; border-radius: 20px; padding: 20px 20px 16px;
  background: linear-gradient(180deg, #1E1B4B 0%%, #27247A 55%%, #3730A3 100%%);
  border: 1px solid rgba(129, 140, 248, .35); box-shadow: 0 18px 40px rgba(49, 46, 129, .35); }
.st-key-fq-ai-card .fq-ai-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.st-key-fq-ai-card .fq-ai-title { display: flex; align-items: center; gap: 10px; color: #E0E7FF; font-weight: 600; font-size: .92rem; }
.st-key-fq-ai-card .fq-ai-title .ic { width: 30px; height: 30px; border-radius: 9px; background: rgba(129, 140, 248, .28);
  display: flex; align-items: center; justify-content: center; color: #fff; }
.st-key-fq-ai-card h2 { color: #fff; font-size: clamp(1.15rem, 1.6vw, 1.45rem); font-weight: 700; line-height: 1.25;
  margin: 14px 0 6px; padding: 0; }
.st-key-fq-ai-card p.lead { color: #C7D2FE; font-size: .88rem; margin: 0 0 4px; line-height: 1.5; }
.fq-live { white-space: nowrap; display: inline-flex; align-items: center; gap: 6px; font-size: .7rem; font-weight: 600; padding: 4px 10px;
  border-radius: 999px; background: rgba(16, 185, 129, .16); color: #6EE7B7; border: 1px solid rgba(16, 185, 129, .35); }
.fq-live.off { background: rgba(245, 158, 11, .14); color: #FCD34D; border-color: rgba(245, 158, 11, .35); }
.st-key-fq-ai-prompts button { border-radius: 999px; background: rgba(255, 255, 255, .07); border: 1px solid rgba(199, 210, 254, .22);
  color: #E0E7FF; font-size: .78rem; padding: 4px 12px; min-height: 0; height: auto; }
.st-key-fq-ai-prompts button p { white-space: normal; text-align: left; line-height: 1.3; }
.st-key-fq-ai-prompts button:hover { background: rgba(255, 255, 255, .14); border-color: rgba(199, 210, 254, .45); color: #fff; }
.st-key-fq-ai-card [data-testid="stChatInput"] { background: rgba(11, 15, 20, .55); border: 1px solid rgba(199, 210, 254, .25);
  border-radius: 16px; }
.fq-ai-note { color: #A5B4FC; font-size: .72rem; margin-top: 2px; }

.fq-kpi { container-type: inline-size; background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 16px; padding: 16px 18px; height: 100%%; }
.fq-kpi .head { white-space: nowrap; display: flex; align-items: center; justify-content: space-between; color: var(--fq-ink); font-size: .86rem; font-weight: 500; }
.fq-kpi .head .l { display: flex; align-items: center; gap: 9px; }
.fq-kpi .ic { width: 28px; height: 28px; border-radius: 8px; background: var(--fq-neutral-soft); display: flex; align-items: center;
  justify-content: center; color: var(--fq-muted); }
.fq-kpi .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 14px; }
.fq-kpi .v { font-size: 1.65rem; font-weight: 700; color: var(--fq-ink); letter-spacing: -.02em; line-height: 1.1; }
.fq-kpi .v.neg { color: #F87171; }
.fq-kpi .sub { color: var(--fq-subtle); font-size: .76rem; margin-top: 8px; }
.fq-delta { font-size: .72rem; font-weight: 600; padding: 3px 9px; border-radius: 8px; white-space: nowrap; }
.fq-delta.up { background: var(--fq-success-soft); color: #34D399; }
.fq-delta.down { background: var(--fq-danger-soft); color: #F87171; }

.fq-cardhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 4px; }
.fq-cardhead .l { display: flex; align-items: center; gap: 9px; color: var(--fq-ink); font-weight: 500; font-size: .9rem; }
.fq-cardhead .ic { width: 28px; height: 28px; border-radius: 8px; background: var(--fq-neutral-soft); display: flex;
  align-items: center; justify-content: center; color: var(--fq-muted); }
.fq-cardhead .r { color: var(--fq-subtle); font-size: .74rem; }
.st-key-fq-donut-row > div:last-child { flex: 1 1 180px; min-width: 180px; }  /* below the donut when there is no room beside it */
.fq-legend { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 9px; }
.fq-legend li { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--fq-muted); font-size: .8rem; }
.fq-legend li .n { display: flex; align-items: center; gap: 8px; color: var(--fq-ink); min-width: 0; }
.fq-legend li .n span.t { overflow-wrap: break-word; line-height: 1.3; }
.fq-legend .dot { width: 8px; height: 8px; border-radius: 50%%; flex: none; }
.fq-acc { display: flex; flex-direction: column; }
.fq-acc .line { display: flex; align-items: center; justify-content: space-between; padding: 11px 0; border-bottom: 1px solid var(--fq-border); }
.fq-acc .line:last-child { border-bottom: 0; }
.fq-acc .k { display: flex; align-items: center; gap: 10px; color: var(--fq-ink); font-size: .88rem; }
.fq-acc .k .ic { width: 30px; height: 30px; border-radius: 50%%; display: flex; align-items: center; justify-content: center;
  background: var(--fq-neutral-soft); color: var(--fq-primary-strong); }
.fq-acc .k small { display: block; color: var(--fq-subtle); font-size: .72rem; }
.fq-acc .v { color: var(--fq-ink); font-weight: 600; font-size: 1.02rem; }
.fq-acc .v.neg { color: #F87171; }
.fq-acc .v.muted { color: var(--fq-subtle); font-weight: 500; font-size: .82rem; }

[data-testid="stChatMessage"] { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: 16px; padding: 12px 14px; }
.fq-label-row { display: flex; gap: 6px; flex-wrap: wrap; margin: 2px 0 8px; }

/* ---------- Sidebar labels ---------- */
.fq-sidebar-label { font-size: .68rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
  color: var(--fq-subtle); margin: 0 0 2px; }

/* ---------- Nothing overflows its container (Phase 4.6) ---------- */
/* Text wraps at word boundaries; long unbroken values (numbers, emails, names) break only when they must. */
[data-testid="stMarkdownContainer"], .fq-header, .fq-notice, .fq-card, .fq-insight, .fq-empty, .fq-list li span {
  overflow-wrap: break-word; word-break: normal; min-width: 0; }
.fq-title, .fq-hello h1, .fq-hello p { overflow-wrap: anywhere; }
/* Badges and chips wrap inside their card instead of spilling out. */
.fq-badge { white-space: normal; max-width: 100%%; line-height: 1.35; overflow-wrap: anywhere; }
.fq-live { max-width: 100%%; }
/* Key–value lists: the value moves under its label when there is no room, never one character per line. */
.fq-kv-row { flex-wrap: wrap; column-gap: 16px; row-gap: 2px; }
.fq-kv dt { flex: 0 1 auto; min-width: 8rem; }
.fq-kv dd { flex: 1 1 10rem; min-width: 10rem; overflow-wrap: anywhere; }
/* KPI cards: the number scales with the card and wraps rather than touching the edge. */
.fq-kpi .head { white-space: normal; gap: 8px; }
.fq-kpi .head .l { min-width: 0; }
.fq-kpi .row { flex-wrap: wrap; }
.fq-kpi .v { font-size: clamp(.95rem, 11.5cqi, 1.65rem); overflow-wrap: anywhere; min-width: 0; }  /* the card's width, not the window's */
/* Buttons show their whole label (wrapping if needed) instead of "AI …". */
.stButton button, .stDownloadButton button, .stFormSubmitButton button, [data-testid="stPopover"] > div > button,
[data-testid="stPageLink"] a { height: auto; min-height: 2.5rem; white-space: normal; }
.stButton button p, .stDownloadButton button p, .stFormSubmitButton button p, [data-testid="stPopover"] button p,
[data-testid="stPageLink"] a p { white-space: normal; overflow: visible; text-overflow: clip; text-align: center; line-height: 1.3; }
/* Columns may shrink, but not below a usable width: they stack on narrow screens. */
[data-testid="stColumn"] { min-width: 0; }
@media (max-width: 640px) {
  [data-testid="stButtonGroup"] > div { flex-wrap: wrap; row-gap: 6px; overflow-x: visible; }  /* filter rows wrap instead of hiding options */
  [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
  [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { flex: 1 1 100%% !important; width: 100%% !important; }
}
/* Tab lists wrap onto a second line instead of hiding tabs off the edge; date ranges keep room for both dates. */
[data-baseweb="tab-list"] { flex-wrap: wrap; row-gap: 4px; }
[data-testid="stDateInput"] { min-width: 14.5rem; }
/* Tables never push the page sideways: they scroll inside their own box. */
[data-testid="stDataFrame"], [data-testid="stTable"] { max-width: 100%%; overflow-x: auto; }

/* ---------- Collapsed sidebar: the content uses the full width ---------- */
[data-testid="stMain"] .block-container { margin-left: auto; margin-right: auto; width: 100%%; }
@media (min-width: 768px) {
  .stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .block-container {
    max-width: 1440px; padding-left: 2rem; padding-right: 2rem; }
}

/* ---------- Assistant page: a comfortable reading column, the question box pinned below it ---------- */
.st-key-fq-assistant { max-width: 780px; margin: 0 auto; }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottomBlockContainer"] { max-width: 780px; margin: 0 auto; }
.st-key-fq-assistant [data-testid="stChatMessage"] { padding: 14px 4px; line-height: 1.65; }
.st-key-fq-assistant [data-testid="stChatMessage"] p { margin-bottom: .6rem; }
.fq-chip { display: inline-block; font-size: .7rem; font-weight: 600; letter-spacing: .01em; padding: 3px 10px;
  border-radius: 999px; border: 1px solid var(--fq-border); color: var(--fq-muted); background: var(--fq-neutral-soft);
  margin-bottom: 6px; max-width: 100%%; white-space: normal; }
.fq-chip.success { color: #34D399; background: var(--fq-success-soft); border-color: var(--fq-success-border); }
.fq-chip.primary { color: var(--fq-primary-strong); background: var(--fq-primary-soft); border-color: var(--fq-primary-border); }
.fq-chip.warning { color: #FBBF24; background: var(--fq-warning-soft); border-color: var(--fq-warning-border); }
.fq-chip.danger { color: #F87171; background: var(--fq-danger-soft); border-color: var(--fq-danger-border); }

/* The app's own small controls */
.st-key-fq-open-at-top { position: absolute; height: 0; overflow: hidden; }
.st-key-fq-language-picker { position: fixed; top: 12px; right: 16px; z-index: 999991; width: auto; }
[class*="st-key-fq_alerts_actions"] button p, .st-key-fq_new_chat button p { white-space: nowrap; }

/* ---------- Small screens ---------- */
@media (max-width: 640px) {
  .st-key-fq-needs-attention [class*="st-key-fq_alerts_card"] [data-testid="stCaptionContainer"] { display: none; }  /* one line per alert; the Alerts page has the figures */
  .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 4rem; }
  .fq-title { font-size: 1.3rem; }
  .st-key-fq-ai-card h2 { font-size: 1.2rem; }
  .fq-avatar span.name { display: none; }
}
"""


def stylesheet() -> str:
    variables = " ".join(f"--fq-{name}: {value};" for name, value in TOKENS.items())
    return _CSS % {"variables": variables}


def apply_theme() -> None:
    st.html(f"<style>{stylesheet()}</style>")
