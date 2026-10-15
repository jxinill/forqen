"""The explicit list of assistant plugins. Adding a module to the assistant means adding one line here."""

from __future__ import annotations

from forqen.modules.finance.assistant_plugin import finance_manifest
from forqen.modules.finance.documents.service import DocumentService
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.service import FinanceService
from forqen.modules.sales.assistant_plugin import sales_manifest
from forqen.modules.sales.service import SalesService

from .bridges.sales_finance import sales_finance_bridge
from .core import ToolRegistry


def build_registry(finance: FinanceService, metrics: MetricsService, documents: DocumentService | None = None,
                   sales: SalesService | None = None) -> ToolRegistry:  # fmt: skip
    registry = ToolRegistry()
    registry.register(finance_manifest(finance, metrics, documents))
    if sales is not None:
        registry.register(sales_manifest(sales))
        registry.register(sales_finance_bridge())  # explains Sales booked vs revenue received through the core
    # Inventory AI and Admin AI are coming soon; they register here once they have real tools.
    return registry
