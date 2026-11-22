from forqen.frontend.design.components import _module_card, badge
from forqen.frontend.design.formatting import timestamp
from forqen.frontend.design.theme import stylesheet
from forqen.frontend.design.tokens import ALIASES, DARK, LIGHT, THEME
from forqen.modules.registry import ModuleSpec, ModuleStatus


def test_badge_escapes_html():
    html = badge('<script>alert("x")</script>', "warning")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_module_card_escapes_text_and_marks_featured():
    spec = ModuleSpec("k", "<b>Evil</b>", "x & y", ModuleStatus.IN_DEVELOPMENT, 1, "icon", "₹", ("a",))
    html = _module_card(spec)
    assert "<b>Evil</b>" not in html and "&lt;b&gt;Evil" in html
    assert "x &amp; y" in html
    assert "featured" in html and "Coming first" in html


def test_stylesheet_defines_every_token():
    for appearance, tokens in (("light", LIGHT), ("dark", DARK), ("system", LIGHT), ("system", DARK)):
        css = stylesheet(appearance)
        mode = "dark" if tokens is DARK else "light"
        named = THEME[mode]
        assert all(f"--{name}: {value};" in css for name, value in named.items()), appearance  # the sixteen named tokens
        assert all((f"--fq-{name}: var(--{ALIASES[name]});" if name in ALIASES else f"--fq-{name}: {value};") in css
                   for name, value in tokens.items()), appearance  # older names point at them
    assert "prefers-color-scheme: dark" in stylesheet("system") and "prefers-color-scheme" not in stylesheet("dark")


def test_every_variable_the_stylesheet_uses_is_defined():
    import re

    for appearance in ("light", "dark"):
        css = stylesheet(appearance)
        used = set(re.findall(r"var\(--fq-([\w-]+)\)", css))
        defined = set(re.findall(r"--fq-([\w-]+):", css))
        assert used <= defined, used - defined


def test_headlines_keep_normal_letter_spacing_in_hindi_and_gujarati():
    assert "--fq-headline-tracking: normal" in stylesheet(language="hi")
    assert "--fq-headline-tracking: normal" in stylesheet(language="gu")
    assert "--fq-headline-tracking: normal" not in stylesheet(language="en")


def test_formatting_helpers():
    assert timestamp("2026-10-09T06:05:13+00:00") == "09 Oct 2026, 06:05 UTC"
    assert timestamp("not a date") == "not a date"
