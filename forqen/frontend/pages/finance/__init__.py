"""Finance AI pages, registered in forqen/frontend/pages/__init__.py under the "finance" module key."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import import_page, invoices, metrics_center, overview, transactions

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class SubPage:
    title: str
    icon: str  # Material icon name
    url_path: str
    render: Callable


FINANCE_PAGES: tuple[SubPage, ...] = (
    SubPage("Finance overview", "monitoring", "finance", overview.render),
    SubPage("Metrics Center", "calculate", "finance-metrics", metrics_center.render),
    SubPage("Import records", "upload_file", "finance-import", import_page.render),
    SubPage("Transactions", "receipt", "finance-transactions", transactions.render),
    SubPage("Invoices & payments", "receipt_long", "finance-invoices", invoices.render),
)
