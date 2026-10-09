"""Finance AI pages, registered in forqen/frontend/pages/__init__.py under the "finance" module key."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import documents, insights, invoices, metrics_center, overview, transactions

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
    SubPage("Transactions", "receipt", "finance-transactions", transactions.render),
    SubPage("Invoices & payments", "receipt_long", "finance-invoices", invoices.render),
    SubPage("Metrics Center", "calculate", "finance-metrics", metrics_center.render),
    SubPage("Financial insights", "lightbulb", "finance-insights", insights.render),
    SubPage("Documents & imports", "upload_file", "finance-import", documents.render),
)
