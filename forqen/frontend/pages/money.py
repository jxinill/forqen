"""Money (Money.dc.html): Overview, Cash forecast, Bank and cash, Insights, Metrics and For your CA."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .finance import forecast as forecast_page
from .finance import overview as overview_page


def overview(services: AppServices, ctx: BusinessContext | None) -> None:
    overview_page.render(services, ctx)


def forecast(services: AppServices, ctx: BusinessContext | None) -> None:
    forecast_page.render(services, ctx)


__all__ = ["forecast", "overview"]
