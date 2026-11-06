"""Continue with Google on Log in and Sign up. The button appears only when Google sign-in is configured in .env."""

from __future__ import annotations

from forqen.app_factory import AppServices


def google_button(services: AppServices, *, mode: str) -> None:
    """Nothing until Google sign-in is configured (filled in with the sign-in flow)."""
    return None


__all__ = ["google_button"]
