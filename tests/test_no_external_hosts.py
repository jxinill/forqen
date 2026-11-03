"""No page makes the browser load anything from another host: fonts (Inter is bundled), icons, styles, scripts and images
all come from this computer. Links a user may click are allowed; automatic loads are not."""

from __future__ import annotations

import re
import tomllib

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")
# What makes a browser fetch by itself: CSS @import and url(), and src / link-href / srcset attributes.
AUTO_LOAD = re.compile(r"""@import\s+(?:url\()?\s*['"]?\s*(?:https?:)?//|url\(\s*['"]?\s*(?:https?:)?//|"""
                       r"""\bsrc(?:set)?\s*=\s*['"]?\s*(?:https?:)?//|<link\b[^>]*\bhref\s*=\s*['"]?\s*(?:https?:)?//|"""
                       r"""!\[[^\]]*\]\(\s*(?:https?:)?//""", re.IGNORECASE)  # fmt: skip


def walk(node):
    yield node
    for child in (getattr(node, "children", None) or {}).values():
        yield from walk(child)


def outside_loads(at: AppTest) -> list[str]:
    found = []
    for node in walk(at._tree):
        proto = getattr(node, "proto", None)
        if proto is None:
            continue
        for field in ("body", "label", "help"):
            if field in {d.name for d in proto.DESCRIPTOR.fields}:
                value = getattr(proto, field)
                if isinstance(value, str) and (m := AUTO_LOAD.search(value)):
                    found.append(f"{node.type}.{field}: …{value[max(0, m.start() - 40):m.end() + 60]}…")
    return found


def test_the_check_finds_an_outside_font_or_image():
    assert AUTO_LOAD.search("@import url('https://fonts.googleapis.com/css2?family=Inter');")
    assert AUTO_LOAD.search('<img src="https://tracker.example/p.png">') and AUTO_LOAD.search("![x](http://evil.test/i.png)")
    assert AUTO_LOAD.search('<link rel="stylesheet" href="//cdn.example/x.css">')
    assert not AUTO_LOAD.search('<a href="https://aistudio.google.com/apikey">Google AI Studio</a>')  # a link to click
    assert not AUTO_LOAD.search("url(app/static/fonts/InterVariable.woff2)")


def test_the_font_is_bundled_and_served_from_this_computer():
    config = tomllib.loads((PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["server"]["enableStaticServing"] is True
    faces = {face["family"]: face for face in config["theme"]["fontFaces"]}
    assert set(faces) == {"Inter", "Noto Sans Devanagari", "Noto Sans Gujarati"}
    for face in faces.values():
        assert not face["url"].startswith(("http:", "https:", "//"))
        font = PROJECT_ROOT / face["url"].removeprefix("app/")
        assert font.is_file() and font.read_bytes()[:4] in (b"wOF2", b"\0\0\0")
    assert (PROJECT_ROOT / "static" / "fonts" / "NotoSansDevanagari-OFL.txt").is_file() and (PROJECT_ROOT / "static" / "fonts" / "NotoSansGujarati-OFL.txt").is_file()
    assert (PROJECT_ROOT / "static" / "fonts" / "Inter-LICENSE.txt").is_file()  # SIL Open Font License travels with it
    from forqen.frontend.design.theme import _CSS

    assert "fonts.googleapis" not in _CSS and not AUTO_LOAD.search(_CSS)


@pytest.mark.parametrize("demo", [True, False], ids=["demo mode", "normal mode"])
def test_no_page_loads_anything_from_another_host(tmp_path, monkeypatch, demo):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "development")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "true" if demo else "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "hosts.db"))
    st.cache_resource.clear()
    try:
        at = AppTest.from_file(APP, default_timeout=60)
        if not demo:
            from forqen.frontend.state import get_services
            from forqen.models.business import BusinessProfileInput, BusinessType

            s = get_services()
            profile = BusinessProfileInput("Ravi Traders", "IN", "INR", BusinessType.RETAIL)
            signed = s.accounts.sign_up("ravi@example.com", "Ravi", "harbour-lantern-42", business=profile)
            ctx = s.access.open_business(signed.principal, s.access.accessible_businesses(signed.principal)[0][0].id)
            s.businesses.complete_setup(ctx, profile, ai_enabled=False, fy_start_month=4)
            at.session_state["fq_session_token"] = signed.token
        at.run()
        assert not at.exception
        found = outside_loads(at)
        for url_path, page_hash in {info.get("url_pathname"): h for h, info in at._registered_pages.items()}.items():
            at._page_hash = page_hash
            at.run()
            assert not at.exception, url_path
            found += [f"{url_path}: {f}" for f in outside_loads(at)]
        assert found == []
    finally:
        st.cache_resource.clear()
