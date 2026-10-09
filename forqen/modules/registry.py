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


MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec(
        key="finance",
        name="Finance AI",
        summary="Bookkeeping, GST-ready invoicing, cash-flow insight and an AI finance assistant.",
        status=ModuleStatus.IN_DEVELOPMENT,
        phase=1,
        nav_icon="account_balance",
        card_icon="₹",
        required_permission=Permission.FINANCE_VIEW,
        planned_capabilities=(
            "Chart of accounts and ledgers tailored to Indian SMBs",
            "Sales and purchase invoices with GST calculation",
            "Expense capture and automatic categorisation",
            "Receivables and payables tracking with follow-up reminders",
            "Cash-flow dashboard and short-term forecast",
            "AI finance assistant: ask questions about your books in plain language",
        ),
    ),
    ModuleSpec(
        key="sales",
        name="Sales AI",
        summary="Lead tracking, pipeline insight and AI-suggested follow-ups.",
        status=ModuleStatus.PLANNED,
        phase=2,
        nav_icon="trending_up",
        card_icon="↗",
        planned_capabilities=(
            "Customer and lead records",
            "Sales pipeline with stages",
            "Quotations that convert into Finance AI invoices",
            "AI follow-up suggestions and lead scoring",
        ),
    ),
    ModuleSpec(
        key="inventory",
        name="Inventory AI",
        summary="Stock levels, reorder alerts and demand forecasting.",
        status=ModuleStatus.PLANNED,
        phase=3,
        nav_icon="inventory_2",
        card_icon="▦",
        planned_capabilities=(
            "Item master and stock levels across locations",
            "Purchase orders linked to Finance AI payables",
            "Low-stock and reorder alerts",
            "AI demand forecasting",
        ),
    ),
    ModuleSpec(
        key="admin",
        name="Admin AI",
        summary="Team, documents, vendors and compliance reminders in one place.",
        status=ModuleStatus.PLANNED,
        phase=4,
        nav_icon="admin_panel_settings",
        card_icon="✓",
        planned_capabilities=(
            "Team members, roles and invitations",
            "Document storage and search",
            "Compliance calendar (GST, TDS and other due dates)",
            "Vendor records and AI-drafted paperwork",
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
