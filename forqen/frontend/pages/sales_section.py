"""Sales (Sales.dc.html): Overview, Orders and Customers."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .sales import customers as customers_page
from .sales import orders as orders_page
from .sales import overview as overview_page


def overview(services: AppServices, ctx: BusinessContext | None) -> None:
    overview_page.render(services, ctx)


def overview_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    return ""


def orders(services: AppServices, ctx: BusinessContext | None) -> None:
    orders_page.render(services, ctx)


def customers(services: AppServices, ctx: BusinessContext | None) -> None:
    customers_page.render(services, ctx)


__all__ = ["customers", "orders", "overview", "overview_subtitle"]
