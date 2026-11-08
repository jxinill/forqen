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


def allowed_removed(url: str, text: str, sentence: str) -> str:
    """The page text without the two places that may name Google, both on the Privacy page only: the provider sentence
    and the "Sign in with Google" section (title and body, exactly). Anything else still counts."""
    if url not in ("privacy", "settings-privacy"):  # Settings → Privacy since Phase 8.1 (the old address opens it)
        return text
    from forqen.frontend.pages.privacy import google_section

    title, body = google_section()
    return text.replace(sentence, "", 1).replace(title, "", 1).replace(body, "", 1)


def test_the_allowance_is_narrow():
    """Only the Privacy page's provider sentence and its Sign in with Google section are allowed to name Google."""
    from forqen.frontend.pages.privacy import google_section

    title, body = google_section()
    sentence = "Your summarised figures go to Google Gemini, a third-party processor."
    privacy = "\n".join((title, body, sentence, "Other text."))
    assert not PROVIDER.search(allowed_removed("privacy", privacy, sentence))
    assert PROVIDER.search(allowed_removed("privacy", privacy + "\nAnswers by Gemini.", sentence)).group(0) == "Gemini"  # stray
    assert PROVIDER.search(allowed_removed("settings", "Written with Gemini.", sentence)).group(0) == "Gemini"  # another page
    assert PROVIDER.search(allowed_removed("settings", "\n".join((title, body)), sentence))  # the section text, not on Privacy
    assert not PROVIDER.search(allowed_removed("metrics", "Google Ads spend", sentence))  # an advertising channel, not the AI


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
            text = allowed_removed(url, shown(at), sentence)
            if PROVIDER.search(text):
                found[url] = PROVIDER.search(text).group(0)
        assert found == {}
    finally:
        st.cache_resource.clear()
