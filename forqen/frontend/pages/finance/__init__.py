"""Finance AI pages, registered in forqen/frontend/pages/__init__.py under the "finance" module key."""

from __future__ import annotations

from forqen.i18n import lt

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
    SubPage(lt("finance.finance_overview"), "monitoring", "finance", overview.render),
    SubPage(lt("finance.transactions"), "receipt", "finance-transactions", transactions.render),
    SubPage(lt("finance.invoices"), "receipt_long", "finance-invoices", invoices.render),
    SubPage(lt("finance.create_invoices"), "post_add", "finance-create", billing_page.render),
    SubPage(lt("finance.collections"), "payments", "finance-collections", collections.render),
    SubPage(lt("finance.bills_to_pay"), "request_quote", "finance-bills", bills.render),
    SubPage(lt("finance.cash_forecast"), "query_stats", "finance-forecast", forecast.render),
    SubPage(lt("finance.ca_pack"), "folder_zip", "finance-ca-pack", ca_pack_page.render),
    SubPage(lt("finance.metrics_center"), "calculate", "finance-metrics", metrics_center.render),
    SubPage(lt("finance.financial_insights"), "lightbulb", "finance-insights", insights.render),
    SubPage(lt("finance.documents_imports"), "description", "finance-import", documents.render),
    SubPage(lt("finance.import_from_tally"), "upload_file", "finance-tally", tally_page.render, Permission.FINANCE_EDIT),
)
