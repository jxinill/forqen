from forqen.frontend.design.components import _module_card, badge
from forqen.frontend.design.formatting import timestamp
from forqen.frontend.design.theme import TOKENS, stylesheet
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
    css = stylesheet()
    assert all(f"--fq-{name}: {value};" in css for name, value in TOKENS.items())
    assert "%(" not in css


def test_formatting_helpers():
    assert timestamp("2026-10-09T06:05:13+00:00") == "09 Oct 2026, 06:05 UTC"
    assert timestamp("not a date") == "not a date"
