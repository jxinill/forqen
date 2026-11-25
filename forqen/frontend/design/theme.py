"""The global stylesheet, generated from the design tokens (forqen/frontend/design/tokens.py) for the reader's appearance.

Navy sunset (docs/design/DESIGN.md): light is the default, dark is a switch, "Follow my device" uses the browser's
preference. Every colour, glow, radius and spacing value here is a `var(--fq-...)` from the tokens; this module writes
no colour of its own (tests/test_design_tokens.py checks it). Glows go around boxes, never inside them; card, table and
chart interiors stay solid.
"""

from __future__ import annotations

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from forqen.i18n import current_language

from .tokens import APPEARANCES, DEFAULT_APPEARANCE, FONTS, HEADLINE, css_variables

CARD_COUNTER = "fq_card_counter"
SHOWN_MODE = "fq_shown_mode"

_CSS = """
/* ---------- Base ---------- */
html, body, .stApp, [data-testid="stSidebar"], button, input, textarea, select { font-family: var(--fq-font); }
.stApp { background-color: var(--fq-canvas); background-image: var(--fq-page-glow); background-repeat: no-repeat;
  color: var(--fq-ink); font-variant-numeric: tabular-nums; }
.stApp:has(.fq-plain-page) { background-image: none; }  /* table heavy pages keep a calm, plain background */
.stApp:has(.st-key-fq-assistant) { background-image: var(--fq-assistant-glow); }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stAppViewContainer"], [data-testid="stMain"] { color: var(--fq-ink); }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1320px; }
h1, h2, h3, h4, h5, h6, [data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li,
[data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] { color: var(--fq-ink); }
h1, h2, h3, h4 { letter-spacing: var(--fq-headline-tracking-small); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--fq-muted); }
a, [data-testid="stMarkdownContainer"] a { color: var(--fq-link); }
a:hover, [data-testid="stMarkdownContainer"] a:hover { color: var(--fq-link-hover); }
hr { border-color: var(--fq-border); }
.msr { font-family: 'Material Symbols Rounded'; font-weight: 400; font-style: normal; font-size: 18px; line-height: 1;
  display: inline-block; vertical-align: middle; -webkit-font-feature-settings: 'liga'; font-feature-settings: 'liga'; }
:focus-visible { outline: 3px solid var(--fq-focus-ring); outline-offset: 1px; }

/* ---------- Headline: Inter Display, extra bold, tight, two tone; at most one per screen ---------- */
.fq-headline { font-family: var(--fq-font); font-weight: var(--fq-headline-weight); letter-spacing: var(--fq-headline-tracking);
  line-height: var(--fq-headline-line); font-optical-sizing: auto; color: var(--fq-ink); margin: 0; padding: 0;
  font-size: clamp(36px, 4vw, 52px); overflow-wrap: anywhere; }
.fq-headline .two { color: var(--fq-muted); }
.fq-headline.figure { font-size: clamp(28px, 3vw, 40px); }
.fq-eyebrow { font-size: 13px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--fq-muted); margin: 0 0 6px; }
.fq-brand-word { text-transform: none; letter-spacing: normal; }

/* ---------- The logo (design/brand.py): the starburst cut out of a circle, in the page's own colours ---------- */
.fq-logo { display: inline-flex; align-items: center; gap: 10px; }
.fq-logo-mark { position: relative; display: inline-block; flex: none; border-radius: 50%; background: var(--fq-logo-circle, var(--fq-ink)); }
.fq-logo-mark::after { content: ""; position: absolute; inset: 18%; background: var(--fq-logo-star, var(--fq-canvas));
  -webkit-mask: var(--fq-starburst) center / contain no-repeat; mask: var(--fq-starburst) center / contain no-repeat; }
.fq-logo-word { font-size: 20px; font-weight: 800; letter-spacing: -0.02em; color: var(--fq-logo-circle, var(--fq-ink)); line-height: 1; }
[data-testid="stSidebarLogo"], [data-testid="stHeaderLogo"] { content: var(--fq-logo-img); border-radius: 50%; }

/* ---------- Sidebar (Phase 8.4, Shell.dc.html): 264px, a little darker than the page, a thin right border. The logo and
   the bell; the business switcher; "New"; Today and Business; then Settings and the person, always visible: the sections
   scroll between them. 36px rows, 14.5px labels, 18px outlined icons. ---------- */
section[data-testid="stSidebar"] { background: var(--fq-sidebar); border-right: 1px solid var(--border); }
@media (min-width: 768px) {
  section[data-testid="stSidebar"][aria-expanded="true"] { width: 264px !important; min-width: 264px !important; max-width: 264px !important; }
  section[data-testid="stSidebar"][aria-expanded="true"]:has(.fq-rail-on) { width: 72px !important; min-width: 72px !important; max-width: 72px !important; }
  [data-testid="stSidebarCollapseButton"] { display: none !important; }  /* desktop folds to a rail with its own button */
}
[data-testid="stSidebarHeader"] { padding: 18px 18px 10px; height: auto; min-height: 0; }
[data-testid="stSidebarHeader"] > :first-child { display: flex; align-items: center; gap: 10px; background: transparent; border: 0; }
[data-testid="stSidebarHeader"] > :first-child::after { content: "ForQen"; font-size: 17px; font-weight: 800; letter-spacing: -0.02em; color: var(--text); }
[data-testid="stSidebarLogo"] { width: 28px !important; height: 28px !important; box-shadow: none; }
[data-testid="stSidebarContent"] { padding: 0 !important; overflow: hidden !important; display: flex; flex-direction: column; height: 100dvh; }
[data-testid="stSidebarUserContent"] { padding: 0 12px 12px !important; flex: 1 1 auto; min-height: 0; box-sizing: border-box; display: flex; flex-direction: column; }
[data-testid="stSidebarUserContent"] > div { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; }
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] { flex: 1 1 auto; min-height: 0; gap: 0; }
/* The sections scroll; the header and the bottom stay (nothing is cut off on a short window). */
[data-testid="stLayoutWrapper"]:has(> .st-key-fq-nav), .st-key-fq-nav { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; scrollbar-width: thin; }
/* The bell: a plain 32px icon button with a red count. */
.st-key-fq-side-head { position: absolute; top: 16px; right: 14px; z-index: 1000; width: auto !important; gap: 4px; flex-wrap: nowrap; }
.st-key-fq-side-head [class*="st-key-fq-bell"] button, .st-key-fq-rail-toggle button {
  width: 32px !important; min-width: 32px !important; height: 32px !important; min-height: 32px !important; padding: 0; border-radius: 8px !important;
  border: 0 !important; background: transparent !important; box-shadow: none !important; color: var(--text) !important; justify-content: center; }
.st-key-fq-rail-toggle button:hover, .st-key-fq-side-head [class*="st-key-fq-bell"] button:hover { background: var(--fq-nav-hover) !important; }
.st-key-fq-side-head [class*="st-key-fq-bell"] button [data-testid="stIconMaterial"], .st-key-fq-rail-toggle button [data-testid="stIconMaterial"] {
  font-size: 18px; color: var(--text); font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; margin: 0; }
.st-key-fq-side-head [class*="st-key-fq-bell"] button p { min-width: 16px; height: 16px; padding: 0 4px; font-size: 10px; line-height: 16px; }
.st-key-fq-side-head [class*="st-key-fq-bell"] button [data-testid="stMarkdownContainer"] { top: -2px; right: -3px; }
/* The business switcher: a real button (the popover's own, laid over the card) with a menu. */
.st-key-fq-side-business { gap: 0; margin: 2px 0 0; }
.st-key-fq-biz-switch { position: relative; }
.fq-biz-card { display: flex; align-items: center; gap: 10px; padding: 8px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); }
.fq-biz-card .tile { flex: none; width: 32px; height: 32px; border-radius: 8px; background: var(--surface-sunk); color: var(--text); display: flex;
  align-items: center; justify-content: center; font-size: 12px; font-weight: 800; }
.fq-biz-card .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.fq-biz-card .txt b { font-size: 14px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fq-biz-card .txt small { font-size: 12px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fq-biz-card .chev { flex: none; font-size: 18px; color: var(--text-muted); }
.st-key-fq-biz-switch > [data-testid="stElementContainer"]:has([data-testid="stPopover"]), .st-key-fq-biz-switch [data-testid="stPopover"] {
  position: absolute !important; inset: 0; width: 100% !important; height: 100%; margin: 0; z-index: 2; }
.st-key-fq-biz-switch [data-testid="stPopover"] > div, .st-key-fq-biz-switch [data-testid="stPopover"] > div > button {
  width: 100% !important; height: 100% !important; min-height: 0 !important; }
.st-key-fq-biz-switch [data-testid="stPopover"] > div > button { background: transparent !important; border: 0 !important; box-shadow: none !important; border-radius: 12px;
  color: transparent !important; padding: 0; }
.st-key-fq-biz-switch [data-testid="stPopover"] > div > button * { opacity: 0; }
.st-key-fq-biz-switch [data-testid="stPopover"] > div > button:hover { background: var(--fq-nav-hover) !important; }
.st-key-fq-biz-switch [data-testid="stPopover"] > div > button:focus-visible { outline: 3px solid var(--focus); outline-offset: 1px; }
[class*="st-key-fq-biz-o"] .stButton button { min-height: 40px; justify-content: flex-start; border: 0 !important; background: transparent !important; box-shadow: none !important;
  padding: 0 8px; font-weight: 500; font-size: 14px; color: var(--text); }
[class*="st-key-fq-biz-o"] .stButton button:hover, .st-key-fq-biz-join .stButton button:hover { background: var(--fq-nav-hover) !important; }
[class*="st-key-fq-biz-on-"] .stButton button { font-weight: 600; }
[class*="st-key-fq-biz-on-"] .stButton button::after { content: "✓"; margin-left: auto; color: var(--good); font-weight: 800; }
.fq-biz-rule { height: 1px; background: var(--border); margin: 6px 0; }
.st-key-fq-biz-join .stButton button { min-height: 36px; justify-content: flex-start; border: 0 !important; background: transparent !important; box-shadow: none !important;
  padding: 0 8px; font-weight: 500; font-size: 14px; color: var(--text-muted); }
/* "New" under the switcher. */
.st-key-fq-side-new { margin: 12px 0 6px; }
.st-key-fq-side-new [data-testid="stPopover"], .st-key-fq-side-new [data-testid="stPopover"] > div, .st-key-fq-side-new [class*="st-key-fq-side-newmenu"] { width: 100% !important; }
.st-key-fq-side-new [data-testid="stPopover"] > div > button { width: 100%; min-height: 38px !important; border-radius: 10px; border: 1px solid var(--input-border) !important;
  background: var(--surface) !important; color: var(--text) !important; box-shadow: none !important; font-size: 14px; font-weight: 600; justify-content: center; }
.st-key-fq-side-new [data-testid="stPopover"] > div > button p { font-weight: 600; }
.st-key-fq-side-new [data-testid="stLayoutWrapper"], .st-key-fq-side-new .st-key-fq-side-newmenu, .st-key-fq-side-new [data-testid="stElementContainer"] { width: 100% !important; }
.st-key-fq-side-new [data-testid="stPopover"] > div > button [data-testid="stIconMaterial"] ~ div:last-child:not(:has(p)),
.st-key-fq-side-new [data-testid="stPopover"] > div > button svg:last-child { display: none; }  /* no chevron on "New" */
[class*="st-key-fq-biz-o"] .stButton button > div, .st-key-fq-biz-join .stButton button > div { width: 100%; justify-content: flex-start; }
[class*="st-key-fq-biz-o"] .stButton button p, .st-key-fq-biz-join .stButton button p { text-align: left !important; }
/* The sections, in two groups: 36px rows, 14.5px labels, the open one a soft highlight in 600. */
.fq-nav-group { margin: 12px 10px 4px; font-size: 12px; font-weight: 600; color: var(--text-muted); }
.st-key-fq-nav, .st-key-fq-nav-foot { gap: 1px !important; }
[class*="st-key-fq-nav-o"], [class*="st-key-fq-nav-o"] [data-testid="stPageLink"], [class*="st-key-fq-nav-o"] [data-testid="stPageLink"] > div { min-height: 36px; height: 36px; }
[class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a { min-height: 36px !important; height: 36px; padding: 0 10px; margin: 0; gap: 10px; border-radius: 8px;
  display: flex; align-items: center; justify-content: flex-start; background: transparent; }
[class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a p { color: var(--text); font-size: 14.5px; font-weight: 500; text-align: left; white-space: nowrap; line-height: 20px; }
[class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a [data-testid="stIconMaterial"] { font-size: 18px; width: 18px; color: var(--text);
  font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; }
[class*="st-key-fq-nav-off-"] [data-testid="stPageLink"] a:hover { background: var(--fq-nav-hover); }
[class*="st-key-fq-nav-on-"] [data-testid="stPageLink"] a { background: var(--fq-nav-soft); }
[class*="st-key-fq-nav-on-"] [data-testid="stPageLink"] a p { font-weight: 600; color: var(--text) !important; }
[class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a:focus-visible { outline: 3px solid var(--focus); outline-offset: -1px; }
/* Settings and the person: always at the bottom. */
[data-testid="stLayoutWrapper"]:has(> .st-key-fq-side-foot), .st-key-fq-side-foot { flex: none; margin-top: 0; }
.st-key-fq-side-foot { gap: 2px; padding-top: 8px; border-top: 1px solid var(--border); }
.st-key-fq-side-user { gap: 6px; padding: 6px 0 0 8px; flex-wrap: nowrap !important; }
.fq-side-person { display: flex; align-items: center; gap: 10px; min-width: 0; }
.fq-side-avatar { flex: none; width: 30px; height: 30px; border-radius: 50%; object-fit: cover; background: var(--surface-sunk); color: var(--text);
  display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 800; }
.fq-side-who { display: flex; flex-direction: column; min-width: 0; }
.fq-side-name { font-size: 14px; font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fq-side-who small { font-size: 12px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.st-key-fq-side-identity { gap: 4px; }
/* Folded to a rail: icons only, centred; the name of each shows as its tooltip. */
section[data-testid="stSidebar"]:has(.fq-rail-on) [data-testid="stSidebarHeader"] > :first-child::after { content: none; }
section[data-testid="stSidebar"]:has(.fq-rail-on) [data-testid="stSidebarHeader"] { padding: 18px 0 10px; justify-content: center; }
section[data-testid="stSidebar"]:has(.fq-rail-on) [data-testid="stSidebarUserContent"] { padding: 0 8px 12px !important; }
section[data-testid="stSidebar"]:has(.fq-rail-on) .st-key-fq-side-head { position: static; flex-direction: column; margin: 0 auto 8px; }
section[data-testid="stSidebar"]:has(.fq-rail-on) .st-key-fq-side-business, section[data-testid="stSidebar"]:has(.fq-rail-on) .st-key-fq-side-new,
section[data-testid="stSidebar"]:has(.fq-rail-on) .fq-side-who, section[data-testid="stSidebar"]:has(.fq-rail-on) .fq-nav-group { display: none; }
section[data-testid="stSidebar"]:has(.fq-rail-on) [class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a { justify-content: center; padding: 0; width: 40px; margin: 0 auto; }
section[data-testid="stSidebar"]:has(.fq-rail-on) [class*="st-key-fq-nav-o"] [data-testid="stPageLink"] a p { display: none; }
section[data-testid="stSidebar"]:has(.fq-rail-on) .st-key-fq-side-user { justify-content: center; padding: 6px 0 0; flex-direction: column; gap: 8px; }
@media (min-width: 768px) { .st-key-fq-section-actions .st-key-fq-new { display: none; } }  /* "New" lives in the sidebar on wider screens */

/* ---------- Cards: every bordered container and form (a subtle glow around, solid inside) ---------- */
[class*="st-key-fq-card"], [class*="st-key-fq_alerts_card"], [class*="st-key-adm_task_"], [class*="st-key-adm_rem_"],
[class*="st-key-fq-links-"], .st-key-fq-log-notice, .st-key-fq-cash-outlook, [class*="st-key-payroll_card_"] {
  background: var(--fq-surface); border: 1px solid var(--fq-border) !important; border-radius: var(--fq-radius-card) !important;
  box-shadow: var(--fq-glow-subtle); }
/* Strong glow: the Assistant, Needs attention, the log in card and the Assistant question box. */
.st-key-fq-needs-attention, .st-key-fq-card-start, [class*="st-key-fq-strong-card"] {
  background: var(--fq-surface); border: 1px solid var(--fq-border) !important; border-radius: var(--fq-radius-card) !important;
  box-shadow: var(--fq-glow-strong) !important; padding: 22px; }
.fq-urgent-glow { box-shadow: var(--fq-glow-alert); }

/* ---------- Metrics, buttons, inputs ---------- */
div[data-testid="stMetric"] { container-type: inline-size; background: var(--fq-surface); border: 1px solid var(--fq-border);
  border-radius: var(--fq-radius-card); padding: 16px 20px; box-shadow: var(--fq-glow-subtle); }
div[data-testid="stMetricValue"] { letter-spacing: -.03em; font-weight: 800; color: var(--fq-ink); font-size: clamp(18px, 12cqi, 28px); }
div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] * { white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: break-word; }
div[data-testid="stMetricLabel"] p { color: var(--fq-muted); font-size: 13px; font-weight: 600; }
.stButton button, .stDownloadButton button, [data-testid="stPopover"] button, [data-testid="stFormSubmitButton"] button,
[data-testid="stPageLink"] a, [data-testid="stLinkButton"] a {
  border-radius: var(--fq-radius-control); min-height: var(--fq-touch); font-weight: 700; font-size: 14px;
  background: var(--fq-surface); color: var(--fq-ink); border: 1px solid var(--fq-border); }
[data-testid="stPageLink"] a { background: transparent; border: 0; }
[data-testid="stPageLink"] a p, [data-testid="stPageLink"] a span { color: var(--fq-link); font-weight: 700; }
.stButton button:hover, .stDownloadButton button:hover, [data-testid="stFormSubmitButton"] button:hover {
  border-color: var(--fq-border-strong); color: var(--fq-ink); background: var(--fq-surface-2); }
.stButton button p, .stDownloadButton button p, [data-testid="stFormSubmitButton"] button p { color: inherit; }
/* Apricot is the only accent button. */
.stButton button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"],
.stDownloadButton button[kind="primary"], [data-testid="stLinkButton"] a[kind="primary"] {
  background: var(--fq-accent); color: var(--fq-on-accent); border: 0; font-weight: 800; box-shadow: var(--fq-glow-accent); }
.stButton button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"]:hover {
  background: var(--fq-accent-hover); color: var(--fq-on-accent); }
/* The strong secondary button: navy in light mode, cream in dark mode. */
[class*="st-key-fq-strong-btn"] button, [class*="st-key-fq-strong-btn"] a {
  background: var(--fq-strong); color: var(--fq-on-strong); border: 0; font-weight: 800; box-shadow: var(--fq-glow-strong-button); }
[class*="st-key-fq-strong-btn"] button:hover, [class*="st-key-fq-strong-btn"] a:hover { background: var(--fq-strong); color: var(--fq-on-strong); opacity: .92; }
[class*="st-key-fq-strong-btn"] button p, [class*="st-key-fq-strong-btn"] a p, [class*="st-key-fq-strong-btn"] a span { color: var(--fq-on-strong); }
[data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="textarea"], [data-baseweb="select"] > div,
[data-testid="stNumberInputContainer"], [data-testid="stTextInputRootElement"] {
  background: var(--fq-input-bg); border-color: var(--fq-border-strong); border-radius: var(--fq-radius-control); }
[data-baseweb="input"] input, [data-baseweb="textarea"] textarea, [data-baseweb="select"] div, [data-baseweb="base-input"] input {
  color: var(--fq-input-ink); -webkit-text-fill-color: var(--fq-input-ink); }
[data-baseweb="input"] input, [data-baseweb="base-input"] input, [data-baseweb="textarea"] textarea { background: transparent; }
[data-baseweb="popover"] ul, [data-baseweb="popover"] [role="listbox"], [data-baseweb="menu"] { background: var(--fq-surface-solid); color: var(--fq-ink); }
[data-baseweb="popover"] li { color: var(--fq-ink); }
[data-testid="stChatInput"] { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: var(--fq-radius-card); }
[data-testid="stChatInput"] textarea { color: var(--fq-input-ink); -webkit-text-fill-color: var(--fq-input-ink); }
[data-testid="stChatInputSubmitButton"] { background: var(--fq-accent); color: var(--fq-on-accent); border-radius: var(--fq-radius-pill); box-shadow: var(--fq-glow-accent); }
[data-testid="stChatInputSubmitButton"] svg { color: var(--fq-on-accent); fill: var(--fq-on-accent); }
[data-baseweb="tab-list"] { gap: 8px; border-bottom: 0; flex-wrap: wrap; row-gap: 6px; }
[data-baseweb="tab"] { border-radius: var(--fq-radius-pill); min-height: 40px; padding: 0 16px; border: 1px solid var(--fq-border);
  background: var(--fq-chip-bg); color: var(--fq-ink); font-weight: 700; }
[data-baseweb="tab"][aria-selected="true"] { background: var(--fq-tab-on-bg); color: var(--fq-tab-on-ink); border-color: transparent; }
[data-baseweb="tab"] p { color: inherit; }
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] { display: none; }
[data-testid="stButtonGroup"] button { border-radius: var(--fq-radius-pill); border: 1px solid var(--fq-border); background: var(--fq-chip-bg);
  color: var(--fq-ink); font-weight: 700; min-height: 40px; }
[data-testid="stButtonGroup"] button[aria-checked="true"] { background: var(--fq-tab-on-bg) !important; color: var(--fq-tab-on-ink) !important; border-color: transparent; }
[data-testid="stButtonGroup"] button p { color: inherit; }
[data-testid="stFileUploaderDropzone"] { background: var(--fq-surface); border: 1px dashed var(--fq-border-strong); border-radius: var(--fq-radius-control); color: var(--fq-ink); }
[data-testid="stExpander"] details { border-radius: var(--fq-radius-control); border-color: var(--fq-border); background: var(--fq-surface-2); }
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary p { color: var(--fq-ink); font-weight: 700; }
[data-testid="stAlert"] { border-radius: var(--fq-radius-row); }
[data-testid="stAlertContentInfo"] { background: var(--fq-info-soft); color: var(--fq-info-soft-ink); }
[data-testid="stAlertContentWarning"] { background: var(--fq-warning-soft); color: var(--fq-warning-soft-ink); }
[data-testid="stAlertContentError"] { background: var(--fq-danger-soft); color: var(--fq-danger-soft-ink); }
[data-testid="stAlertContentSuccess"] { background: var(--fq-success-soft); color: var(--fq-success-soft-ink); }
[data-testid="stAlert"] p { color: inherit; }
[data-testid="stCheckbox"] label p, [data-testid="stRadio"] label p, [data-testid="stToggle"] label p { color: var(--fq-ink); }
[data-testid="stToast"] { background: var(--fq-surface-solid); color: var(--fq-ink); border: 1px solid var(--fq-border); }
[data-testid="stDataFrame"], [data-testid="stTable"] { border-radius: var(--fq-radius-row); box-shadow: var(--fq-glow-subtle); max-width: 100%; overflow-x: auto; }
[data-testid="stTable"] table, [data-testid="stTable"] th, [data-testid="stTable"] td { color: var(--fq-ink); border-color: var(--fq-border); background: var(--fq-surface); }

/* ---------- Charts: crisp in light mode; in dark mode a soft edge glow on each bar and along each line ---------- */
[data-testid="stVegaLiteChart"] .mark-rect path { filter: drop-shadow(0 0 6px var(--fq-chart-glow-bar)); }
[data-testid="stVegaLiteChart"] .mark-line path, [data-testid="stVegaLiteChart"] .mark-area path { filter: drop-shadow(0 0 5px var(--fq-chart-glow-line)); }

/* ---------- Page header ---------- */
.fq-header { margin-bottom: 1rem; }
.fq-title-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.fq-title { font-size: clamp(26px, 2.6vw, 34px); font-weight: 800; line-height: 1.1; color: var(--fq-ink); margin: 0;
  letter-spacing: var(--fq-headline-tracking-small); font-optical-sizing: auto; overflow-wrap: anywhere; }
.fq-subtitle { color: var(--fq-muted); font-size: 15px; line-height: 1.5; margin: 6px 0 0; max-width: 760px; }

/* ---------- Notices, sections, badges ---------- */
.fq-notice { display: flex; gap: 8px; border: 1px solid; border-radius: var(--fq-radius-row); padding: 10px 14px; font-size: 14px; line-height: 1.45; margin: 0 0 1rem; }
.fq-notice.warning { background: var(--fq-warning-soft); color: var(--fq-warning-soft-ink); border-color: var(--fq-warning-soft); }
.fq-notice.info { background: var(--fq-info-soft); color: var(--fq-info-soft-ink); border-color: var(--fq-info-soft); }
.fq-notice.neutral { background: var(--fq-surface); color: var(--fq-muted); border-color: var(--fq-border); }
.fq-section { display: flex; align-items: center; gap: 10px; font-size: 17px; font-weight: 800; color: var(--fq-ink); margin: 1.5rem 0 .7rem; }
.fq-badge, .fq-chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 800; padding: 5px 10px;
  border-radius: var(--fq-radius-pill); border: 1px solid transparent; max-width: 100%; white-space: normal; line-height: 1.35; overflow-wrap: anywhere; }
.fq-badge .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.fq-badge.success, .fq-chip.success { background: var(--fq-success-soft); color: var(--fq-success-soft-ink); }
.fq-badge.warning, .fq-chip.warning { background: var(--fq-warning-soft); color: var(--fq-warning-soft-ink); }
.fq-badge.danger, .fq-chip.danger { background: var(--fq-danger-soft); color: var(--fq-danger-soft-ink); }
.fq-badge.primary, .fq-chip.primary, .fq-badge.info { background: var(--fq-info-soft); color: var(--fq-info-soft-ink); }
.fq-badge.neutral, .fq-chip.neutral { background: var(--fq-neutral-soft); color: var(--fq-neutral-soft-ink); }
.fq-chip { margin-bottom: 6px; }
.fq-demo-banner { background: var(--fq-warning-soft); color: var(--fq-warning-soft-ink); border-radius: var(--fq-radius-row);
  padding: 8px 14px; margin-bottom: 10px; font-weight: 700; font-size: 14px; text-align: center; }

/* ---------- Module cards, key/value lists, lists, empty states, insights ---------- */
.fq-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 20px; }
.fq-card { background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: var(--fq-radius-card); padding: 20px; height: 100%;
  min-height: 180px; display: flex; flex-direction: column; gap: 10px; box-shadow: var(--fq-glow-subtle); }
.fq-card-icon { flex: none; width: 36px; height: 36px; border-radius: 10px; display: flex; align-items: center; justify-content: center;
  font-weight: 700; font-size: 1.05rem; background: var(--fq-surface-2); color: var(--fq-ink); }
.fq-card-title { font-weight: 800; font-size: 16px; color: var(--fq-ink); margin: 0; }
.fq-card-body { font-size: 14px; color: var(--fq-muted); line-height: 1.5; margin: 0; flex: 1; }
.fq-card-meta { font-size: 13px; color: var(--fq-muted); margin: 0; }
.fq-kv { display: flex; flex-direction: column; gap: 8px; font-size: 14px; margin: 0; }
.fq-kv-row { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; column-gap: 16px; row-gap: 2px; }
.fq-kv dt { color: var(--fq-muted); flex: 0 1 auto; min-width: 8rem; }
.fq-kv dd { margin: 0; color: var(--fq-ink); font-weight: 600; text-align: right; flex: 1 1 10rem; min-width: 10rem; overflow-wrap: anywhere; }
[class*="st-key-fq-metrics"] > div { flex: 1 1 200px; min-width: 200px; }
.fq-list { list-style: none; padding: 0; margin: 0; }
.fq-list li { display: flex; gap: 10px; align-items: baseline; padding: 10px 0; font-size: 15px; color: var(--fq-ink); border-bottom: 1px solid var(--fq-border); }
.fq-list li:last-child { border-bottom: 0; }
.fq-list .marker { color: var(--fq-muted); flex: none; width: 1em; text-align: center; }
.fq-list .marker.done { color: var(--fq-success); }
.fq-list .meta { margin-left: auto; color: var(--fq-muted); font-size: 13px; white-space: nowrap; padding-left: 12px; }
.fq-list .sub { display: block; color: var(--fq-muted); font-size: 13px; }
.fq-empty { text-align: center; padding: 32px 20px; border: 1px dashed var(--fq-border-strong); border-radius: var(--fq-radius-card); color: var(--fq-muted); background: var(--fq-surface); }
.fq-empty .glyph { font-size: 1.5rem; color: var(--fq-muted); }
.fq-empty h3 { color: var(--fq-ink); font-size: clamp(22px, 2vw, 28px); font-weight: 800; letter-spacing: var(--fq-headline-tracking-small); margin: 8px 0 4px; padding: 0; }
.fq-empty p { font-size: 14px; margin: 0; }
.fq-insight { border: 1px solid var(--fq-border); border-left-width: 4px; border-radius: var(--fq-radius-row); background: var(--fq-surface);
  padding: 12px 16px; margin-bottom: 10px; box-shadow: var(--fq-glow-subtle); }
.fq-insight.warning { border-left-color: var(--fq-warning); }
.fq-insight.positive { border-left-color: var(--fq-success); }
.fq-insight.info { border-left-color: var(--fq-chart-2); }
.fq-insight-title { font-weight: 800; color: var(--fq-ink); margin: 0 0 4px; font-size: 15px; }
.fq-insight-body { color: var(--fq-muted); margin: 0; font-size: 14px; line-height: 1.5; }
.fq-insight-kind { font-size: 12px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; margin: 0 0 4px; }
.fq-insight.warning .fq-insight-kind { color: var(--fq-warning); }
.fq-insight.positive .fq-insight-kind { color: var(--fq-success); }
.fq-insight.info .fq-insight-kind { color: var(--fq-muted); }

/* ---------- Metrics Center ---------- */
.fq-formula { font-family: var(--fq-font-mono); font-size: 13px; color: var(--fq-ink); background: var(--fq-surface-2); border: 1px solid var(--fq-border);
  border-radius: 10px; padding: 10px 12px; margin: 4px 0 8px; line-height: 1.5; overflow-wrap: anywhere; }
.fq-formula .tag { font-family: inherit; font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--fq-muted); display: block; margin-bottom: 2px; }
.fq-result { border-radius: var(--fq-radius-card); padding: 16px 18px; border: 1px solid var(--fq-border); background: var(--fq-surface); box-shadow: var(--fq-glow-subtle); }
.fq-result.warn { border-color: var(--fq-warning); }
.fq-result.bad { border-color: var(--fq-danger); }
.fq-result .label { font-size: 12px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--fq-muted); }
.fq-result .value { font-size: clamp(26px, 2.6vw, 34px); font-weight: 800; letter-spacing: -0.03em; color: var(--fq-ink); line-height: 1.2; margin: 2px 0 6px; }
.fq-result .value.negative { color: var(--fq-danger); }
.fq-result .message { color: var(--fq-ink); font-size: 15px; margin: 2px 0 6px; }
.fq-result .badges { display: flex; gap: 6px; flex-wrap: wrap; }

/* ---------- Figure cards and rows used across pages ---------- */
.fq-kpi { container-type: inline-size; display: block; padding: 20px; border-radius: var(--fq-radius-card); background: var(--fq-surface);
  border: 1px solid var(--fq-border); box-shadow: var(--fq-glow-subtle); color: var(--fq-ink); height: 100%; box-sizing: border-box; }
.fq-kpi .label { display: block; font-size: 13px; font-weight: 600; color: var(--fq-muted); }
.fq-kpi .v { display: block; font-size: clamp(18px, 13cqi, 28px); font-weight: 800; letter-spacing: -0.03em; margin-top: 8px; overflow-wrap: anywhere; }
.fq-kpi .v.neg { color: var(--fq-danger); }
.fq-kpi .note { display: block; font-size: 13px; font-weight: 700; margin-top: 4px; color: var(--fq-muted); }
.fq-kpi .note.good { color: var(--fq-success); }
.fq-kpi .note.warn { color: var(--fq-warning); }
.fq-kpi .note.bad { color: var(--fq-danger); }
.fq-acc { display: flex; flex-direction: column; }
.fq-acc .line { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 48px; padding: 6px 4px; border-bottom: 1px solid var(--fq-border); }
.fq-acc .line:last-child { border-bottom: 0; }
.fq-acc .k { display: flex; align-items: center; gap: 10px; color: var(--fq-ink); font-size: 15px; min-width: 0; }
.fq-acc .k small { display: block; color: var(--fq-muted); font-size: 13px; }
.fq-acc .v { color: var(--fq-ink); font-weight: 700; font-size: 15px; }
.fq-acc .v.neg { color: var(--fq-danger); }
.fq-acc .v.muted { color: var(--fq-muted); font-weight: 600; font-size: 13px; }
.fq-pill { font-size: 12px; font-weight: 700; padding: 4px 10px; border-radius: var(--fq-radius-pill); background: var(--fq-surface-2); color: var(--fq-muted); white-space: nowrap; }
.fq-cardhead { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 4px; }
.fq-cardhead h2, .fq-cardhead .l { margin: 0; padding: 0; font-size: 17px; font-weight: 800; color: var(--fq-ink); letter-spacing: 0; }
.fq-cardhead .r { color: var(--fq-muted); font-size: 13px; }
.fq-legend { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 8px 16px; }
.fq-legend li { display: flex; align-items: center; gap: 6px; color: var(--fq-muted); font-size: 13px; }
.fq-legend .dot { width: 10px; height: 10px; border-radius: 3px; flex: none; }
.fq-legend .dot.s1 { background: var(--fq-chart-1); }
.fq-legend .dot.s2 { background: var(--fq-chart-2); }
.fq-start-step { color: var(--fq-ink); font-size: 15px; }
.fq-start-step small { color: var(--fq-muted); }
.fq-start-step .msr.done { color: var(--fq-success); }
.fq-start-step .msr.todo { color: var(--fq-muted); }
.fq-sidebar-label { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--fq-muted); margin: 0 0 2px; }

/* ---------- Nothing overflows its container ---------- */
[data-testid="stMarkdownContainer"], .fq-header, .fq-notice, .fq-card, .fq-insight, .fq-empty, .fq-list li span { overflow-wrap: break-word; word-break: normal; min-width: 0; }
.stButton button, .stDownloadButton button, .stFormSubmitButton button, [data-testid="stPopover"] > div > button,
[data-testid="stPageLink"] a { height: auto; min-height: var(--fq-touch); white-space: nowrap; }
.stButton button p, .stDownloadButton button p, .stFormSubmitButton button p, [data-testid="stPopover"] button p,
[data-testid="stPageLink"] a p { white-space: nowrap; word-break: keep-all; overflow: visible; text-overflow: clip; text-align: center; line-height: 1.3; }
[data-testid="stColumn"] { min-width: 0; }
[data-testid="stDateInput"] { min-width: 14.5rem; }
[data-testid="stMain"] .block-container { margin-left: auto; margin-right: auto; width: 100%; }
@media (min-width: 768px) {
  .stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .block-container { max-width: 1440px; padding-left: 2rem; padding-right: 2rem; }
}
@media (max-width: 640px) {
  [data-testid="stButtonGroup"] > div { flex-wrap: wrap; row-gap: 6px; overflow-x: visible; }
  [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
  [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { flex: 1 1 100% !important; width: 100% !important; }
  .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 4rem; }
  .st-key-fq-needs-attention [class*="st-key-fq_alerts_card"] [data-testid="stCaptionContainer"] { display: none; }
}

/* ---------- Fields and buttons (Phase 8.2): one shared look for every form ----------
   One border per field (on the outer box; every box inside it is borderless), 48px high, radius 14px, the label above
   at 14px medium, helper and error text below at 13px, a readable placeholder, an apricot focus ring. Buttons never wrap
   their label. */
[data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label { font-size: 14px; font-weight: 500; line-height: 20px; }
[data-testid="stWidgetLabel"] { margin-bottom: 2px; }
[data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"], [data-testid="stDateInputField"],
[data-baseweb="select"] > div, [data-testid="stSelectbox"] div:has(> input), [data-baseweb="textarea"] {
  border: 1px solid var(--fq-border-strong) !important; border-radius: 14px !important; background: var(--fq-input-bg) !important; box-shadow: none; }
[data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"], [data-testid="stDateInputField"], [data-baseweb="select"] > div, [data-testid="stSelectbox"] div:has(> input) {
  min-height: 48px; }
[data-testid="stSelectbox"] div:has(> input) > input { padding-left: 14px; font-size: 15px; }
[data-testid="stTextInputRootElement"] [data-baseweb="base-input"], [data-testid="stNumberInputContainer"] [data-baseweb="input"],
[data-testid="stNumberInputContainer"] [data-baseweb="base-input"], [data-testid="stDateInputField"] [data-baseweb="input"],
[data-testid="stDateInputField"] [data-baseweb="base-input"], [data-testid="stDateInputField"] input, [data-baseweb="textarea"] [data-baseweb="base-input"],
[data-baseweb="textarea"] textarea, [data-testid="stTextInputRootElement"] input, [data-testid="stNumberInputContainer"] input {
  border: 0 !important; background: transparent !important; box-shadow: none !important; border-radius: 0; }
[data-testid="stTextInputRootElement"] input, [data-testid="stNumberInputContainer"] input, [data-testid="stDateInputField"] input,
[data-baseweb="select"] [role="combobox"], [data-baseweb="textarea"] textarea { font-size: 15px; }
[data-testid="stTextInputRootElement"] input, [data-testid="stNumberInputContainer"] input, [data-testid="stDateInputField"] input { padding-left: 14px; }
[data-testid="stNumberInputContainer"] button { border: 0 !important; background: transparent !important; color: var(--fq-muted); min-height: 0; }
[data-testid="stNumberInputContainer"] button:hover { background: var(--fq-nav-hover) !important; color: var(--fq-ink); }
input::placeholder, textarea::placeholder { color: var(--fq-muted) !important; -webkit-text-fill-color: var(--fq-muted) !important; opacity: 1; }
[data-testid="stTextInputRootElement"]:focus-within, [data-testid="stNumberInputContainer"]:focus-within, [data-testid="stDateInputField"]:focus-within,
[data-baseweb="select"] > div:focus-within, [data-testid="stSelectbox"] div:has(> input):focus-within, [data-baseweb="textarea"]:focus-within {
  border-color: var(--fq-accent) !important; box-shadow: 0 0 0 3px var(--fq-focus-ring) !important; }
[data-testid="InputInstructions"], [data-testid="stWidgetLabel"] + div [data-testid="stCaptionContainer"] p,
[data-testid="stForm"] [data-testid="stCaptionContainer"] p, [data-testid="stForm"] [data-testid="stAlert"] p { font-size: 13px; }
[data-testid="stCheckbox"] p, [data-testid="stRadio"] label p, [data-testid="stToggle"] p { font-size: 15px; }
[data-testid="stRadio"] [role="radiogroup"] { gap: 4px 16px; }
/* Forms: up to about 560px wide on desktop (full width on phones); forms that hold a table keep the room they need. */
@media (min-width: 768px) {
  [data-testid="stForm"]:not(:has([data-testid="stDataFrame"], [data-testid="stDataEditor"], [data-testid="stFileUploader"])) { max-width: 560px; }
  [data-testid="stForm"] [data-testid="stNumberInput"], [data-testid="stForm"] [data-testid="stDateInput"],
  [data-testid="stForm"] [data-testid="stTimeInput"] { max-width: 280px; }
  [data-testid="stForm"] [data-testid="stColumn"] [data-testid="stNumberInput"], [data-testid="stForm"] [data-testid="stColumn"] [data-testid="stDateInput"],
  [data-testid="stForm"] [data-testid="stColumn"] [data-testid="stTimeInput"] { max-width: none; }
}
/* A form is not a second box: inside a card it is borderless; on its own it takes the card look only when drawn with a
   border (Streamlit's border=True). */
[data-testid="stForm"] { border-radius: var(--fq-radius-card) !important; }
[data-testid="stLayoutWrapper"] [data-testid="stForm"], [data-testid="stExpander"] [data-testid="stForm"], [data-testid="stPopoverBody"] [data-testid="stForm"],
[data-testid="stDialog"] [data-testid="stForm"] { box-shadow: none; }
/* The small "?" beside a label is an icon, not a button. */
[data-testid="stWidgetLabel"] button { border: 0 !important; background: transparent !important;
  box-shadow: none !important; min-height: 0 !important; min-width: 0 !important; padding: 0 !important; }
/* Segmented choices (Light / Dark / Follow my device): separate pills, all rounded. */
[data-testid="stButtonGroup"] > div { gap: 6px; }
[data-testid="stButtonGroup"] button { border-radius: var(--fq-radius-pill) !important; padding: 0 16px; }
/* Buttons: one line, never squeezed below their label. */
.stButton button, .stDownloadButton button, .stFormSubmitButton button, [data-testid="stPopover"] > div > button, [data-testid="stLinkButton"] a {
  white-space: nowrap; min-width: max-content; }
[data-testid="stLinkButton"] a p { white-space: nowrap; }

/* ---------- Home for a new business (Phase 8.2) ---------- */
.fq-start-head .r { display: inline-flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }
.fq-ring { position: relative; display: inline-block; width: 22px; height: 22px; border-radius: 50%;
  background: conic-gradient(var(--fq-success) var(--fq-ring-share, 0%), var(--fq-nav-soft) 0); }
.fq-ring > span { position: absolute; inset: 4px; border-radius: 50%; background: var(--fq-surface); }
[class*="st-key-fq-start-row-"] { min-height: 56px; padding: 6px 0; border-top: 1px solid var(--fq-border); gap: 12px; flex-wrap: nowrap !important; }
.fq-start-step { display: flex; align-items: flex-start; gap: 10px; }
.fq-start-step .msr { font-size: 20px; line-height: 22px; flex: none; }
.fq-start-step .t { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.fq-start-step .t b { font-size: 15px; font-weight: 600; color: var(--fq-ink); line-height: 22px; }
.fq-start-step .t small { font-size: 13px; color: var(--fq-muted); line-height: 18px; }
.fq-start-step.done .t b { color: var(--fq-muted); font-weight: 500; }
.fq-start-step.done .t small { display: none; }
[class*="st-key-fq-start-go-"] [data-testid="stPageLink"] a { width: 36px; min-width: 36px; height: 36px; min-height: 36px !important; padding: 0;
  justify-content: center; border-radius: 50%; border: 1px solid var(--fq-border) !important; background: var(--fq-surface); }
[class*="st-key-fq-start-go-"] [data-testid="stPageLink"] a:hover { background: var(--fq-nav-hover); }
[class*="st-key-fq-start-go-"] [data-testid="stPageLink"] a p { display: none; }  /* the step's name is its tooltip */
[class*="st-key-fq-start-go-"] [data-testid="stPageLink"] a [data-testid="stIconMaterial"] { font-size: 18px; color: var(--fq-ink); }
.st-key-fq-start-foot { border-top: 1px solid var(--fq-border); padding-top: 8px; }
.st-key-fq-start-foot button { min-height: 36px; color: var(--fq-muted); font-weight: 500; }
.fq-section-head { margin: 8px 0 0; }
.fq-section-title { font-size: 18px; font-weight: 600; color: var(--fq-ink); margin: 0; letter-spacing: -0.01em; }
.fq-section-sub { font-size: 14px; color: var(--fq-muted); margin: 4px 0 0; }
.st-key-fq-preview { gap: 0; margin-top: 4px; border-radius: var(--fq-radius-card); background: var(--fq-surface); border: 1px solid var(--fq-border);
  box-shadow: var(--fq-glow-subtle); padding: 4px 20px; }
[class*="st-key-fq-preview-card-"] { padding: 16px 0; flex-wrap: nowrap !important; }
[class*="st-key-fq-preview-card-"]:not(.st-key-fq-preview-card-0) { border-top: 1px solid var(--fq-border); }
.fq-preview { display: flex; align-items: flex-start; gap: 14px; }
.fq-preview .msr { flex: none; width: 36px; height: 36px; border-radius: 10px; background: var(--fq-nav-soft); color: var(--fq-ink); font-size: 20px;
  display: inline-flex; align-items: center; justify-content: center; }
.fq-preview .t { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.fq-preview b { font-size: 15px; font-weight: 600; color: var(--fq-ink); line-height: 22px; }
.fq-preview small { font-size: 13px; color: var(--fq-muted); line-height: 18px; }
[class*="st-key-fq-preview-go-"] [data-testid="stPageLink"] a { justify-content: center; border: 1px solid var(--fq-border) !important; border-radius: var(--fq-radius-control);
  background: var(--fq-surface); min-height: 40px !important; padding: 0 14px; }
[class*="st-key-fq-preview-go-"] [data-testid="stPageLink"] a:hover { background: var(--fq-nav-hover); }
[class*="st-key-fq-preview-go-"] [data-testid="stPageLink"] a p, [class*="st-key-fq-preview-go-"] [data-testid="stPageLink"] a span { color: var(--fq-ink); font-weight: 600; font-size: 14px; }
@media (max-width: 640px) {
  [class*="st-key-fq-preview-card-"] { flex-wrap: wrap !important; }
  [class*="st-key-fq-preview-go-"] { padding-left: 50px; }
}
.st-key-fq-preview-sample { margin-top: 8px; padding: 16px 20px; border-radius: var(--fq-radius-card); border: 1px dashed var(--fq-border-strong); }
.st-key-fq-preview-sample .fq-section-sub { margin: 0; }

/* Empty pages (Phase 8.2): the actions under an empty state, one row of buttons, the sample business last. */
[class*="st-key-fq-empty-actions-"] { margin-top: 12px; justify-content: center; }
[class*="st-key-fq-empty-actions-"] [data-testid="stPageLink"] a { border: 1px solid var(--fq-border) !important; border-radius: var(--fq-radius-control);
  background: var(--fq-surface); min-height: 44px !important; padding: 0 16px; }
[class*="st-key-fq-empty-actions-"] [data-testid="stPageLink"] a:hover { background: var(--fq-nav-hover); }
[class*="st-key-fq-empty-actions-"] [data-testid="stPageLink"] a p, [class*="st-key-fq-empty-actions-"] [data-testid="stPageLink"] a span { color: var(--fq-ink); font-weight: 600; }
[class*="st-key-fq-empty-actions-"] [data-testid="stLayoutWrapper"], [class*="st-key-fq-empty-actions-"] [data-testid="stHorizontalBlock"] { width: auto !important; flex: 0 0 auto !important; }
[class*="st-key-fq-empty-actions-"] .stButton button { color: var(--fq-muted); border-style: dashed; }

/* ---------- The app's own small controls ---------- */
.st-key-fq-open-at-top, .st-key-fq-scroll-to-form { position: absolute; height: 0; overflow: hidden; }
.st-key-fq-language-picker { position: fixed; top: 12px; right: 16px; z-index: 999991; width: auto; }
[class*="st-key-fq_alerts_actions"] button p, .st-key-fq_new_chat button p { white-space: nowrap; }

/* ---------- People who ask for less motion ---------- */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}
"""

_PAGES_CSS = """
/* ================= The night pages: Welcome, Log in, Sign up (Welcome.dc.html, Login.dc.html) ================= */
.stApp:has(.fq-night-page) { background: var(--fq-grain), var(--fq-fluted), var(--fq-night-sky), var(--fq-night-bg); color: var(--fq-night-ink); }
.stApp:has(.fq-night-login) { background: var(--fq-grain), var(--fq-fluted), var(--fq-night-sky-login), var(--fq-night-bg); }
.stApp:has(.fq-night-page) .block-container { max-width: 1440px; padding-left: clamp(20px, 5vw, 72px); padding-right: clamp(20px, 5vw, 72px); }
.stApp:has(.fq-night-page) [data-testid="stHeader"] img { display: none; }  /* the night header has its own logo */
.fq-night-logo { display: flex; align-items: center; gap: 10px; }
.stApp:has(.fq-night-page) .fq-logo { --fq-logo-circle: var(--fq-night-ink); --fq-logo-star: var(--fq-night-bg); }
.stApp:has(.fq-night-page) .fq-logo-word { font-size: 22px; }
.st-key-fq-night-header-welcome { margin: 0 0 8px; padding: 12px 16px 12px 20px; border-radius: var(--fq-radius-card); border: 1px solid var(--fq-night-line);
  background: var(--fq-night-glass); backdrop-filter: blur(16px); }
.stApp:has(.fq-night-page) [data-testid="stButtonGroup"] > div { gap: 4px; padding: 4px; border-radius: var(--fq-radius-pill); background: var(--fq-night-pill-bg);
  border: 1px solid var(--fq-night-line-soft); }
.stApp:has(.fq-night-page) [data-testid="stButtonGroup"] button { min-height: 36px; border: 0; background: transparent; color: var(--fq-night-ink); font-weight: 600; }
.stApp:has(.fq-night-page) [data-testid="stButtonGroup"] button[aria-checked="true"] { background: var(--fq-pill-cream) !important; color: var(--fq-card-ink) !important; }
.stApp:has(.fq-night-page) .stButton button[kind="tertiary"] { color: var(--fq-night-ink); background: transparent; border: 0; min-height: var(--fq-touch); }
.stApp:has(.fq-night-page) .stButton button[kind="secondary"] { min-height: 52px; padding: 0 26px; background: var(--fq-night-ghost); color: var(--fq-night-ink);
  border: 1px solid var(--fq-night-ghost-line); backdrop-filter: blur(10px); font-size: 16px; }
.stApp:has(.fq-night-page) .stButton button[kind="primary"] { min-height: 44px; padding: 0 20px; font-size: 15px; }
.st-key-fq-welcome-actions .stButton button { min-height: 52px !important; padding: 0 26px !important; font-size: 16px !important; }
.fq-night-eyebrow { font-size: 13px; font-weight: 600; letter-spacing: .12em; text-transform: uppercase; color: var(--fq-night-muted); margin-bottom: 22px; }
.fq-headline.fq-night-headline { color: var(--fq-night-ink); font-size: clamp(48px, 6.4vw, 92px); line-height: 1.02; }
.fq-headline.fq-night-headline.login { font-size: clamp(44px, 5.4vw, 76px); line-height: 1.03; }
.fq-headline.fq-night-headline .two { color: var(--fq-night-muted); }
p.fq-night-sub { margin: 22px 0 0; font-size: 19px; line-height: 1.5; color: var(--fq-night-body) !important; max-width: 560px; }
p.fq-night-note { margin: 0; font-size: 14px; line-height: 1.5; color: var(--fq-night-note) !important; max-width: 520px; }
.fq-sample { display: flex; flex-direction: column; gap: 16px; max-width: 520px; font-variant-numeric: tabular-nums; color: var(--fq-night-ink); }
.fq-sample-label { font-size: 12px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; color: var(--fq-night-note); }
.fq-sample-panel, .fq-sample-answer { border-radius: var(--fq-radius-card); padding: 18px 20px; background: var(--fq-night-glass-strong);
  border: 1px solid var(--fq-night-line); backdrop-filter: blur(16px); display: flex; flex-direction: column; gap: 12px; }
.fq-sample-panel { box-shadow: var(--fq-night-panel-glow); }
.fq-sample-panel .h { font-size: 15px; font-weight: 700; }
.fq-sample-answer { box-shadow: var(--fq-night-answer-glow); gap: 8px; }
.fq-sample-row { display: flex; gap: 12px; align-items: center; font-size: 14px; }
.fq-sample-row .t { flex: 1; }
.fq-sample-row .lvl, .fq-sample-row .lvl.danger { font-size: 12px; font-weight: 700; color: var(--fq-night-danger); }  /* night colours in both modes */
.fq-sample .fq-dot.danger { background: var(--fq-night-danger); color: var(--fq-night-danger); box-shadow: 0 0 10px currentColor; }
.fq-sample-question { align-self: flex-end; max-width: 80%; border-radius: 18px 18px 6px 18px; padding: 12px 16px; background: var(--fq-accent);
  color: var(--fq-on-accent); font-size: 15px; font-weight: 600; }
.fq-verified { align-self: flex-start; font-size: 12px; font-weight: 700; padding: 5px 10px; border-radius: var(--fq-radius-pill);
  background: var(--fq-night-success-soft); color: var(--fq-night-success); }
.fq-sample-answer .lead { font-size: 15px; line-height: 1.5; color: var(--fq-night-body); }
.fq-sample-answer .fig { font-size: 32px; font-weight: 800; letter-spacing: -0.03em; text-shadow: var(--fq-night-figure-glow); }
.fq-sample-answer .good { font-size: 14px; font-weight: 700; color: var(--fq-night-success); }
.fq-pills { position: relative; height: 230px; margin-top: 24px; max-width: 460px; }
.fq-pills span { position: absolute; padding: 16px 24px; border-radius: var(--fq-radius-pill); font-size: 17px; font-weight: 700; white-space: nowrap; }
.fq-pills .p1 { left: 0; top: 0; background: var(--fq-accent); color: var(--fq-on-accent); transform: rotate(-4deg); box-shadow: var(--fq-night-pill-glow); }
.fq-pills .p2 { left: 70px; top: 78px; background: var(--fq-pill-cream); color: var(--fq-card-ink); transform: rotate(3deg); box-shadow: var(--fq-night-shadow); }
.fq-pills .p3 { left: 10px; top: 156px; background: var(--fq-pill-blue); color: var(--fq-pill-blue-ink); transform: rotate(-2deg); box-shadow: var(--fq-night-blue-glow); }
/* The cream card: the same in light and dark mode. */
.st-key-fq-login-card { max-width: 460px; margin-left: auto; padding: 36px 32px 28px; border-radius: var(--fq-radius-login-card); background: var(--fq-card);
  color: var(--fq-card-ink); box-shadow: var(--fq-night-card-glow); }
.st-key-fq-login-card [data-testid="stForm"] { background: transparent; border: 0 !important; box-shadow: none; padding: 0; }
.st-key-fq-login-card p, .st-key-fq-login-card label, .st-key-fq-login-card [data-testid="stWidgetLabel"] p,
.st-key-fq-login-card [data-testid="stMarkdownContainer"] p { color: var(--fq-card-ink) !important; }
.st-key-fq-login-card [data-testid="stWidgetLabel"] p { font-size: 14px; font-weight: 600; }
.st-key-fq-login-card [data-baseweb="input"], .st-key-fq-login-card [data-baseweb="base-input"], .st-key-fq-login-card [data-baseweb="select"] > div {
  background: var(--fq-card-input); border: 1px solid var(--fq-card-line); min-height: 50px; }
.st-key-fq-login-card [data-baseweb="input"], .st-key-fq-login-card [data-baseweb="select"] > div, .st-key-fq-login-card [data-testid="stTextInputRootElement"] { border: 1px solid var(--fq-card-line) !important; }
.st-key-fq-login-card [data-baseweb="input"] input, .st-key-fq-login-card [data-baseweb="select"] div {
  color: var(--fq-card-ink); -webkit-text-fill-color: var(--fq-card-ink); font-size: 16px; }
.st-key-fq-login-card [data-baseweb="input"] button, .st-key-fq-login-card [data-baseweb="input"] > div,
.st-key-fq-login-card [data-baseweb="select"] > div > div { background: var(--fq-card-input) !important; color: var(--fq-card-ink); }
.st-key-fq-login-card [data-baseweb="input"] button svg, .st-key-fq-login-card [data-baseweb="select"] svg,
.st-key-fq-login-card [data-testid="stTextInputRootElement"] button svg, .st-key-fq-login-card [data-testid="stTextInputRootElement"] button span {
  color: var(--fq-card-muted) !important; fill: var(--fq-card-muted) !important; }
.st-key-fq-login-card input, .st-key-fq-login-card textarea, .st-key-fq-login-card [data-baseweb="base-input"], .st-key-fq-login-card [data-testid="stTextInputRootElement"],
.st-key-fq-login-card [data-baseweb="input"] button, .st-key-fq-login-card [data-baseweb="select"] > div {
  background: var(--fq-card-input) !important; background-color: var(--fq-card-input) !important; color: var(--fq-card-ink) !important; }
.st-key-fq-login-card [data-testid="stPageLink"] [data-testid="stIconMaterial"] { display: none; }
.st-key-fq-login-card [data-testid="stFormSubmitButton"] button { min-height: 52px; background: var(--fq-card-button); color: var(--fq-card-button-ink);
  border: 0; font-size: 16px; font-weight: 800; box-shadow: var(--fq-card-button-glow); }
.st-key-fq-login-card [data-testid="stFormSubmitButton"] button p { color: var(--fq-card-button-ink) !important; }
.st-key-fq-login-card [data-testid="stAlertContentError"] { background: var(--fq-card-error-bg); color: var(--fq-card-error-ink); }
.st-key-fq-login-card [data-testid="stAlertContentError"] p { color: var(--fq-card-error-ink) !important; }
.st-key-fq-login-card [data-testid="stPageLink"] a p, .st-key-fq-login-card [data-testid="stPageLink"] a span { color: var(--fq-card-ink) !important; font-weight: 700; text-decoration: underline; }
.st-key-fq-login-card [data-testid="stPageLink"] a { min-height: 0; padding: 0; }
.st-key-fq-login-card [data-testid="stRadio"] label p { color: var(--fq-card-ink) !important; }
h2.fq-login-title { margin: 0 0 4px; font-size: 30px; font-weight: 800; letter-spacing: var(--fq-headline-tracking-small); text-align: center; color: var(--fq-card-ink); }
p.fq-login-forgot { margin: 0; font-size: 13px; line-height: 1.5; color: var(--fq-card-muted) !important; text-align: center; }
.fq-login-rule { height: 1px; background: var(--fq-card-rule); margin: 4px 0; }
.fq-login-q { font-size: 15px; color: var(--fq-card-ink); }
.st-key-fq-login-card .stButton button[kind="secondary"] { min-height: 50px; background: var(--fq-card-input); color: var(--fq-card-ink);
  border: 1px solid var(--fq-card-line); font-size: 15px; }
.st-key-fq-login-card .stButton button[kind="tertiary"] { color: var(--fq-card-muted); }
.fq-or { display: flex; align-items: center; gap: 12px; color: var(--fq-card-muted); font-size: 13px; }
.fq-or::before, .fq-or::after { content: ""; flex: 1; height: 1px; background: var(--fq-card-rule); }
.fq-login-q.muted { font-size: 14px; color: var(--fq-card-muted); }

/* ================= Error pages (Error.dc.html) ================= */
.stApp:has(.fq-pixels) { background-image: none; }
body:has(.fq-pixels) [data-testid="stDialog"] { display: none; }  /* our page says it; Streamlit's own notice would repeat it */
.stApp:has(.fq-pixels) [data-testid="stHeader"] img { display: none; }
.stApp:has(.fq-pixels) .fq-header, .stApp:has(.fq-pixels) .fq-demo-banner { display: none; }  /* only the error page, nothing drawn before it */
.fq-pixels { position: fixed; inset: 0; display: grid; grid-template-columns: repeat(26, minmax(0, 1fr)); grid-template-rows: repeat(16, minmax(0, 1fr));
  z-index: 0; pointer-events: none; }
.fq-px.core { background: var(--fq-pixel-core); box-shadow: var(--fq-pixel-core-glow); }
.fq-px.ring-a { background: var(--fq-pixel-ring-a); box-shadow: var(--fq-pixel-ring-glow); }
.fq-px.ring-b { background: var(--fq-pixel-ring-b); box-shadow: var(--fq-pixel-ring-glow); }
.fq-px.sky-a { background: var(--fq-pixel-sky-a); }
.fq-px.sky-b { background: var(--fq-pixel-sky-b); }
.fq-px.ground-a { background: var(--fq-pixel-ground-a); }
.fq-px.ground-b { background: var(--fq-pixel-ground-b); }
.fq-px.deep-a { background: var(--fq-pixel-deep-a); }
.fq-px.deep-b { background: var(--fq-pixel-deep-b); }
.st-key-fq-error-card { position: relative; z-index: 1; max-width: 640px; margin-top: 8vh; padding: 28px 32px 32px; border-radius: 28px;
  background: var(--fq-scrim); backdrop-filter: blur(6px); gap: 16px; }
.fq-error-logo { position: relative; z-index: 1; margin: 8px 0 0; }
.fq-error-code { font-family: var(--fq-font-mono); font-size: 18px; color: var(--fq-muted); }
.fq-headline.fq-error-headline { font-size: clamp(64px, 9vw, 132px); line-height: .95; margin: 8px 0 12px; }
p.fq-error-sub { margin: 0; font-size: 20px; line-height: 1.45; color: var(--fq-muted) !important; max-width: 520px; }
p.fq-error-note { margin: 4px 0 0; font-size: 14px; color: var(--fq-muted) !important; }
.st-key-fq-error-actions .stButton button { min-height: 52px; padding: 0 24px; font-size: 16px; }

/* ================= Home (Home.dc.html) ================= */
.fq-home-date { font-size: 14px; font-weight: 600; color: var(--fq-muted); margin-bottom: 6px; }
.st-key-fq-hero { position: relative; overflow: hidden; border-radius: var(--fq-radius-hero); background: var(--fq-hero); color: var(--fq-hero-ink);
  box-shadow: var(--fq-glow-strong); padding: 24px; gap: 16px; }
.st-key-fq-hero::before { content: ""; position: absolute; inset: 0; background: var(--fq-fluted-hero); pointer-events: none; }
.st-key-fq-hero > div { position: relative; }
.fq-hero-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--fq-hero-muted); }
.fq-hero-title { font-size: 26px; font-weight: 800; letter-spacing: var(--fq-headline-tracking-small); line-height: 1.2; color: var(--fq-hero-ink); margin-top: 16px; }
.st-key-fq-hero [data-testid="stForm"] { background: transparent; border: 0 !important; box-shadow: none; padding: 0; }
.st-key-fq-hero [data-baseweb="input"], .st-key-fq-hero [data-baseweb="base-input"], .st-key-fq-hero [data-testid="stTextInputRootElement"] { background: var(--fq-hero-input-bg); border: 0; min-height: 50px; }
.st-key-fq-hero [data-baseweb="input"] input { color: var(--fq-hero-input-ink); -webkit-text-fill-color: var(--fq-hero-input-ink); font-size: 15px; }
.st-key-fq-hero-ask [data-testid="stFormSubmitButton"] button { min-height: 50px; padding: 0 24px; }
.st-key-fq-hero-chips .stButton button { min-height: 38px; border-radius: var(--fq-radius-pill); border: 1px solid var(--fq-hero-chip-line);
  background: var(--fq-hero-chip-bg); color: var(--fq-hero-ink); font-weight: 600; }
.st-key-fq-hero-chips .stButton button:hover { background: var(--fq-hero-chip-bg); color: var(--fq-hero-ink); border-color: var(--fq-hero-ink); }
.fq-hero-note { font-size: 12px; color: var(--fq-hero-muted); }
h2.fq-panel-title { margin: 0; padding: 0; font-size: 17px; font-weight: 800; color: var(--fq-ink); letter-spacing: 0; }
p.fq-panel-empty { margin: 0; color: var(--fq-muted) !important; font-size: 14px; }
.fq-attn { display: flex; gap: 12px; align-items: flex-start; padding: 12px; border-radius: 14px; background: var(--fq-surface-2); color: var(--fq-ink); }
.fq-attn .t { flex: 1; min-width: 0; }
.fq-attn .t b { display: block; font-size: 15px; font-weight: 700; }
.fq-attn .t small { display: block; font-size: 13px; color: var(--fq-muted); margin-top: 2px; }
.lvl { font-size: 12px; font-weight: 800; white-space: nowrap; }
.lvl.danger { color: var(--fq-danger); }
.lvl.warning { color: var(--fq-warning); }
.lvl.info { color: var(--fq-muted); }
.fq-dot { width: 10px; height: 10px; border-radius: 50%; flex: none; margin-top: 5px; box-shadow: var(--fq-glow-dot); }
.fq-dot.danger { background: var(--fq-danger); color: var(--fq-danger); }
.fq-dot.warning { background: var(--fq-warning); color: var(--fq-warning); }
.fq-dot.info { background: var(--fq-chart-2); color: var(--fq-chart-2); }
[class*="st-key-fq-attention-row"] { gap: 2px; }
[class*="st-key-fq-attention-row"] [data-testid="stPageLink"] a { min-height: 32px; padding-left: 34px; }
.st-key-fq-figures { gap: 20px; }
.st-key-fq-figures > [data-testid="stElementContainer"] { flex: 1 1 220px; min-width: 200px; }
.st-key-fq-card-money, .st-key-fq-card-due, .st-key-fq-card-start { padding: 22px; }
[class*="st-key-fq-card-"], [class*="st-key-fq-strong-card-forecast"] { padding: 20px 22px; }
[class*="st-key-fq-due-task-"], [class*="st-key-fq-due-reminder-"] { min-height: 48px; border-bottom: 1px solid var(--fq-border); }
.fq-due-title { font-size: 15px; color: var(--fq-ink); }
[class*="st-key-fq-due-task-"] [data-testid="stCheckbox"], [class*="st-key-fq-due-task-"] > [data-testid="stElementContainer"]:first-child,
[class*="st-key-fq-due-reminder-"] > [data-testid="stElementContainer"]:first-child { flex: 1 1 auto; min-width: 0; }
[class*="st-key-fq-due-"] [data-testid="stCheckbox"] p { font-size: 15px; white-space: normal !important; overflow-wrap: anywhere; }
[class*="st-key-fq-due-"] [data-testid="stCheckbox"], [class*="st-key-fq-due-"] [data-testid="stCheckbox"] label,
[class*="st-key-fq-due-"] [data-testid="stCheckbox"] [data-testid="stMarkdownContainer"] { min-width: 0; max-width: 100%; white-space: normal; overflow-wrap: anywhere; }

/* ================= Assistant (Assistant.dc.html) ================= */
.st-key-fq-assistant { max-width: 900px; margin: 0 auto; }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottomBlockContainer"] { max-width: 760px; margin: 0 auto; }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottom"] > div { background: var(--fq-fade); }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottom"] [data-testid="stChatInput"] { box-shadow: var(--fq-glow-strong); border-radius: var(--fq-radius-card); }
/* Phase 8.3: like a chat. The question in a light bubble, the answer as plain text, a quiet row of actions under it. */
.st-key-fq-assistant { padding-bottom: 32px; }
.stApp:has(.st-key-fq-assistant) .block-container { padding-bottom: 180px; }  /* the last answer never hides behind the follow up box */
.fq-user-bubble { margin: 24px 0 8px auto; max-width: 80%; width: fit-content; padding: 12px 18px; border-radius: 20px 20px 6px 20px;
  background: var(--surface-sunk); color: var(--text); font-size: 16px; font-weight: 500; line-height: 1.5; overflow-wrap: anywhere; }
[class*="st-key-fq-answer-"]:not([class*="st-key-fq-answer-actions-"]) { gap: 10px; }
[class*="st-key-fq-answer-"] [data-testid="stMarkdownContainer"] p, [class*="st-key-fq-answer-"] [data-testid="stMarkdownContainer"] li {
  font-size: 16px; line-height: 1.65; color: var(--text); }
.fq-answer-note { margin: 0; font-size: 14px; color: var(--text-muted); }
[class*="st-key-fq-answer-actions-"] { gap: 2px !important; margin-top: -2px; flex-wrap: wrap; }
[class*="st-key-fq-answer-actions-"] .stButton button { min-height: 36px !important; height: 36px; min-width: 36px; padding: 0 8px; border: 0 !important;
  border-radius: 10px; background: transparent !important; box-shadow: none !important; color: var(--text-muted) !important; font-weight: 500; font-size: 14px; }
[class*="st-key-fq-answer-actions-"] .stButton button:hover { background: var(--fq-nav-hover) !important; color: var(--text) !important; }
[class*="st-key-fq-answer-actions-"] .stButton button p { font-size: 14px; font-weight: 500; text-decoration: underline; text-underline-offset: 3px; }
[class*="st-key-fq-answer-actions-"] [data-testid="stIconMaterial"] { font-size: 18px; font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; }
[class*="st-key-fq-fb-on-"] .stButton button { color: var(--text) !important; background: var(--surface-sunk) !important; }
[class*="st-key-fq-fb-on-"] [data-testid="stIconMaterial"] { font-variation-settings: "FILL" 1, "wght" 300, "GRAD" 0, "opsz" 20; }
.fq-copy { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-width: 36px; height: 36px; padding: 0 8px; border: 0;
  border-radius: 10px; background: transparent; color: var(--text-muted); font: inherit; cursor: pointer; }
.fq-copy:hover { background: var(--fq-nav-hover); color: var(--text); }
.st-key-fq-copy-script { position: absolute; width: 0; height: 0; overflow: hidden; }
.msr.fq-thin { font-size: 18px; font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; }
.fq-copy .i { display: inline-flex; } .fq-copy .i.b { display: none; }
.fq-copy.done .i.a { display: none; } .fq-copy.done .i.b { display: inline-flex; color: var(--good); }
.fq-copy:focus-visible, .fq-info:focus-visible { outline: 3px solid var(--focus); outline-offset: 1px; }
.fq-info { position: relative; display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px; border-radius: 10px;
  color: var(--text-muted); cursor: help; }
.fq-info:hover, .fq-info:focus { color: var(--text); background: var(--fq-nav-hover); }
.fq-info::after { content: attr(data-tip); position: absolute; left: 50%; bottom: calc(100% + 8px); transform: translateX(-50%); width: max-content;
  max-width: min(320px, 80vw); padding: 10px 12px; border-radius: 12px; background: var(--surface); color: var(--text); border: 1px solid var(--border);
  box-shadow: var(--fq-glow-subtle); font-size: 13px; line-height: 1.45; font-weight: 500; white-space: normal; opacity: 0; pointer-events: none;
  transition: opacity .12s; z-index: 50; }
.fq-info:hover::after, .fq-info:focus::after { opacity: 1; }
.fq-info:not(:hover):not(:focus)::after { display: none; }  /* a hidden tooltip takes no room (no sideways scroll at a page edge) */
.fq-page-info .fq-info::after, .fq-title-row .fq-info::after { left: auto; right: 0; transform: none; }
[class*="st-key-fq-numbers-"] { padding: 16px; border-radius: 16px; background: var(--bg); border: 1px solid var(--border); gap: 10px; }
/* The question boxes: one border (--input-border), the --focus ring on focus, nothing else orange. */
[data-testid="stChatInput"] { border: 1px solid var(--input-border) !important; background: var(--surface) !important; }
[data-testid="stChatInput"]:focus-within { border-color: var(--input-border) !important; box-shadow: 0 0 0 3px var(--focus) !important; }
[data-testid="stChatInput"] > div, [data-testid="stChatInput"] [data-baseweb], [data-testid="stChatInput"] textarea {
  border: 0 !important; box-shadow: none !important; outline: none !important; }

/* ================= Phones ================= */
@media (max-width: 640px) {
  /* Phase 8.3: the phone header is solid, so text never scrolls under the logo; the follow up box sits above the bottom bar. */
  [data-testid="stHeader"] { background: var(--bg) !important; }
  .stApp:has(.st-key-fq-bottom-bar) [data-testid="stBottom"] > div { padding-bottom: 72px !important; }
  .fq-headline { font-size: 32px; }
  .fq-headline.fq-night-headline { font-size: 40px; }
  .fq-headline.fq-error-headline { font-size: 56px; }
  .fq-pills { display: none; }
  .st-key-fq-login-card { margin: 8px 0 0; padding: 28px 20px 22px; }
  .st-key-fq-hero { padding: 20px; }
  .st-key-fq-error-card { margin-top: 2vh; padding: 22px 20px; }
  .fq-user-bubble { max-width: 92%; }
}
"""

_SECTIONS_CSS = """
/* ================= Phase 8.1: the sidebar, a section's heading and tabs, "+ New", the bell and its panel ================= */
/* The bell beside the logo, with the unread count as a red pill. */
[class*="st-key-fq-bell"] button { width: 44px; min-width: 44px; height: 44px; min-height: 44px; padding: 0; border-radius: 14px;
  background: var(--fq-surface); border: 1px solid var(--fq-border); position: relative; }
[class*="st-key-fq-bell"] button [data-testid="stMarkdownContainer"] { position: absolute; top: -7px; right: -7px; }
[class*="st-key-fq-bell"] button p { min-width: 20px; height: 20px; padding: 0 6px; border-radius: 999px; background: var(--fq-danger);
  color: var(--fq-on-strong); font-size: 11px; font-weight: 800; line-height: 20px; }
.st-key-fq-bell button [data-testid="stMarkdownContainer"], .st-key-fq-bell-head button [data-testid="stMarkdownContainer"] { display: none; }
.st-key-fq-bell-head, .st-key-fq-bell-head-unread { display: none; }

/* A section's heading: the section and a line about the open tab, the actions on the right. */
.st-key-fq-section-head { justify-content: space-between; flex-wrap: wrap; row-gap: 12px; margin-bottom: 4px; }
.st-key-fq-section-head .fq-headline { font-size: clamp(32px, 3.6vw, 46px); line-height: 1.05; }
.st-key-fq-section-actions { margin-left: auto; }

/* The tabs, as pills; the open one navy. */
.st-key-fq-tabs { gap: 6px; margin: 4px 0 8px; }
[class*="st-key-fq-tab-"] [data-testid="stPageLink"] a { min-height: 40px; padding: 0 16px; border-radius: 999px; border: 1px solid var(--fq-border);
  background: var(--fq-surface); display: flex; align-items: center; }
[class*="st-key-fq-tab-"] [data-testid="stPageLink"] a p { color: var(--fq-ink); font-size: 14px; font-weight: 700; white-space: nowrap; }
[class*="st-key-fq-tab-on-"] [data-testid="stPageLink"] a { background: var(--fq-tab-on-bg); border-color: var(--fq-tab-on-bg); }
[class*="st-key-fq-tab-on-"] [data-testid="stPageLink"] a p { color: var(--fq-tab-on-ink) !important; }
[class*="st-key-fq-tab-"] [data-testid="stPageLink"] a [data-testid="stIconMaterial"],
[class*="st-key-fq-tab-"] [data-testid="stPageLink"] a > span:has(> [data-testid="stIconMaterial"]) { display: none; }  /* no empty icon slot */

/* "+ New": the apricot button and its dark menu of things to create (Money mockup). */
.st-key-fq-new [data-testid="stPopover"] > div > button { background: var(--fq-accent); border: 0; border-radius: 14px; box-shadow: var(--fq-glow-accent); }
.st-key-fq-new [data-testid="stPopover"] > div > button p, .st-key-fq-new [data-testid="stPopover"] > div > button span {
  font-weight: 800; color: var(--fq-on-accent); }
[data-testid="stPopoverBody"]:has(.st-key-fq-new-grid) { background: var(--fq-hero-solid); border-radius: 20px; width: min(460px, 94vw); }
.fq-new-title { color: var(--fq-hero-muted); font-size: 13px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; margin: 0; }
.st-key-fq-new-grid { display: grid !important; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
[class*="st-key-fq-new-item-"] { width: auto !important; }
[class*="st-key-fq-new-item-"] button { width: 100%; min-height: 76px; flex-direction: column; gap: 6px; border-radius: 14px; border: 0;
  background: transparent; padding: 8px 4px; }
[class*="st-key-fq-new-item-"] button:hover { background: var(--fq-hero-hover); }
[class*="st-key-fq-new-item-"] button > div { display: flex; flex-direction: column; align-items: center; gap: 6px; }
[class*="st-key-fq-new-item-"] button p { color: var(--fq-hero-ink); font-size: 12px; font-weight: 700; line-height: 1.25; white-space: normal;
  word-break: keep-all; overflow-wrap: normal; text-align: center; }
[class*="st-key-fq-new-item-"] button [data-testid="stIconMaterial"] { color: var(--fq-accent); font-size: 22px; }

/* The alerts panel: slides out from the left (Notifications mockup). */
div[role="dialog"]:has(.fq-alerts-panel) { border-radius: 22px; box-shadow: var(--fq-glow-strong); }
.fq-alerts-group { margin: 10px 0 0; font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--fq-muted); }
[class*="st-key-fq-alert-urgent-"], [class*="st-key-fq-alert-important-"], [class*="st-key-fq-alert-info-"] {
  padding: 12px 0; border-bottom: 1px solid var(--fq-border); gap: 10px; }
.fq-alert-row { display: flex; gap: 12px; align-items: flex-start; }
.fq-alert-tile { position: relative; flex: none; width: 40px; height: 40px; border-radius: 12px; display: flex; align-items: center; justify-content: center; }
.fq-alert-tile.urgent { background: var(--fq-danger-soft); }
.fq-alert-tile.important { background: var(--fq-warning-soft); }
.fq-alert-tile.info { background: var(--fq-info-soft); }
.fq-alert-dot { width: 10px; height: 10px; border-radius: 50%; }
.urgent .fq-alert-dot { background: var(--fq-danger); }
.important .fq-alert-dot { background: var(--fq-warning); }
.info .fq-alert-dot { background: var(--fq-info-soft-ink); }
.fq-alert-unread { position: absolute; top: -3px; right: -3px; width: 10px; height: 10px; border-radius: 50%; background: var(--fq-accent);
  border: 2px solid var(--fq-surface-solid); }
.fq-alert-text { min-width: 0; }
.fq-alert-text p { margin: 0; }
.fq-alert-title { font-size: 15px; font-weight: 600; color: var(--fq-ink); line-height: 1.35; }
[class*="-unread-"] .fq-alert-title { font-weight: 800; }
.fq-alert-meta { font-size: 13px; color: var(--fq-muted); margin-top: 2px !important; }
.fq-alert-level { font-weight: 800; }
.fq-alert-level.urgent { color: var(--fq-danger); }
.fq-alert-level.important { color: var(--fq-warning); }
.fq-alert-level.info { color: var(--fq-info-soft-ink); }
.fq-alert-detail { font-size: 14px; color: var(--fq-ink); margin-top: 4px !important; line-height: 1.45; }
[class*="st-key-fq-alert-actions-"] { padding-left: 52px; }
[class*="st-key-fq-alert-main-"] [data-testid="stPageLink"] a { background: var(--fq-strong); border-radius: 12px; padding: 0 14px; min-height: 40px; }
[class*="st-key-fq-alert-main-"] [data-testid="stPageLink"] a p { color: var(--fq-on-strong) !important; font-weight: 700; font-size: 14px; }
.fq-alerts-empty { text-align: center; padding: 28px 8px; display: flex; flex-direction: column; gap: 4px; color: var(--fq-muted); }
.fq-alerts-empty strong { color: var(--fq-ink); font-size: 18px; }
.st-key-fq-alerts-foot { border-top: 1px solid var(--fq-border); padding-top: 12px; margin-top: 6px; }

/* Product photos: the photo on a soft tile, or the initials tile when there is none. */
.fq-photo-tile, .fq-initials-tile { flex: none; display: inline-flex; align-items: center; justify-content: center; border-radius: 12px;
  background: var(--fq-surface-2); border: 1px solid var(--fq-border); overflow: hidden; vertical-align: middle; }
.fq-photo-tile img { width: 100%; height: 100%; object-fit: contain; }
.fq-initials-tile { font-weight: 800; color: var(--fq-ink); font-size: 15px; }

/* ================= Phase 8.1: the section pages (Money, Payments, Sales, Stock, Team, Add data) ================= */
[class*="st-key-fq-figures-"] { gap: 16px; }
[class*="st-key-fq-figures-"] > [data-testid="stElementContainer"] { flex: 1 1 200px; min-width: 180px; }
.fq-kpi.strong { box-shadow: var(--fq-glow-strong); }
.fq-spark { display: block; width: 100%; height: 30px; margin-top: 10px; stroke: var(--fq-chart-1); }
.fq-kpi-label { margin: 0; font-size: 14px; font-weight: 600; color: var(--fq-muted) !important; }
.fq-kpi-value { margin: 6px 0 4px; font-size: 28px; font-weight: 800; letter-spacing: -0.035em; color: var(--fq-ink); }
.fq-card-note { margin: 4px 0 0; font-size: 13px; color: var(--fq-muted) !important; line-height: 1.45; }
.st-key-fq-strong-card-forecast .fq-headline { font-size: clamp(24px, 2.4vw, 32px); margin-top: 10px; }
.fq-answer-note { margin: 10px 0 0; font-size: 14px; color: var(--fq-muted) !important; line-height: 1.5; }
/* The dark highlight cards (Money's lowest cash, Team's today). */
.st-key-fq-hero-money, .st-key-fq-hero-team { position: relative; overflow: hidden; border-radius: var(--fq-radius-hero); background: var(--fq-hero);
  color: var(--fq-hero-ink); box-shadow: var(--fq-glow-strong); padding: 24px; gap: 10px; }
.fq-hero-figure { margin: 0; font-size: clamp(30px, 3vw, 40px); font-weight: 800; letter-spacing: -0.035em; color: var(--fq-hero-ink); }
.fq-hero-figure.neg { color: var(--fq-hero-ink); }
.fq-hero-note { margin: 0; font-size: 14px; line-height: 1.5; color: var(--fq-hero-muted); }
[class*="st-key-fq-hero-"] [data-testid="stPageLink"] a p { color: var(--fq-hero-ink); }
[class*="st-key-fq-accent-btn"] button, [class*="st-key-fq-accent-btn"] a { background: var(--fq-accent); border: 0; border-radius: 14px;
  box-shadow: var(--fq-glow-accent); min-height: 46px; padding: 0 18px; }
[class*="st-key-fq-accent-btn"] button p, [class*="st-key-fq-accent-btn"] a p, [class*="st-key-fq-accent-btn"] button span { color: var(--fq-on-accent) !important; font-weight: 800; }
[class*="st-key-fq-ghost-btn"] button { background: transparent; border: 1px solid var(--fq-hero-chip-line); border-radius: 14px; min-height: 46px; }
[class*="st-key-fq-ghost-btn"] button p, [class*="st-key-fq-ghost-btn"] button span { color: var(--fq-hero-ink) !important; font-weight: 700; }
/* Activity feed. */
.fq-feed-row { display: flex; gap: 12px; align-items: flex-start; padding: 10px 0; border-top: 1px solid var(--fq-border); }
.fq-feed-row:first-of-type { border-top: 0; }
.fq-feed-icon { flex: none; width: 34px; height: 34px; border-radius: 10px; background: var(--fq-surface-2); color: var(--fq-chart-1);
  display: inline-flex; align-items: center; justify-content: center; font-size: 10px; }
.fq-feed-row .t { font-size: 14px; color: var(--fq-ink); line-height: 1.45; }
.fq-feed-row small { display: block; color: var(--fq-muted); font-size: 12px; margin-top: 2px; }
/* Who to call today. */
[class*="st-key-fq-call-row-"] { padding: 12px 0; border-top: 1px solid var(--fq-border); }
.fq-call-who .name { font-size: 16px; font-weight: 800; color: var(--fq-ink); }
.fq-call-who small, .fq-call-amount small { display: block; font-size: 13px; color: var(--fq-muted); margin-top: 4px; }
.fq-call-amount { text-align: right; min-width: 120px; }
.fq-call-amount b { font-size: 20px; font-weight: 800; letter-spacing: -0.02em; color: var(--fq-ink); }
/* Plain tables drawn by the app (All items, recent counts). */
.fq-table-wrap { overflow-x: auto; background: var(--fq-surface); border: 1px solid var(--fq-border); border-radius: var(--fq-radius-card); padding: 4px 14px; }
.fq-table { width: 100%; min-width: 720px; border-collapse: collapse; font-size: 14px; color: var(--fq-ink); }
.fq-table th { text-align: left; font-size: 12px; font-weight: 600; color: var(--fq-muted); padding: 10px 8px; border-bottom: 1px solid var(--fq-border); }
.fq-table td { padding: 10px 8px; border-bottom: 1px solid var(--fq-border); vertical-align: middle; }
.fq-table tr:last-child td { border-bottom: 0; }
.fq-table .r { text-align: right; white-space: nowrap; }
.fq-table td small { display: block; font-size: 12px; color: var(--fq-muted); }
.fq-table .bad { color: var(--fq-danger); } .fq-table .warn { color: var(--fq-warning); } .fq-table .good { color: var(--fq-success); }
.fq-item { display: flex; align-items: center; gap: 12px; }
.fq-item b { display: block; font-weight: 700; }
/* Orders by day. */
.fq-day-head { display: flex; justify-content: space-between; padding: 10px 14px; background: var(--fq-surface-2); border-radius: 10px;
  font-size: 14px; font-weight: 700; color: var(--fq-muted); margin-top: 8px; }
.fq-order-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 12px 14px; border-bottom: 1px solid var(--fq-border); }
.fq-order-row .who { flex: 1 1 220px; min-width: 0; }
.fq-order-row .who b { display: block; font-size: 15px; color: var(--fq-ink); }
.fq-order-row .who small { display: block; font-size: 13px; color: var(--fq-muted); }
.fq-order-row .amt { flex: 0 0 120px; text-align: right; font-size: 16px; font-weight: 800; color: var(--fq-ink); }
.fq-order-row .fq-chip { margin-bottom: 0; }
/* Team. */
.st-key-fq-team-cards > [data-testid="stElementContainer"] { flex: 1 1 240px; min-width: 220px; }
.fq-person { border-radius: var(--fq-radius-card); background: var(--fq-surface); border: 1px solid var(--fq-border); box-shadow: var(--fq-glow-subtle);
  overflow: hidden; color: var(--fq-ink); }
.fq-person .top { display: flex; justify-content: space-between; gap: 8px; padding: 16px 16px 0; }
.fq-person .top .fq-chip { margin-bottom: 0; }
.fq-person .who { display: flex; align-items: center; gap: 12px; padding: 12px 16px 16px; }
.fq-person .who b { font-size: 19px; font-weight: 800; letter-spacing: -0.02em; }
.fq-person .month { display: flex; justify-content: space-between; padding: 12px 16px 6px; background: var(--fq-surface-2); border-top: 1px solid var(--fq-border);
  font-size: 13px; font-weight: 700; color: var(--fq-muted); }
.fq-person .bar { margin: 0 16px 16px; height: 8px; border-radius: 999px; background: var(--fq-border); overflow: hidden; }
.fq-person .bar span { display: block; height: 100%; border-radius: 999px; background: var(--fq-strong); }
.fq-person .month + .bar { margin-top: 0; }
.fq-avatar { flex: none; width: 44px; height: 44px; border-radius: 50%; background: var(--fq-info-soft); color: var(--fq-info-soft-ink);
  display: inline-flex; align-items: center; justify-content: center; font-weight: 800; }
[class*="st-key-fq-att-row-"] { padding: 10px 0; border-bottom: 1px solid var(--fq-border); }
.fq-att-who { display: flex; align-items: center; gap: 12px; }
.fq-att-who b { display: block; font-size: 16px; color: var(--fq-ink); }
.fq-att-who small { display: block; font-size: 13px; color: var(--fq-muted); }
.fq-att-day { font-size: 17px; font-weight: 800; color: var(--fq-ink); padding: 0 6px; }
/* Add data. */
.fq-group-label { margin: 14px 0 0; font-size: 12px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--fq-muted) !important; }
[class*="st-key-fq-source-"] { padding: 12px 0; border-bottom: 1px solid var(--fq-border); }
.fq-source { display: flex; align-items: center; gap: 14px; }
.fq-source b { display: block; font-size: 16px; color: var(--fq-ink); }
.fq-source small { display: block; font-size: 14px; color: var(--fq-muted); margin-top: 2px; }
.fq-source-tile { flex: none; width: 44px; height: 44px; border-radius: 14px; display: inline-flex; align-items: center; justify-content: center; }
.fq-source-tile.info { background: var(--fq-info-soft); color: var(--fq-info-soft-ink); }
.fq-source-tile.warning { background: var(--fq-warning-soft); color: var(--fq-warning-soft-ink); }
.fq-source-tile.danger { background: var(--fq-danger-soft); color: var(--fq-danger-soft-ink); }
.fq-source-tile.success { background: var(--fq-success-soft); color: var(--fq-success-soft-ink); }
.fq-source-tile.neutral { background: var(--fq-neutral-soft); color: var(--fq-ink); }
.fq-steps { display: flex; gap: 6px; list-style: none; margin: 0 0 14px; padding: 0; }
.fq-steps li { flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 12px; font-weight: 700; color: var(--fq-muted); }
.fq-steps li span { height: 6px; border-radius: 999px; background: var(--fq-border); }
.fq-steps li.on { color: var(--fq-ink); }
.fq-steps li.on span { background: var(--fq-strong); }
.fq-drop { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 28px 16px; border-radius: 18px; border: 2px dashed var(--fq-border-strong);
  background: var(--fq-input-bg); text-align: center; color: var(--fq-ink); }
.fq-drop small { color: var(--fq-muted); }
[class*="st-key-fq-import-row-"] { padding: 8px 0; border-bottom: 1px solid var(--fq-border); }
.fq-import b { display: block; font-size: 14px; color: var(--fq-ink); }
.fq-import small { display: block; font-size: 12px; color: var(--fq-muted); }
.fq-import-added { font-size: 14px; font-weight: 700; color: var(--fq-ink); white-space: nowrap; }
.fq-empty-big { text-align: center; padding: 36px 16px 12px; }
.fq-empty-big h2 { font-size: 28px; font-weight: 800; letter-spacing: -0.03em; color: var(--fq-ink); margin: 0 0 10px; }
.fq-empty-big p { max-width: 520px; margin: 0 auto; color: var(--fq-muted); line-height: 1.55; }
@media (max-width: 640px) {
  /* Phase 8.0 leftovers: Welcome's header on one line (Log in and Create account are in the hero just below), and
     Home's period and theme switch side by side. */
  .st-key-fq-night-header-welcome { flex-wrap: nowrap; padding: 10px 12px; }
  .st-key-fq-night-header-welcome .st-key-fq_welcome_login_top, .st-key-fq-night-header-welcome .st-key-fq_welcome_create_top { display: none; }
  .st-key-fq-night-header-welcome [data-testid="stButtonGroup"] button { padding: 0 8px; min-height: 34px; }
  .st-key-fq-home-tools { flex-wrap: nowrap !important; width: 100% !important; }
  .st-key-fq-home-tools > [data-testid="stElementContainer"]:first-child { flex: 1 1 auto; min-width: 0; width: auto !important; }
  .st-key-fq-home-tools [data-testid="stSelectbox"] { width: 100% !important; min-width: 0; }
  .st-key-fq-home-tools [data-testid="stDateInput"], .st-key-fq-home-tools [data-baseweb="select"] { min-width: 0; }
  .st-key-fq-home-tools > [data-testid="stElementContainer"]:last-child { flex: none; }
  .fq-call-amount { text-align: left; }
  .fq-hero-figure { font-size: 30px; }
}

/* Phones: a bottom bar (Home, To do, Assistant, More); the bell moves into each page's heading. */
.st-key-fq-bottom-bar { display: none; }
@media (max-width: 767px) {
  .st-key-fq-bell-head, .st-key-fq-bell-head-unread { display: block; }
  .st-key-fq-bottom-bar { display: flex; position: fixed; left: 0; right: 0; bottom: 0; z-index: 999990; background: var(--fq-surface-solid);
    border-top: 1px solid var(--fq-border); padding: 6px 6px calc(6px + env(safe-area-inset-bottom)); justify-content: space-around;
    box-shadow: var(--fq-glow-subtle); }
  .st-key-fq-bottom-bar > div { flex: 1 1 0; min-width: 0; }
  .st-key-fq-bottom-bar [data-testid="stPageLink"] a, .st-key-fq-bottom-more [data-testid="stPopover"] > div > button {
    flex-direction: column; gap: 2px; min-height: 52px; padding: 4px 2px; border: 0; background: transparent; justify-content: center; width: 100%; }
  .st-key-fq-bottom-bar [data-testid="stPageLink"] a p, .st-key-fq-bottom-more button p { font-size: 12px; font-weight: 700; color: var(--fq-muted); }
  [class*="st-key-fq-bottom-on-"] [data-testid="stPageLink"] a p, [class*="st-key-fq-bottom-on-"] [data-testid="stPageLink"] a span {
    color: var(--fq-ink) !important; font-weight: 800; }
  [data-testid="stMain"] .block-container { padding-bottom: 96px; }
  .st-key-fq-section-actions { margin-left: 0; }
  .st-key-fq-new-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

/* ---------- Type scale and spacing (Phase 8.2) ----------
   Page titles: the two-tone headline. Section titles 18px semibold. Body 15px. Labels 13px (form labels 14px, above).
   Numbers in tabular figures. 24px between sections, 20px inside every card. */
[data-testid="stMain"] [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] p,
[data-testid="stMain"] [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] li { font-size: 15px; }  /* st.markdown text only, never labels or figures */
[data-testid="stMain"] [data-testid="stCaptionContainer"] p, [data-testid="stMain"] [data-testid="stCaptionContainer"] { font-size: 13px; }
.fq-section, .fq-cardhead h2, .fq-cardhead .l, h2.fq-panel-title, .fq-section-title,
[data-testid="stMain"] [data-testid="stMarkdownContainer"] h3, [data-testid="stMain"] [data-testid="stHeading"] h3 {
  font-size: 18px !important; font-weight: 600 !important; letter-spacing: -0.01em; line-height: 1.3; }
.fq-section { margin: 24px 0 12px; }
.fq-kpi .label, div[data-testid="stMetricLabel"] p, .fq-kpi-label, .fq-hero-eyebrow, .fq-home-date { font-size: 13px; }
.fq-kpi .note { font-weight: 600; }
.fq-kpi .v, .fq-kpi-value, div[data-testid="stMetricValue"], .fq-table, [data-testid="stDataFrame"], .fq-pill, .lvl,
[data-testid="stNumberInputContainer"] input { font-variant-numeric: tabular-nums; }
[data-testid="stExpander"] summary p { font-size: 15px; font-weight: 600; }
/* 24px between the parts of a page; cards keep 20px inside, so nothing touches an edge. */
[data-testid="stMain"] .block-container > div > [data-testid="stVerticalBlock"],
[data-testid="stMain"] .block-container > [data-testid="stVerticalBlock"] { row-gap: 24px; }
[class*="st-key-fq-card"], [class*="st-key-fq_alerts_card"], .st-key-fq-needs-attention, .st-key-fq-card-start, [class*="st-key-fq-strong-card"],
[class*="st-key-payroll_card_"], .st-key-fq-cash-outlook, div[data-testid="stMetric"], .fq-kpi { padding: 20px !important; }
/* A widget whose key happens to start like a card's (adm_task_show, payroll_card_month) is a widget, not a card. */
[data-testid="stElementContainer"][class*="st-key-fq-card"], [data-testid="stElementContainer"][class*="st-key-adm_task_"],
[data-testid="stElementContainer"][class*="st-key-adm_rem_"], [data-testid="stElementContainer"][class*="st-key-payroll_card_"],
[data-testid="stElementContainer"][class*="st-key-fq-links-"] {
  background: transparent !important; border: 0 !important; box-shadow: none !important; padding: 0 !important; border-radius: 0 !important; }
/* The section heading: the "+ New" button sits on the right even when the heading wraps; the phone-only bell takes no room. */
@media (min-width: 768px) {
  .st-key-fq-section-actions > [data-testid="stLayoutWrapper"]:has(> .st-key-fq-bell-head, > .st-key-fq-bell-head-unread),
  .st-key-fq-section-actions > [data-testid="stElementContainer"]:has(.st-key-fq-bell-head, .st-key-fq-bell-head-unread),
  .st-key-fq-home-tools > [data-testid="stLayoutWrapper"]:has(> .st-key-fq-bell-head, > .st-key-fq-bell-head-unread) { display: none; }
}
/* Phones: the period chooser on Home takes its own full row, so its dates are never cut off. */
@media (max-width: 640px) {
  .st-key-fq-home-tools { flex-wrap: wrap !important; }
  .st-key-fq-home-tools > [data-testid="stElementContainer"]:first-child { flex: 1 1 100% !important; width: 100% !important; }
  .st-key-fq-home-tools > [data-testid="stElementContainer"]:has([data-testid="stSelectbox"]) { flex: 1 1 100% !important; width: 100% !important; }
  /* Figures two to a row, so a page of figures is not a long column of cards. */
  .st-key-fq-figures, [class*="st-key-fq-figures-"] { gap: 12px !important; }
  .st-key-fq-figures > [data-testid="stElementContainer"], [class*="st-key-fq-figures-"] > [data-testid="stElementContainer"] {
    flex: 1 1 calc(50% - 6px) !important; min-width: 0 !important; max-width: calc(50% - 6px); }
  .fq-kpi { padding: 16px !important; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]) { gap: 12px; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]) > [data-testid="stColumn"] {
    flex: 1 1 calc(50% - 6px) !important; width: calc(50% - 6px) !important; min-width: 0 !important; }
  div[data-testid="stMetric"] { padding: 16px !important; }
}

/* ================= Phase 8.3: Settings (Settings.dc.html) ================= */
section[data-testid="stSidebar"]:has(.st-key-fq-settings-nav) .st-key-fq-side-business,
section[data-testid="stSidebar"]:has(.st-key-fq-settings-nav) .st-key-fq-side-head { display: none; }
@media (min-width: 768px) {
  section[data-testid="stSidebar"][aria-expanded="true"]:has(.st-key-fq-settings-nav):not(:has(.fq-rail-on)) { width: 280px !important; min-width: 280px !important; max-width: 280px !important; }
}
.st-key-fq-settings-nav { gap: 2px; }
.st-key-fq-set-back [data-testid="stPageLink"] a { min-height: 40px; padding: 0 10px; border-radius: 10px; background: transparent; }
.st-key-fq-set-back [data-testid="stPageLink"] a p { color: var(--text-muted); font-size: 15px; font-weight: 600; }
.st-key-fq-set-back [data-testid="stPageLink"] a:hover { background: var(--fq-nav-hover); }
.fq-set-group { margin: 10px 10px 2px; font-size: 13px; font-weight: 600; color: var(--text-muted); }
[class*="st-key-fq-nav-o"][class*="-set-"], [class*="st-key-fq-nav-o"][class*="-set-"] [data-testid="stPageLink"],
[class*="st-key-fq-nav-o"][class*="-set-"] [data-testid="stPageLink"] > div, [class*="st-key-fq-nav-o"][class*="-set-"] [data-testid="stPageLink"] a { min-height: 36px !important; height: 36px !important; }
section[data-testid="stSidebar"]:has(.fq-rail-on) .fq-set-group { display: none; }
.fq-set-head h1 { margin: 0; font-size: 34px; line-height: 1.1; font-weight: 800; letter-spacing: -0.03em; color: var(--text); }
.fq-set-head p { margin: 8px 0 0; font-size: 16px; color: var(--text-muted); }
.fq-set-h2 { margin: 8px 0 0; font-size: 18px; font-weight: 700; color: var(--text); }
.fq-set-h2.inline { margin: 0; }
[class*="st-key-fq-set-card-"] { border-radius: 18px; background: var(--surface); border: 1px solid var(--border); padding: 0 22px !important; gap: 0 !important; }
[class*="st-key-fq-set-card-danger-"] { border-color: var(--urgent); }
[class*="st-key-fq-set-row-"] { padding: 16px 0; border-bottom: 1px solid var(--border); gap: 10px 16px !important; flex-wrap: wrap; min-height: 72px; }
[class*="st-key-fq-set-card-"] > [data-testid="stLayoutWrapper"]:last-child [class*="st-key-fq-set-row-"],
[class*="st-key-fq-set-card-"] > [class*="st-key-fq-set-row-"]:last-child { border-bottom: 0; }
[class*="st-key-fq-set-row-"] > [data-testid="stElementContainer"]:first-child { flex: 1 1 260px !important; min-width: 0; }
.fq-set-text .t { font-size: 16px; font-weight: 600; color: var(--text); }
.fq-set-text .d { margin-top: 3px; font-size: 14px; line-height: 1.45; color: var(--text-muted); }
.fq-set-text.danger .t { color: var(--urgent); }
.fq-set-value { font-size: 15px; font-weight: 600; color: var(--text); }
[class*="st-key-fq-set-ctl-"] { flex-direction: row !important; align-items: center; gap: 10px !important; flex-wrap: wrap; }
[class*="st-key-fq-set-ctl-"] [data-testid="stPopover"] > div > button, [class*="st-key-fq-set-ctl-"] .stButton button,
[class*="st-key-fq-set-ctl-"] [data-testid="stPageLink"] a { min-height: 44px; padding: 0 16px; border-radius: 12px; border: 1px solid var(--input-border) !important;
  background: transparent; color: var(--text); font-size: 14px; font-weight: 700; }
[class*="st-key-fq-set-ctl-"] [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; font-size: 14px; }
.st-key-fq-set-row-theme { flex-direction: column !important; align-items: stretch; }
.st-key-fq-set-row-theme > [data-testid="stElementContainer"]:first-child { flex: none !important; }
.st-key-fq-set-themes { gap: 12px !important; }
[class*="st-key-fq-theme-"] { flex: 1 1 150px; padding: 10px; border-radius: 16px; border: 2px solid var(--border); background: var(--surface); gap: 10px !important; }
[class*="st-key-fq-theme-on-"] { border-color: var(--text); }
[class*="st-key-fq-theme-"] .stButton button { min-height: 40px; border: 0 !important; background: transparent !important; box-shadow: none !important; justify-content: flex-start;
  padding: 0 4px; font-weight: 700; color: var(--text); }
.fq-theme-preview { position: relative; height: 72px; border-radius: 10px; overflow: hidden; }
.fq-theme-preview i { position: absolute; left: 10px; top: 10px; width: 40%; height: 8px; border-radius: 4px; }
.fq-theme-preview b { position: absolute; left: 10px; top: 26px; width: 70%; height: 30px; border-radius: 8px; }
.fq-theme-preview.light { background: var(--fq-preview-light-bg); border: 1px solid var(--border); }
.fq-theme-preview.light i { background: var(--fq-preview-light-bar); } .fq-theme-preview.light b { background: var(--fq-preview-light-card); }
.fq-theme-preview.dark { background: var(--fq-preview-dark-bg); }
.fq-theme-preview.dark i { background: var(--fq-preview-dark-bar); } .fq-theme-preview.dark b { background: var(--fq-preview-dark-card); }
.fq-theme-preview.system { background: linear-gradient(90deg, var(--fq-preview-light-bg) 50%, var(--fq-preview-dark-bg) 50%); border: 1px solid var(--border); }
.fq-theme-preview.system i { background: var(--fq-preview-device-bar); } .fq-theme-preview.system b { background: var(--fq-preview-device-card); }
/* Account */
.st-key-fq-set-profile { border-radius: 20px; background: var(--surface); border: 1px solid var(--border); padding: 24px 20px 16px !important; gap: 14px !important; }
.st-key-fq-set-photo { position: relative; justify-content: center; }
.fq-avatar-big { width: 104px; height: 104px; border-radius: 28px; object-fit: cover; display: flex; align-items: center; justify-content: center;
  background: var(--surface-sunk); color: var(--text); font-size: 40px; font-weight: 800; }
.st-key-fq-set-photo-btn { margin-left: -30px; align-self: flex-end; }
.st-key-fq-set-photo-btn button { width: 40px !important; min-width: 40px; height: 40px; min-height: 40px !important; padding: 0;
  border-radius: 50% !important; border: 3px solid var(--surface) !important; background: var(--btn-navy) !important; color: var(--fq-on-strong) !important; }
.st-key-fq-set-photo-btn button [data-testid="stIconMaterial"] { color: var(--fq-on-strong); font-size: 18px; margin: 0; }
.st-key-fq-set-photo-btn button [data-testid="stIconMaterial"] ~ *, .st-key-fq-set-photo-btn button > div > :not(:first-child) { display: none; }
.fq-set-email { display: flex; flex-direction: column; gap: 2px; font-size: 14px; color: var(--text-muted); }
.fq-set-email b { font-size: 15px; color: var(--text); font-weight: 600; }
.st-key-fq-set-links { border-radius: 20px; background: var(--surface); border: 1px solid var(--border); padding: 4px 8px !important; gap: 0 !important; }
.st-key-fq-set-links .stButton button, .st-key-fq-set-links [data-testid="stPageLink"] a { width: 100%; min-height: 52px; justify-content: space-between;
  border: 0 !important; border-bottom: 1px solid var(--border) !important; border-radius: 0; background: transparent !important; box-shadow: none !important; padding: 0 12px; }
.st-key-fq-set-links > [data-testid="stElementContainer"]:last-child .stButton button { border-bottom: 0 !important; }
.st-key-fq-set-links .stButton button::after, .st-key-fq-set-links [data-testid="stPageLink"] a::after { content: "›"; flex: 1; text-align: right; font-size: 20px; color: var(--text-muted); }
.st-key-fq-set-links [data-testid="stIconMaterial"] { display: none; }
.st-key-fq-set-links [data-testid="stElementContainer"], .st-key-fq-set-links .stButton, .st-key-fq-set-links [data-testid="stPageLink"],
.st-key-fq-set-links [data-testid="stPageLink"] > div { width: 100% !important; }
.st-key-fq-set-links .stButton button, .st-key-fq-set-links [data-testid="stPageLink"] a { display: flex; }
.st-key-fq-set-links .stButton button p, .st-key-fq-set-links [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; font-size: 15px; }
.st-key-fq-set-links [data-testid="stIconMaterial"] { color: var(--text-muted); }
.st-key-fq-set-biz-head { border-bottom: 1px solid var(--border); padding-bottom: 10px; }
.st-key-fq-set-join [data-testid="stPopover"] > div > button { min-height: 40px; border-radius: 999px; border: 1px solid var(--text) !important; background: transparent; }
[class*="st-key-fq-set-list-"] { gap: 0 !important; }
.fq-set-item { display: flex; align-items: center; gap: 14px; padding: 14px 0; border-bottom: 1px solid var(--border); }
.fq-set-item .tile { flex: none; width: 44px; height: 44px; border-radius: 12px; background: var(--surface-sunk); color: var(--text); display: flex;
  align-items: center; justify-content: center; font-weight: 800; font-size: 15px; }
.fq-set-item .tile.msr { font-size: 20px; font-weight: 400; font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; }
.fq-set-item .tile.g { background: var(--surface); border: 1px solid var(--border); }
.fq-set-item .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.fq-set-item .txt b { font-size: 16px; font-weight: 700; color: var(--text); }
.fq-set-item .txt small { font-size: 13px; color: var(--text-muted); }
.fq-set-item .role { font-size: 14px; color: var(--text-muted); }
[class*="st-key-fq-set-session-"], .st-key-fq-set-signin-password { border-bottom: 1px solid var(--border); }
[class*="st-key-fq-set-session-"] .fq-set-item, .st-key-fq-set-signin-password .fq-set-item { border-bottom: 0; }
.fq-pill.good { background: var(--fq-success-soft); color: var(--fq-success-soft-ink); }
.fq-set-event { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; border-top: 1px solid var(--border); font-size: 14px; color: var(--text); }
.fq-set-event small { color: var(--text-muted); font-variant-numeric: tabular-nums; }

/* ================= Phase 8.3: password pages (Password.dc.html) ================= */
.fq-pw-art { position: relative; overflow: hidden; min-height: 560px; border-radius: 24px; background: var(--fq-night-bg); color: var(--fq-night-ink);
  display: flex; align-items: flex-end; padding: 48px clamp(24px, 4vw, 56px); }
.fq-pw-art .sky { position: absolute; inset: 0; background: var(--fq-night-sky-login); }
.fq-pw-art .sky::after { content: ""; position: absolute; inset: 0; background: var(--fq-grain); }
.fq-pw-art-text { position: relative; }
.fq-pw-art .big { margin: 0; font-size: clamp(40px, 4.6vw, 64px); line-height: 1.02; font-weight: 800; letter-spacing: -0.035em; }
.fq-pw-art .big span { color: var(--fq-night-muted); }
.fq-pw-art .cursor { display: inline-block; width: .5em; height: .09em; margin-left: .06em; background: var(--fq-accent); box-shadow: var(--fq-night-pill-glow);
  animation: fq-blink 1.1s step-end infinite; }
@keyframes fq-blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
.fq-pw-art .small { margin: 20px 0 0; font-size: 17px; line-height: 1.5; color: var(--fq-night-body); max-width: 440px; }
[class*="st-key-fq-pw-card-"] { max-width: 440px; width: 100%; margin: 0 auto; gap: 16px !important; }
.fq-pw-title { margin: 0; font-size: 34px; font-weight: 800; letter-spacing: -0.03em; color: var(--text); }
.fq-pw-sub { margin: 8px 0 0; font-size: 16px; line-height: 1.5; color: var(--text-muted); }
.fq-pw-sub strong { color: var(--text); }
.fq-pw-icon { width: 56px; height: 56px; border-radius: 16px; display: flex; align-items: center; justify-content: center; margin-bottom: 14px;
  background: var(--surface); border: 1px solid var(--border); }
.fq-pw-icon .msr { font-size: 26px; color: var(--text); }
.fq-pw-icon.glow { box-shadow: var(--fq-glow-strong); }
.fq-pw-icon.good { background: var(--fq-success-soft); border: 0; } .fq-pw-icon.good .msr { color: var(--good); }
.fq-pw-icon.important { background: var(--fq-warning-soft); border: 0; } .fq-pw-icon.important .msr { color: var(--important); }
.fq-pw-note { display: flex; flex-direction: column; gap: 6px; padding: 16px 18px; border-radius: 16px; background: var(--surface); border: 1px solid var(--border);
  font-size: 15px; line-height: 1.5; color: var(--text-muted); }
.fq-pw-note b { color: var(--text); font-size: 16px; }
.fq-pw-checks { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 6px; }
.fq-pw-checks li { display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--text-muted); }
.fq-pw-checks li.ok { color: var(--good); }
.fq-pw-checks .dot { width: 18px; height: 18px; border-radius: 50%; background: var(--input-border); color: var(--bg); font-size: 11px; font-weight: 800;
  display: flex; align-items: center; justify-content: center; }
.fq-pw-checks li.ok .dot { background: var(--good); }
.fq-pw-checks .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.st-key-fq-pw-change { border-radius: 16px; background: var(--bg); border: 1px solid var(--border); padding: 18px !important; margin: 4px 0 14px; max-width: 560px; gap: 12px !important; }
.st-key-fq-pw-links { margin-top: 8px; }
.st-key-fq-pw-links [data-testid="stPageLink"] a p, [class*="st-key-fq-pw-go-"] [data-testid="stPageLink"] a p { color: var(--link); font-weight: 700; font-size: 15px; }
.fq-pw-bar { display: inline-block; width: 1px; height: 18px; background: var(--input-border); }
[class*="st-key-fq-pw-card-"] [class*="st-key-fq-pw-go-forgot"] [data-testid="stPageLink"] a,
[class*="st-key-fq-pw-card-done"] [class*="st-key-fq-pw-go-login"] [data-testid="stPageLink"] a { min-height: 52px; justify-content: center; border-radius: 14px;
  background: var(--btn-navy); }
[class*="st-key-fq-pw-card-"] [class*="st-key-fq-pw-go-forgot"] [data-testid="stPageLink"] a p,
[class*="st-key-fq-pw-card-done"] [class*="st-key-fq-pw-go-login"] [data-testid="stPageLink"] a p { color: var(--fq-on-strong); font-weight: 800; }
.st-key-fq-login-forgot [data-testid="stPageLink"] a p { color: var(--fq-card-ink); font-weight: 700; text-decoration: underline; text-underline-offset: 3px; font-size: 14px; }
@media (prefers-reduced-motion: reduce) { .fq-pw-art .cursor { animation: none; } }
@media (max-width: 640px) { .fq-pw-art { min-height: 240px; padding: 28px 22px; } .fq-pw-art .small { display: none; } }

/* ================= Phase 8.3: public pages (About, Legal, Contact, Help) ================= */
[class*="st-key-fq-public-"] { max-width: 1200px; margin: 0 auto; gap: 28px !important; }
/* Text links have no page icon (the mockups); Streamlit's own small header logo is not shown on these pages. */
[class*="st-key-fq-pub-nav-"] [data-testid="stIconMaterial"], .st-key-fq-pub-login [data-testid="stIconMaterial"], [class*="st-key-fq-pub-f-"] [data-testid="stIconMaterial"],
[class*="st-key-fq-accent-btn-pub"] [data-testid="stIconMaterial"], [class*="st-key-fq-pub-ghost-"] [data-testid="stIconMaterial"],
[class*="st-key-fq-pub-plain-"] [data-testid="stIconMaterial"], [class*="st-key-fq-pub-lk-"]:not(.st-key-fq-pub-lk-back) [data-testid="stIconMaterial"],
.st-key-fq-pw-links [data-testid="stIconMaterial"], [class*="st-key-fq-pw-go-"] [data-testid="stIconMaterial"] { display: none; }
.stApp:has([class*="st-key-fq-public-"]) [data-testid="stHeaderLogo"], .stApp:has([class*="st-key-fq-pw-card-"]) [data-testid="stHeaderLogo"] { display: none; }
.st-key-fq-pub-top { padding: 8px 0; flex-wrap: wrap; row-gap: 10px !important; }
[class*="st-key-fq-pub-nav-"] [data-testid="stPageLink"] a { min-height: 44px; padding: 0 4px; border-radius: 0; background: transparent; }
[class*="st-key-fq-pub-nav-"] [data-testid="stPageLink"] a p { color: var(--text); font-size: 16px; font-weight: 500; }
[class*="st-key-fq-pub-nav-on-"] [data-testid="stPageLink"] a { box-shadow: inset 0 -2px 0 var(--fq-accent); }
[class*="st-key-fq-pub-nav-on-"] [data-testid="stPageLink"] a p { font-weight: 700; }
.st-key-fq-pub-login [data-testid="stPageLink"] a { min-height: 44px; padding: 0 18px; border-radius: 999px; border: 1px solid var(--text) !important; background: transparent; }
.st-key-fq-pub-login [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; }
.fq-pub-logo .fq-logo-word { font-size: 22px; }
[class*="st-key-fq-pub-foot"] { border-top: 1px solid var(--border); padding: 20px 0 28px; margin-top: 24px; }
.st-key-fq-pub-foot-dark { border-top: 0; border-radius: 24px; background: var(--fq-night-bg); padding: 24px 28px !important; }
.st-key-fq-pub-foot-links { gap: 6px 22px !important; }
[class*="st-key-fq-pub-f-"] [data-testid="stPageLink"] a { min-height: 44px; padding: 0; background: transparent; }
[class*="st-key-fq-pub-f-"] [data-testid="stPageLink"] a p { color: var(--text); font-weight: 500; font-size: 15px; }
[class*="st-key-fq-pub-f-on-"] [data-testid="stPageLink"] a p { font-weight: 700; text-decoration: underline; text-underline-offset: 4px; text-decoration-color: var(--fq-accent); }
.st-key-fq-pub-foot-dark [class*="st-key-fq-pub-f-"] [data-testid="stPageLink"] a p, .st-key-fq-pub-foot-dark .fq-pub-copy { color: var(--fq-night-muted); }
.fq-pub-copy { font-size: 14px; color: var(--text-muted); }
[class*="st-key-fq-accent-btn-pub"] [data-testid="stPageLink"] a { min-height: 52px; padding: 0 26px; border-radius: 999px; background: var(--fq-accent);
  box-shadow: var(--fq-glow-accent); }
[class*="st-key-fq-accent-btn-pub"] [data-testid="stPageLink"] a p { color: var(--fq-on-accent); font-weight: 800; font-size: 16px; }
[class*="st-key-fq-pub-ghost-"] [data-testid="stPageLink"] a { min-height: 52px; padding: 0 24px; border-radius: 999px; border: 1px solid var(--text) !important; background: transparent; }
[class*="st-key-fq-pub-ghost-"] [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; font-size: 16px; }
[class*="st-key-fq-pub-plain-"] [data-testid="stPageLink"] a { min-height: 52px; background: transparent; }
[class*="st-key-fq-pub-plain-"] [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; font-size: 16px; }
.fq-pub-hero { position: relative; padding: 32px 0 0; }
.fq-pub-hero .fq-headline { font-size: clamp(40px, 5.6vw, 76px); max-width: 860px; }
.fq-pub-lines { position: absolute; right: 0; top: 10px; width: 38%; height: 260px; pointer-events: none; }
.fq-pub-lines i { position: absolute; left: 0; right: 0; height: 2px; border-radius: 2px; transform-origin: left; }
.fq-pub-lines i:nth-child(1) { top: 70%; background: var(--fq-chart-2); transform: rotate(-24deg); }
.fq-pub-lines i:nth-child(2) { top: 85%; background: linear-gradient(90deg, transparent, var(--fq-accent)); transform: rotate(-30deg); }
.fq-pub-lines i:nth-child(3) { top: 95%; background: var(--fq-accent); opacity: .7; transform: rotate(-18deg); }
.fq-pub-lines b { position: absolute; right: 18%; top: 4%; width: 12px; height: 12px; border-radius: 50%; background: var(--fq-accent); box-shadow: var(--fq-glow-accent); }
@media (max-width: 900px) { .fq-pub-lines { display: none; } }
.fq-pub-band { border-radius: 24px; background: var(--surface-sunk); padding: clamp(40px, 6vw, 80px) clamp(20px, 5vw, 48px); text-align: center; }
.fq-pub-band .eyebrow { margin: 0 0 18px; font-size: 13px; font-weight: 800; letter-spacing: .32em; color: var(--link); }
.fq-pub-band .mission { margin: 0 auto; max-width: 900px; font-size: clamp(24px, 3vw, 40px); line-height: 1.2; font-weight: 800; letter-spacing: -0.03em; color: var(--text); }
.fq-pub-story { display: flex; flex-wrap: wrap; gap: 48px; align-items: center; padding: 24px 0; }
.fq-pub-story .txt { flex: 1 1 420px; max-width: 540px; }
.fq-pub-story h2, .fq-pub-band h2, .fq-pub-cta h2 { margin: 0 0 20px; font-size: clamp(32px, 3.4vw, 44px); font-weight: 800; letter-spacing: -0.03em; color: var(--text); }
.fq-pub-story p { margin: 0 0 16px; font-size: 18px; line-height: 1.65; color: var(--text-muted); }
.fq-pub-story .mock { flex: 1 1 380px; display: flex; justify-content: center; perspective: 1400px; }
.fq-pub-story .tilt { width: 100%; max-width: 440px; transform: rotateX(18deg) rotateZ(-10deg); border-radius: 26px; background: var(--bg); border: 1px solid var(--border);
  padding: 20px; box-shadow: 0 0 60px var(--glow); display: flex; flex-direction: column; gap: 10px; }
.fq-pub-story .mh { display: flex; align-items: center; gap: 8px; color: var(--text); }
.fq-pub-story .mh .dot { width: 18px; height: 18px; border-radius: 50%; background: var(--text); }
.fq-pub-story .mh small { margin-left: auto; color: var(--text-muted); font-size: 12px; }
.fq-pub-story .mg { font-size: 20px; font-weight: 800; letter-spacing: -0.03em; color: var(--text); }
.fq-pub-story .mg span { color: var(--text-muted); }
.fq-pub-story .mrow { display: flex; justify-content: space-between; gap: 10px; padding: 11px 14px; border-radius: 14px; background: var(--surface); border: 1px solid var(--border);
  font-size: 13px; color: var(--text); }
.fq-pub-story .mrow.two { display: grid; grid-template-columns: 1fr 1fr; padding: 0; background: transparent; border: 0; }
.fq-pub-story .mrow.two > div { padding: 12px; border-radius: 14px; background: var(--surface); border: 1px solid var(--border); display: flex; flex-direction: column; }
.fq-pub-story .mrow small { color: var(--text-muted); font-size: 12px; } .fq-pub-story .mrow b { font-weight: 800; }
.fq-pub-story .mrow b.urgent { color: var(--urgent); } .fq-pub-story .mrow b.important { color: var(--important); }
.fq-pub-story .mask { padding: 11px 14px; border-radius: 999px; background: var(--input); border: 1px solid var(--input-border); color: var(--text-muted); font-size: 13px; }
.fq-pub-band.beliefs { text-align: left; }
.fq-pub-band.beliefs h2 { text-align: center; }
.fq-pub-band .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 18px; }
.fq-pub-band .belief { padding: 24px; border-radius: 22px; background: var(--surface); border: 1px solid var(--border); }
.fq-pub-band .belief .tile { width: 44px; height: 44px; border-radius: 14px; background: var(--surface-sunk); display: flex; align-items: center; justify-content: center; margin-bottom: 16px; }
.fq-pub-band .belief .msr { font-size: 22px; color: var(--text); }
.fq-pub-band .belief h3 { margin: 0 0 8px; font-size: 19px; font-weight: 800; color: var(--text); }
.fq-pub-band .belief p { margin: 0; font-size: 15px; line-height: 1.55; color: var(--text-muted); }
.fq-pub-cta { text-align: center; padding: 24px 0 0; }
.fq-pub-cta p { margin: 0 auto; max-width: 620px; font-size: 19px; line-height: 1.6; color: var(--text-muted); }
.st-key-fq-pub-question { border-radius: 24px; background: var(--fq-night-bg); background-image: var(--fq-night-sky-login); padding: 48px clamp(20px, 5vw, 48px) !important; }
.fq-pub-q { margin: 0; font-size: clamp(24px, 3vw, 36px); letter-spacing: -0.03em; color: var(--fq-night-ink); }
.fq-pub-q strong { font-weight: 800; } .fq-pub-q span { color: var(--fq-night-muted); }
.st-key-fq-pub-question [class*="st-key-fq-pub-ghost-"] [data-testid="stPageLink"] a { border-color: var(--fq-night-ink) !important; }
.st-key-fq-pub-question [class*="st-key-fq-pub-ghost-"] [data-testid="stPageLink"] a p { color: var(--fq-night-ink); }
.st-key-fq-pub-help-more .fq-pub-q { color: var(--text); font-size: 22px; }
/* Legal */
.fq-pub-legal-hero { border-radius: 24px; background: var(--fq-night-bg); background-image: var(--fq-night-sky-login); padding: 64px 20px 80px; text-align: center; color: var(--fq-night-ink); }
.fq-pub-legal-hero h1 { margin: 0; font-size: clamp(44px, 6vw, 80px); font-weight: 800; letter-spacing: -0.035em; color: var(--fq-night-ink) !important; }
.fq-pub-legal-hero p { margin: 14px auto 0; max-width: 620px; font-size: 18px; line-height: 1.5; color: var(--fq-night-muted); }
.st-key-fq-pub-legal-index { gap: 48px 40px !important; padding: 24px 0; }
[class*="st-key-fq-pub-legal-card-"], .st-key-fq-pub-legal-index > [data-testid="stLayoutWrapper"] { flex: 1 1 300px !important; min-width: 260px; gap: 8px !important; }
[class*="st-key-fq-pub-legal-card-"] h2 { margin: 0; font-size: 24px; line-height: 1.2; font-weight: 700; letter-spacing: -0.02em; color: var(--text); }
[class*="st-key-fq-pub-legal-card-"] p { margin: 6px 0 4px; font-size: 16px; line-height: 1.5; color: var(--text-muted); }
[class*="st-key-fq-pub-lk-"] [data-testid="stPageLink"] a { min-height: 44px; padding: 0; background: transparent; }
[class*="st-key-fq-pub-lk-"] [data-testid="stPageLink"] a p { color: var(--link); font-weight: 700; font-size: 15px; text-decoration: underline; text-underline-offset: 3px; }
.fq-pub-toc { display: flex; flex-direction: column; gap: 4px; margin-top: 12px; }
.fq-pub-toc b { font-size: 13px; color: var(--text-muted); padding-bottom: 6px; }
.fq-pub-toc a { padding: 6px 0; font-size: 15px; color: var(--text-muted); text-decoration: none; }
.fq-pub-toc a:hover { color: var(--text); }
.fq-pub-doc { max-width: 720px; }
.fq-pub-doc .updated { margin: 0 0 24px; font-size: 14px; color: var(--text-muted); }
.fq-pub-doc .short { padding: 18px 20px; border-radius: 18px; background: var(--surface-sunk); border: 1px solid var(--border); margin-bottom: 28px; }
.fq-pub-doc .short b { display: block; font-size: 15px; font-weight: 800; margin-bottom: 6px; color: var(--text); }
.fq-pub-doc .short p { margin: 0; font-size: 16px; line-height: 1.6; color: var(--text); }
.fq-pub-doc h2 { margin: 28px 0 8px; font-size: 22px; font-weight: 800; letter-spacing: -0.02em; color: var(--text); scroll-margin-top: 80px; }
.fq-pub-doc p { margin: 0; font-size: 17px; line-height: 1.7; color: var(--text-muted); }
.fq-pub-doc .ask { margin-top: 36px; font-size: 15px; }
/* Contact */
.fq-pub-h1 { font-size: clamp(40px, 5.4vw, 72px) !important; margin: 24px 0 0; }
.fq-pub-lead { margin: 20px 0 0; max-width: 520px; font-size: 18px; line-height: 1.6; color: var(--text-muted); }
.st-key-fq-pub-mail { margin-top: 20px; border-radius: 22px; background: var(--fq-night-bg); background-image: var(--fq-night-sky-login); padding: 28px !important;
  box-shadow: 0 0 48px var(--glow); gap: 16px !important; }
.st-key-fq-pub-mail .lbl { font-size: 14px; font-weight: 600; color: var(--fq-night-muted); }
.st-key-fq-pub-mail .addr { display: block; margin-top: 6px; font-size: clamp(20px, 2.6vw, 30px); font-weight: 800; letter-spacing: -0.02em; color: var(--fq-night-ink);
  word-break: break-all; text-decoration: none; }
.fq-copy.with-label { min-height: 46px; padding: 0 20px; border-radius: 999px; background: var(--fq-accent); color: var(--fq-on-accent); font-weight: 800; font-size: 15px;
  box-shadow: var(--fq-glow-accent); }
.fq-copy.with-label:hover { background: var(--fq-accent-hover); color: var(--fq-on-accent); }
.fq-copy.with-label .i { display: none !important; }
.fq-pub-mailto { min-height: 46px; display: inline-flex; align-items: center; padding: 0 20px; border-radius: 999px; border: 1.5px solid var(--fq-night-ink);
  color: var(--fq-night-ink); font-size: 15px; font-weight: 700; text-decoration: none; }
.fq-pub-linkedin { margin-top: 16px; display: flex; align-items: center; gap: 16px; padding: 20px 22px; border-radius: 22px; background: var(--surface-sunk); border: 1px solid var(--border); flex-wrap: wrap; }
.fq-pub-linkedin .tile { flex: none; width: 48px; height: 48px; border-radius: 14px; background: var(--btn-navy); color: var(--fq-on-strong); display: flex; align-items: center;
  justify-content: center; font-weight: 800; font-size: 18px; }
.fq-pub-linkedin .txt { flex: 1; min-width: 160px; display: flex; flex-direction: column; }
.fq-pub-linkedin .txt b { font-size: 17px; font-weight: 800; color: var(--text); } .fq-pub-linkedin .txt small { font-size: 15px; color: var(--text-muted); }
.fq-pub-linkedin a { font-size: 15px; font-weight: 800; color: var(--link); text-decoration: underline; text-underline-offset: 3px; min-height: 44px; display: inline-flex; align-items: center; }
.fq-pub-h2 { margin: 32px 0 4px; font-size: 22px; font-weight: 800; color: var(--text); }
.st-key-fq-pub-quick { gap: 12px !important; }
[class*="st-key-fq-pub-quick-"] { width: 100% !important; }
[class*="st-key-fq-pub-quick-"] [data-testid="stPageLink"] a { width: 100%; min-height: 64px; padding: 0 20px; border-radius: 18px; background: var(--surface);
  border: 1px solid var(--border) !important; justify-content: flex-start; }
[class*="st-key-fq-pub-quick-"] [data-testid="stPageLink"] a p { color: var(--text); font-weight: 700; font-size: 16px; }
.fq-pub-tips { margin-top: 8px; padding: 18px 20px; border-radius: 18px; background: var(--surface-sunk); border: 1px solid var(--border); }
.fq-pub-tips b { font-size: 16px; color: var(--text); }
.fq-pub-tips ul { margin: 8px 0 0; padding-left: 20px; font-size: 15px; line-height: 1.7; color: var(--text); }
.fq-pub-tips p { margin: 10px 0 0; font-size: 14px; font-weight: 700; color: var(--important); }
/* Help */
.fq-pub-guides { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; }
.fq-pub-guides .guide { padding: 22px; border-radius: 20px; background: var(--surface); border: 1px solid var(--border); }
.fq-pub-guides .msr { font-size: 22px; color: var(--text); }
.fq-pub-guides h3 { margin: 10px 0 6px; font-size: 18px; font-weight: 700; color: var(--text); }
.fq-pub-guides p { margin: 0; font-size: 15px; line-height: 1.55; color: var(--text-muted); }
@media (max-width: 640px) {
  [class*="st-key-fq-set-row-"] > [data-testid="stElementContainer"]:first-child { flex: 1 1 100% !important; }
  .fq-set-head h1 { font-size: 28px; }
  .fq-pub-story .tilt { transform: none; }
  .st-key-fq-pub-top { gap: 8px 14px !important; }
}

/* ================= Phase 8.4: the Assistant like Claude (Shell.dc.html) ================= */
.st-key-fq-newchat { max-width: 720px; margin: 12vh auto 0; align-items: center; gap: 28px !important; }
.fq-newchat-title { margin: 0; display: flex; align-items: center; justify-content: center; gap: 14px; font-size: 38px; font-weight: 700;
  letter-spacing: -0.03em; color: var(--text); text-align: center; }
.st-key-fq-composer-first { width: 100%; }
.st-key-fq-composer-first [data-testid="stChatInput"] textarea { min-height: 56px; }
.fq-newchat-note { margin: 0; font-size: 13px; color: var(--text-muted); text-align: center; }
.st-key-fq-assistant-chips { gap: 8px !important; justify-content: center; }
.st-key-fq-assistant-chips .stButton button { min-height: 38px; padding: 0 14px; border-radius: 10px; border: 1px solid var(--border) !important; background: var(--surface);
  color: var(--text); font-size: 14px; font-weight: 500; box-shadow: none; }
.st-key-fq-assistant-chips .stButton button:hover { border-color: var(--input-border) !important; background: var(--input); }
.st-key-fq-assistant-chips .stButton button [data-testid="stIconMaterial"] { font-size: 16px; color: var(--text-muted); font-variation-settings: "FILL" 0, "wght" 300, "GRAD" 0, "opsz" 20; }
/* The composer: radius 22px, ONE 1px border, a soft shadow; on focus the border darkens and a soft ring shows. */
[data-testid="stChatInput"] { border-radius: 22px !important; border: 1px solid var(--input-border) !important; background: var(--surface) !important;
  box-shadow: var(--fq-glow-subtle) !important; }
[data-testid="stChatInput"]:focus-within { border-color: var(--text-muted) !important; box-shadow: 0 0 0 3px var(--focus), var(--fq-glow-subtle) !important; }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottom"] [data-testid="stChatInput"] { box-shadow: var(--fq-glow-subtle) !important; border-radius: 22px !important; }
.stApp:has(.st-key-fq-assistant) [data-testid="stBottom"] [data-testid="stChatInput"]:focus-within { box-shadow: 0 0 0 3px var(--focus), var(--fq-glow-subtle) !important; }
[data-testid="stChatInputSubmitButton"] { width: 34px; height: 34px; border-radius: 10px !important; background: var(--fq-accent) !important; color: var(--fq-on-accent) !important;
  box-shadow: none !important; }
[data-testid="stChatInputSubmitButton"]:disabled { background: var(--border) !important; color: var(--text-muted) !important; }
[data-testid="stChatInputSubmitButton"]:disabled svg { color: var(--text-muted) !important; fill: var(--text-muted) !important; }
[data-testid="stChatInputFileUploadButton"] button, [data-testid="stChatInput"] [data-testid="stChatInputFileUploadButton"] { border-radius: 10px; color: var(--text-muted); }
/* The conversation: a bar with the first question and New chat; the answer beside the small mark. */
.st-key-fq-chat-top { position: sticky; top: 0; z-index: 5; padding: 12px 0; margin-bottom: 8px; background: var(--bg); border-bottom: 1px solid var(--border); }
.fq-chat-title { font-size: 15px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: block; }
.st-key-fq-chat-top .stButton button { min-height: 36px; padding: 0 14px; border-radius: 10px; border: 1px solid var(--input-border) !important; background: transparent; font-weight: 600; }
[class*="st-key-fq-answer-line-"] { gap: 14px !important; flex-wrap: nowrap !important; align-items: flex-start; }
.fq-answer-mark { display: inline-flex; margin-top: 2px; }
[class*="st-key-fq-answer-line-"] > [data-testid="stLayoutWrapper"], [class*="st-key-fq-answer-line-"] > [class*="st-key-fq-answer-"] { flex: 1 1 auto; min-width: 0; }
.fq-user-bubble { max-width: 75%; border-radius: 18px; font-size: 16px; font-weight: 400; }
.st-key-fq-scroll-newest { position: absolute; width: 0; height: 0; overflow: hidden; }
/* The note under the pinned composer (its words come from the page, see .fq-composer-note). */
.st-key-fq-chat-thread { max-width: 760px; width: 100%; margin: 0 auto; gap: 28px !important; padding-top: 16px; }
@media (min-width: 768px) {
  .stApp:has(.st-key-fq-assistant) [data-testid="stBottomBlockContainer"] { max-width: 824px; padding-left: 32px !important; padding-right: 32px !important; }
}
@media (max-width: 767px) {
  .st-key-fq-newchat { margin-top: 4vh; gap: 20px !important; }
  .fq-newchat-title { font-size: 28px; gap: 10px; flex-wrap: wrap; }
  .fq-newchat-title .fq-logo-mark { width: 28px !important; height: 28px !important; }
  .st-key-fq-chat-thread { gap: 20px !important; }
}
[data-testid="stChatInput"] > div { background: transparent !important; border-radius: 21px !important; }
.fq-composer-note { display: none; }
.stApp:has(.fq-composer-note) [data-testid="stBottomBlockContainer"]::after { content: var(--fq-composer-note-text, ""); display: block; margin-top: 8px;
  text-align: center; font-size: 12px; color: var(--text-muted); }

/* ================= Phase 8.4: Home (Shell.dc.html), one layout for every business ================= */
.st-key-fq-home { max-width: 1120px; width: 100%; margin: 0 auto; gap: 24px !important; }
.st-key-fq-home-head { flex-wrap: wrap !important; row-gap: 8px !important; justify-content: space-between; }
h1.fq-home-title { margin: 0; padding: 0; font-size: 36px; line-height: 1.1; font-weight: 800; letter-spacing: -0.035em; color: var(--text); }
h1.fq-home-title .two { color: var(--text-muted); }
.st-key-fq-home-tools { flex-wrap: nowrap !important; width: auto !important; }
.st-key-fq-home .fq-home-date { font-size: 14px; font-weight: 500; color: var(--text-muted); margin: 0; white-space: nowrap; }
/* The ask bar: it opens the Assistant. */
.st-key-fq-home-ask .stButton button { min-height: 56px; padding: 0 10px 0 20px; border-radius: 18px; border: 1px solid var(--input-border) !important;
  background: var(--surface) !important; box-shadow: var(--fq-glow-subtle); justify-content: flex-start; gap: 12px; }
.st-key-fq-home-ask .stButton button p { flex: 1; text-align: left; font-size: 16px; font-weight: 400; color: var(--text-muted) !important; }
.st-key-fq-home-ask .stButton button::after { content: "arrow_upward"; font-family: 'Material Symbols Rounded'; font-size: 20px; line-height: 1;
  flex: none; width: 36px; height: 36px; border-radius: 50%; background: var(--accent); color: var(--fq-on-accent);
  display: flex; align-items: center; justify-content: center; }
.st-key-fq-home-ask .stButton button > div { flex: 1; justify-content: flex-start; }
.st-key-fq-home-ask .stButton button [data-testid="stMarkdownContainer"] { width: 100%; }
.st-key-fq-home-ask .stButton button:hover { border-color: var(--text-muted) !important; }
.st-key-fq-home-ask .stButton button:focus-visible { box-shadow: 0 0 0 3px var(--focus) !important; }
/* The four number cards. */
.st-key-fq-home .st-key-fq-figures { gap: 14px !important; }
.st-key-fq-home .st-key-fq-figures > [data-testid="stElementContainer"] { flex: 1 1 200px; min-width: 180px; }
.st-key-fq-home .fq-kpi { padding: 18px 20px !important; border-radius: 20px; background: var(--surface); border: 1px solid var(--border); box-shadow: none; height: 100%; }
.st-key-fq-home .fq-kpi .label { font-size: 13px; font-weight: 500; }
.st-key-fq-home .fq-kpi .v { margin-top: 6px; font-size: 26px; }
.st-key-fq-home .fq-kpi .v.none { font-size: 20px; font-weight: 700; color: var(--text-muted); }
.st-key-fq-home .fq-kpi .note { font-weight: 500; }
/* The cards under the figures: radius 22. */
.st-key-fq-home .st-key-fq-needs-attention { padding: 0 !important; gap: 0 !important; border-radius: 22px; background: var(--surface); border: 1px solid var(--border);
  box-shadow: 0 0 40px var(--glow); }
.st-key-fq-home .st-key-fq-attention-head { padding: 18px 22px 8px; }
.st-key-fq-home .st-key-fq-needs-attention > [data-testid="stElementContainer"]:has(.fq-panel-empty) { padding: 6px 22px 20px; }
.st-key-fq-attention-all .stButton button { white-space: nowrap; min-height: 32px; padding: 0 4px; border: 0 !important; background: transparent !important; box-shadow: none !important; }
.st-key-fq-attention-all .stButton button:hover p { text-decoration: underline; }
.st-key-fq-home [class*="st-key-fq-attention-go-"] [data-testid="stPageLink"] a [data-testid="stIconMaterial"], .st-key-fq-home [class*="st-key-fq-attention-go-"] [data-testid="stPageLink"] a img { display: none; }
.st-key-fq-attention-all .stButton button p { font-size: 14px; font-weight: 700; color: var(--link) !important; white-space: nowrap; }
.st-key-fq-home [class*="st-key-fq-attention-row-"] { padding: 14px 22px; gap: 14px !important; border-top: 1px solid var(--border); flex-wrap: nowrap !important; }
.st-key-fq-home .fq-attn { padding: 0; background: transparent; border-radius: 0; gap: 14px; }
.st-key-fq-home .fq-attn .fq-dot { width: 8px; height: 8px; margin-top: 7px; }
.st-key-fq-home .fq-attn .t b { font-size: 15px; font-weight: 600; }
.st-key-fq-home .fq-attn .t small { font-size: 13.5px; }
.st-key-fq-home [class*="st-key-fq-attention-go-"] [data-testid="stPageLink"] a { padding: 0 !important; min-height: 24px; }
.st-key-fq-home [class*="st-key-fq-attention-go-"] [data-testid="stPageLink"] a p { font-size: 14px; font-weight: 700; color: var(--text) !important; white-space: nowrap; }
.st-key-fq-home [class*="st-key-fq-attention-go-"] [data-testid="stPageLink"] a p::after { content: " ›"; }
.st-key-fq-home .st-key-fq-card-money, .st-key-fq-home .st-key-fq-card-due, .st-key-fq-home .st-key-fq-card-start { padding: 18px 22px !important;
  border-radius: 22px; background: var(--surface); border: 1px solid var(--border); box-shadow: none; }
.st-key-fq-home .st-key-fq-card-start { margin-top: 0; }
.st-key-fq-home .st-key-fq-start-foot { padding-top: 12px; flex-wrap: nowrap !important; }
p.fq-panel-sub { margin: 2px 0 0; font-size: 13px; color: var(--text-muted); }
p.fq-panel-more { margin: 0; font-size: 13px; color: var(--text-muted); }
.fq-bars { margin-top: 12px; height: 120px; display: flex; align-items: flex-end; gap: 10px; }
.fq-bars .wk { flex: 1; display: flex; gap: 3px; align-items: flex-end; height: 100%; }
.fq-bars .wk span { flex: 1; border-radius: 4px 4px 0 0; }
.fq-bars .in, .fq-bars-key i.in { background: var(--link); }
.fq-bars .out, .fq-bars-key i.out { background: var(--accent); }
.fq-bars-key { display: flex; gap: 16px; margin-top: 10px; font-size: 13px; color: var(--text-muted); }
.fq-bars-key i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }
.st-key-fq-home [data-testid="stColumn"] > [data-testid="stVerticalBlock"] { gap: 18px !important; }
.st-key-fq-home .st-key-fq-due-all [data-testid="stPageLink"] a p { font-size: 14px; font-weight: 700; color: var(--link) !important; }
@media (max-width: 767px) {
  .st-key-fq-home { gap: 18px !important; }
  h1.fq-home-title { font-size: 28px; }
  .st-key-fq-home .st-key-fq-figures { gap: 12px !important; }
  .st-key-fq-home .st-key-fq-figures > [data-testid="stElementContainer"] { flex: 1 1 calc(50% - 6px) !important; min-width: 0 !important; }
  .st-key-fq-home .fq-kpi { padding: 14px 16px !important; }
  .st-key-fq-home .fq-kpi .v { font-size: 22px; }
  .st-key-fq-home [class*="st-key-fq-attention-row-"] { flex-wrap: wrap !important; padding: 12px 18px; }
  .st-key-fq-home [class*="st-key-fq-attention-go-"] { padding-left: 22px; }
  .st-key-fq-home .st-key-fq-card-start, .st-key-fq-home .st-key-fq-card-money, .st-key-fq-home .st-key-fq-card-due { padding: 16px !important; }
  .st-key-fq-home .st-key-fq-start-foot { flex-wrap: wrap !important; }
  .st-key-fq-home .st-key-fq-start-foot > * { flex: 1 1 100% !important; width: 100% !important; min-width: 0; }
  .st-key-fq-home .st-key-fq-start-foot .stButton button { padding: 0 12px; font-size: 14px; }
}

/* ================= Phase 8.4: clean pages ================= */
/* A settings summary card (e.g. Payroll settings): label and value pairs, with Edit on the right of the title. */
.st-key-fq-pay-settings { padding: 18px 22px; border-radius: 22px; background: var(--surface); border: 1px solid var(--border); gap: 10px !important; margin-top: 8px; }
.st-key-fq-pay-settings-head .stButton button { min-height: 34px; padding: 0 12px; border-radius: 10px; }
dl.fq-summary { display: grid; grid-template-columns: max-content 1fr; gap: 8px 24px; margin: 0 !important; padding: 0 !important; font-size: 14px; }
dl.fq-summary dt { color: var(--text-muted); margin: 0; }
dl.fq-summary dd { color: var(--text); font-weight: 600; margin: 0; }
@media (max-width: 640px) { dl.fq-summary { grid-template-columns: 1fr; gap: 2px; } dl.fq-summary dd { margin-bottom: 8px; } }
.fq-section .fq-info { width: 28px; height: 28px; margin-left: 4px; vertical-align: middle; }
/* A page's explanation: the (i) beside the title, or at the right of a tab's first line inside a section. */
.fq-title-row .fq-info { width: 32px; height: 32px; margin-left: 6px; align-self: center; }
.fq-page-info { display: flex; justify-content: flex-end; margin: -8px 0 -28px; position: relative; z-index: 1; pointer-events: none; }
.fq-page-info .fq-info { pointer-events: auto; }
/* Account: "Join with a code" without a dropdown arrow; "Change" as plain text without the page's icon. */
.st-key-fq-set-join [data-testid="stPopover"] button [data-testid="stIconMaterial"], .st-key-fq-set-join [data-testid="stPopover"] button svg { display: none; }
.st-key-fq-set-change-link [data-testid="stPageLink"] a [data-testid="stIconMaterial"], .st-key-fq-set-change-link [data-testid="stPageLink"] a img { display: none; }
/* Account: the links in the profile card start at the left, with the arrow at the right. */
.st-key-fq-set-links .stButton button > div, .st-key-fq-set-links [data-testid="stPageLink"] a > div { flex: 1 1 auto; justify-content: flex-start; text-align: left; }
.st-key-fq-set-links .stButton button p, .st-key-fq-set-links [data-testid="stPageLink"] a p { text-align: left; }
.st-key-fq-set-links .stButton button::after, .st-key-fq-set-links [data-testid="stPageLink"] a::after { flex: none !important; }
.st-key-fq-set-links [data-testid="stPageLink"] a > span:first-child:has(+ span) { display: none; }  /* the page icon's slot */
.st-key-fq-set-links [data-testid="stPageLink"] a > span:last-child { flex: 1 1 auto; text-align: left; }
/* Account below 1180px: the profile card above the lists, so nothing in it is squeezed or cut off. */
@media (max-width: 1180px) {
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-fq-set-profile) { flex-wrap: wrap !important; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-fq-set-profile) > [data-testid="stColumn"] { flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
  .st-key-fq-set-profile { max-width: 520px; }
  .st-key-fq-set-links { max-width: 520px; }
}

/* ================= Phase 8.4: 1024px (a laptop or tablet with the sidebar open) ================= */
@media (max-width: 1180px) {
  /* Team: the today and salary cards go under the people instead of squeezing beside them. */
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-fq-team-cards) { flex-wrap: wrap !important; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-fq-team-cards) > [data-testid="stColumn"] { flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
  /* To do: the filter and "Assigned to" on their own lines; each row's buttons only as wide as they need. */
  [data-testid="stHorizontalBlock"]:has(.st-key-adm_task_filter), [data-testid="stHorizontalBlock"]:has(.st-key-adm_rem_filter) { flex-wrap: wrap !important; }
  [data-testid="stHorizontalBlock"]:has(.st-key-adm_task_filter) > [data-testid="stColumn"],
  [data-testid="stHorizontalBlock"]:has(.st-key-adm_rem_filter) > [data-testid="stColumn"] { flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
  [data-testid="stHorizontalBlock"]:has([class*="st-key-adm_done_"]), [data-testid="stHorizontalBlock"]:has([class*="st-key-adm_rdone_"]) { flex-wrap: wrap !important; gap: 8px !important; }
  [data-testid="stHorizontalBlock"]:has([class*="st-key-adm_done_"]) > [data-testid="stColumn"],
  [data-testid="stHorizontalBlock"]:has([class*="st-key-adm_rdone_"]) > [data-testid="stColumn"] { flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; }
}
"""

# Streamlit's own widgets (tables, menus, date pickers) take their colours from the theme Streamlit sends to the browser
# at the start of every page run. NATIVE_MODE holds the mode this session chose; `native_theme` puts that mode's token
# values in the message (see _session_theme below), so tables match the page in either mode and meaning colours keep
# their hue. "Follow my device" leaves Streamlit's own light and dark themes, which follow the device, in place.
NATIVE_MODE = "fq_native_mode"


def resolve(appearance: str | None) -> str:
    return appearance if appearance in APPEARANCES else DEFAULT_APPEARANCE


def _variables(appearance: str) -> str:
    """CSS variables for the appearance; "system" picks light or dark from the browser's preference."""
    from .brand import logo_variables

    if appearance == "system":
        return (f":root {{ {css_variables('light')} {logo_variables('light')} }}\n"
                f"@media (prefers-color-scheme: dark) {{ :root {{ {css_variables('dark')} {logo_variables('dark')} }} }}")  # fmt: skip
    mode = "dark" if appearance == "dark" else "light"
    return f":root {{ {css_variables(mode)} {logo_variables(mode)} }}"


def _language_rules(language: str) -> str:
    """Hindi and Gujarati keep the large headline size with normal letter spacing, in their own fonts."""
    if language not in ("hi", "gu"):
        return ""
    tracking = HEADLINE["tracking-indic"]
    return f":root {{ --fq-headline-tracking: {tracking}; --fq-headline-tracking-small: {tracking}; --fq-font: {FONTS[language]}; }}"


def stylesheet(appearance: str = DEFAULT_APPEARANCE, *, language: str = "en") -> str:
    """The whole stylesheet for an appearance ("light", "dark" or "system") and a language."""
    return "\n".join((_variables(resolve(appearance)), _language_rules(language), _CSS, _PAGES_CSS, _SECTIONS_CSS))


def native_mode() -> str | None:
    """The mode Streamlit's own widgets loaded in (it follows the device, or what the browser remembered)."""
    try:
        return st.context.theme.type
    except Exception:  # noqa: BLE001  (outside a running app)
        return None


def shown_mode(appearance: str) -> str:
    """The mode the page shows: the choice, or for "Follow my device" the device's mode."""
    appearance = resolve(appearance)
    return (native_mode() or "light") if appearance == "system" else appearance


def apply_theme(appearance: str = DEFAULT_APPEARANCE) -> None:
    """The stylesheet for this run, in the reader's appearance and language."""
    st.session_state[CARD_COUNTER] = 0
    appearance = resolve(appearance)
    st.session_state[SHOWN_MODE] = shown_mode(appearance)
    st.html(f"<style>{stylesheet(appearance, language=current_language())}</style>")


def choose_native_mode(appearance: str | None) -> None:
    """Streamlit's own widgets in this mode from the next page run on ("system": they follow the device). Called before
    a rerun when the mode changes (sign-in, the appearance switch) and on every run."""
    st.session_state[NATIVE_MODE] = appearance if appearance in ("light", "dark") else None


# ---------------------------------------------------------------- Streamlit's own widgets in the chosen mode

_NATIVE_FIELDS = {"primaryColor": "primary_color", "backgroundColor": "background_color", "secondaryBackgroundColor": "secondary_background_color",
                  "textColor": "text_color", "linkColor": "link_color", "borderColor": "border_color"}  # fmt: skip


def native_theme(theme_msg, mode: str) -> None:
    """Fill Streamlit's theme message with `mode`'s token values: the main theme and its light and dark variants alike, so
    whichever the browser picks, tables and menus use the chosen mode's colours."""
    from .tokens import streamlit_theme

    values = streamlit_theme(mode)
    for target in (theme_msg, theme_msg.light, theme_msg.dark):
        for key, field_name in _NATIVE_FIELDS.items():
            setattr(target, field_name, values[key])
        target.base = target.BaseTheme.DARK if mode == "dark" else target.BaseTheme.LIGHT
        target.sidebar.background_color = values["sidebarBackground"]


def _install_session_theme() -> None:
    from streamlit.runtime.app_session import AppSession

    original = AppSession._create_new_session_message
    if getattr(original, "_fq_session_theme", False):
        return

    def _session_theme(self, *args, **kwargs):
        msg = original(self, *args, **kwargs)
        try:
            mode = self._session_state[NATIVE_MODE]
        except (KeyError, AttributeError):
            mode = None
        if mode in ("light", "dark"):
            native_theme(msg.new_session.custom_theme, mode)
        return msg

    _session_theme._fq_session_theme = True  # type: ignore[attr-defined]
    AppSession._create_new_session_message = _session_theme  # type: ignore[method-assign]


_install_session_theme()


# ---------------------------------------------------------------- every bordered container is a card

_original_container = DeltaGenerator.container


def _container(self, *args, **kwargs):
    """A bordered container without a key gets one ("fq-card-auto-<n>"), so the card style (surface, radius, subtle glow)
    reaches every card in the app: Streamlit gives bordered containers no attribute of their own."""
    if kwargs.get("border") and not kwargs.get("key"):
        n = st.session_state.get(CARD_COUNTER, 0) + 1
        st.session_state[CARD_COUNTER] = n
        kwargs["key"] = f"fq-card-auto-{n}"
    return _original_container(self, *args, **kwargs)


if DeltaGenerator.container.__name__ != "_container":
    DeltaGenerator.container = _container  # type: ignore[method-assign]
