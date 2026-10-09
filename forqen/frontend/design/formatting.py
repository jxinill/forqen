"""Display formatting helpers (Indian conventions)."""

from __future__ import annotations

from datetime import datetime


def lakh(value: float, symbol: str = "₹") -> str:
    """Format an amount already expressed in lakh, e.g. 24.83 -> '₹24.8 L'."""
    return f"{symbol}{value:,.1f} L"


def signed(value: float, suffix: str = "", decimals: int = 1) -> str:
    return f"{value:+,.{decimals}f}{suffix}"


def timestamp(iso_value: str) -> str:
    """'2026-10-09T06:05:13+00:00' -> '09 Oct 2026, 06:05 UTC'. Falls back to the raw value."""
    try:
        moment = datetime.fromisoformat(iso_value)
    except (TypeError, ValueError):
        return iso_value
    zone = moment.tzname() or ""
    return f"{moment:%d %b %Y, %H:%M} {'UTC' if zone in ('UTC', '+00:00') else zone}".strip()
