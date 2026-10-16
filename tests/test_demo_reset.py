"""tools/reset_demo_data.py: refuses anything not positively demo, dry run changes nothing, apply backs up first."""

import hashlib
import sqlite3
from dataclasses import replace
from datetime import date, datetime

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.demo_reset import ResetRefused, apply_reset, plan_reset
from forqen.demo.profiles import DemoProfile, generate
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.models import InvoiceDraft
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
from tools.reset_demo_data import main

AS_OF = date(2026, 10, 9)


@pytest.fixture
def setup(tmp_path):
    """An existing install: identical imported rows in Traders and Kitchen (as before Phase 2.1), an invoice in
    Traders, and a real, non-demo business with its own records that must never be touched."""
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "forqen.db", demo_mode=True)
    services = build_services(settings)
    services.finance._clock = lambda: AS_OF
    asha = services.auth.sign_in("usr_demo_asha")
    rows = [{"row": 2, "date": "05/09/2026", "type": "Income", "amount": "80000", "category": "Sales", "description": "a"},
            {"row": 3, "date": "06/09/2026", "type": "Expense", "amount": "30000", "category": "Rent", "description": "b"}]  # fmt: skip
    for biz in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = services.access.open_business(asha, biz)
        report = validate_rows(rows, ParseOptions(today=AS_OF), services.finance.existing_records(ctx))
        services.finance.import_transactions(ctx, build_plan(report, [2, 3], source_name="same-file.csv"))
    traders = services.access.open_business(asha, "biz_demo_traders")
    services.finance.create_invoice(traders, InvoiceDraft("INV-1", "Alpha", date(2026, 9, 1), date(2026, 9, 30), 500_00))
    with services.db.transaction() as conn:  # a real customer business, not a demo one
        conn.execute("INSERT INTO businesses (id, name, country_code, currency_code, business_type, state, city, is_demo, "
                     "created_at, updated_at) VALUES ('biz_real', 'Real Shop', 'IN', 'INR', 'retail', 'Goa', 'Panaji', 0, '', '')")
        conn.execute("INSERT INTO memberships (user_id, business_id, role, created_at) VALUES ('usr_demo_asha', 'biz_real', 'owner', '')")
    real = services.access.open_business(asha, "biz_real")
    report = validate_rows(rows, ParseOptions(today=AS_OF), services.finance.existing_records(real))
    services.finance.import_transactions(real, build_plan(report, [2, 3], source_name="real.csv"))
    for ctx in (traders, real):  # an earlier purchase import in a demo business, and the real shop's own stock records
        purchase = [{"row": 2, "reference": "B-1", "date": "04/09/2026", "supplier": "Local Supplier", "product": "Real item",
                     "quantity": "4", "unit_cost": "250", "line_total": None, "unit": "piece"}]  # fmt: skip
        checked = validate_purchase_rows(purchase, InventoryParseOptions(today=AS_OF), known_products=services.inventory.known_products(ctx))
        services.inventory.import_purchases(ctx, checked, source_name="purchases.csv", confirmed=True)
    return settings, services


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def count(db, table, business):
    with sqlite3.connect(db) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ?", (business,)).fetchone()[0]  # noqa: S608


# ------------------------------------------------------------------ refusal


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE businesses SET is_demo = 0 WHERE id = 'biz_demo_traders'",  # demo flag cleared
        "UPDATE businesses SET name = 'Rao Traders' WHERE id = 'biz_demo_kitchen'",  # renamed: may now hold real data
    ],
    ids=["not-flagged-demo", "renamed"],
)
def test_refuses_when_a_target_is_not_positively_a_demo_business(setup, tamper, capsys):
    settings, services = setup
    with services.db.transaction() as conn:
        conn.execute(tamper)
    before = digest(settings.database_path)
    with pytest.raises(ResetRefused, match="cannot be positively identified"):
        plan_reset(settings.database_path, AS_OF)
    assert main(["--database", str(settings.database_path), "--as-of", "2026-10-09", "--apply"]) == 2
    assert "REFUSED" in capsys.readouterr().err
    assert digest(settings.database_path) == before
    assert not (settings.database_path.parent / "backups").exists()


def test_refuses_a_missing_database(tmp_path):
    with pytest.raises(ResetRefused, match="No database"):
        plan_reset(tmp_path / "nope.db", AS_OF)


# ------------------------------------------------------------------ dry run


def test_dry_run_reports_and_changes_nothing(setup, capsys):
    settings, _ = setup
    before = digest(settings.database_path)
    assert main(["--database", str(settings.database_path), "--as-of", "2026-10-09"]) == 0
    out = capsys.readouterr().out
    assert digest(settings.database_path) == before
    assert not (settings.database_path.parent / "backups").exists()

    traders, kitchen = generate(DemoProfile.TRADERS, AS_OF), generate(DemoProfile.KITCHEN, AS_OF)
    assert "DRY RUN" in out and "--apply" in out
    assert "Demo Traders Pvt. Ltd. [biz_demo_traders]" in out
    assert ("delete: 1 inventory purchase_lines, 1 inventory purchases, 1 inventory import_batches, 2 transactions, "
            "1 import_batches, 1 invoices, 1 customers, 1 products, 1 suppliers  (10 rows)") in out  # the invoice's customer too
    for data in (traders, kitchen):
        assert (f"insert: {len(data.transactions)} transactions, {len(data.invoices)} invoices, {len(data.orders)} sales orders, "
                f"{len(data.customers)} customers, {len(data.products)} products, {len(data.purchases)} purchases, "
                f"{len(data.counts)} stock counts, {len(data.adjustments)} stock adjustments") in out
    assert "Demo New Shop" in out and "left empty on purpose" in out
    assert "Real Shop" not in out and "biz_real" not in out


# ------------------------------------------------------------------ apply


@pytest.mark.slow
def test_apply_backs_up_then_replaces_only_the_demo_businesses(setup):
    settings, _ = setup
    db = settings.database_path
    real_before = count(db, "finance_transactions", "biz_real")
    plan = plan_reset(db, AS_OF)
    backup = apply_reset(plan, settings, backup_dir=db.parent / "backups", now=datetime(2026, 10, 12, 9, 30, 5))

    assert backup.name == "forqen-20261012-093005.db" and backup.parent == db.parent / "backups"
    assert count(backup, "finance_transactions", "biz_demo_traders") == 2  # backup holds the old data
    traders, kitchen = generate(DemoProfile.TRADERS, AS_OF), generate(DemoProfile.KITCHEN, AS_OF)
    assert count(db, "finance_transactions", "biz_demo_traders") == len(traders.transactions)
    assert count(db, "finance_invoices", "biz_demo_traders") == len(traders.invoices)
    assert count(db, "finance_transactions", "biz_demo_kitchen") == len(kitchen.transactions)
    for biz, data in (("biz_demo_traders", traders), ("biz_demo_kitchen", kitchen)):
        assert count(db, "sales_orders", biz) == len(data.orders)
        assert count(db, "sales_order_lines", biz) == sum(len(o.draft.lines) for o in data.orders)
        assert count(db, "customers", biz) == len(data.customers) and count(db, "products", biz) == len(data.products)
    assert count(backup, "customers", "biz_demo_traders") == 1  # the old customer is in the backup
    for table in ("finance_transactions", "sales_orders", "customers", "products"):
        assert count(db, table, "biz_demo_newshop") == 0
    for biz, data in (("biz_demo_traders", traders), ("biz_demo_kitchen", kitchen)):
        assert count(db, "inventory_purchases", biz) == len(data.purchases)
        assert count(db, "inventory_purchase_lines", biz) == sum(len(x.draft.lines) for x in data.purchases)
        assert count(db, "inventory_counts", biz) == len(data.counts)
        assert count(db, "inventory_adjustments", biz) == len(data.adjustments)
    assert count(backup, "inventory_purchases", "biz_demo_traders") == 1  # the earlier import is in the backup
    for table in ("inventory_purchases", "inventory_counts", "inventory_adjustments", "suppliers"):
        assert count(db, table, "biz_demo_newshop") == 0
    assert count(db, "finance_transactions", "biz_real") == real_before  # untouched
    assert count(db, "inventory_purchases", "biz_real") == 1 and count(db, "suppliers", "biz_real") == 1
    with sqlite3.connect(db) as conn:
        audits = conn.execute("SELECT business_id, details FROM audit_log WHERE action = 'demo.reset' ORDER BY business_id").fetchall()
        assert [a[0] for a in audits] == ["biz_demo_kitchen", "biz_demo_newshop", "biz_demo_traders"]
        assert all("forqen-20261012-093005.db" in a[1] for a in audits)
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE business_id = 'biz_real' AND action = 'demo.reset'").fetchone()[0] == 0


def test_apply_refuses_if_the_database_changed_after_the_dry_run(setup):
    settings, services = setup
    plan = plan_reset(settings.database_path, AS_OF)
    with services.db.transaction() as conn:
        conn.execute("UPDATE businesses SET is_demo = 0 WHERE id = 'biz_demo_kitchen'")
    with pytest.raises(ResetRefused):
        apply_reset(plan, settings, backup_dir=settings.database_path.parent / "backups")
    assert not (settings.database_path.parent / "backups").exists()


def test_apply_refuses_outside_demo_mode(setup):
    settings, _ = setup
    plan = plan_reset(settings.database_path, AS_OF)
    with pytest.raises(ResetRefused, match="FORQEN_DEMO_MODE=true"):
        apply_reset(plan, replace(settings, demo_mode=False), backup_dir=settings.database_path.parent / "backups")
    assert not (settings.database_path.parent / "backups").exists()
