"""The explicit list of assistant plugins. Adding a module to the assistant means adding one line here."""

from __future__ import annotations

from collections.abc import Iterable

from forqen.data.parties import CustomerRepository, SupplierRepository
from forqen.modules.admin.assistant_plugin import admin_manifest
from forqen.modules.admin.payroll_service import PayrollService
from forqen.modules.admin.service import AdminService
from forqen.modules.finance.assistant_plugin import finance_manifest
from forqen.modules.finance.documents.service import DocumentService
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.service import FinanceService
from forqen.modules.inventory.assistant_plugin import inventory_manifest
from forqen.modules.inventory.service import InventoryService
from forqen.modules.sales.assistant_plugin import sales_manifest
from forqen.modules.sales.service import SalesService
from forqen.services.auth import BusinessContext

from .bridges.finance_inventory import finance_inventory_bridge
from .bridges.sales_finance import sales_finance_bridge
from .core import ToolRegistry


def shared_party_names(ctx: BusinessContext) -> Iterable[str]:
    """Customer and supplier names in the business's shared records, for the leak check. Finance's free-text
    counterparties are added by the Finance plugin."""
    return [c.name for c in ctx.repository(CustomerRepository).list()] + ctx.repository(SupplierRepository).names()


def build_registry(finance: FinanceService, metrics: MetricsService, documents: DocumentService | None = None,
                   sales: SalesService | None = None, inventory: InventoryService | None = None,
                   admin: AdminService | None = None, payroll: PayrollService | None = None) -> ToolRegistry:  # fmt: skip
    registry = ToolRegistry(shared_party_names)
    registry.register(finance_manifest(finance, metrics, documents))
    if sales is not None:
        registry.register(sales_manifest(sales))
        registry.register(sales_finance_bridge())  # explains Sales booked vs revenue received through the core
    if inventory is not None:
        registry.register(inventory_manifest(inventory))
        registry.register(finance_inventory_bridge())  # how much of a loss is spending still held as stock
    if admin is not None:
        registry.register(admin_manifest(admin, payroll or PayrollService(admin.today)))
    return registry
