"""Composition root: builds every service from settings. UI-independent and testable."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from forqen.ai.providers import AIProvider, create_ai_provider
from forqen.assistant.assistant import FinancialAssistant
from forqen.assistant.tools import AssistantTools, reported_statements_tool
from forqen.config import Settings, load_settings
from forqen.data.database import Database, SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.modules.finance.documents.service import DocumentService
from forqen.modules.finance.documents.storage import DocumentStore
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.service import FinanceService
from forqen.services.auth import AccessControl, DemoAuthProvider, create_auth_provider
from forqen.services.business_service import BusinessService


@dataclass(frozen=True)
class AppServices:
    settings: Settings
    db: Database
    auth: DemoAuthProvider
    access: AccessControl
    businesses: BusinessService
    finance: FinanceService
    metrics: MetricsService
    ai: AIProvider
    documents: DocumentService
    assistant: FinancialAssistant


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("forqen").setLevel(level)


def build_services(settings: Settings | None = None) -> AppServices:
    settings = settings or load_settings()
    configure_logging(settings.log_level)

    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    if settings.seed_demo_data:
        seed_demo_data(db)

    return AppServices(
        settings=settings,
        db=db,
        auth=create_auth_provider(settings, db),
        access=AccessControl(db),
        businesses=BusinessService(db),
        finance=(finance := FinanceService()),
        metrics=(metrics := MetricsService(finance)),
        ai=(ai := create_ai_provider(settings.ai)),
        # Uploaded files live next to the database, in the git-ignored local data folder.
        documents=(documents := DocumentService(finance, DocumentStore(settings.database_path.parent / "documents"), ai)),
        assistant=FinancialAssistant(ai, AssistantTools(finance, metrics, extra=[reported_statements_tool(documents)])),
    )
