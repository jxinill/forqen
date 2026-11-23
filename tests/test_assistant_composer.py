"""Phase 8.4: the Assistant like Claude (Shell.dc.html): one composer, its two states, and nothing under it."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")
CHIPS = ["Who owes me money?", "What is running low?", "Will cash run short?", "Sales this month"]


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "composer.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def assistant() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == "assistant")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def html(at: AppTest) -> str:
    return "\n".join(getattr(h.proto, "body", "") for h in at.get("html"))


def chips(at: AppTest) -> list[str]:
    return [b.label for b in at.button if str(b.key or "").startswith("fq_assistant_chip_")]


def test_a_new_chat_has_one_composer_the_greeting_four_chips_and_the_language_line():
    at = assistant()
    assert len(at.chat_input) == 1 and at.chat_input[0].placeholder == "Ask about your money, sales, stock or team"
    page = html(at)
    assert 'class="fq-newchat-title"' in page and "Good " in page and "Asha" in page  # the greeting with the mark
    assert chips(at) == CHIPS and not any(label.endswith(".") for label in chips(at))  # no full stops
    assert "You can write in English, Hindi or Gujarati." in page
    assert "New chat" not in [b.label for b in at.button]  # nothing to start over yet
    assert "Every figure is calculated" not in page  # the note belongs to the pinned composer only


def test_in_a_conversation_the_composer_is_pinned_with_the_note_and_new_chat_starts_over():
    at = assistant()
    next(b for b in at.button if b.label == CHIPS[0]).click().run()
    assert not at.exception
    page = html(at)
    assert len(at.chat_input) == 1 and at.chat_input[0].placeholder == "Reply to ForQen"
    assert page.count('class="fq-user-bubble"') == 1 and 'class="fq-answer-mark"' in page
    assert "Every figure is calculated from your records. The AI only explains." in page  # shown under the composer
    assert not chips(at) and "Show the numbers" in [b.label for b in at.button]
    next(b for b in at.button if b.label == "New chat").click().run()
    assert chips(at) == CHIPS and 'class="fq-user-bubble"' not in html(at)
