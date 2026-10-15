"""The time budget of one user question, shared by the resilience layer and the providers.

`forqen.ai.resilience` opens a budget for each question; a provider asks `request_timeout()` how long its next request
may take, so a single slow request can never outlast the question's budget. Outside a question the provider's own
timeout applies unchanged.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from typing import Any

from forqen.errors import AIProviderError

_DEADLINE: ContextVar[tuple[float, Callable[[], float]] | None] = ContextVar("forqen_ai_deadline", default=None)
MIN_REQUEST_SECONDS = 1.0  # never send a request with a shorter timeout than this


@contextmanager
def deadline(seconds: float, clock: Callable[[], float] = time.monotonic) -> Iterator[None]:
    """Everything inside must finish within `seconds` (nested deadlines keep the outer, earlier one)."""
    if _DEADLINE.get() is not None:
        yield
        return
    token = _DEADLINE.set((clock() + seconds, clock))
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def remaining() -> float | None:
    """Seconds left in the current question's budget, or None outside a question."""
    current = _DEADLINE.get()
    if current is None:
        return None
    end, clock = current
    return max(0.0, end - clock())


def request_timeout(default: float, minimum: float = MIN_REQUEST_SECONDS) -> float:
    """The timeout for the next request: the provider's own timeout, cut to what is left of the budget, and never
    below `minimum` (the shortest deadline the provider accepts). When less than `minimum` is left there is no time
    for another request: AIProviderError, not marked temporary, so it is neither retried nor sent to a fallback model."""
    left = remaining()
    if left is None:
        return max(minimum, default)
    if left < minimum:
        raise AIProviderError(
            f"There was not enough time left in the limit for a question to ask the AI again (it needs at least "
            f"{minimum:g} seconds), so verified figures are shown.", kind="budget",
            detail=f"Not sent: {left:.1f} s left of the question's budget; the provider needs at least {minimum:g} s.",
        )  # fmt: skip
    return max(minimum, min(default, left))


def parse_retry_after(value: Any) -> float | None:
    """Seconds from a Retry-After header ("30" or an HTTP date) or a Google RetryInfo delay ("30s", "1.5s")."""
    if value is None:
        return None
    text = str(value).strip()
    if match := re.fullmatch(r"(\d+(?:\.\d+)?)s?", text):
        return float(match.group(1))
    try:
        return max(0.0, parsedate_to_datetime(text).timestamp() - time.time())
    except (TypeError, ValueError, IndexError):
        return None


def find_retry_delay(details: Any) -> float | None:
    """The retryDelay of a Google RetryInfo anywhere in an error's details, if present."""
    if isinstance(details, dict):
        if "retryDelay" in details:
            return parse_retry_after(details["retryDelay"])
        values = details.values()
    elif isinstance(details, list | tuple):
        values = details
    else:
        return None
    for value in values:
        if (found := find_retry_delay(value)) is not None:
            return found
    return None


__all__ = ["deadline", "find_retry_delay", "parse_retry_after", "remaining", "request_timeout"]
