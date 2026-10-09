"""Display formatting helpers (Indian conventions)."""

from __future__ import annotations

from datetime import datetime


def timestamp(iso_value: str) -> str:
    """'2026-10-09T06:05:13+00:00' -> '09 Oct 2026, 06:05 UTC'. Falls back to the raw value."""
    try:
        moment = datetime.fromisoformat(iso_value)
    except (TypeError, ValueError):
        return iso_value
    zone = moment.tzname() or ""
    return f"{moment:%d %b %Y, %H:%M} {'UTC' if zone in ('UTC', '+00:00') else zone}".strip()
