"""Provider errors are diagnosable from the log and the answer details: the provider's code and message are kept,
never the API key, the prompt, figures or names. Fake clients and providers only."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from google.genai import errors
from streamlit.testing.v1 import AppTest

from forqen.ai.providers import AIReply, ChatMessage, GeminiProvider, ToolCall
from forqen.ai.resilience import CircuitBreaker, ResilientProvider
from forqen.ai.secrets import SecretFilter, safe_detail
from forqen.app_factory import configure_logging
from forqen.assistant.core import AnswerMode, Assistant
from forqen.config import AIProviderName, AISettings
from forqen.errors import AIProviderError

from .conftest import ScriptedProvider

KEY = "AIzaSyTESTKEY-not-a-real-key-0123456789"
HELLO = [ChatMessage("user", "Hello")]


def gemini_failing_with(exc):
    class Models:
        def generate_content(self, **kwargs):
            raise exc

    return GeminiProvider(AISettings(AIProviderName.GEMINI, "gemini-3.8-flash", "", KEY, 30), client=SimpleNamespace(models=Models()))


def test_the_providers_code_and_message_are_kept_and_logged(caplog):
    deadline = errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                  "message": "Manually set deadline 5s is too short. Minimum allowed deadline is 10s."}})  # fmt: skip
    with caplog.at_level(logging.WARNING), pytest.raises(AIProviderError) as raised:
        gemini_failing_with(deadline).chat(HELLO)
    detail = raised.value.detail
    assert detail == "HTTP 400 INVALID_ARGUMENT: Manually set deadline 5s is too short. Minimum allowed deadline is 10s."
    assert raised.value.kind == "400" and detail in caplog.text and "gemini-3.8-flash" in caplog.text


def test_the_key_and_request_data_never_reach_the_detail_or_the_log(caplog):
    leaky = errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message":
        f"Invalid value \"Sharma Traders paid ₹4,62,008\" at 'contents[0].parts' for https://x.invalid/v1?key={KEY}&alt=json "
        f"(key {KEY})"}})  # fmt: skip
    with caplog.at_level(logging.WARNING), pytest.raises(AIProviderError) as raised:
        gemini_failing_with(leaky).chat(HELLO)
    for text in (raised.value.detail, caplog.text):
        assert KEY not in text and "Sharma" not in text and "4,62,008" not in text
    assert "'contents[0].parts'" in raised.value.detail and "[REDACTED]" in raised.value.detail


def test_any_google_shaped_key_is_removed_and_long_messages_are_cut():
    assert "AIza" not in safe_detail("bad key AIzaSyAnotherKeyThatWasNotConfigured12345")
    assert len(safe_detail("x" * 1000)) == 300


def test_a_long_quota_message_keeps_its_start_and_the_name_of_the_exceeded_quota():
    message = ("HTTP 429 RESOURCE_EXHAUSTED: You exceeded your current quota, please check your plan and billing details. "
               "For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. To monitor "
               "your current usage, head to: https://ai.dev/rate-limit. * Quota exceeded for metric: "
               "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, model: gemini-3.8-flash "
               "Please retry in 37.2s.")  # fmt: skip
    detail = safe_detail(message)
    assert len(detail) <= 300 and " … " in detail
    assert detail.startswith("HTTP 429 RESOURCE_EXHAUSTED: You exceeded your current quota")
    assert "generate_content_free_tier_requests, limit: 20, model: gemini-3.8-flash Please retry in 37.2s." in detail


def test_every_log_record_is_cleaned_whichever_library_wrote_it(caplog):
    configure_logging("INFO", (KEY,))
    root = logging.getLogger()
    assert all(any(isinstance(f, SecretFilter) for f in h.filters) for h in root.handlers)
    caplog.handler.addFilter(SecretFilter((KEY,)))  # pytest's capture handler stands in for the console handler
    with caplog.at_level(logging.INFO):
        logging.getLogger("httpx").info("HTTP Request: POST https://g.invalid/v1?key=%s", KEY)
        logging.getLogger("google_genai").warning("using api key %s", KEY)
    assert KEY not in caplog.text and caplog.text.count("[REDACTED]") == 2


def test_an_answer_that_falls_back_carries_the_detail_and_each_error(registry, finance, seeded):
    class Failing(GeminiProvider):
        def __init__(self):
            super().__init__(AISettings(AIProviderName.GEMINI, "main", "", KEY, 30), client=SimpleNamespace(models=self))

        def generate_content(self, **kwargs):
            raise errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "The model is overloaded."}})

    clock = SimpleNamespace(now=0.0)
    provider = ResilientProvider(Failing(), budget_seconds=60, breaker=CircuitBreaker(clock=lambda: clock.now),
                                 sleep=lambda s: None, clock=lambda: clock.now)  # fmt: skip
    answer = Assistant(provider, registry, clock=finance.today, templates=False).answer(seeded, "How did I do last month?")
    assert answer.mode is AnswerMode.AI_ERROR and answer.results
    assert answer.error_detail == "HTTP 503 UNAVAILABLE: The model is overloaded."
    assert answer.provider_errors == ("503", "503", "503")


def test_a_successful_answer_has_no_error_detail(registry, finance, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    answer = Assistant(ScriptedProvider([plan, AIReply("Fine.")]), registry, clock=finance.today, templates=False).answer(seeded, "How did I do?")
    assert answer.mode is AnswerMode.AI and answer.error_detail == "" and answer.provider_errors == ()


def _error_answer() -> None:
    from types import SimpleNamespace

    from forqen.assistant.core import AnswerMode, AssistantAnswer, ToolResult
    from forqen.config import AIProviderName
    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.assistant import info_icon, info_text, render_answer as _render_answer

    apply_theme()
    answer = AssistantAnswer("How did I do?", "Verified figures.", AnswerMode.AI_ERROR,
                             (ToolResult("finance.get_financial_summary", "Financial summary", "Last month"),),
                             error="Gemini is temporarily unavailable (HTTP 503). Try again shortly.",
                             error_detail="HTTP 503 UNAVAILABLE: The model is overloaded.")  # fmt: skip
    services = SimpleNamespace(ai=SimpleNamespace(external=True, name=AIProviderName.GEMINI))
    _render_answer(answer, services, shared_names=False)
    st.html(info_icon(info_text(answer, services, False)))  # the (i) under the answer


@pytest.mark.slow
def test_the_screen_shows_a_neutral_reason_and_no_provider_details(monkeypatch):
    """The provider's own message and error details stay in the server log and the answer's record (for debugging);
    the screen says plainly that the AI could not answer, without naming the provider or a model (Phase 4.6)."""
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    at = AppTest.from_function(_error_answer, default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    shown = " ".join([c.value for c in at.caption] + [m.value for m in at.markdown])
    assert "Verified figures, AI unavailable" in " ".join(str(h.proto) for h in at.get("html"))
    assert "Gemini" not in shown and "HTTP 503" not in shown and "overloaded" not in shown
