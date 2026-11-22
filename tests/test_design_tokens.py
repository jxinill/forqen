"""The design system's rules (docs/design/DESIGN.md), checked on the tokens and the generated stylesheet."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from forqen.frontend.design import tokens
from forqen.frontend.design.theme import stylesheet

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND = PROJECT_ROOT / "forqen" / "frontend"
TOKEN_MODULE = FRONTEND / "design" / "tokens.py"

HEX = re.compile(r"(?<![\w&/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])")
RGB = re.compile(r"\brgba?\(\s*\d")


def colours_in(text: str) -> list[str]:
    """Every hex or rgb colour written in `text`."""
    return [m[0] for m in HEX.finditer(text)] + [m[0] for m in RGB.finditer(text)]


# ---------------------------------------------------------------- no colour outside the token module


def test_the_colour_guard_can_fail():
    assert colours_in('st.html("<b style=\'color:#C42B1C\'>Late</b>")') == ["#C42B1C"]
    assert colours_in("box-shadow: 0 0 4px rgba(0, 0, 0, .2); fill: #fff") == ["#fff", "rgba(0"]
    assert colours_in("Invoice #12, see #section-2, &#8377; and https://x.test/#abc") == []


def test_no_page_or_component_writes_a_colour_of_its_own():
    found = {}
    for path in FRONTEND.rglob("*.py"):
        if path == TOKEN_MODULE:
            continue
        if hits := colours_in(path.read_text(encoding="utf-8")):
            found[str(path.relative_to(PROJECT_ROOT))] = hits[:5]
    assert not found, found


def test_streamlit_config_matches_the_tokens():
    """.streamlit/config.toml is written by tools/build_theme.py from the tokens; it must not drift."""
    config = tomllib.loads((PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    for mode in ("light", "dark"):
        theme, wanted = config["theme"][mode], tokens.streamlit_theme(mode)
        for key in ("primaryColor", "backgroundColor", "secondaryBackgroundColor", "textColor", "linkColor", "borderColor"):
            assert theme[key] == wanted[key], (mode, key)
        assert theme["sidebar"]["backgroundColor"] == wanted["sidebarBackground"]


# ---------------------------------------------------------------- contrast (WCAG AA)


def _rgba(value: str) -> tuple[float, float, float, float]:
    value = value.strip()
    if value.startswith("#"):
        h = value[1:]
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0
    r, g, b, *a = (float(x) for x in re.findall(r"[\d.]+", value))
    return r, g, b, a[0] if a else 1.0


def _over(top: str, bottom: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b, a = _rgba(top)
    return tuple(c * a + d * (1 - a) for c, d in zip((r, g, b), bottom))  # type: ignore[return-value]


def _luminance(rgb: tuple[float, float, float]) -> float:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(text: str, background: str, canvas: str) -> float:
    base = _rgba(canvas)[:3]
    bg = _over(background, base)
    fg = _over(text, bg)
    hi, lo = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


PAIRS = [  # (text token, background token)
    *[(text, bg) for text in ("ink", "muted", "link", "danger", "warning", "success") for bg in ("canvas", "surface", "surface-2")],
    ("input-ink", "input-bg"), ("on-accent", "accent"), ("on-strong", "strong"), ("nav-active-ink", "nav-active-bg"),
    ("hero-ink", "hero-solid"), ("hero-muted", "hero-solid"), ("hero-input-ink", "hero-input-bg"), ("tab-on-ink", "tab-on-bg"),
    ("user-bubble-ink", "user-bubble"), ("ink", "chip-bg"), ("danger-soft-ink", "danger-soft"), ("warning-soft-ink", "warning-soft"),
    ("success-soft-ink", "success-soft"), ("info-soft-ink", "info-soft"), ("neutral-soft-ink", "neutral-soft"),
    ("chart-label", "canvas"), ("chart-label", "surface"), ("chart-title", "surface"),
]  # fmt: skip


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize(("text", "background"), PAIRS)
def test_every_text_and_background_pair_meets_wcag_aa(mode, text, background):
    t = tokens.MODES[mode]
    assert contrast(t[text], t[background], t["canvas"]) >= 4.5, (mode, text, background)


@pytest.mark.parametrize(("text", "background"), [("night-ink", "night-bg"), ("night-muted", "night-bg"), ("night-body", "night-bg"),
                                                 ("night-note", "night-bg"), ("night-danger", "night-bg"), ("night-success", "night-bg"),
                                                 ("pill-blue-ink", "pill-blue"), ("card-ink", "card"), ("card-muted", "card"),
                                                 ("card-ink", "card-input"), ("card-error-ink", "card-error-bg"), ("card-button-ink", "card-button"),
                                                 ("card-ink", "card-soft")])  # fmt: skip
def test_the_night_pages_meet_wcag_aa(text, background):
    n = tokens.NIGHT
    assert contrast(n[text], n[background], n["night-bg"]) >= 4.5, (text, background)


def test_the_contrast_check_can_fail():
    assert contrast("#FFB070", "#FFFBF4", "#F4EDE0") < 4.5  # apricot text on cream would fail


# ---------------------------------------------------------------- the agreed exceptions


def _declarations(css: str):
    """(selector, property, value) for every declaration in the stylesheet."""
    for block in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selector = block[1].strip()
        for decl in block[2].split(";"):
            if ":" in decl:
                prop, value = decl.split(":", 1)
                yield selector, prop.strip().lower(), value.strip()


def _resolved(css: str, mode: str):
    """Declarations with every var(--fq-x) replaced by the token's value in `mode`."""
    values = {**tokens.MODES[mode], **tokens.NIGHT, **{f"pixel-{k}": v for k, v in tokens.PIXEL_SUNSET.items()}}
    for selector, prop, value in _declarations(css):
        yield selector, prop, re.sub(r"var\(--fq-([\w-]+)\)", lambda m: values.get(m[1], m[0]), value)


CORAL_FORMS = (tokens.CORAL.lower(), tokens.CORAL_RGB.replace(",", ", "), tokens.CORAL_RGB)
GLOW_PROPERTIES = {"box-shadow", "background-image", "text-shadow", "filter"}


def _has_coral(value: str) -> bool:
    v = value.lower().replace(" ", "")
    return tokens.CORAL.lower() in v or tokens.CORAL_RGB in v


@pytest.mark.parametrize("appearance", ["light", "dark"])
def test_coral_is_only_a_glow_or_gradient(appearance):
    """Never on buttons, text, numbers or icons: coral appears only in shadows and in gradients."""
    for selector, prop, value in _resolved(stylesheet(appearance), appearance):
        if prop.startswith("--fq-") or prop == "--glow" or not _has_coral(value):  # --glow: the glow colour token itself
            continue  # a variable's definition: where it is used is what counts
        if ".fq-px" in selector:
            continue  # the error pages' pixel block sunset: an illustration in the brand colours (Error.dc.html)
        assert prop in GLOW_PROPERTIES or (prop in ("background", "background-image") and "gradient" in value.lower()), (selector, prop, value)


def test_coral_tokens_are_glows_only():
    for mode, values in tokens.MODES.items():
        for name, value in values.items():
            if _has_coral(value):
                assert name.startswith(("glow", "page-glow", "assistant-glow", "hero")) and ("gradient" in value or "px" in value), (mode, name)
    for palette in tokens.CHART.values():
        assert tokens.CORAL not in palette["series"]


@pytest.mark.parametrize("appearance", ["light", "dark"])
def test_apricot_is_the_only_accent_button(appearance):
    rules = list(_resolved(stylesheet(appearance), appearance))
    primary = [(s, v) for s, p, v in rules if 'kind="primary' in s and p in ("background", "background-color")]
    assert primary and all(tokens.APRICOT in v or tokens.APRICOT_HOVER in v for _, v in primary), primary
    for selector, prop, value in rules:  # no other button is filled with an accent colour of its own
        if "button" in selector and prop in ("background", "background-color") and 'kind="primary' not in selector:
            assert tokens.CORAL not in value and tokens.MEANING[appearance]["warning"] not in value, (selector, value)


def test_warnings_are_deep_ochre_never_apricot():
    assert tokens.LIGHT["warning"] == "#8A5A00" and tokens.DARK["warning"] == "#FFD166"
    for values in tokens.MODES.values():
        for name in ("warning", "warning-soft", "warning-soft-ink"):
            assert tokens.APRICOT.lower() not in values[name].lower() and tokens.APRICOT_RGB not in values[name]


def test_light_mode_glows_are_soft_shadows_never_neon():
    """Theme.dc.html (Phase 8.3): the glow sits around a box in both modes, as a soft halo; in light mode it stays soft."""
    for name, value in tokens.LIGHT.items():
        if name.startswith("glow") and value != "none":
            alphas = [float(a) for a in re.findall(r"rgba\([\d,\s]+,\s*([\d.]+)\)", value.replace("var(--glow)", tokens.THEME["light"]["glow"]))]
            assert alphas and max(alphas) <= 0.4, (name, value)  # soft, never neon
    assert tokens.LIGHT["glow-alert"] == "none" and tokens.LIGHT["glow-dot"] == "none"
    assert tokens.CHART["light"]["bar-glow"] is None and tokens.CHART["light"]["line-glow"] is None


def test_reduced_motion_is_respected():
    css = stylesheet("dark")
    block = css[css.index("prefers-reduced-motion"):]
    assert "animation: none" in block and "transition: none" in block


# ---------------------------------------------------------------- tables and Streamlit's own widgets in the chosen mode


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_tables_use_the_token_values_of_the_chosen_mode(mode):
    """Streamlit draws tables from the theme it sends each page run: ForQen fills that theme with the chosen mode's tokens
    (main, light and dark variants alike), so tables match the page in either mode with no colour filter."""
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    from forqen.frontend.design.theme import native_theme

    msg = ForwardMsg()
    native_theme(msg.new_session.custom_theme, mode)
    t = tokens.MODES[mode]
    for theme in (msg.new_session.custom_theme, msg.new_session.custom_theme.light, msg.new_session.custom_theme.dark):
        assert theme.background_color == t["canvas"] and theme.text_color == t["ink"]  # cells and their text
        assert theme.secondary_background_color == t["surface-solid"]  # headers
        assert theme.primary_color == tokens.APRICOT and theme.link_color == t["link"]
        assert theme.base == (theme.BaseTheme.DARK if mode == "dark" else theme.BaseTheme.LIGHT)
        assert theme.sidebar.background_color == t["sidebar"]


def test_meaning_colours_in_tables_keep_their_hue():
    """No invert or hue-rotate filter anywhere: urgent red, important ochre and good green stay themselves."""
    for appearance in ("light", "dark", "system"):
        css = stylesheet(appearance)
        assert "invert(" not in css and "hue-rotate" not in css


def test_every_page_run_sends_the_chosen_modes_theme():
    from streamlit.runtime.app_session import AppSession

    import forqen.frontend.design.theme  # noqa: F401  (installs the hook)

    assert getattr(AppSession._create_new_session_message, "_fq_session_theme", False)
