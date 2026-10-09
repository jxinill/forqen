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


class NotFoundError(ForqenError):
    default_message = "The requested record was not found."


class PermissionDeniedError(ForqenError):
    default_message = "You do not have permission to do that."


class DatabaseError(ForqenError):
    default_message = "The database could not complete the request."


class AIProviderError(ForqenError):
    default_message = "The AI provider could not complete the request."
