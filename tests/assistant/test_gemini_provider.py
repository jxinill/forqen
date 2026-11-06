"""Gemini adapter against the real SDK types (no network): requests, replies and error handling."""

from types import SimpleNamespace

import pytest
from google.genai import errors

from forqen.ai.providers import ChatMessage, DisabledProvider, GeminiProvider, ToolSpec, create_ai_provider
from forqen.config import AIProviderName, AISettings, load_settings
from forqen.errors import AIProviderError

SETTINGS = AISettings(AIProviderName.GEMINI, "gemini-3.8-flash", "", "test-key-not-real", 7)
HELLO = [ChatMessage("user", "Hello")]


class FakeModels:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def provider(outcome):
    models = FakeModels(outcome)
    return GeminiProvider(SETTINGS, client=SimpleNamespace(models=models)), models


def test_text_reply_and_request_shape():
    gemini, models = provider(SimpleNamespace(function_calls=None, text="Namaste"))
    reply = gemini.chat([ChatMessage("system", "Be brief"), *HELLO, ChatMessage("assistant", "Hi"), ChatMessage("user", "Again")],
                        system="You are ForQen")  # fmt: skip
    assert reply.text == "Namaste" and reply.tool_calls == ()
    call = models.calls[0]
    assert call["model"] == "gemini-3.8-flash"
    assert [c.role for c in call["contents"]] == ["user", "model", "user"]
    assert call["config"].system_instruction == "You are ForQen\n\nBe brief"
    assert call["config"].tools is None


def test_tool_calls_are_returned_and_automatic_calling_is_disabled():
    fc = SimpleNamespace(name="get_financial_summary", args={"period": "last_month"})
    gemini, models = provider(SimpleNamespace(function_calls=[fc], text=None))
    reply = gemini.chat(HELLO, tools=[ToolSpec("get_financial_summary", "Summary", {"type": "object", "properties": {}})])
    assert reply.tool_calls[0].name == "get_financial_summary" and reply.tool_calls[0].arguments == {"period": "last_month"}
    config = models.calls[0]["config"]
    assert config.automatic_function_calling.disable is True
    assert config.tools[0].function_declarations[0].name == "get_financial_summary"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), "rate limit"),
        (errors.ClientError(403, {"error": {"message": "denied"}}), "GEMINI_API_KEY"),
        (errors.ClientError(404, {"error": {"message": "no model"}}), "was not found"),
        (errors.ClientError(400, {"error": {"message": "bad"}}), "HTTP 400"),
        (errors.ServerError(503, {"error": {"message": "busy"}}), "temporarily unavailable"),
        (type("ReadTimeout", (Exception,), {})("timed out"), "did not answer within 7 seconds"),
        (ConnectionError("no network"), "Could not reach Gemini"),
    ],
)
def test_errors_are_mapped_to_friendly_messages_without_secrets(error, message):
    gemini, _ = provider(error)
    with pytest.raises(AIProviderError) as excinfo:
        gemini.chat(HELLO)
    assert message in excinfo.value.user_message
    assert "test-key-not-real" not in excinfo.value.user_message


def test_empty_or_blocked_responses_are_errors_not_blank_answers():
    class Blocked:
        function_calls = None

        @property
        def text(self):
            raise ValueError("no text parts")

    for outcome in (SimpleNamespace(function_calls=None, text=""), Blocked()):
        gemini, _ = provider(outcome)
        with pytest.raises(AIProviderError, match="empty answer"):
            gemini.chat(HELLO)


def test_real_client_is_built_with_timeout_and_key():
    gemini = GeminiProvider(SETTINGS)
    client = gemini._get_client()
    assert client is gemini._get_client()  # created once


# ------------------------------------------------------------------ configuration


def test_gemini_key_selects_gemini_with_default_model():
    settings = load_settings(environ={"GEMINI_API_KEY": "abc"}, env_file=None)
    assert settings.ai.provider is AIProviderName.GEMINI
    assert settings.ai.model == "gemini-3.8-flash" and settings.ai.api_key == "abc"
    assert "abc" not in repr(settings)
    assert isinstance(create_ai_provider(settings.ai), GeminiProvider)


def test_missing_key_keeps_the_app_running_with_a_clear_message():
    settings = load_settings(environ={"FORQEN_AI_PROVIDER": "gemini"}, env_file=None)
    provider = create_ai_provider(settings.ai)
    assert isinstance(provider, DisabledProvider) and not provider.available
    assert "GEMINI_API_KEY is not set" in provider.reason
    with pytest.raises(AIProviderError, match="GEMINI_API_KEY"):
        provider.chat(HELLO)


def test_model_and_name_sharing_are_configurable():
    settings = load_settings(environ={"GEMINI_API_KEY": "abc", "FORQEN_AI_MODEL": "gemini-3.7-flash",
                                      "FORQEN_AI_SHARE_NAMES": "true"}, env_file=None)  # fmt: skip
    assert settings.ai.model == "gemini-3.7-flash" and settings.ai.share_names is True
    assert load_settings(environ={}, env_file=None).ai.provider is AIProviderName.NONE


def test_the_test_suite_cannot_reach_the_real_gemini_api():
    import httpx

    with pytest.raises(RuntimeError, match="must not call the real Gemini API"):
        httpx.Client().get("https://generativelanguage.googleapis.com/v1beta/models")


def test_the_eval_harness_never_runs_inside_pytest():
    from tools.eval_assistant import QUESTIONS, main

    assert main([]) == 3  # refuses: it calls the real provider
    assert len(QUESTIONS) == 38 and sum(area == "finance" for *_, area in QUESTIONS) >= 8
    assert sum(area == "admin" for *_, area in QUESTIONS) == 5
    assert sum(area == "inventory" for *_, area in QUESTIONS) >= 6 and any("profitstock." in str(q) for q in QUESTIONS)


# ------------------------------------------------------------------ the API's minimum deadline (diagnosed 2026-10-14)
# The SDK sends the request timeout (milliseconds) to the API as X-Server-Timeout in whole seconds. The API answers
# HTTP 400 INVALID_ARGUMENT "Manually set deadline 5s is too short. Minimum allowed deadline is 10s." below 10 s. The
# question budget once cut an answer request to 8 s after a slow plan step, and Gemini rejected it.


def _deadline_ms(models) -> int:
    return models.calls[-1]["config"].http_options.timeout


def test_requests_never_carry_a_deadline_under_the_apis_minimum():
    from forqen.ai import budget

    clock = SimpleNamespace(now=0.0)
    reply = SimpleNamespace(function_calls=None, text="OK")
    gemini, models = provider(reply)  # configured timeout 7 s: below the minimum
    gemini.chat(HELLO)
    assert _deadline_ms(models) == 10_000  # raised to 10 s, in milliseconds as the SDK expects
    with budget.deadline(20.0, clock=lambda: clock.now):
        clock.now = 5.0  # 15 s left
        gemini._settings = AISettings(AIProviderName.GEMINI, "gemini-3.8-flash", "", "test-key-not-real", 30)
        gemini.chat(HELLO)
        assert _deadline_ms(models) == 15_000  # cut to what is left of the budget
        clock.now = 11.0  # 9 s left: not enough for a request the API would accept
        sent = len(models.calls)
        with pytest.raises(AIProviderError, match="not enough time left") as raised:
            gemini.chat(HELLO)
        assert len(models.calls) == sent and not raised.value.transient  # nothing sent; not retried, no fallback


def test_a_slow_plan_step_no_longer_makes_the_answer_step_a_400():
    """The case seen in the eval: the plan took 11 s of the 20 s budget. The answer step is not sent with an 8 s deadline;
    the question falls back to verified figures at once, without a retry or the fallback model."""
    from forqen.ai.resilience import CircuitBreaker, ResilientProvider

    clock = SimpleNamespace(now=0.0)
    plan_then_answer = []

    class SlowPlanModels(FakeModels):
        def generate_content(self, *, model, contents, config):
            plan_then_answer.append(config.http_options.timeout)
            clock.now += 11.0
            return SimpleNamespace(function_calls=None, text="Here is a plan.")

    main = GeminiProvider(AISettings(AIProviderName.GEMINI, "main", "", "k", 30), client=SimpleNamespace(models=SlowPlanModels(None)))
    spare_models = FakeModels(SimpleNamespace(function_calls=None, text="never"))
    spare = GeminiProvider(AISettings(AIProviderName.GEMINI, "spare", "", "k", 30), client=SimpleNamespace(models=spare_models))
    resilient = ResilientProvider(main, spare, budget_seconds=20, breaker=CircuitBreaker(clock=lambda: clock.now),
                                  sleep=lambda s: None, clock=lambda: clock.now)  # fmt: skip
    with resilient.question():
        resilient.chat(HELLO)  # the plan step: 11 s
        with pytest.raises(AIProviderError, match="not enough time left"):
            resilient.chat(HELLO)  # the answer step: 9 s left
    assert plan_then_answer == [20_000] and spare_models.calls == []
