"""Application error types.

Every error carries a `user_message` that is safe to show in the UI: it never contains
stack traces, SQL, file contents or secrets.
"""

from __future__ import annotations


class ForqenError(Exception):
    """Base class for expected, user-presentable errors."""

    default_message = "Something went wrong. Please try again."

    def __init__(self, message: str | None = None) -> None:
        self.user_message = message or self.default_message
        super().__init__(self.user_message)


class ConfigurationError(ForqenError):
    default_message = "Forqen is not configured correctly."


class ValidationError(ForqenError):
    default_message = "Some of the values entered are not valid."


class PossibleDuplicate(ValidationError):
    """A record typed in by hand looks like one already saved; it is saved only if the person confirms."""

    default_message = "This looks like a record that is already saved."


class NotFoundError(ForqenError):
    default_message = "The requested record was not found."


class PermissionDeniedError(ForqenError):
    default_message = "You do not have permission to do that."


class DatabaseError(ForqenError):
    default_message = "The database could not complete the request."


# HTTP statuses worth retrying: rate limited (429) and temporary server trouble (500, 503, 504).
RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 503, 504})


class AIProviderError(ForqenError):
    """An AI request failed. `status` is the HTTP status when there was one; `retry_after` the seconds the provider
    asked us to wait (Retry-After); `transient` whether trying again may work (the statuses above, or a timeout)."""

    default_message = "The AI provider could not complete the request."

    def __init__(self, message: str | None = None, *, status: int | None = None, retry_after: float | None = None,
                 timeout: bool = False, detail: str = "", kind: str = "") -> None:  # fmt: skip
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.timeout = timeout
        self.transient = timeout or status in RETRYABLE_HTTP_STATUSES
        # The provider's own code and message, made safe (forqen.ai.secrets.safe_detail): for logs and answer details.
        self.detail = detail
        # What went wrong, for counting: "503", "timeout", "budget" (no time left), "paused" (circuit breaker), "error".
        self.kind = kind or (str(status) if status else "timeout" if timeout else "error")
