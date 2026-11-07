"""Products and stock (Stock.dc.html): All items, Purchases, Counts and adjustments, Supplier prices and Expiry."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .inventory import adjustments, counts as counts_page, expiry_page, stock_list, supplier_prices


def items(services: AppServices, ctx: BusinessContext | None) -> None:
    stock_list.render(services, ctx)


def items_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    return ""


def counts(services: AppServices, ctx: BusinessContext | None) -> None:
    counts_page.render(services, ctx)
    adjustments.render(services, ctx)


def prices(services: AppServices, ctx: BusinessContext | None) -> None:
    supplier_prices.render(services, ctx)


def expiry(services: AppServices, ctx: BusinessContext | None) -> None:
    expiry_page.render(services, ctx)


__all__ = ["counts", "expiry", "items", "items_subtitle", "prices"]
