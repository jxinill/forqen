"""Finance AI pages, registered in forqen/frontend/pages/__init__.py under the "finance" module key."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from forqen.models.identity import Permission

from . import tally_page  # noqa: I001
from . import billing_page, bills, ca_pack_page, collections, documents, forecast, insights, invoices, metrics_center, overview, transactions

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class SubPage:
    title: str
    icon: str  # Material icon name
    url_path: str
    render: Callable
    permission: Permission | None = None  # left out of the navigation for members without it


FINANCE_PAGES: tuple[SubPage, ...] = (
    SubPage("Finance Overview", "monitoring", "finance", overview.render),
    SubPage("Transactions", "receipt", "finance-transactions", transactions.render),
    SubPage("Invoices", "receipt_long", "finance-invoices", invoices.render),
    SubPage("Create invoices", "post_add", "finance-create", billing_page.render),
    SubPage("Collections", "payments", "finance-collections", collections.render),
    SubPage("Bills to pay", "request_quote", "finance-bills", bills.render),
    SubPage("Cash forecast", "query_stats", "finance-forecast", forecast.render),
    SubPage("CA pack", "folder_zip", "finance-ca-pack", ca_pack_page.render),
    SubPage("Metrics Center", "calculate", "finance-metrics", metrics_center.render),
    SubPage("Financial Insights", "lightbulb", "finance-insights", insights.render),
    SubPage("Documents & Imports", "description", "finance-import", documents.render),
    SubPage("Import from Tally", "upload_file", "finance-tally", tally_page.render, Permission.FINANCE_EDIT),
)
