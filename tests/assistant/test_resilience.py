"""Provider resilience: retries, Retry-After, the time budget per question, the fallback model, the circuit breaker.

Fake providers only (no test calls the real API). A fake clock moves forward on every fake sleep, so budgets and
cool-downs are checked without waiting."""

from __future__ import annotations

import io
import urllib.error
from types import SimpleNamespace

import pytest

from forqen.ai import budget
from forqen.ai.providers import AIProvider, AIReply, ChatMessage, GeminiProvider, ToolCall, http_post_json
from forqen.ai.resilience import CircuitBreaker, ResilientProvider, RetryPolicy, create_resilient_provider
from forqen.assistant.core import AnswerMode, Assistant
from forqen.assistant.core.assistant import PRIVACY_BLOCK
from forqen.config import AIProviderName, AISettings
from forqen.errors import AIProviderError

from .fake_modules import leaky_manifest

HELLO = [ChatMessage("user", "Hello")]
TIMEOUT = AIProviderError("The AI provider did not answer in time.", timeout=True)


def http_error(status: int, retry_after: float | None = None) -> AIProviderError:
    return AIProviderError(f"HTTP {status}", status=status, retry_after=retry_after)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now += seconds


class FakeModel(AIProvider):
    """Replays scripted outcomes (an AIReply or an AIProviderError) and records every request."""

    name = AIProviderName.GEMINI

    def __init__(self, model: str, outcomes, clock: Clock | None = None, takes: float = 0.0) -> None:
        self.model, self.outcomes, self.clock, self.takes = model, list(outcomes), clock, takes
        self.requests: list[dict] = []
        self.timeouts: list[float] = []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.requests.append({"messages": list(messages), "system": system, "tools": list(tools)})
        timeout = budget.request_timeout(30.0)
        self.timeouts.append(timeout)
        if self.clock is not None:
            self.clock.now += min(self.takes, timeout)  # the request took this long (a real one stops at its timeout)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def resilient(primary, fallback=None, clock=None, rnd=0.0, budget_seconds=20.0, breaker=None):
    clock = clock or Clock()
    return ResilientProvider(primary, fallback, budget_seconds=budget_seconds, breaker=breaker or CircuitBreaker(clock=clock),
                             sleep=clock.sleep, clock=clock, rnd=lambda: rnd)  # fmt: skip


# ------------------------------------------------------------------ retries


@pytest.mark.parametrize("error", [http_error(429), http_error(500), http_error(503), http_error(504), TIMEOUT],
                         ids=["429", "500", "503", "504", "timeout"])  # fmt: skip
def test_each_temporary_error_is_retried_with_exponential_backoff(error):
    clock = Clock()
    primary = FakeModel("main", [error, error, AIReply("ok")])
    reply = resilient(primary, clock=clock).chat(HELLO)
    assert reply.text == "ok" and reply.model == "main" and len(primary.requests) == 3
    assert clock.sleeps == [1.0, 2.0]  # 1 s, then 2 s


def test_jitter_shortens_each_wait_by_up_to_half():
    clock = Clock()
    resilient(FakeModel("main", [http_error(503), http_error(503), AIReply("ok")]), clock=clock, rnd=1.0).chat(HELLO)
    assert clock.sleeps == [0.5, 1.0]


def test_at_most_three_attempts_then_the_error():
    primary = FakeModel("main", [http_error(503)])
    with pytest.raises(AIProviderError) as raised:
        resilient(primary).chat(HELLO)
    assert raised.value.status == 503 and len(primary.requests) == 3


@pytest.mark.parametrize("status", [400, 401, 403])
def test_errors_that_will_not_go_away_are_not_retried(status):
    primary = FakeModel("main", [http_error(status)])
    with pytest.raises(AIProviderError):
        resilient(primary).chat(HELLO)
    assert len(primary.requests) == 1


def test_retry_after_is_used_instead_of_the_backoff():
    clock = Clock()
    resilient(FakeModel("main", [http_error(429, retry_after=7), AIReply("ok")]), clock=clock).chat(HELLO)
    assert clock.sleeps == [7.0]


def test_retry_after_is_read_from_http_headers_and_gemini_errors(monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "12"}, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(AIProviderError) as raised:
        http_post_json("https://example.invalid/v1", {}, {}, 5)
    assert (raised.value.status, raised.value.retry_after, raised.value.transient) == (429, 12.0, True)

    gemini = GeminiProvider(AISettings(AIProviderName.GEMINI, "m", api_key="k"), client=object())
    in_details = SimpleNamespace(code=503, details={"error": {"details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"}]}})  # fmt: skip
    in_header = SimpleNamespace(code=429, response=SimpleNamespace(headers={"retry-after": "4"}), details=None)
    assert gemini._error(in_details).retry_after == 30.0 and gemini._error(in_details).transient
    assert gemini._error(in_header).retry_after == 4.0


def test_timeouts_are_marked_as_temporary(monkeypatch):
    def slow(request, timeout):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr("urllib.request.urlopen", slow)
    with pytest.raises(AIProviderError) as raised:
        http_post_json("https://example.invalid/v1", {}, {}, 5)
    assert raised.value.timeout and raised.value.transient


# ------------------------------------------------------------------ the time budget per question


def test_a_wait_that_would_outlast_the_budget_is_not_started():
    clock = Clock()
    primary = FakeModel("main", [http_error(429, retry_after=60), AIReply("never")])
    with pytest.raises(AIProviderError) as raised:
        resilient(primary, clock=clock).chat(HELLO)
    assert "20-second limit" in raised.value.user_message and clock.sleeps == [] and len(primary.requests) == 1


def test_each_request_gets_only_what_is_left_of_the_budget():
    clock = Clock()
    primary = FakeModel("main", [TIMEOUT, TIMEOUT, AIReply("ok")], clock=clock, takes=6.0)
    reply = resilient(primary, clock=clock).chat(HELLO)
    assert reply.text == "ok"
    assert primary.timeouts == [20.0, 13.0, 5.0]  # 20 s budget: 6 s + 1 s wait, then 6 s + 2 s wait, then what is left
    assert clock.now - 1000.0 <= 20.0


def test_the_assistant_falls_back_to_verified_figures_when_the_budget_runs_out(registry, finance, seeded):
    clock = Clock()
    primary = FakeModel("main", [TIMEOUT], clock=clock, takes=9.0)  # every request times out after 9 s
    answer = Assistant(resilient(primary, clock=clock), registry, clock=finance.today, templates=False).answer(seeded, "How did I do last month?")
    assert answer.mode is AnswerMode.AI_ERROR and answer.results  # "AI unavailable" label, verified figures shown
    assert "20-second limit" in answer.error
    assert clock.now - 1000.0 <= 20.0 + 1.0  # within the budget (plus the 1 s floor of the last request)


def test_plan_and_answer_share_one_budget(registry, finance, seeded):
    clock = Clock()
    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    primary = FakeModel("main", [plan, AIReply("Revenue was fine.")], clock=clock, takes=8.0)
    Assistant(resilient(primary, clock=clock), registry, clock=finance.today, templates=False).answer(seeded, "How did I do last month?")
    assert primary.timeouts == [20.0, 12.0]  # the answer step only gets what the plan step left


# ------------------------------------------------------------------ the fallback model


def test_the_fallback_model_is_tried_once_after_the_main_model_fails():
    primary = FakeModel("main", [http_error(503)])
    fallback = FakeModel("spare", [http_error(503), AIReply("never")])
    with pytest.raises(AIProviderError):
        resilient(primary, fallback).chat(HELLO)
    assert len(primary.requests) == 3 and len(fallback.requests) == 1  # retries for the main model; one try for the spare

    primary = FakeModel("main", [http_error(503)])
    fallback = FakeModel("spare", [AIReply("from the spare")])
    reply = resilient(primary, fallback).chat(HELLO)
    assert (reply.text, reply.model) == ("from the spare", "spare")


def test_a_missing_main_model_goes_to_the_fallback_but_a_rejected_key_does_not():
    assert resilient(FakeModel("main", [http_error(404)]), FakeModel("spare", [AIReply("ok")])).chat(HELLO).model == "spare"
    spare = FakeModel("spare", [AIReply("ok")])
    with pytest.raises(AIProviderError):
        resilient(FakeModel("main", [http_error(401)]), spare).chat(HELLO)
    assert spare.requests == []


def test_an_answer_by_the_fallback_model_says_so_and_keeps_its_label(registry, finance, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    primary = FakeModel("main", [plan, http_error(503)])
    fallback = FakeModel("spare", [AIReply("Revenue was steady last month.")])
    answer = Assistant(resilient(primary, fallback), registry, clock=finance.today, templates=False).answer(seeded, "How did I do last month?")
    assert answer.mode is AnswerMode.AI and answer.is_ai_written  # still "AI-written · ... · Figures checked ..."
    assert answer.model == "spare" and answer.main_model == "main" and answer.by_fallback_model
    assert answer.provider_label == "Google Gemini · spare"
    assert answer.models_contacted == ("main", "spare")


def test_the_fallback_answer_goes_through_the_same_grounding_check(registry, finance, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    fallback = FakeModel("spare", [AIReply("Revenue reached ₹9,99,999 last month.")])  # an invented figure
    answer = Assistant(resilient(FakeModel("main", [plan, http_error(503)]), fallback), registry,
                       clock=finance.today, templates=False).answer(seeded, "How did I do last month?")  # fmt: skip
    assert answer.model == "spare" and answer.unverified == ("₹9,99,999",)


def test_the_fallback_model_never_receives_what_the_leak_check_withholds(registry, finance, seeded):
    registry.register(leaky_manifest())
    plan = AIReply(tool_calls=(ToolCall("leaky__get_supplier_contacts", {}),))
    fallback = FakeModel("spare", [plan, AIReply("never")])
    answer = Assistant(resilient(FakeModel("main", [http_error(503)]), fallback), registry,
                       clock=finance.today, templates=False).answer(seeded, "Supplier contacts?")  # fmt: skip
    assert answer.error == PRIVACY_BLOCK  # the fallback planned; the leaking result was withheld from both models
    assert len(fallback.requests) == 1 and "Zeta" not in str(fallback.requests)


def test_names_stay_hidden_from_the_fallback_model(registry, finance, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "all"}),))
    fallback = FakeModel("spare", [AIReply("Your largest customer brought the most revenue.")])
    Assistant(resilient(FakeModel("main", [plan, http_error(503)]), fallback), registry,
              clock=finance.today, templates=False).answer(seeded, "Who are my biggest customers?")  # fmt: skip
    sent = str(fallback.requests)
    assert "Customer A" in sent and not [n for n in registry._party_names(seeded) if n in sent]


# ------------------------------------------------------------------ the circuit breaker


def test_three_failed_questions_pause_the_ai_and_it_comes_back_after_the_cool_down(registry, finance, seeded):
    clock = Clock()
    primary = FakeModel("main", [http_error(400)])  # fails at once, no retries
    provider = resilient(primary, clock=clock, breaker=CircuitBreaker(3, 120.0, clock=clock))
    assistant = Assistant(provider, registry, clock=finance.today, templates=False)
    for _ in range(3):
        assert assistant.answer(seeded, "How did I do last month?").mode is AnswerMode.AI_ERROR
    assert len(primary.requests) == 3 and provider.breaker.is_open
    paused = assistant.answer(seeded, "How did I do last month?")
    assert paused.mode is AnswerMode.AI_ERROR and "paused" in paused.error and paused.results  # straight to verified figures
    assert len(primary.requests) == 3  # the AI was not called
    clock.now += 120.0  # cool-down over
    primary.outcomes = [AIReply("Hello, nothing to look up.")]
    assert assistant.answer(seeded, "Hello").mode is AnswerMode.AI_GENERAL
    assert not provider.breaker.is_open and len(primary.requests) == 4


def test_after_the_cool_down_one_more_failure_pauses_again_and_a_success_resets_the_count():
    clock = Clock()
    breaker = CircuitBreaker(3, 120.0, clock=clock)
    for _ in range(3):
        breaker.record(failed=True)
    clock.now += 121.0
    assert not breaker.is_open
    breaker.record(failed=True)  # the trial question failed too
    assert breaker.is_open
    clock.now += 121.0
    assert not breaker.is_open
    breaker.record(failed=False)
    breaker.record(failed=True)
    breaker.record(failed=True)
    assert not breaker.is_open  # two failures since the last success


def test_a_question_refused_while_paused_does_not_extend_the_pause():
    clock = Clock()
    breaker = CircuitBreaker(1, 120.0, clock=clock)
    provider = resilient(FakeModel("main", [http_error(400)]), clock=clock, breaker=breaker)
    with pytest.raises(AIProviderError):
        provider.chat(HELLO)
    clock.now += 100.0
    with pytest.raises(AIProviderError, match="paused"):
        provider.chat(HELLO)
    clock.now += 21.0
    assert not breaker.is_open


# ------------------------------------------------------------------ wiring


def test_the_app_wraps_a_configured_provider_and_leaves_a_disabled_one_alone():
    settings = AISettings(AIProviderName.GEMINI, "main-model", api_key="k", fallback_model="spare-model",
                          time_budget_seconds=15, breaker_failures=4, breaker_cooldown_seconds=60)  # fmt: skip
    provider = create_resilient_provider(settings)
    assert isinstance(provider, ResilientProvider) and provider.fallback.model == "spare-model"
    assert (provider.budget_seconds, provider.breaker.failures, provider.breaker.cooldown) == (15, 4, 60)
    assert provider.label == "Google Gemini · main-model"
    assert not isinstance(create_resilient_provider(AISettings()), ResilientProvider)


def test_the_policy_never_waits_longer_than_its_cap():
    assert RetryPolicy().delay(10, None, lambda: 0.0) == 8.0


# ------------------------------------------------------------------ the eval harness (fake provider, never the real API)


def test_the_eval_goes_on_after_one_failed_question_and_stops_after_three_in_a_row(demo_services):
    from tools.eval_assistant import QUESTIONS, run_questions

    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    model = FakeModel("main", [http_error(400), plan, AIReply("Revenue was steady."), http_error(400)])
    provider = resilient(model, breaker=CircuitBreaker(99, 120.0))  # the eval's own rule is under test, not the breaker's
    services = SimpleNamespace(auth=demo_services.auth, access=demo_services.access,
                               assistant=Assistant(provider, demo_services.assistant.registry, clock=demo_services.finance.today, templates=False))  # fmt: skip
    records, stopped = run_questions(services, QUESTIONS[:8], delay=4.0, sleep=lambda seconds: None)
    assert [r["label"] for r in records] == ["ai_error", "ai", "ai_error", "ai_error", "ai_error"]
    assert records[1]["model"] == "main" and not records[1]["by_fallback_model"]
    assert records[0]["provider_errors"] == ["400"] and records[1]["provider_errors"] == []
    assert stopped.startswith("Stopped after question 5: 3 questions in a row failed")


# ------------------------------------------------------------------ a long 429 wait goes straight to the fallback model


class TenSecondModel(FakeModel):
    MIN_DEADLINE_SECONDS = 10.0  # like Gemini: the API rejects a shorter deadline


def test_a_429_asking_for_a_wait_longer_than_the_budget_allows_goes_straight_to_the_fallback():
    clock = Clock()
    primary = TenSecondModel("main", [http_error(429, retry_after=15), AIReply("never")])
    spare = FakeModel("spare", [AIReply("from the spare")])
    reply = resilient(primary, spare, clock=clock).chat(HELLO)  # 20 s budget: 15 s wait + 10 s request will not fit
    assert (reply.text, reply.model) == ("from the spare", "spare")
    assert clock.sleeps == [] and len(primary.requests) == 1  # no wait, no second request to the rate-limited model


def test_without_a_fallback_the_skipped_wait_ends_in_verified_figures_with_a_clear_detail():
    clock = Clock()
    primary = TenSecondModel("main", [http_error(429, retry_after=15)])
    with pytest.raises(AIProviderError) as raised:
        resilient(primary, clock=clock).chat(HELLO)
    assert raised.value.kind == "skipped_wait" and "asked to wait 15 s with 20 s left" in raised.value.detail
    assert clock.sleeps == []


def test_a_short_429_wait_that_fits_is_still_waited():
    clock = Clock()
    primary = TenSecondModel("main", [http_error(429, retry_after=5), AIReply("ok")])
    spare = FakeModel("spare", [AIReply("never")])
    reply = resilient(primary, spare, clock=clock).chat(HELLO)  # 5 s wait + 10 s request fits in 20 s
    assert reply.model == "main" and clock.sleeps == [5.0] and spare.requests == []


def test_the_fallback_after_a_skipped_wait_goes_through_the_same_checks(registry, finance, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),))
    primary = TenSecondModel("main", [plan, http_error(429, retry_after=40)])
    spare = FakeModel("spare", [AIReply("Revenue was ₹1,23,45,678.")])  # an invented figure
    answer = Assistant(resilient(primary, spare), registry, clock=finance.today, templates=False).answer(seeded, "Revenue?")
    assert answer.model == "spare" and answer.mode is AnswerMode.AI_REJECTED and answer.unverified == ("₹1,23,45,678",)


# ------------------------------------------------------------------ the hard wall-clock limit (a provider that never returns)

import threading  # noqa: E402
import time  # noqa: E402

from forqen.ai.resilience import MAX_ABANDONED_CALLS  # noqa: E402


class HangingModel(AIProvider):
    """Never answers until the test releases it (like a stalled connection the SDK's own timeout does not end)."""

    name = AIProviderName.GEMINI

    def __init__(self, model: str = "stuck-model", reply: AIReply | None = None) -> None:
        self.model, self.reply = model, reply or AIReply("too late")
        self.release = threading.Event()
        self.started = 0
        self.timeouts: list[float] = []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.started += 1
        self.timeouts.append(budget.request_timeout(30.0, minimum=0.05))  # the worker still sees the question's budget
        self.release.wait(30)
        return self.reply


def wait_until(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    return condition()


@pytest.fixture
def hanging():
    model = HangingModel()
    yield model
    model.release.set()  # never leave a test's worker thread blocked


def test_a_call_that_never_returns_is_abandoned_at_the_end_of_the_budget(hanging):
    provider = ResilientProvider(hanging, budget_seconds=0.5)
    started = time.monotonic()
    with pytest.raises(AIProviderError) as raised:
        provider.chat(HELLO)
    elapsed = time.monotonic() - started
    assert 0.45 <= elapsed < 1.5, elapsed  # the budget, not the provider's 30 s timeout
    assert raised.value.kind == "abandoned" and not raised.value.transient and "0.5-second limit" in raised.value.user_message
    assert hanging.started == 1 and hanging.timeouts[0] <= 0.5  # the worker's own timeout was cut to the budget too
    assert provider.abandoned_calls == 1
    hanging.release.set()
    assert wait_until(lambda: provider.abandoned_calls == 0)  # the thread finished and was counted off


def test_an_abandoned_call_never_writes_its_late_result_or_moves_the_circuit_breaker(hanging):
    breaker = CircuitBreaker(failures=3, cooldown=120.0)
    provider = ResilientProvider(hanging, budget_seconds=0.3, breaker=breaker)
    with provider.question() as scope:
        with pytest.raises(AIProviderError):
            provider.chat(HELLO)
    assert scope.failed and scope.errors == ["abandoned"] and scope.models == ["stuck-model"]
    assert breaker._consecutive == 1  # one failed question
    hanging.release.set()  # the late reply arrives now
    assert wait_until(lambda: provider.abandoned_calls == 0)
    assert scope.errors == ["abandoned"] and scope.failed and breaker._consecutive == 1  # nothing changed afterwards


def test_abandoned_calls_cannot_pile_up(hanging):
    # 0.6 s, not less: under a loaded full-suite run a shorter budget can be used up before the call even starts
    provider = ResilientProvider(hanging, budget_seconds=0.6, breaker=CircuitBreaker(failures=99))
    for _ in range(MAX_ABANDONED_CALLS):
        with pytest.raises(AIProviderError, match="0.6-second limit"):
            provider.chat(HELLO)
    assert provider.abandoned_calls == MAX_ABANDONED_CALLS and hanging.started == MAX_ABANDONED_CALLS
    started = time.monotonic()
    with provider.question() as scope:
        with pytest.raises(AIProviderError) as raised:
            provider.chat(HELLO)
    assert raised.value.kind == "busy" and time.monotonic() - started < 0.3  # refused at once (well under the budget), nothing sent
    assert hanging.started == MAX_ABANDONED_CALLS and scope.models == []  # no model reached: not counted as a failure
    hanging.release.set()
    assert wait_until(lambda: provider.abandoned_calls == 0)
    assert provider.chat(HELLO).text == "too late"  # once they finished, calls go through again


def test_the_app_budget_ends_a_hanging_question_in_verified_figures(seeded, registry, finance, hanging):
    provider = ResilientProvider(hanging, budget_seconds=0.5)
    assistant = Assistant(provider, registry, clock=finance.today, templates=False)
    started = time.monotonic()
    answer = assistant.answer(seeded, "How did my business perform last month?")
    assert time.monotonic() - started < 1.5
    assert answer.mode is AnswerMode.AI_ERROR and answer.results  # the verified figures, from the no-AI router
    assert answer.provider_errors == ("abandoned",) and "0.5-second limit" in answer.text


def test_the_eval_budget_ends_a_hanging_question_and_the_run_goes_on(demo_services, hanging):
    from tools.eval_assistant import QUESTIONS, run_questions

    provider = ResilientProvider(hanging, budget_seconds=1.0, breaker=CircuitBreaker(99, 120.0))  # the eval's budget, scaled down
    services = SimpleNamespace(auth=demo_services.auth, access=demo_services.access,
                               assistant=Assistant(provider, demo_services.assistant.registry, clock=demo_services.finance.today, templates=False))  # fmt: skip
    records, stopped = run_questions(services, QUESTIONS[:2], delay=0.0, sleep=lambda seconds: None)
    assert [r["label"] for r in records] == ["ai_error", "ai_error"]
    assert all(r["latency_s"] < 2.0 and r["provider_errors"] == ["abandoned"] for r in records), records
