"""The app's sections and their tabs (Phase 8.1), the sidebar drawn from them, and the redirects from old page addresses.

The sidebar lists Home, Assistant, To do, Money, Payments, Sales, Products and stock, Team and Add data, with Settings
at the bottom. A section shows only the tabs its reader's role allows, and a section with no tab left is not listed. Each
tab is its own page with its own address (money-forecast, payments-pay, ...), so the browser's back button, saved links
and the assistant's links open the tab itself. Every address the app had before 8.1 (finance-forecast, admin-tasks, ...)
still works: it opens the tab that took its place.
"""

from __future__ import annotations

from forqen.i18n import Lazy, lt

from collections.abc import Callable
from dataclasses import dataclass, field


from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

PageRenderer = Callable[[AppServices, BusinessContext | None], None]
Subtitle = Callable[[AppServices, BusinessContext], str]


@dataclass(frozen=True)
class Tab:
    key: str
    title: Lazy
    url_path: str
    render: PageRenderer
    permission: Permission | None = None  # left out for readers without it
    old: tuple[str, ...] = ()  # addresses from before Phase 8.1 that open this tab
    plain: bool = False  # table heavy: a plain background, no page glow (DESIGN.md)
    subtitle: Lazy | Subtitle | None = None  # the second line of the heading: a fixed line, or one worked out from the records
    icon: str = ""  # Settings: the item's own icon in the grouped list (Material icon name)

    def allowed(self, ctx: BusinessContext | None) -> bool:
        return self.permission is None or (ctx is not None and ctx.can(self.permission))


@dataclass(frozen=True)
class Section:
    key: str
    title: Lazy
    icon: str  # Material icon name
    tabs: tuple[Tab, ...]
    heading: Lazy | None = None  # the page heading when it differs from the sidebar label
    hidden: tuple[Tab, ...] = field(default=())  # pages of this section that are not tabs (a product's own page, an import)
    tab_headings: bool = False  # each tab other than the first is headed by its own name (Sales, Team), not the section's

    def visible(self, ctx: BusinessContext | None) -> list[Tab]:
        return [t for t in self.tabs if t.allowed(ctx)]


def _lazy_renderer(module: str, name: str = "render") -> PageRenderer:
    """A page's render function, imported when the page first runs (keeps the app's start quick and imports acyclic)."""

    def run(services: AppServices, ctx: BusinessContext | None):  # noqa: ANN202  (a page draws; a subtitle returns its line)
        import importlib

        return getattr(importlib.import_module(f"forqen.frontend.pages.{module}"), name)(services, ctx)

    run.__qualname__ = f"{module}.{name}"
    return run


R = _lazy_renderer

# ---------------------------------------------------------------------------------------------------------- the sections

TODO = Section("todo", lt("sections.todo"), "task_alt", (
    Tab("tasks", lt("sections.tasks"), "todo", R("admin.tasks"), Permission.ADMIN_VIEW, ("admin-tasks",), subtitle=lt("sections.tasks_sub")),
    Tab("reminders", lt("sections.reminders"), "todo-reminders", R("admin.reminders"), Permission.ADMIN_VIEW, ("admin-reminders",),
        subtitle=lt("sections.reminders_sub")),
))  # fmt: skip

MONEY = Section("money", lt("sections.money"), "account_balance_wallet", (
    Tab("overview", lt("sections.overview"), "money", R("money", "overview"), Permission.FINANCE_VIEW, ("finance",),
        subtitle=lt("sections.money_overview_sub")),
    Tab("forecast", lt("sections.cash_forecast"), "money-forecast", R("money", "forecast"), Permission.FINANCE_VIEW, ("finance-forecast",),
        subtitle=lt("sections.money_forecast_sub")),
    Tab("bank", lt("sections.bank_and_cash"), "money-bank", R("finance.transactions"), Permission.FINANCE_VIEW, ("finance-transactions",),
        plain=True, subtitle=lt("sections.money_bank_sub")),
    Tab("insights", lt("sections.insights"), "money-insights", R("finance.insights"), Permission.FINANCE_VIEW, ("finance-insights",),
        subtitle=lt("sections.money_insights_sub")),
    Tab("metrics", lt("sections.metrics"), "money-metrics", R("finance.metrics_center"), Permission.FINANCE_VIEW, ("finance-metrics",),
        plain=True, subtitle=lt("sections.money_metrics_sub")),
    Tab("ca", lt("sections.for_your_ca"), "money-ca", R("finance.ca_pack_page"), Permission.FINANCE_PACK, ("finance-ca-pack",),
        subtitle=lt("sections.money_ca_sub")),
))  # fmt: skip

PAYMENTS = Section("payments", lt("sections.payments"), "payments", (
    Tab("collect", lt("sections.to_collect"), "payments", R("payments", "collect"), Permission.FINANCE_VIEW, ("finance-collections",),
        subtitle=R("payments", "collect_subtitle")),  # type: ignore[arg-type]
    Tab("pay", lt("sections.to_pay"), "payments-pay", R("payments", "pay"), Permission.FINANCE_VIEW, ("finance-bills",),
        subtitle=R("payments", "pay_subtitle")),  # type: ignore[arg-type]
    Tab("documents", lt("sections.invoices_and_quotations"), "payments-documents", R("payments", "documents"), Permission.FINANCE_VIEW,
        ("finance-invoices", "finance-create"), subtitle=lt("sections.payments_documents_sub")),
))  # fmt: skip

SALES = Section("sales", lt("sections.sales"), "trending_up", (
    Tab("overview", lt("sections.overview"), "sales", R("sales_section", "overview"), Permission.SALES_VIEW, (),
        subtitle=R("sales_section", "overview_subtitle")),  # type: ignore[arg-type]
    Tab("orders", lt("sections.orders"), "sales-orders", R("sales_section", "orders"), Permission.SALES_VIEW, ("sales-orders",), plain=True,
        subtitle=lt("sections.sales_orders_sub")),
    Tab("customers", lt("sections.customers"), "sales-customers", R("sales_section", "customers"), Permission.SALES_VIEW, ("sales-customers",),
        subtitle=lt("sections.sales_customers_sub")),
), tab_headings=True)  # fmt: skip

STOCK = Section("stock", lt("sections.products_and_stock"), "inventory_2", (
    Tab("items", lt("sections.all_items"), "stock", R("stock", "items"), Permission.INVENTORY_VIEW, ("inventory", "inventory-stock", "sales-products"),
        plain=True, subtitle=R("stock", "items_subtitle")),  # type: ignore[arg-type]
    Tab("purchases", lt("sections.purchases"), "stock-purchases", R("inventory.purchases"), Permission.INVENTORY_VIEW, ("inventory-purchases",),
        subtitle=lt("sections.stock_purchases_sub")),
    Tab("counts", lt("sections.counts_and_adjustments"), "stock-counts", R("stock", "counts"), Permission.INVENTORY_VIEW,
        ("inventory-counts", "inventory-adjustments"), subtitle=lt("sections.stock_counts_sub")),
    Tab("prices", lt("sections.supplier_prices"), "stock-prices", R("stock", "prices"), Permission.INVENTORY_VIEW, ("inventory-prices",),
        subtitle=lt("sections.stock_prices_sub")),
    Tab("expiry", lt("sections.expiry"), "stock-expiry", R("stock", "expiry"), Permission.INVENTORY_VIEW, ("inventory-expiry",),
        subtitle=lt("sections.stock_expiry_sub")),
), hidden=(
    Tab("item", lt("sections.item"), "stock-item", R("inventory.product"), Permission.INVENTORY_VIEW, ("inventory-product",)),
))  # fmt: skip

TEAM = Section("team", lt("sections.team"), "badge", (
    Tab("people", lt("sections.people"), "team", R("team", "people"), Permission.ADMIN_VIEW, ("admin-staff",),
        subtitle=R("team", "people_subtitle")),  # type: ignore[arg-type]
    Tab("attendance", lt("sections.attendance"), "team-attendance", R("team", "attendance"), Permission.ADMIN_VIEW, ("admin-attendance",),
        subtitle=lt("sections.team_attendance_sub")),
    Tab("payroll", lt("sections.payroll"), "team-payroll", R("admin.payroll"), Permission.PAYROLL_VIEW, ("admin-payroll",), plain=True,
        subtitle=lt("sections.team_payroll_sub")),
), heading=lt("sections.your_team"), tab_headings=True)  # fmt: skip

ADD_DATA = Section("add-data", lt("sections.add_data"), "upload_file", (
    Tab("sources", lt("sections.add_data"), "add-data", R("add_data"), None, ("finance-import", "finance-tally", "sales-import"),
        subtitle=lt("sections.add_data_sub")),
), hidden=(
    Tab("bank", lt("add_data.bank_statement"), "add-data-bank", R("add_data", "bank"), Permission.FINANCE_EDIT),
    Tab("tally", lt("add_data.tally"), "add-data-tally", R("finance.tally_page"), Permission.FINANCE_EDIT),
    Tab("photo", lt("add_data.bill_photo"), "add-data-photo", R("add_data", "photo"), Permission.INVENTORY_EDIT),
    Tab("sales", lt("add_data.sales"), "add-data-sales", R("sales.import_page"), Permission.SALES_EDIT),
    Tab("transactions", lt("add_data.transactions"), "add-data-transactions", R("add_data", "transactions"), Permission.FINANCE_EDIT),
    Tab("purchases", lt("add_data.purchases"), "add-data-purchases", R("add_data", "purchases"), Permission.INVENTORY_EDIT),
    Tab("bills", lt("add_data.supplier_bills"), "add-data-bills", R("add_data", "bills"), Permission.FINANCE_EDIT),
    Tab("counts", lt("add_data.stock_counts"), "add-data-counts", R("add_data", "counts"), Permission.INVENTORY_EDIT),
))  # fmt: skip

# Settings (Settings.dc.html, Phase 8.3): its own screen. Each item is a page; the grouped list on the left (SETTINGS_GROUPS)
# replaces the app's sidebar while one is open.
_SS = "settings_screen"
SETTINGS = Section("settings", lt("sections.settings"), "settings", (
    Tab("account", lt("settings_screen.account"), "settings", R(_SS, "account"), None, subtitle=lt("settings_screen.account_sub"), icon="person"),
    Tab("security", lt("settings_screen.security"), "settings-security", R(_SS, "security"), None, subtitle=lt("settings_screen.security_sub"),
        icon="lock"),
    Tab("preferences", lt("settings_screen.preferences"), "settings-preferences", R(_SS, "preferences"), None,
        subtitle=lt("settings_screen.preferences_sub"), icon="tune"),
    Tab("business", lt("settings_screen.business_profile"), "settings-business", R(_SS, "business"), None,
        subtitle=lt("settings_screen.business_sub"), icon="storefront"),
    Tab("members", lt("settings_screen.members"), "settings-members", R("members"), Permission.MEMBERS_MANAGE, ("members",),
        subtitle=lt("sections.members_sub"), icon="group"),
    Tab("invoices", lt("settings_screen.invoices"), "settings-invoices", R(_SS, "invoices"), Permission.DATA_CONTROL,
        subtitle=lt("settings_screen.invoices_sub"), icon="receipt_long"),
    Tab("payroll", lt("settings_screen.payroll"), "settings-payroll", R(_SS, "payroll"), Permission.PAYROLL_VIEW,
        subtitle=lt("settings_screen.payroll_sub"), icon="account_balance_wallet"),
    Tab("alerts", lt("settings_screen.alerts"), "settings-alerts", R("alerts", "settings_page"), None, subtitle=lt("sections.alerts_sub"),
        icon="notifications"),
    Tab("ai", lt("settings_screen.assistant_and_ai"), "settings-ai", R(_SS, "ai"), None, subtitle=lt("settings_screen.ai_sub"), icon="auto_awesome"),
    Tab("data", lt("sections.your_data"), "settings-data", R("data"), None, ("data",), subtitle=lt("sections.data_sub"), icon="download"),
    Tab("privacy", lt("sections.privacy"), "settings-privacy", R("privacy"), None, ("privacy",), subtitle=lt("sections.privacy_sub"), icon="shield"),
    Tab("help", lt("settings_screen.help_and_contact"), "settings-help", R(_SS, "help_page"), None, subtitle=lt("settings_screen.help_sub"),
        icon="help"),
    Tab("about", lt("settings_screen.about_forqen"), "settings-about", R(_SS, "about_page"), None, subtitle=lt("settings_screen.about_sub"),
        icon="info"),
    Tab("legal", lt("settings_screen.terms_and_legal"), "settings-legal", R(_SS, "legal_page"), None, icon="description"),
))  # fmt: skip
SETTINGS_GROUPS: tuple[tuple[Lazy, tuple[str, ...]], ...] = (
    (lt("settings_screen.group_account"), ("account", "security", "preferences")),
    (lt("settings_screen.group_business"), ("business", "members", "invoices", "payroll", "alerts")),
    (lt("settings_screen.group_assistant"), ("ai",)),
    (lt("settings_screen.group_data"), ("data", "privacy")),
    (lt("settings_screen.group_forqen"), ("help", "about", "legal")),
)

# Home and the Assistant are pages of their own, without tabs or a section heading.
SECTIONS: tuple[Section, ...] = (TODO, MONEY, PAYMENTS, SALES, STOCK, TEAM, ADD_DATA)
ALL_SECTIONS: tuple[Section, ...] = (*SECTIONS, SETTINGS)


def section_visible(section: Section, ctx: BusinessContext | None) -> bool:
    """A section is listed when its reader may see at least one tab. Add data: when they may add at least one kind."""
    if section is ADD_DATA:
        return any(t.allowed(ctx) for t in ADD_DATA.hidden)
    return bool(section.visible(ctx))


def all_tabs() -> list[tuple[Section, Tab]]:
    return [(s, t) for s in ALL_SECTIONS for t in (*s.tabs, *s.hidden)]


def tab_for(url_path: str) -> tuple[Section, Tab] | None:
    return next(((s, t) for s, t in all_tabs() if t.url_path == url_path), None)


def old_addresses() -> dict[str, str]:
    """Every page address from before Phase 8.1 → the address of the tab that took its place."""
    moved = {old: t.url_path for _, t in all_tabs() for old in t.old}
    moved["alerts"] = "home"  # the Alerts page became the bell's panel (opened on arrival)
    return moved


def section_of(url_path: str) -> Section | None:
    found = tab_for(url_path)
    return found[0] if found else None


__all__ = ["ADD_DATA", "ALL_SECTIONS", "MONEY", "PAYMENTS", "SALES", "SECTIONS", "SETTINGS", "SETTINGS_GROUPS", "STOCK", "TEAM", "TODO", "Section", "Tab",
           "all_tabs", "old_addresses", "section_of", "section_visible", "tab_for"]  # fmt: skip
