"""Design tokens: the only place in the app where a colour, glow, radius, spacing or type value is written.

Source of truth: docs/design/DESIGN.md (Navy sunset, locked 6 November 2026). Pages and components use these through CSS
variables (`--fq-<name>`) from `theme.stylesheet`, or through the Python names below (charts, the Streamlit config built
by tools/build_theme.py). tests/test_design_tokens.py fails on any hex or rgb colour written anywhere else in the
frontend, checks the agreed exceptions (coral only in glows, apricot the only accent button, ochre warnings, neon only in
dark mode) and that every text and background pair meets WCAG AA in both modes.
"""

from __future__ import annotations

from typing import Literal

from forqen.models.identity import APPEARANCES  # light, dark, "system" (follows the device: prefers-color-scheme)

Mode = Literal["light", "dark"]
DEFAULT_APPEARANCE = "light"  # DESIGN.md: light reads well in a bright shop

# ---------------------------------------------------------------- brand colours (named once)
NAVY = "#14213D"
NIGHT_NAVY = "#0A1226"
HERO_NIGHT = "#101C3A"
CREAM = "#F4EDE0"
CREAM_SURFACE = "#FFFBF4"
CREAM_BORDER = "#E6DAC6"
INPUT_BORDER = "#D8CCB6"
SLATE = "#56607A"
MIST = "#A9B1C6"
HAZE = "#D9D2C4"
PERIWINKLE = "#8FA8E8"
APRICOT = "#FFB070"
APRICOT_HOVER = "#FFC896"
CORAL = "#FF6B5B"  # light only: glows and gradients, never on buttons, text, numbers or icons
DUSK = "#2B4A8F"
WHITE = "#FFFFFF"

CORAL_RGB = "255,107,91"
DUSK_RGB = "43,74,143"
NAVY_RGB = "20,33,61"
PERIWINKLE_RGB = "143,168,232"
APRICOT_RGB = "255,176,112"
APRICOT_GLOW_RGB = "255,140,90"
CREAM_RGB = "244,237,224"

# Meaning colours: always with a word or an icon, never colour alone.
MEANING = {
    "light": {"danger": "#C42B1C", "warning": "#8A5A00", "success": "#1E7A46"},
    "dark": {"danger": "#FF5C7A", "warning": "#FFD166", "success": "#4ADE80"},
}

# ---------------------------------------------------------------- per mode
LIGHT: dict[str, str] = {
    "canvas": CREAM,
    "surface": CREAM_SURFACE,
    "surface-solid": CREAM_SURFACE,  # what a glass surface looks like over the canvas (for contrast checks)
    "surface-2": CREAM,  # rows inside a card, the numbers drawer
    "border": CREAM_BORDER,
    "border-strong": INPUT_BORDER,
    "ink": NAVY,
    "muted": SLATE,
    "link": NAVY,
    "link-hover": DUSK,
    "input-bg": WHITE,
    "input-ink": NAVY,
    "sidebar": CREAM,
    "nav-active-bg": NAVY,
    "nav-active-ink": CREAM,
    "nav-hover": "rgba(20,33,61,0.05)",  # the sidebar: a light tint on hover
    "nav-soft": "rgba(20,33,61,0.08)",  # the open section: a soft filled pill
    "hero": f"radial-gradient(460px 270px at 75% 130%, {CORAL} 0%, transparent 62%), "
            f"radial-gradient(420px 260px at 0% -20%, {DUSK} 0%, transparent 62%), {NAVY}",
    "hero-solid": NAVY,
    "hero-ink": CREAM,
    "hero-muted": HAZE,
    "hero-hover": "rgba(255,255,255,0.08)",  # a hovered item on a navy surface
    "hero-input-bg": CREAM_SURFACE,
    "hero-input-ink": NAVY,
    "accent": APRICOT,
    "accent-hover": APRICOT_HOVER,
    "on-accent": NAVY,
    "strong": NAVY,
    "on-strong": CREAM,
    "chip-bg": "rgba(255,251,244,0.75)",
    "tab-on-bg": NAVY,
    "tab-on-ink": CREAM,
    "user-bubble": NAVY,
    "user-bubble-ink": CREAM,
    "chart-1": NAVY,
    "chart-2": PERIWINKLE,
    "chart-grid": "rgba(20,33,61,0.10)",
    "chart-label": SLATE,
    "chart-title": NAVY,
    "chart-glow-bar": "transparent",  # crisp in light mode
    "chart-glow-line": "transparent",
    "danger": MEANING["light"]["danger"],
    "warning": MEANING["light"]["warning"],
    "success": MEANING["light"]["success"],
    "danger-soft": "#FBE9E6",
    "danger-soft-ink": "#8E1E13",
    "warning-soft": "#F6EAD0",
    "warning-soft-ink": "#6B4600",
    "success-soft": "#E3F1E8",
    "success-soft-ink": "#17603A",
    "info-soft": "#E4E8F2",
    "info-soft-ink": NAVY,
    "neutral-soft": CREAM,
    "neutral-soft-ink": SLATE,
    # Glows: soft coloured shadows in light mode, never neon.
    "glow-strong": f"0 14px 40px rgba({CORAL_RGB},0.18)",
    "glow-subtle": f"0 10px 30px rgba({NAVY_RGB},0.10)",
    "glow-alert": "none",
    "glow-accent": f"0 8px 24px rgba({APRICOT_GLOW_RGB},0.40)",
    "glow-strong-button": f"0 10px 26px rgba({NAVY_RGB},0.28)",
    "glow-logo": "none",
    "glow-dot": "none",
    "glow-bar-1": "none",
    "glow-bar-2": "none",
    "glow-text-figure": "none",
    "page-glow": f"radial-gradient(900px 340px at 70% -120px, rgba({CORAL_RGB},0.16), transparent 70%), "
                 f"radial-gradient(700px 300px at 10% -120px, rgba({DUSK_RGB},0.12), transparent 70%)",
    "assistant-glow": f"radial-gradient(760px 420px at 50% 0%, rgba({CORAL_RGB},0.16), transparent 70%), "
                      f"radial-gradient(520px 360px at 0% 40%, rgba({APRICOT_RGB},0.18), transparent 70%), "
                      f"radial-gradient(520px 360px at 100% 45%, rgba({DUSK_RGB},0.10), transparent 70%)",
    "fade": f"linear-gradient(transparent, {CREAM} 40%)",
    "focus-ring": f"rgba({APRICOT_RGB},0.6)",
    "scrim": f"rgba({CREAM_RGB},0.88)",
}

DARK: dict[str, str] = {
    "canvas": NIGHT_NAVY,
    "surface": "rgba(255,255,255,0.05)",
    "surface-solid": "#151D30",  # rgba(255,255,255,0.05) over the night navy canvas
    "surface-2": "rgba(255,255,255,0.05)",
    "border": "rgba(200,190,170,0.18)",
    "border-strong": "rgba(200,190,170,0.30)",
    "ink": CREAM,
    "muted": MIST,
    "link": APRICOT,
    "link-hover": APRICOT_HOVER,
    "input-bg": "rgba(0,0,0,0.35)",
    "input-ink": CREAM,
    "sidebar": NIGHT_NAVY,
    "nav-active-bg": f"rgba({APRICOT_RGB},0.16)",
    "nav-active-ink": APRICOT,
    "nav-hover": "rgba(244,237,224,0.05)",
    "nav-soft": "rgba(244,237,224,0.09)",
    "hero": f"radial-gradient(420px 260px at 70% 130%, {CORAL} 0%, transparent 62%), "
            f"radial-gradient(500px 300px at 10% -25%, {DUSK} 0%, transparent 70%), {HERO_NIGHT}",
    "hero-solid": HERO_NIGHT,
    "hero-ink": CREAM,
    "hero-muted": HAZE,
    "hero-hover": "rgba(255,255,255,0.08)",  # a hovered item on a navy surface
    "hero-input-bg": "rgba(0,0,0,0.35)",
    "hero-input-ink": CREAM,
    "accent": APRICOT,
    "accent-hover": APRICOT_HOVER,
    "on-accent": NAVY,
    "strong": CREAM,
    "on-strong": NAVY,
    "chip-bg": "rgba(255,255,255,0.04)",
    "tab-on-bg": CREAM,
    "tab-on-ink": NAVY,
    "user-bubble": APRICOT,
    "user-bubble-ink": NAVY,
    "chart-1": CREAM,
    "chart-2": PERIWINKLE,
    "chart-grid": "rgba(200,190,170,0.14)",
    "chart-label": MIST,
    "chart-title": CREAM,
    "chart-glow-bar": f"rgba({PERIWINKLE_RGB},0.5)",  # a soft edge glow on each bar
    "chart-glow-line": f"rgba({CREAM_RGB},0.35)",  # along the line
    "danger": MEANING["dark"]["danger"],
    "warning": MEANING["dark"]["warning"],
    "success": MEANING["dark"]["success"],
    "danger-soft": "rgba(255,92,122,0.14)",
    "danger-soft-ink": MEANING["dark"]["danger"],
    "warning-soft": "rgba(255,209,102,0.14)",
    "warning-soft-ink": MEANING["dark"]["warning"],
    "success-soft": "rgba(74,222,128,0.14)",
    "success-soft-ink": MEANING["dark"]["success"],
    "info-soft": f"rgba({PERIWINKLE_RGB},0.16)",
    "info-soft-ink": "#C9D5F5",
    "neutral-soft": "rgba(255,255,255,0.06)",
    "neutral-soft-ink": MIST,
    # Glows: around boxes, never inside them.
    "glow-strong": f"0 0 48px rgba({CORAL_RGB},0.22)",
    "glow-subtle": f"0 0 32px rgba({PERIWINKLE_RGB},0.12)",
    "glow-alert": "0 0 32px rgba(255,92,122,0.25)",
    "glow-accent": f"0 0 26px rgba({APRICOT_GLOW_RGB},0.55)",
    "glow-strong-button": f"0 0 26px rgba({CREAM_RGB},0.25)",
    "glow-logo": f"0 0 20px rgba({APRICOT_GLOW_RGB},0.55)",
    "glow-dot": "0 0 10px currentColor",
    "glow-bar-1": f"0 0 12px rgba({CREAM_RGB},0.35)",
    "glow-bar-2": f"0 0 12px rgba({PERIWINKLE_RGB},0.5)",
    "glow-text-figure": f"0 0 16px rgba({APRICOT_GLOW_RGB},0.35)",
    "page-glow": f"radial-gradient(900px 380px at 70% -140px, rgba({CORAL_RGB},0.30), transparent 70%), "
                 f"radial-gradient(700px 340px at 10% -140px, rgba({DUSK_RGB},0.55), transparent 70%)",
    "assistant-glow": f"radial-gradient(760px 420px at 50% -40px, rgba({CORAL_RGB},0.28), transparent 70%), "
                      f"radial-gradient(520px 360px at 0% 40%, rgba({DUSK_RGB},0.45), transparent 70%), "
                      f"radial-gradient(520px 360px at 100% 50%, rgba({APRICOT_RGB},0.12), transparent 70%)",
    "fade": f"linear-gradient(transparent, {NIGHT_NAVY} 40%)",
    "focus-ring": f"rgba({APRICOT_RGB},0.6)",
    "scrim": "rgba(10,18,38,0.82)",
}

MODES: dict[str, dict[str, str]] = {"light": LIGHT, "dark": DARK}

# ---------------------------------------------------------------- the night pages (welcome, log in, sign up)
# The welcome and log in mockups are night scenes in both modes: the sunset is the brand's first impression.
NIGHT: dict[str, str] = {
    "night-bg": NIGHT_NAVY,
    "night-sky": f"radial-gradient(900px 520px at 8% 110%, rgba({CORAL_RGB},0.75), transparent 65%), "
                 f"linear-gradient(172deg, transparent 18%, rgba({CORAL_RGB},0.38) 24%, transparent 32%), "
                 f"radial-gradient(800px 520px at 95% -10%, rgba({DUSK_RGB},0.85), transparent 70%), "
                 f"radial-gradient(700px 500px at 70% 70%, rgba({NAVY_RGB},0.9), transparent 70%)",
    "night-sky-login": f"radial-gradient(820px 500px at 0% 105%, rgba({CORAL_RGB},0.65), transparent 65%), "
                       f"linear-gradient(168deg, transparent 52%, rgba({CORAL_RGB},0.28) 58%, transparent 66%), "
                       f"radial-gradient(760px 520px at 100% -10%, rgba({DUSK_RGB},0.85), transparent 70%)",
    "fluted": "repeating-linear-gradient(90deg, rgba(255,255,255,0.035) 0px, rgba(255,255,255,0.035) 2px, transparent 2px, transparent 22px)",
    "fluted-hero": "repeating-linear-gradient(90deg, rgba(255,255,255,0.05) 0px, rgba(255,255,255,0.05) 2px, transparent 2px, transparent 18px)",
    "grain": "radial-gradient(rgba(255,255,255,0.07) 0.8px, transparent 1.2px) 0 0 / 4px 4px",
    "grain-light": f"radial-gradient(rgba({NAVY_RGB},0.10) 0.8px, transparent 1.2px) 0 0 / 4px 4px",
    "night-ink": CREAM,
    "night-muted": "#C9D2E6",
    "night-body": "#D9DEEA",
    "night-note": "#B8C0D4",
    "night-glass": "rgba(16,28,58,0.45)",
    "night-glass-strong": "rgba(10,18,38,0.55)",
    "night-line": f"rgba({CREAM_RGB},0.16)",
    "night-line-soft": f"rgba({CREAM_RGB},0.10)",
    "night-pill-bg": "rgba(0,0,0,0.25)",
    "night-ghost": f"rgba({CREAM_RGB},0.08)",
    "night-ghost-line": f"rgba({CREAM_RGB},0.28)",
    "night-card-glow": f"0 0 60px rgba({CORAL_RGB},0.28), 0 24px 60px rgba(0,0,0,0.35)",
    "night-panel-glow": f"0 0 48px rgba({CORAL_RGB},0.22)",
    "night-answer-glow": f"0 0 32px rgba({PERIWINKLE_RGB},0.14)",
    "night-pill-glow": f"0 0 30px rgba({APRICOT_GLOW_RGB},0.45)",
    "night-blue-glow": f"0 0 30px rgba({PERIWINKLE_RGB},0.4)",
    "night-shadow": "0 10px 30px rgba(0,0,0,0.25)",
    "night-figure-glow": f"0 0 16px rgba({APRICOT_GLOW_RGB},0.35)",
    # Chips on the navy Assistant card (the same in both modes: the card is navy in both).
    "hero-chip-bg": f"rgba({CREAM_RGB},0.08)",
    "hero-chip-line": f"rgba({CREAM_RGB},0.25)",
    # The cream log in card (Login.dc.html): the same in both modes.
    "card": CREAM_SURFACE,
    "card-ink": NAVY,
    "card-muted": SLATE,
    "card-input": WHITE,
    "card-line": INPUT_BORDER,
    "card-rule": CREAM_BORDER,
    "card-soft": CREAM,
    "card-error-bg": "#FBE9E6",
    "card-error-ink": "#8E1E13",
    "card-button": NAVY,
    "card-button-ink": CREAM,
    "card-button-glow": f"0 10px 26px rgba({NAVY_RGB},0.28)",
    "night-danger": MEANING["dark"]["danger"],
    "night-success": MEANING["dark"]["success"],
    "night-success-soft": "rgba(74,222,128,0.14)",
    "pill-cream": CREAM,
    "pill-blue": PERIWINKLE,
    "pill-blue-ink": NIGHT_NAVY,
}

# The error pages' pixel block sunset (Error.dc.html), in brand colours.
PIXEL_SUNSET: dict[str, str] = {
    "core": APRICOT, "core-glow": f"0 0 30px rgba({APRICOT_GLOW_RGB},0.55)",
    "ring-a": CORAL, "ring-b": "#FF8A6A", "ring-glow": f"0 0 24px rgba({CORAL_RGB},0.35)",
    "sky-a": DUSK, "sky-b": "#3A5BA6", "ground-a": CORAL, "ground-b": NAVY, "deep-a": NAVY, "deep-b": "#1D2F57",
}

# ---------------------------------------------------------------- shape, spacing, type
RADII = {"hero": "22px", "card": "20px", "control": "14px", "row": "12px", "pill": "999px", "login-card": "24px"}
SPACE = {str(n): f"{4 * n}px" for n in range(0, 17)}  # the 4px grid: --fq-space-4 is 16px
TOUCH = "44px"
FONTS = {
    "en": "'Inter', 'Noto Sans Devanagari', 'Noto Sans Gujarati', 'Segoe UI', system-ui, -apple-system, sans-serif",
    "hi": "'Noto Sans Devanagari', 'Inter', 'Segoe UI', system-ui, sans-serif",
    "gu": "'Noto Sans Gujarati', 'Inter', 'Segoe UI', system-ui, sans-serif",
    "mono": "ui-monospace, 'Cascadia Mono', Consolas, monospace",
}
HEADLINE = {"weight": "800", "tracking": "-0.035em", "tracking-small": "-0.02em", "tracking-indic": "normal", "line": "1.05"}

# Chart series for Altair (no CSS variables inside a chart): first and second series, then the rest of the palette.
CHART = {
    "light": {"series": (NAVY, PERIWINKLE, "#1E7A46", "#8A5A00", DUSK, "#7A5C99", "#3F7F86", SLATE),
              "grid": LIGHT["chart-grid"], "label": SLATE, "title": NAVY, "value": NAVY, "profit": NAVY, "loss": MEANING["light"]["danger"],
              "bar-glow": None, "line-glow": None},
    "dark": {"series": (CREAM, PERIWINKLE, "#4ADE80", "#FFD166", "#7FA3FF", "#C9A8F0", "#6FD3D9", MIST),
             "grid": DARK["chart-grid"], "label": MIST, "title": CREAM, "value": CREAM, "profit": PERIWINKLE, "loss": MEANING["dark"]["danger"],
             "bar-glow": f"rgba({PERIWINKLE_RGB},0.5)", "line-glow": f"rgba({CREAM_RGB},0.35)"},
}


def css_variables(mode: Mode) -> str:
    """`--fq-<name>: value;` for every token of `mode`, plus the mode-free ones."""
    names = {**MODES[mode], **NIGHT, **{f"pixel-{k}": v for k, v in PIXEL_SUNSET.items()},
             **{f"radius-{k}": v for k, v in RADII.items()}, **{f"space-{k}": v for k, v in SPACE.items()},
             "touch": TOUCH, "font": FONTS["en"], "font-mono": FONTS["mono"], "headline-weight": HEADLINE["weight"],
             "headline-tracking": HEADLINE["tracking"], "headline-tracking-small": HEADLINE["tracking-small"],
             "headline-line": HEADLINE["line"], "mode": mode}  # fmt: skip
    return " ".join(f"--fq-{name}: {value};" for name, value in names.items())


def streamlit_theme(mode: Mode) -> dict[str, str]:
    """Streamlit's own widget colours for `mode` (written into .streamlit/config.toml by tools/build_theme.py)."""
    t = MODES[mode]
    return {"primaryColor": APRICOT, "backgroundColor": t["canvas"], "secondaryBackgroundColor": t["surface-solid"],
            "textColor": t["ink"], "linkColor": t["link"], "borderColor": CREAM_BORDER if mode == "light" else "#2C3448",
            "sidebarBackground": t["sidebar"]}  # fmt: skip
