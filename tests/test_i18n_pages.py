"""Phase 8.4: the interface is in English for everyone. There is no language picker on Welcome, Log in or anywhere; a person
whose saved language is Hindi or Gujarati still sees English pages; Settings → Preferences explains the rule. The Assistant
answers in the language the question is written in (tested with the Assistant)."""

from __future__ import annotations

import re

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT
from forqen.i18n import LANGUAGES, review
from forqen.models.business import BusinessProfileInput, BusinessType

APP = str(PROJECT_ROOT / "app.py")
PASSWORD = "Test-password-for-pages-1"
INDIC = re.compile(r"[ऀ-ॿ઀-૿]")  # Devanagari and Gujarati letters
STYLES = re.compile(r"<style.*?</style>|<script.*?</script>", re.S)


@pytest.fixture(autouse=True)
def normal_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "pages.db"))
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def services():
    from forqen.frontend.state import get_services

    return get_services()


def shown(at: AppTest) -> str:
    """Everything on the page a person reads (not the stylesheet)."""
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button]
    parts += [STYLES.sub(" ", getattr(h.proto, "body", "")) for h in at.get("html")]
    return "\n".join(parts)


def open_page(at: AppTest, url_path: str) -> AppTest:
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == url_path)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def language_pickers(at: AppTest) -> list:
    """Widgets whose choices are the interface languages."""
    return [w for w in (*at.segmented_control, *at.selectbox, *at.radio) if set(LANGUAGES) <= {str(o) for o in w.options}]


def signed_up(email: str, name: str, business: str) -> str:
    signed = services().accounts.sign_up(email, name, PASSWORD, business=BusinessProfileInput(business, "IN", "INR", BusinessType.RETAIL))
    ctx = services().access.open_business(signed.principal, services().access.accessible_businesses(signed.principal)[0][0].id)
    services().businesses.complete_setup(ctx, BusinessProfileInput(business, "IN", "INR", BusinessType.RETAIL), ai_enabled=False, fy_start_month=4)
    return signed


def app_for(token: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["fq_session_token"] = token
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.parametrize("url_path", ["", "login", "signup"])
def test_welcome_log_in_and_sign_up_have_no_language_picker(url_path):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    if url_path:
        open_page(at, url_path)
    assert not at.exception
    assert not language_pickers(at) and not INDIC.search(shown(at))


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_a_person_whose_saved_language_is_hindi_or_gujarati_sees_english_pages(language):
    signed = signed_up("asha@example.com", "Asha Patel", "Asha Stores")
    services().accounts.set_language(signed.principal, language)  # chosen before Phase 8.4: kept, but the interface is English
    at = app_for(signed.token)
    for url_path in ("", "assistant", "money", "settings", "settings-preferences"):
        page = shown(open_page(at, url_path) if url_path else at)
        assert not INDIC.search(page), (url_path, INDIC.findall(page)[:5])
        assert not language_pickers(at), url_path


def test_preferences_explains_the_language_rule_instead_of_offering_a_choice():
    at = app_for(signed_up("ravi@example.com", "Ravi Kumar", "Ravi Traders").token)
    page = shown(open_page(at, "settings-preferences"))
    assert "ForQen is in English. Write to the assistant in English, Hindi or Gujarati and it replies in the same language." in page
    assert not [s for s in at.selectbox if s.key == "fq_set_language"]


def test_hindi_and_gujarati_keep_only_what_the_assistant_and_documents_use():
    kept = review.translated_keys()
    english = review.read_catalog("en")
    for language in ("hi", "gu"):
        assert set(review.read_catalog(language)) == kept, language  # no interface strings; nothing an answer or document needs is missing
    assert {"whatsapp.payslip", "dates.month_1"} <= kept  # documents and answers
    assert "home.money_in_and_out" in english and "home.money_in_and_out" not in kept  # the interface: English only
