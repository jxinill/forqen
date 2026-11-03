"""Keeping the assistant responsive when the AI provider has trouble.

`ResilientProvider` wraps the configured provider (and an optional fallback model) behind the same interface:

* Retries. HTTP 429, 500, 503 and 504 and timeouts are tried again, up to 3 attempts in all, waiting 1 s, then 2 s
  (exponential backoff, each wait reduced by up to half at random so many clients do not retry in step). When the
  provider says how long to wait (Retry-After, or Gemini's RetryInfo), that wait is used instead.
* Time budget. A user question gets 20 s in all (FORQEN_AI_TIME_BUDGET_SECONDS): requests are cut to what is left,
  and no retry starts that could not finish in time. When the budget runs out the assistant shows verified figures.
* Hard limit. The budget is a wall-clock limit that does not rely on the provider's own timeout (the SDK's timeout is
  httpx's, which applies to each phase of a request, connect, write and each read, not to the request as a whole, so
  a stalled or trickling connection can run far past it). Each call runs in a worker thread and is abandoned when the
  budget runs out: its late result is discarded, it never touches the question's record or the circuit breaker, and
  at most MAX_ABANDONED_CALLS abandoned calls may still be running; beyond that, no new call is started (verified
  figures are shown straight away) until one finishes.
* Fallback model. When the main model still fails after its retries (a temporary error, or the model is not found),
  FORQEN_AI_FALLBACK_MODEL is tried once, within the same budget.
* Circuit breaker. After 3 failed questions in a row, AI calls are skipped for 2 minutes and questions go straight
  to verified figures, so nobody waits through an outage. The next question after the pause tries the AI again.

It only decides when and where to send a request. What is sent, and every check on what comes back (grounding,
privacy, leak check), stays with the assistant and applies to every model alike.
"""

from __future__ import annotations

import contextvars
import logging
import random
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from forqen.ai.budget import MIN_REQUEST_SECONDS, deadline, remaining
from forqen.ai.providers import AIProvider, AIReply, ChatMessage, QuestionScope, ToolSpec
from forqen.errors import AIProviderError

logger = logging.getLogger(__name__)

_SCOPE: ContextVar[QuestionScope | None] = ContextVar("forqen_ai_question", default=None)
MAX_ABANDONED_CALLS = 4  # abandoned calls still running (threads cannot be stopped, only left to finish)


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3  # in all, including the first
    base_delay: float = 1.0  # seconds before the 2nd attempt; doubles each time
    max_delay: float = 8.0
    jitter: float = 0.5  # each wait is reduced by up to this share, at random

    def delay(self, attempt: int, retry_after: float | None, rnd: Callable[[], float]) -> float:
        """Seconds to wait after failed attempt number `attempt` (1-based)."""
        if retry_after is not None:
            return retry_after
        backoff = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
        return backoff * (1 - self.jitter * rnd())


class CircuitBreaker:
    """Opens after `failures` failed questions in a row; stays open for `cooldown` seconds."""

    def __init__(self, failures: int = 3, cooldown: float = 120.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.failures, self.cooldown, self._clock = failures, cooldown, clock
        self._consecutive = 0
        self._open_until: float | None = None
        self._lock = threading.Lock()  # Streamlit serves several sessions from one process

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._open_until is not None and self._clock() >= self._open_until:
                self._open_until = None  # cooled down: the next question may try again
                self._consecutive = self.failures - 1  # one more failure reopens it at once
            return self._open_until is not None

    def seconds_left(self) -> float:
        with self._lock:
            return 0.0 if self._open_until is None else max(0.0, self._open_until - self._clock())

    def record(self, *, failed: bool) -> None:
        with self._lock:
            if not failed:
                self._consecutive, self._open_until = 0, None
                return
            self._consecutive += 1
            if self._consecutive >= self.failures:
                self._open_until = self._clock() + self.cooldown
                logger.warning("AI paused for %.0f s after %d failed questions in a row.", self.cooldown, self._consecutive)


class ResilientProvider(AIProvider):
    def __init__(
        self,
        primary: AIProvider,
        fallback: AIProvider | None = None,
        *,
        policy: RetryPolicy = RetryPolicy(),
        budget_seconds: float = 20.0,
        breaker: CircuitBreaker | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rnd: Callable[[], float] = random.random,
    ) -> None:
        self.primary, self.fallback = primary, fallback
        self.policy, self.budget_seconds = policy, budget_seconds
        self.breaker = breaker or CircuitBreaker(clock=clock)
        self._sleep, self._clock, self._rnd = sleep, clock, rnd
        self._abandoned = 0  # calls abandoned at the budget's end that are still running
        self._abandoned_lock = threading.Lock()

    @property
    def abandoned_calls(self) -> int:
        with self._abandoned_lock:
            return self._abandoned

    # Same identity as the main provider: name, model, label, availability, where data goes.
    @property
    def name(self):  # type: ignore[override]
        return self.primary.name

    @property
    def model(self) -> str:  # type: ignore[override]
        return self.primary.model

    @property
    def external(self) -> bool:  # type: ignore[override]
        return self.primary.external or bool(self.fallback and self.fallback.external)

    @property
    def available(self) -> bool:
        return self.primary.available

    @property
    def reason(self) -> str:
        return getattr(self.primary, "reason", "")

    # ------------------------------------------------------------------ one user question

    @contextmanager
    def question(self, budget_seconds: float | None = None) -> Iterator[QuestionScope]:
        """The calls for one user question: one time budget, and one success or failure for the circuit breaker."""
        if (scope := _SCOPE.get()) is not None:  # already inside a question
            yield scope
            return
        scope = QuestionScope()
        token = _SCOPE.set(scope)
        try:
            with deadline(budget_seconds or self.budget_seconds, self._clock):
                yield scope
        finally:
            _SCOPE.reset(token)
            if scope.models:  # only questions that reached a model count (one refused by the open breaker does not)
                self.breaker.record(failed=scope.failed)

    def chat(self, messages: Sequence[ChatMessage], *, system: str = "", tools: Sequence[ToolSpec] = (),
             json_mode: bool = False) -> AIReply:  # fmt: skip
        if _SCOPE.get() is None:  # a call outside a question is a question of its own
            with self.question():
                return self.chat(messages, system=system, tools=tools, json_mode=json_mode)
        scope = _SCOPE.get()
        try:
            return self._chat(scope, messages, system, tools, json_mode)
        except AIProviderError as exc:
            scope.failed = True
            scope.error_detail = exc.detail or exc.user_message
            raise

    def _chat(self, scope: QuestionScope, messages, system, tools, json_mode) -> AIReply:
        if self.breaker.is_open:
            scope.errors.append("paused")
            raise AIProviderError(
                f"The AI is paused for {self.breaker.seconds_left():.0f} more seconds after several failed requests in a "
                "row, so verified figures are shown straight away.", kind="paused",
                detail="Not sent: circuit breaker open after consecutive failed questions.",
            )  # fmt: skip
        try:
            return self._with_retries(scope, self.primary, messages, system, tools, json_mode, self.policy.attempts)
        except AIProviderError as exc:
            if self.fallback is None or not (exc.transient or exc.status == 404):
                raise
            if (remaining() or 0) <= 0:
                raise
            logger.warning("Main AI model %s failed (%s); trying fallback model %s once.",
                           self.primary.model, exc.status or "timeout", self.fallback.model)  # fmt: skip
            return self._with_retries(scope, self.fallback, messages, system, tools, json_mode, attempts=1)

    def _with_retries(self, scope, provider: AIProvider, messages, system, tools, json_mode, attempts: int) -> AIReply:
        for attempt in range(1, attempts + 1):
            if self.abandoned_calls >= MAX_ABANDONED_CALLS:  # checked before anything is sent: no model is recorded
                scope.errors.append("busy")
                raise AIProviderError(
                    "Earlier AI requests are still running after their time ran out, so verified figures are shown "
                    "straight away.", kind="busy",
                    detail=f"Not sent: {MAX_ABANDONED_CALLS} abandoned AI requests are still running.",
                )  # fmt: skip
            if provider.model not in scope.models:
                scope.models.append(provider.model)
            try:
                reply = self._call_within_budget(provider, messages, system, tools, json_mode)
                return replace(reply, model=reply.model or provider.model)
            except AIProviderError as exc:
                scope.errors.append(exc.kind)
                if not exc.transient or attempt == attempts:
                    raise
                wait = self.policy.delay(attempt, exc.retry_after, self._rnd)
                left = remaining()
                # A wait is only worth it if the request after it still fits in the budget (Gemini needs at least
                # 10 s). If not, give up on this model now: the error is temporary, so the fallback model (with its
                # own quota) is tried straight away instead of after a wait that could not end in an answer.
                needed = wait + getattr(provider, "MIN_DEADLINE_SECONDS", MIN_REQUEST_SECONDS)
                if left is not None and needed > left:
                    skipped = "asked to wait" if exc.status == 429 else "would wait"
                    raise AIProviderError(
                        f"The AI did not answer within the {self.budget_seconds:g}-second limit for a question, so verified "
                        "figures are shown.", status=exc.status, timeout=True, kind="skipped_wait",
                        detail=f"{exc.detail or exc.kind}; {skipped} {wait:.0f} s with {left:.0f} s left of the "
                               f"{self.budget_seconds:g} s budget, so the wait was skipped",
                    ) from None  # fmt: skip
                logger.info("AI request failed (%s); retrying in %.1f s (attempt %d of %d).",
                            exc.status or "timeout", wait, attempt + 1, attempts)  # fmt: skip
                self._sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover

    def _call_within_budget(self, provider: AIProvider, messages, system, tools, json_mode) -> AIReply:
        """provider.chat, abandoned when the question's budget runs out (a wall-clock limit, whatever the provider's own
        timeout does). The worker runs in a copy of this context (it sees the budget, so its own request timeout is
        still cut to it) and only ever writes to its own `box`, which nobody reads once the call is abandoned."""
        left = remaining()
        if left is None:  # outside a question there is no budget to enforce
            return provider.chat(messages, system=system, tools=tools, json_mode=json_mode)
        box: dict = {}
        done = threading.Event()
        context = contextvars.copy_context()

        def work() -> None:
            try:
                box["reply"] = context.run(provider.chat, messages, system=system, tools=tools, json_mode=json_mode)
            except BaseException as exc:  # handed to the waiting caller, or dropped if it gave up
                box["error"] = exc
            finally:
                with self._abandoned_lock:
                    done.set()
                    if box.get("abandoned"):
                        self._abandoned -= 1
                        logger.info("An abandoned AI request to %s finished after the budget; its result was discarded.",
                                    provider.model)  # fmt: skip

        threading.Thread(target=contextvars.copy_context().run, args=(work,), name=f"forqen-ai-{provider.model}", daemon=True).start()
        done.wait(left)
        with self._abandoned_lock:
            if not done.is_set():
                box["abandoned"] = True
                self._abandoned += 1
                error = AIProviderError(
                    f"The AI did not answer within the {self.budget_seconds:g}-second limit for a question, so verified "
                    "figures are shown.", timeout=True, kind="abandoned",
                    detail=f"Abandoned after {left:.1f} s: the request was still running when the question's "
                           f"{self.budget_seconds:g} s budget ran out.",
                )  # fmt: skip
                error.transient = False  # no time is left for a retry or the fallback model
                logger.warning("AI request to %s abandoned at the end of the %g s budget.", provider.model, self.budget_seconds)
                raise error
        if "error" in box:
            raise box["error"]
        return box["reply"]




def create_resilient_provider(settings) -> AIProvider:
    """The app's AI provider: the configured one with retries, a time budget per question, the optional fallback model
    and a circuit breaker. Without a working provider (none configured, or no key) it is returned as it is."""
    from dataclasses import replace as replace_settings

    from forqen.ai.providers import create_ai_provider

    primary = create_ai_provider(settings)
    if not primary.available:
        return primary
    fallback = None
    if settings.fallback_model and settings.fallback_model != settings.model:
        fallback = create_ai_provider(replace_settings(settings, model=settings.fallback_model))
    return ResilientProvider(primary, fallback, budget_seconds=settings.time_budget_seconds,
                             breaker=CircuitBreaker(settings.breaker_failures, settings.breaker_cooldown_seconds))  # fmt: skip


__all__ = ["MAX_ABANDONED_CALLS", "CircuitBreaker", "ResilientProvider", "RetryPolicy", "create_resilient_provider"]
