"""Sending email (Phase 8.3): only password reset links today.

ForQen does not pick an email service on its own: choosing one means signing up with an outside company and adding its
key to .env, which the owner decides. Until one is set up, `NO_EMAIL` is used: nothing is sent, and the Forgot password
page says to ask the business owner, who can reset a member's password from Members and roles.

An email service plugs in by implementing `EmailSender` and passing it to `AccountService(email=...)` in app_factory.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class EmailSender(Protocol):
    available: bool

    def send(self, to: str, subject: str, body: str) -> None:
        """Send one plain text email. Raises on failure; the caller never tells the person whether an account exists."""


@dataclass(frozen=True)
class NoEmail:
    """No email service is set up: nothing can be sent."""

    available: bool = False

    def send(self, to: str, subject: str, body: str) -> None:  # noqa: ARG002
        raise RuntimeError("email-not-configured")


NO_EMAIL = NoEmail()

__all__ = ["NO_EMAIL", "EmailSender", "NoEmail"]
