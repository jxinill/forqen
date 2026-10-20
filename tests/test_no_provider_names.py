"""The AI provider is named in exactly one place in the app: one sentence on the Privacy page. No other page, badge or
footnote names it or a model. ("Google Ads" in the Metrics Center is an advertising channel a business may use, not the
AI provider.)"""

from __future__ import annotations

import re

import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")
PROVIDER = re.compile(r"gemini|google(?! ads)", re.IGNORECASE)


def walk(node):
    yield node
    for child in (getattr(node, "children", None) or {}).values():
        yield from walk(child)


def shown(at: AppTest) -> str:
    """Every text the page shows: bodies (markdown, HTML, captions, alerts), labels, help texts and option lists."""
    parts = []
    for node in walk(at._tree):
        proto = getattr(node, "proto", None)
        if proto is None or getattr(node, "type", "") == "code":
            continue
        names = {d.name for d in proto.DESCRIPTOR.fields}
        parts += [getattr(proto, f) for f in ("body", "label", "help", "placeholder") if f in names and isinstance(getattr(proto, f), str)]
        if "options" in names:
            parts += [str(o) for o in proto.options]
    return "\n".join(parts)


def test_only_the_privacy_sentence_names_the_ai_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "gemini")  # configured, so every AI badge and footnote would show
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-never-used")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "names.db"))
    st.cache_resource.clear()
    try:
        from forqen.frontend.pages.privacy import privacy_facts, provider_sentence
        from forqen.frontend.state import get_services
        from forqen.models.business import BusinessProfileInput, BusinessType

        s = get_services()
        assert s.ai.available
        profile = BusinessProfileInput("Ravi Traders", "IN", "INR", BusinessType.RETAIL)
        signed = s.accounts.sign_up("ravi@example.com", "Ravi", "harbour-lantern-42", business=profile)
        ctx = s.access.open_business(signed.principal, s.access.accessible_businesses(signed.principal)[0][0].id)
        s.businesses.complete_setup(ctx, profile, ai_enabled=True, fy_start_month=4)
        sentence = provider_sentence(privacy_facts(s, ctx))
        assert "Google" in sentence and "third-party processor" in sentence

        at = AppTest.from_file(APP, default_timeout=60)
        at.session_state["fq_session_token"] = signed.token
        at.run()
        found = {}
        for url, page_hash in {info.get("url_pathname"): h for h, info in at._registered_pages.items()}.items():
            at._page_hash = page_hash
            at.run()
            assert not at.exception, url
            text = shown(at)
            if url == "privacy":
                text = text.replace(sentence, "", 1)  # the one allowed sentence
            if PROVIDER.search(text):
                found[url] = PROVIDER.search(text).group(0)
        assert found == {}
    finally:
        st.cache_resource.clear()
