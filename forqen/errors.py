"""Application error types.

Every error carries a `user_message` that is safe to show in the UI: it never contains
stack traces, SQL, file contents or secrets.
"""

from __future__ import annotations

from forqen.i18n import lt


class ForqenError(Exception):
    """Base class for expected, user-presentable errors."""

    default_message = lt("errors.something_went_wrong_please_try_again")

    def __init__(self, message: str | None = None) -> None:
        self.user_message = message or self.default_message
        super().__init__(self.user_message)


class ConfigurationError(ForqenError):
    default_message = lt("errors.forqen_is_not_configured_correctly")


class ValidationError(ForqenError):
    default_message = lt("errors.some_of_the_values_entered_are")


class PossibleDuplicate(ValidationError):
    """A record typed in by hand looks like one already saved; it is saved only if the person confirms."""

    default_message = lt("errors.this_looks_like_a_record_that")


class NotFoundError(ForqenError):
    default_message = lt("errors.the_requested_record_was_not_found")


class PermissionDeniedError(ForqenError):
    default_message = lt("errors.you_do_not_have_permission_to")


class DatabaseError(ForqenError):
    default_message = lt("errors.the_database_could_not_complete_the")


# HTTP statuses worth retrying: rate limited (429) and temporary server trouble (500, 503, 504).
RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 503, 504})


class AIProviderError(ForqenError):
    """An AI request failed. `status` is the HTTP status when there was one; `retry_after` the seconds the provider
    asked us to wait (Retry-After); `transient` whether trying again may work (the statuses above, or a timeout)."""

    default_message = lt("errors.the_ai_provider_could_not_complete")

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
