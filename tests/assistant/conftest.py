from datetime import date

import pytest

from forqen.ai.providers import AIProvider, AIReply
from forqen.assistant.core import Assistant
from forqen.assistant.plugins import build_registry
from forqen.config import AIProviderName
from forqen.errors import AIProviderError
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.models import InvoiceDraft
from forqen.modules.finance.service import FinanceService

TODAY = date(2026, 10, 9)


class ScriptedProvider(AIProvider):
    """A fake provider that replays scripted replies and records every request."""

    name = AIProviderName.GEMINI
    model = "test-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.requests.append({"messages": list(messages), "system": system, "tools": list(tools)})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def finance():
    return FinanceService(clock=lambda: TODAY)


@pytest.fixture
def registry(finance):
    return build_registry(finance, MetricsService(finance))


@pytest.fixture
def assistant(registry, finance):
    """Builds the assistant around a given provider, with the same clock as the calculations."""
    return lambda provider: Assistant(provider, registry, clock=finance.today, templates=False)  # the AI path; templates have their own tests


@pytest.fixture
def ctx(auth, access):
    return access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")


ROWS = [
    # August 2026
    ("05/08/2026", "Income", "100000", "Sales", "Alpha Retail"),
    ("06/08/2026", "Expense", "30000", "Rent", "Landlord Co"),
    ("07/08/2026", "Expense", "10000", "Marketing", "Meta"),
    ("08/08/2026", "Expense", "12000", "Stock", "Wholesaler"),
    # September 2026
    ("05/09/2026", "Income", "80000", "Sales", "Alpha Retail"),
    ("06/09/2026", "Expense", "30000", "Rent", "Landlord Co"),
    ("07/09/2026", "Expense", "25000", "Marketing", "Meta"),
    ("08/09/2026", "Expense", "12000", "Stock", "Wholesaler"),
    ("09/09/2026", "Owner investment", "50000", "Capital", "Owner"),
]


@pytest.fixture
def seeded(finance, ctx):
    rows = [{"row": i + 2, "date": d, "type": t, "amount": a, "category": c, "counterparty": cp, "description": f"r{i}"}
            for i, (d, t, a, c, cp) in enumerate(ROWS)]  # fmt: skip
    report = validate_rows(rows, ParseOptions(today=TODAY), finance.existing_records(ctx))
    finance.import_transactions(ctx, build_plan(report, [r["row"] for r in rows], source_name="test.csv"))
    finance.create_invoice(ctx, InvoiceDraft("INV-7", "Beta Stores", date(2026, 8, 1), date(2026, 9, 1), 20_000_00),
                           amount_paid_paise=5_000_00)  # fmt: skip
    return ctx


def provider_error(message="Gemini's rate limit or quota was reached."):
    return AIProviderError(message)


__all__ = ["ScriptedProvider", "AIReply", "TODAY", "provider_error"]
