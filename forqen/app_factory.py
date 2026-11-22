"""Composition root: builds every service from settings. UI-independent and testable."""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

from forqen.ai.providers import AIProvider
from forqen.ai.resilience import create_resilient_provider
from forqen.ai.secrets import SecretFilter
from forqen.services.background import BackgroundRemover
from forqen.services.product_photos import ProductPhotoService
from forqen.assistant.core import Assistant
from forqen.assistant.plugins import build_registry
from forqen.services.question_log import QuestionLogService
from forqen.modules.admin.followup_tasks import AdminFollowUpTasks
from forqen.modules.finance.document_archive import FinanceDocumentArchive
from forqen.modules.finance.tally.service import TallyImportService
from forqen.modules.finance.salary_payments import FinanceSalaryPayments
from forqen.modules.finance.supplier_bills import FinanceSupplierBills
from forqen.modules.finance.forecast_service import ForecastService
from forqen.modules.finance.billing_service import BillingService
from forqen.modules.inventory.stock_import import InventoryStockImport
from forqen.modules.sales.order_entry import SalesOrderEntry
from forqen.modules.finance.ca_pack import CAPackService
from forqen.modules.finance.alert_rules import finance_alerts
from forqen.modules.sales.alert_rules import sales_alerts
from forqen.modules.inventory.alert_rules import inventory_alerts
from forqen.modules.admin.alert_rules import admin_alerts
from forqen.services.alerts import AlertCenter
from forqen.assistant.alerts_plugin import alerts_manifest
from forqen.assistant.help_plugin import help_manifest
from forqen.modules.inventory.bill_photo_service import BillPhotoService
from forqen.modules.inventory.stock_valuation import InventoryStockReader
from forqen.config import Environment, Settings, load_settings
from forqen.data.database import Database, SQLiteDatabase
from forqen.data.repositories import BusinessRepository, MembershipRepository
from forqen.data.seed import DEMO_FINANCE_BUSINESSES, DEMO_OWNER, seed_demo_data
from forqen.modules.admin.payroll_service import PayrollService
from forqen.modules.admin.service import AdminService
from forqen.modules.finance.documents.service import DocumentService
from forqen.modules.finance.documents.storage import DocumentStore
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.order_links import FinanceOrderLinks
from forqen.modules.finance.service import FinanceService
from forqen.modules.inventory.service import InventoryService
from forqen.modules.sales.service import SalesService
from forqen.modules.sales.sold_quantities import SalesSoldQuantities
from forqen.services.accounts import AccountService
from forqen.services.google_sign_in import GoogleSignIn
from forqen.services.google_sign_in import build as build_google_sign_in
from forqen.services.auth import AccessControl, DemoAuthProvider, create_auth_provider
from forqen.services.business_service import BusinessService
from forqen.services.parties import PartiesService


@dataclass(frozen=True)
class AppServices:
    settings: Settings
    db: Database
    auth: DemoAuthProvider | None  # the demo user switcher, only in demo mode (FORQEN_DEMO_MODE=true)
    accounts: AccountService  # real accounts: sign-up, sign-in, sessions, invites, members
    access: AccessControl
    businesses: BusinessService
    finance: FinanceService
    metrics: MetricsService
    ai: AIProvider
    documents: DocumentService
    parties: PartiesService
    sales: SalesService
    inventory: InventoryService
    bill_photos: BillPhotoService
    admin: AdminService
    payroll: PayrollService
    assistant: Assistant
    questions: QuestionLogService
    forecast: ForecastService
    billing: BillingService
    ca_pack: CAPackService
    tally: TallyImportService
    alerts: AlertCenter
    google: GoogleSignIn | None = None  # Sign in with Google, only when it is configured in .env
    photos: ProductPhotoService | None = None  # product photos, with background removal on this computer when installed


def configure_logging(level: str, secrets: tuple[str | None, ...] = ()) -> None:
    """Log to the console. Every handler removes the configured API keys (and anything shaped like a Google API key)
    from every record, whichever library wrote it."""
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("forqen").setLevel(level)
    for handler in logging.getLogger().handlers:
        handler.filters = [f for f in handler.filters if not isinstance(f, SecretFilter)]
        handler.addFilter(SecretFilter(secrets))


def migration_backup_dir(settings: Settings) -> Path | None:
    """Where to back up before migrating: data/backups next to the database, but never for test
    environments or databases in the system's temporary folder."""
    path = Path(settings.database_path).resolve()
    if settings.env is Environment.TEST or path.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return None
    return path.parent / "backups"


def build_services(settings: Settings | None = None) -> AppServices:
    settings = settings or load_settings()
    configure_logging(settings.log_level, (settings.ai.api_key, settings.google.client_secret))  # never in the log

    db = SQLiteDatabase(settings.database_path)
    db.migrate(backup_dir=migration_backup_dir(settings), keep=(settings.backup_keep_daily, settings.backup_keep_weekly))
    if settings.seed_demo_data:
        seed_demo_data(db)

    services = AppServices(
        settings=settings,
        db=db,
        auth=create_auth_provider(settings, db),
        accounts=(accounts := AccountService(db, settings)),
        google=build_google_sign_in(settings.google, accounts),  # None unless configured
        photos=ProductPhotoService(BackgroundRemover(settings.background_model)),
        access=AccessControl(db),
        businesses=BusinessService(db),
        finance=(finance := FinanceService()),
        metrics=(metrics := MetricsService(finance)),
        ai=(ai := create_resilient_provider(settings.ai)),  # retries, time budget, fallback model, circuit breaker
        # Uploaded files live next to the database, in the git-ignored local data folder.
        documents=(documents := DocumentService(finance, DocumentStore(settings.database_path.parent / "documents"), ai)),
        # Same clock as Finance. Invoice links to deleted orders are cleared through the port, implemented by Finance.
        sales=(sales := SalesService(clock=finance.today, order_links=FinanceOrderLinks())),
        # Inventory reads quantities sold only through the shared port, implemented here by Sales.
        inventory=(inventory := InventoryService(SalesSoldQuantities(), clock=finance.today,
                                                 slow_moving_days=settings.inventory_slow_moving_days)),
        bill_photos=BillPhotoService(inventory, ai, free_tier=settings.ai.free_tier, budget_seconds=settings.ai.image_budget_seconds, archive=FinanceDocumentArchive(DocumentStore(settings.database_path.parent / "documents"))),
        admin=(admin := AdminService(clock=finance.today)),
        payroll=(payroll := PayrollService(clock=finance.today, salaries=FinanceSalaryPayments(finance))),
        assistant=Assistant(ai, build_registry(finance, metrics, documents, sales, inventory, admin, payroll), clock=finance.today),
        parties=PartiesService(),
        questions=QuestionLogService(db, settings.question_log_days),
        forecast=(forecast := ForecastService(finance, documents)),
        billing=BillingService(finance),
        ca_pack=CAPackService(finance, documents),
        tally=TallyImportService(finance, DocumentStore(settings.database_path.parent / "documents")),
        alerts=AlertCenter([finance_alerts(finance, forecast), sales_alerts(sales),
                            inventory_alerts(inventory), admin_alerts(admin, payroll)], db, clock=lambda: finance.today()),
    )
    services.questions.purge_expired()  # entries past the retention period
    finance.followup_tasks = AdminFollowUpTasks(admin)  # Finance creates follow-up tasks through the port, never Admin code
    inventory.supplier_bills = FinanceSupplierBills(finance)  # a purchase on credit gets its bill through the port
    services.billing.order_entry = SalesOrderEntry(sales)  # an accepted quotation becomes a sales order through the port
    services.tally.stock = InventoryStockImport(inventory)  # a Tally purchase adds its stock through the port
    services.tally.orders = SalesOrderEntry(sales)  # a Tally sale with stock lines becomes an order through the port
    services.ca_pack.stock = InventoryStockReader(inventory)  # the CA pack reads stock at period end through the port
    services.ca_pack.payroll = payroll  # the CA pack's salary register, through the port
    services.forecast.payroll = payroll  # upcoming salaries in the cash forecast, through the port
    services.assistant.registry.register(alerts_manifest(services.alerts))  # active alerts, across the modules a user may view
    services.assistant.registry.register(help_manifest())  # how to use ForQen itself: works before any data exists
    if settings.demo_mode and settings.seed_demo_data and settings.seed_demo_finance:  # needs the demo switcher
        seed_demo_finance(services)
    return services


def seed_demo_finance(services: AppServices, *, include_sentinels: bool = False, months: int = 12) -> list[str]:
    """Load 12 months of synthetic DEMO DATA (Finance and Sales, ending today by the finance clock) into each
    demo business that is still empty. Returns the business ids that were filled."""
    from forqen.demo.loader import load_demo

    owner = services.auth.sign_in(DEMO_OWNER)
    filled = []
    for business_id in DEMO_FINANCE_BUSINESSES:
        if not BusinessRepository(services.db).exists(business_id) or                 MembershipRepository(services.db).get_role(owner.user.id, business_id) is None:
            continue
        ctx = services.access.open_business(owner, business_id)
        if ctx.business.is_demo and services.finance.data_state(ctx).is_empty and services.sales.data_state(ctx).is_empty:
            load_demo(services, ctx, include_sentinels=include_sentinels, months=months)
            filled.append(business_id)
    if filled:
        logging.getLogger(__name__).info("Loaded demo finance data into %s", ", ".join(filled))
    return filled
