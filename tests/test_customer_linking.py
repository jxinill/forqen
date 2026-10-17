"""Upgrading an existing database: invoices are linked to shared customers by exact name, nothing is guessed,
data is preserved, the change is audited; new invoices then match customers ignoring case and spacing."""

from datetime import date

import pytest

from forqen.app_factory import build_services
from forqen.data import database as dbmod
from forqen.data.database import SQLiteDatabase
from forqen.data.parties import CustomerRepository
from forqen.data.seed import DEMO_BUSINESSES, DEMO_MEMBERSHIPS, DEMO_USERS
from forqen.models.parties import CustomerType
from forqen.modules.finance.calculations import compute_totals
from forqen.modules.finance.models import InvoiceDraft
from forqen.services.parties import customer_link_report

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"

# (business, number, customer name as typed on the invoice, amount paise)
OLD_INVOICES = [
    (TRADERS, "T-1", "Sharma Traders", 10_000_00),
    (TRADERS, "T-2", "Sharma Traders", 5_000_00),
    (TRADERS, "T-3", "sharma traders ", 2_000_00),  # differs only by case/spacing: must NOT be merged
    (TRADERS, "T-4", "Sharma Traders Pvt Ltd", 7_000_00),  # a different name: separate customer
    (KITCHEN, "K-1", "Sharma Traders", 3_000_00),  # same name in another business: separate customer
]


def build_schema_4(path):
    """A database as an install from before Phase 2.0 would have it, filled with plain SQL."""
    real = dbmod.MIGRATIONS
    dbmod.MIGRATIONS = real[:4]
    try:
        db = SQLiteDatabase(path)
        db.migrate()
    finally:
        dbmod.MIGRATIONS = real
    with db.transaction() as conn:  # the demo users and businesses with the columns schema 4 had (plain SQL, like then)
        for u in DEMO_USERS:
            conn.execute("INSERT INTO users (id, email, display_name, created_at) VALUES (?, ?, ?, '')", (u.id, u.email, u.display_name))
        for business_id, b in DEMO_BUSINESSES:
            conn.execute("INSERT INTO businesses (id, name, country_code, currency_code, business_type, state, city, is_demo, "
                         "created_at, updated_at) VALUES (?, ?, 'IN', 'INR', ?, ?, ?, 1, '', '')",
                         (business_id, b.name, str(b.business_type), b.state, b.city))  # fmt: skip
        for user_id, business_id, role in DEMO_MEMBERSHIPS:
            conn.execute("INSERT INTO memberships (user_id, business_id, role, created_at) VALUES (?, ?, ?, '')",
                         (user_id, business_id, str(role)))  # fmt: skip
    with db.transaction() as conn:
        for biz, number, customer, amount in OLD_INVOICES:
            conn.execute("INSERT INTO finance_invoices (business_id, invoice_number, number_key, customer_name, issue_date, due_date, "
                         "amount_paise, is_demo, created_at, updated_at) VALUES (?, ?, ?, ?, '2026-08-01', '2026-09-01', ?, 0, '', '')",
                         (biz, number, number.lower(), customer, amount))  # fmt: skip
        for n, (kind, amount) in enumerate([("income", 50_000_00), ("expense", 20_000_00), ("income", 9_000_00)]):
            conn.execute("INSERT INTO finance_transactions (business_id, txn_date, description, category, txn_type, amount_paise, "
                         "counterparty, payment_status, source, fingerprint, is_demo, created_at) "
                         "VALUES (?, '2026-09-0' || ?, 'old row', 'Sales', ?, ?, 'Sharma Traders', 'paid', 'import', ?, 0, '')",
                         (TRADERS, n + 1, kind, amount, f"fp{n}"))  # fmt: skip
    return db


@pytest.fixture
def upgraded(settings):
    build_schema_4(settings.database_path)
    services = build_services(settings)  # applies migrations 5 to the latest
    services.finance._clock = lambda: TODAY
    return services


def ctx(services, business):
    return services.access.open_business(services.auth.sign_in("usr_demo_asha"), business)


def test_existing_invoices_are_linked_by_exact_name_and_nothing_is_guessed(upgraded):
    traders = ctx(upgraded, TRADERS)
    customers = {c.name: c for c in upgraded.parties.customers(traders)}
    assert set(customers) == {"Sharma Traders", "sharma traders ", "Sharma Traders Pvt Ltd"}
    assert all(c.customer_type is CustomerType.NOT_SET for c in customers.values())
    links = {v.invoice.invoice_number: v.invoice.customer_id for v in upgraded.finance.invoices(traders)}
    assert links["T-1"] == links["T-2"] == customers["Sharma Traders"].id
    assert links["T-3"] == customers["sharma traders "].id != links["T-1"]
    assert links["T-4"] == customers["Sharma Traders Pvt Ltd"].id

    report = customer_link_report(traders)
    assert report.unlinked_invoices == ()
    assert report.name_variants == (("Sharma Traders", "sharma traders "),)  # reported for review, not merged

    kitchen = ctx(upgraded, KITCHEN)
    [kitchen_customer] = upgraded.parties.customers(kitchen)
    assert kitchen_customer.id != customers["Sharma Traders"].id  # tenant-scoped
    assert customer_link_report(kitchen).is_clean


def test_upgrade_preserves_finance_figures_and_is_audited(upgraded):
    traders = ctx(upgraded, TRADERS)
    totals = upgraded.finance.overview(traders).totals
    assert totals == compute_totals(upgraded.finance.transactions(traders))
    assert (totals.revenue_paise, totals.expenses_paise) == (59_000_00, 20_000_00)
    assert sum(v.invoice.amount_paise for v in upgraded.finance.invoices(traders)) == 24_000_00
    audit = [e for e in traders.audit_log().recent(50) if e.action == "customers.linked_from_invoices"]
    assert len(audit) == 1 and "3 customer record(s)" in audit[0].details and "4 invoice(s)" in audit[0].details


def test_new_invoices_match_customers_ignoring_case_and_spacing(settings):
    services = build_services(settings)
    services.finance._clock = lambda: TODAY
    traders = ctx(services, TRADERS)

    def add(number, name):
        services.finance.create_invoice(traders, InvoiceDraft(number, name, date(2026, 9, 1), date(2026, 9, 30), 1_000_00))
        return next(v.invoice.customer_id for v in services.finance.invoices(traders) if v.invoice.invoice_number == number)

    first = add("N-1", "Sharma Traders")
    assert add("N-2", "  SHARMA   traders ") == first  # same customer: case and spaces ignored
    assert add("N-3", "Sharma Traders Pvt Ltd") != first  # no fuzzy matching
    assert [c.name for c in services.parties.customers(traders)] == ["Sharma Traders", "Sharma Traders Pvt Ltd"]
    created = [e for e in traders.audit_log().recent(50) if e.action == "customer.created"]
    assert len(created) == 2


def test_an_ambiguous_name_links_to_the_exact_match_first(upgraded):
    traders = ctx(upgraded, TRADERS)
    repo = traders.repository(CustomerRepository)
    assert repo.find("sharma traders ").name == "sharma traders "  # exact spelling wins
    assert repo.find("SHARMA TRADERS").name == "Sharma Traders"  # otherwise the oldest of the variants
