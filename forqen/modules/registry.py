"""Module registry — the single list of Forqen modules and their delivery status.

The dashboard cards, navigation and module pages are all generated from this list. To add
a module: append a `ModuleSpec` here, then (when it is built) register a page for its key
in `forqen/frontend/pages/__init__.py`. Nothing else needs to change.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from forqen.models.identity import Permission


class ModuleStatus(StrEnum):
    AVAILABLE = "available"
    IN_DEVELOPMENT = "in_development"
    PLANNED = "planned"

    @property
    def label(self) -> str:
        return {"available": "Available", "in_development": "In development", "planned": "Planned"}[self.value]


@dataclass(frozen=True)
class ModuleSpec:
    key: str
    name: str
    summary: str
    status: ModuleStatus
    phase: int
    nav_icon: str  # Material icon name, e.g. "account_balance"
    card_icon: str  # Short glyph shown on dashboard cards
    planned_capabilities: tuple[str, ...]
    required_permission: Permission | None = None

    @property
    def section_title(self) -> str:
        """Sidebar heading for a built module: "Finance AI" -> "Finance"."""
        return self.name.removesuffix(" AI")


MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec(
        key="finance",
        name="Finance AI",
        summary="Import transactions, track invoices and payments, and see profit, trends and insights.",
        status=ModuleStatus.AVAILABLE,
        phase=1,
        nav_icon="account_balance",
        card_icon="₹",
        required_permission=Permission.FINANCE_VIEW,
        planned_capabilities=(
            "Import transactions from CSV or Excel with column mapping and validation",
            "Revenue, expenses, profit, margin and monthly trends",
            "Invoice and payment tracking with outstanding and overdue amounts",
            "Rule-based insights explained in plain language",
            "Later: AI finance assistant, payables, cash-flow forecast",
        ),
    ),
    ModuleSpec(
        key="sales",
        name="Sales AI",
        summary="Orders, customers and products: what sold, to whom and through which channel.",
        status=ModuleStatus.AVAILABLE,
        phase=3,
        nav_icon="trending_up",
        card_icon="↗",
        required_permission=Permission.SALES_VIEW,
        planned_capabilities=(
            "Orders with items, customers and products, imported from CSV or Excel",
            "Sales booked by period, channel, product and customer",
            "Later: Sales tools for the AI assistant, quotations that convert into invoices, follow-up suggestions",
        ),
    ),
    ModuleSpec(
        key="inventory",
        name="Inventory AI",
        summary="Purchases, stock counts and adjustments: expected stock, stock value, low and slow-moving stock.",
        status=ModuleStatus.AVAILABLE,
        phase=4,
        nav_icon="inventory_2",
        card_icon="▦",
        required_permission=Permission.INVENTORY_VIEW,
        planned_capabilities=(
            "Purchases imported from CSV or Excel, stock counts and adjustments with reasons",
            "Expected stock, stock value at weighted average cost, low-stock and slow-moving items",
            "Later: Inventory tools for the AI assistant, purchase orders linked to Finance payables, demand forecasting",
        ),
    ),
    ModuleSpec(
        key="admin",
        name="Admin AI",
        summary="Staff directory, tasks and reminders, with what is due today on Home.",
        status=ModuleStatus.AVAILABLE,
        phase=4,
        nav_icon="admin_panel_settings",
        card_icon="✓",
        required_permission=Permission.ADMIN_VIEW,
        planned_capabilities=(
            "Staff directory (people who work in the business; most never sign in)",
            "Tasks with assignees, due dates and priorities; reminders that repeat weekly, monthly or yearly",
            "Later: documents, compliance calendar (GST, TDS) and vendor paperwork",
        ),
    ),
)


def list_modules() -> tuple[ModuleSpec, ...]:
    return MODULES


def get_module(key: str) -> ModuleSpec:
    for module in MODULES:
        if module.key == key:
            return module
    raise KeyError(f"Unknown module: {key}")
