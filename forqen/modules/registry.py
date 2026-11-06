"""Module registry — the single list of ForQen modules and their delivery status.

The dashboard cards, navigation and module pages are all generated from this list. To add
a module: append a `ModuleSpec` here, then (when it is built) register a page for its key
in `forqen/frontend/pages/__init__.py`. Nothing else needs to change.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from dataclasses import dataclass
from enum import StrEnum

from forqen.models.identity import Permission


class ModuleStatus(StrEnum):
    AVAILABLE = "available"
    IN_DEVELOPMENT = "in_development"
    PLANNED = "planned"

    @property
    def label(self) -> str:
        return {"available": tr("registry.available"), "in_development": tr("registry.in_development"), "planned": tr("registry.planned")}[self.value]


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
        """Sidebar heading for a built module, in the reader's language: "Finance AI" -> "Finance"."""
        return str(_SECTION_TITLES.get(self.key, str(self.name).removesuffix(" AI")))


_SECTION_TITLES = {"finance": lt("finance.alert_rules.finance"), "sales": lt("sales.alert_rules.sales"),
                   "inventory": lt("inventory.alert_rules.inventory"), "admin": lt("admin.alert_rules.admin")}  # fmt: skip

MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec(
        key="finance",
        name=lt("registry.finance_ai"),
        summary=lt("registry.import_transactions_track_invoices_and_payme"),
        status=ModuleStatus.AVAILABLE,
        phase=1,
        nav_icon="account_balance",
        card_icon="₹",
        required_permission=Permission.FINANCE_VIEW,
        planned_capabilities=(
            lt("registry.import_transactions_from_csv_or_excel"),
            lt("registry.revenue_expenses_profit_margin_and_monthly"),
            lt("registry.invoice_and_payment_tracking_with_outstandin"),
            lt("registry.rule_based_insights_explained_in_plain"),
            lt("registry.later_ai_finance_assistant_payables_cash"),
        ),
    ),
    ModuleSpec(
        key="sales",
        name=lt("registry.sales_ai"),
        summary=lt("registry.orders_customers_and_products_what_sold"),
        status=ModuleStatus.AVAILABLE,
        phase=3,
        nav_icon="trending_up",
        card_icon="↗",
        required_permission=Permission.SALES_VIEW,
        planned_capabilities=(
            lt("registry.orders_with_items_customers_and_products"),
            lt("registry.sales_booked_by_period_channel_product"),
            lt("registry.later_sales_tools_for_the_ai"),
        ),
    ),
    ModuleSpec(
        key="inventory",
        name=lt("registry.inventory_ai"),
        summary=lt("registry.purchases_stock_counts_and_adjustments_expec"),
        status=ModuleStatus.AVAILABLE,
        phase=4,
        nav_icon="inventory_2",
        card_icon="▦",
        required_permission=Permission.INVENTORY_VIEW,
        planned_capabilities=(
            lt("registry.purchases_imported_from_csv_or_excel"),
            lt("registry.expected_stock_stock_value_at_weighted"),
            lt("registry.later_inventory_tools_for_the_ai"),
        ),
    ),
    ModuleSpec(
        key="admin",
        name=lt("registry.admin_ai"),
        summary=lt("registry.staff_directory_tasks_and_reminders_with"),
        status=ModuleStatus.AVAILABLE,
        phase=4,
        nav_icon="admin_panel_settings",
        card_icon="✓",
        required_permission=Permission.ADMIN_VIEW,
        planned_capabilities=(
            lt("registry.staff_directory_people_who_work_in"),
            lt("registry.tasks_with_assignees_due_dates_and"),
            lt("registry.later_documents_compliance_calendar_gst_tds"),
        ),
    ),
)


def list_modules() -> tuple[ModuleSpec, ...]:
    return MODULES


def get_module(key: str) -> ModuleSpec:
    for module in MODULES:
        if module.key == key:
            return module
    raise KeyError(tr("registry.unknown_module", key_=key))
