"""Invoices and payments survive restarts; a restart reopens the business the user was using.

"Restart" here means building a completely new set of services and a new SQLite connection
on the same database file, exactly what happens when the app process starts again.
"""

from dataclasses import replace
from datetime import date

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.app_factory import build_services
from forqen.config import PROJECT_ROOT
from forqen.data.database import LATEST_SCHEMA_VERSION
from forqen.errors import PermissionDeniedError
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.models import InvoiceDraft, InvoiceStatus, PaymentDraft
from forqen.modules.finance.service import FinanceService
from tests.sidebar import pick_business

TODAY = date(2026, 10, 9)


def restart(settings):
    """A fresh process: new services, new database connection, same file."""
    services = build_services(settings)
    services = replace(services, finance=FinanceService(clock=lambda: TODAY))
    principal = services.auth.sign_in("usr_demo_asha")
    return services, principal


def open_traders(services, principal):
    return services.access.open_business(principal, "biz_demo_traders")


def test_invoice_scenario_survives_two_restarts(settings):
    # Existing transaction data that must not be touched.
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    rows = [
        {"row": 2, "date": "05/09/2026", "type": "Income", "amount": "50000", "category": "Sales", "description": "a"},
        {"row": 3, "date": "06/09/2026", "type": "Expense", "amount": "20000", "category": "Rent", "description": "b"},
    ]
    report = validate_rows(rows, ParseOptions(today=TODAY), services.finance.existing_records(ctx))
    services.finance.import_transactions(ctx, build_plan(report, [2, 3], source_name="bank.csv"))
    totals_before = services.finance.overview(ctx).totals

    # 1–2. Create ₹10,000 with ₹4,000 paid → ₹6,000 outstanding.
    invoice_id = services.finance.create_invoice(
        ctx, InvoiceDraft("INV-PERSIST-1", "Alpha Retail", date(2026, 9, 1), date(2026, 10, 31), 10_000_00),
        amount_paid_paise=4_000_00,
    )  # fmt: skip
    view = services.finance.invoices(ctx)[0]
    assert (view.invoice.id, view.outstanding_paise, view.status) == (invoice_id, 6_000_00, InvoiceStatus.PARTIALLY_PAID)

    # 3–4. Restart: same ID, amount, status, balance.
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    [view] = services.finance.invoices(ctx)
    assert view.invoice.id == invoice_id
    assert view.invoice.invoice_number == "INV-PERSIST-1"
    assert view.invoice.amount_paise == 10_000_00
    assert view.invoice.paid_paise == 4_000_00
    assert view.status is InvoiceStatus.PARTIALLY_PAID
    assert view.outstanding_paise == 6_000_00

    # 5–6. Another ₹2,000 → ₹4,000 outstanding.
    services.finance.record_payment(ctx, invoice_id, PaymentDraft(2_000_00, date(2026, 10, 5), "UPI"))
    assert services.finance.invoices(ctx)[0].outstanding_paise == 4_000_00

    # 7–8. Restart again: invoice and full payment history intact.
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    [view] = services.finance.invoices(ctx)
    assert (view.invoice.id, view.outstanding_paise, view.invoice.paid_paise) == (invoice_id, 4_000_00, 6_000_00)
    payments = services.finance.payments(ctx, invoice_id)
    assert [(p.amount_paise, p.payment_date) for p in payments] == [(4_000_00, date(2026, 9, 1)), (2_000_00, date(2026, 10, 5))]
    assert payments[1].note == "UPI"

    # 9. Transactions and overview unchanged; invoices did not leak into revenue.
    overview = services.finance.overview(ctx)
    assert overview.totals == totals_before
    assert overview.receivables.outstanding_paise == 4_000_00
    assert len(services.finance.transactions(ctx)) == 2


def test_edits_to_invoices_persist(settings):
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    invoice_id = services.finance.create_invoice(
        ctx, InvoiceDraft("INV-EDIT", "Beta", date(2026, 9, 1), date(2026, 9, 30), 5_000_00)
    )
    services.finance.update_invoice(ctx, invoice_id, InvoiceDraft("INV-EDIT", "Beta Traders", date(2026, 9, 1), date(2026, 11, 30), 7_500_00))

    services, asha = restart(settings)
    [view] = services.finance.invoices(open_traders(services, asha))
    assert (view.invoice.customer_name, view.invoice.amount_paise, view.invoice.due_date) == ("Beta Traders", 7_500_00, date(2026, 11, 30))


def test_upgrading_the_schema_keeps_existing_invoices(settings):
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    services.finance.create_invoice(ctx, InvoiceDraft("INV-OLD", "Gamma", date(2026, 9, 1), date(2026, 9, 30), 1_000_00))
    # Roll the schema back to version 2, as an older install would have it.
    with services.db.transaction() as conn:
        conn.execute("DROP TABLE user_preferences")
        conn.execute("DELETE FROM schema_version WHERE version = 3")

    services, asha = restart(settings)  # applies migration 3 again
    assert [v.invoice.invoice_number for v in services.finance.invoices(open_traders(services, asha))] == ["INV-OLD"]
    with services.db.transaction() as conn:
        assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == LATEST_SCHEMA_VERSION


# ------------------------------------------------------------------ business chosen after a restart


def test_restart_reopens_the_last_selected_business(settings):
    services, asha = restart(settings)
    assert services.access.preferred_business(asha) is None  # nothing used yet
    services.access.remember_business(asha, "biz_demo_traders")

    services, asha = restart(settings)
    assert services.access.preferred_business(asha) == "biz_demo_traders"


def test_falls_back_to_the_business_with_the_latest_activity(settings):
    services, asha = restart(settings)
    ctx = open_traders(services, asha)
    services.finance.create_invoice(ctx, InvoiceDraft("INV-1", "Alpha", date(2026, 9, 1), date(2026, 9, 30), 100_00))

    services, asha = restart(settings)
    assert services.access.preferred_business(asha) == "biz_demo_traders"


def test_remembered_business_is_ignored_after_access_is_removed(settings):
    services, asha = restart(settings)
    services.access.remember_business(asha, "biz_demo_kitchen")
    with services.db.transaction() as conn:
        conn.execute("DELETE FROM memberships WHERE user_id = 'usr_demo_asha' AND business_id = 'biz_demo_kitchen'")
    assert services.access.preferred_business(asha) is None
    with pytest.raises(PermissionDeniedError):
        services.access.remember_business(asha, "biz_demo_textiles")


def test_full_app_restart_keeps_business_and_shows_invoices(settings, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(settings.database_path))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    app = str(PROJECT_ROOT / "app.py")
    st.cache_resource.clear()

    first = AppTest.from_file(app, default_timeout=30)
    first.run()
    services, asha = restart(settings)
    alphabetical_first = services.access.accessible_businesses(asha)[0][0].id
    assert first.session_state["fq_business_id"] == alphabetical_first  # nothing remembered yet
    assert alphabetical_first != "biz_demo_traders"  # so the switch below is a real change
    traders = services.access.open_business(asha, "biz_demo_traders").business.name
    pick_business(first, traders)  # the sidebar's business switcher menu
    assert first.session_state["fq_business_id"] == "biz_demo_traders"

    services, asha = restart(settings)
    services.finance.create_invoice(
        open_traders(services, asha), InvoiceDraft("INV-UI", "Alpha", date(2026, 9, 1), date(2026, 9, 30), 10_000_00)
    )

    st.cache_resource.clear()  # app restart: new process-wide services, new session
    second = AppTest.from_file(app, default_timeout=30)
    second.run()
    assert not second.exception
    assert second.session_state["fq_business_id"] == "biz_demo_traders"
    st.cache_resource.clear()
