"""Add data (AddData.dc.html): every import in one place."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .finance import bills as bills_page
from .finance import documents, import_page
from .inventory import bill_photo, counts as counts_page, purchases as purchases_page


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    documents.render(services, ctx)


def bank(services: AppServices, ctx: BusinessContext | None) -> None:
    documents.render(services, ctx)


def photo(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        bill_photo.add_from_photo(services, ctx)


def transactions(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        import_page.render_body(services, ctx)


def purchases(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        purchases_page._import(services, ctx)


def bills(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        bills_page._import(services, ctx)


def counts(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        counts_page._import(services, ctx)


__all__ = ["bank", "bills", "counts", "photo", "purchases", "render", "transactions"]
