"""Payments (Payments.dc.html): To collect, To pay, and Invoices and quotations."""

from __future__ import annotations

from forqen.app_factory import AppServices
from forqen.services.auth import BusinessContext

from .finance import billing_page, bills, collections


def collect(services: AppServices, ctx: BusinessContext | None) -> None:
    collections.render(services, ctx)


def collect_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    return ""


def pay(services: AppServices, ctx: BusinessContext | None) -> None:
    bills.render(services, ctx)


def pay_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    return ""


def documents(services: AppServices, ctx: BusinessContext | None) -> None:
    billing_page.render(services, ctx)


__all__ = ["collect", "collect_subtitle", "documents", "pay", "pay_subtitle"]
