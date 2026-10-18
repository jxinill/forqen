"""Authorisation at the moment of the write: every write re-checks the member's role and membership in the database.

A page is drawn with the member's role at that time; the member may be downgraded or removed before they click. Each
write below is attempted with the context from before the change (exactly what a page holds) and must be refused,
leaving every record of the business unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
import streamlit as st

from forqen.errors import PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role

PASSWORD = "harbour-lantern-42"


@pytest.fixture
def services(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "stale.db"))
    st.cache_resource.clear()
    from forqen.frontend.state import get_services

    yield get_services()
    st.cache_resource.clear()


@dataclass
class World:
    s: Any
    owner: Any  # the Owner's context (stays an Owner)
    member: Any  # the member's context, taken while they were an Owner too: what their open page holds
    ids: dict[str, Any]


def build(s) -> World:
    from forqen.modules.admin.models import ReminderDraft, StaffDraft, TaskDraft
    from forqen.modules.finance import importer as fin
    from forqen.modules.finance.metrics.repository import DataSource, SavedCalculationDraft, SavedInput
    from forqen.modules.finance.models import InvoiceDraft, PaymentDraft
    from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
    from forqen.modules.sales import importer as sal

    profile = BusinessProfileInput("Ravi Traders", "IN", "INR", BusinessType.RETAIL)
    ravi = s.accounts.sign_up("ravi@example.com", "Ravi", PASSWORD, business=profile)
    owner = s.access.open_business(ravi.principal, s.access.accessible_businesses(ravi.principal)[0][0].id)
    s.businesses.complete_setup(owner, profile, ai_enabled=False, fy_start_month=4)
    _, code = s.accounts.create_invite(owner, Role.OWNER)
    meera = s.accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code)
    member = s.access.open_business(meera.principal, owner.business.id)
    assert member.role is Role.OWNER

    today = s.finance.today()
    table = fin.read_table(fin.template_csv().encode(), "example.csv")
    report = fin.validate_rows(fin.build_staging(table, fin.guess_mapping(table.columns)), fin.ParseOptions(today=today))
    s.finance.import_transactions(owner, fin.build_plan(report, {c.row for c in report.checks}, source_name="example.csv"))
    invoice = s.finance.create_invoice(owner, InvoiceDraft("INV-1", "Alpha", today - timedelta(days=5), today + timedelta(days=5), 100_000))
    payment = s.finance.record_payment(owner, invoice, PaymentDraft(10_000, today))
    table = sal.read_table(sal.template_csv(sal.Shape.LINES).encode(), "sales.csv")
    sales_report = sal.validate_sales_rows(sal.build_staging(table, sal.guess_mapping(table.columns, sal.Shape.LINES)),
                                           sal.SalesParseOptions(sal.Shape.LINES, today=today))  # fmt: skip
    s.sales.import_orders(owner, sal.build_plan(sales_report), source_name="sales.csv", shape="lines", rows_in_file=3, confirmed_new=True)
    rows = [{"row": 2, "reference": "PB-1", "date": (today - timedelta(days=3)).strftime("%d/%m/%Y"), "supplier": "Vidyut",
             "product": "Copper wire", "quantity": "20", "unit_cost": "1540", "line_total": None, "unit": "roll"}]  # fmt: skip
    purchases = validate_purchase_rows(rows, InventoryParseOptions(today=today), known_products=s.inventory.known_products(owner))
    s.inventory.import_purchases(owner, purchases, source_name="bills.csv", confirmed=True)
    staff = s.admin.add_staff(owner, StaffDraft("Mahesh", "Cook"))
    task = s.admin.add_task(owner, TaskDraft("Call the supplier", due_date=today))
    reminder = s.admin.add_reminder(owner, ReminderDraft("Pay rent", today + timedelta(days=2)))
    saved = s.metrics.save(owner, SavedCalculationDraft(
        name="ROAS", metric_key="roas", inputs={"attributed_revenue": SavedInput("35000", DataSource.MANUAL),
                                               "ad_spend": SavedInput("10000", DataSource.MANUAL)},
        confirmations={}, result_status="", result_value=None, result_display="", result_text="", currency="INR",
        period_start=today - timedelta(days=30), period_end=today, channel="Meta Ads", data_source=DataSource.MANUAL,
        is_estimate=False))  # fmt: skip
    invite, _ = s.accounts.create_invite(owner, Role.VIEWER)
    doc = s.documents.analyse(owner, "statement.csv", fin.template_csv().encode())
    wire = next(p for p in s.inventory.products(owner) if p.name == "Copper wire")
    ids = dict(
        txn=s.finance.transactions(owner)[0].id, fin_batch=s.finance.import_batches(owner)[0].id, invoice=invoice,
        payment=payment, sales_batch=s.sales.import_batches(owner)[0].id, inv_batch=s.inventory.import_batches(owner)[0].id,
        product=wire, staff=staff, task=task, reminder=reminder, saved=saved, invite=invite.id, doc=doc,
        customer=s.parties.customers(owner)[0].id, today=today, plan=fin.build_plan(report, {c.row for c in report.checks},
        source_name="again.csv"), sales_plan=sal.build_plan(sales_report), purchases=purchases, owner_id=ravi.principal.user.id,
    )  # fmt: skip
    return World(s, owner, member, ids)


def writes(w: World) -> dict[str, Any]:
    """Every write a member can make, as the member's (stale) page would make it."""
    from forqen import data_control
    from forqen.modules.admin.models import ReminderDraft, StaffDraft, TaskDraft
    from forqen.modules.finance.models import InvoiceDraft, PaymentDraft, TransactionType
    from forqen.modules.inventory.models import AdjustmentDraft, AdjustmentReason
    from forqen.modules.inventory.service import CountEntry
    from forqen.models.parties import CustomerDraft, ProductDraft, ProductKind

    s, c, i = w.s, w.member, w.ids
    today = i["today"]
    profile = BusinessProfileInput("Taken Over", "IN", "INR", BusinessType.RETAIL)
    return {
        "finance.import_transactions": lambda: s.finance.import_transactions(c, i["plan"]),
        "finance.reclassify_transaction": lambda: s.finance.reclassify_transaction(c, i["txn"], TransactionType.EXPENSE, "Misc"),
        "finance.delete_import": lambda: s.finance.delete_import(c, i["fin_batch"]),
        "finance.create_invoice": lambda: s.finance.create_invoice(c, InvoiceDraft("INV-2", "Beta", today, today, 5_000)),
        "finance.update_invoice": lambda: s.finance.update_invoice(c, i["invoice"], InvoiceDraft("INV-9", "Beta", today, today, 5_000)),
        "finance.delete_invoice": lambda: s.finance.delete_invoice(c, i["invoice"]),
        "finance.record_payment": lambda: s.finance.record_payment(c, i["invoice"], PaymentDraft(1_000, today)),
        "finance.delete_payment": lambda: s.finance.delete_payment(c, i["payment"]),
        "documents.save_reference": lambda: s.documents.save_reference(c, i["doc"], b"Date,Amount\n"),
        "metrics.delete_saved": lambda: s.metrics.delete_saved(c, i["saved"]),
        "sales.import_orders": lambda: s.sales.import_orders(c, i["sales_plan"], source_name="x.csv", shape="lines", rows_in_file=3,
                                                             confirmed_new=True),  # fmt: skip
        "sales.delete_import": lambda: s.sales.delete_import(c, i["sales_batch"]),
        "inventory.import_purchases": lambda: s.inventory.import_purchases(c, i["purchases"], source_name="y.csv", confirmed=True),
        "inventory.record_counts": lambda: s.inventory.record_counts(c, [CountEntry(i["product"].id, Decimal(18))], today),
        "inventory.adjust": lambda: s.inventory.adjust(c, AdjustmentDraft(i["product"].id, today, Decimal(-1), AdjustmentReason.DAMAGED)),
        "inventory.update_stock_settings": lambda: s.inventory.update_stock_settings(c, i["product"].id, ProductKind.STOCK, False, None),
        "inventory.delete_import": lambda: s.inventory.delete_import(c, i["inv_batch"]),
        "admin.add_staff": lambda: s.admin.add_staff(c, StaffDraft("New person")),
        "admin.update_staff": lambda: s.admin.update_staff(c, i["staff"], StaffDraft("Renamed")),
        "admin.delete_staff": lambda: s.admin.delete_staff(c, i["staff"]),
        "admin.add_task": lambda: s.admin.add_task(c, TaskDraft("New task")),
        "admin.update_task": lambda: s.admin.update_task(c, i["task"], TaskDraft("Renamed task")),
        "admin.complete_task": lambda: s.admin.complete_task(c, i["task"]),
        "admin.delete_task": lambda: s.admin.delete_task(c, i["task"]),
        "admin.add_reminder": lambda: s.admin.add_reminder(c, ReminderDraft("New reminder", today)),
        "admin.update_reminder": lambda: s.admin.update_reminder(c, i["reminder"], ReminderDraft("Renamed", today)),
        "admin.complete_reminder": lambda: s.admin.complete_reminder(c, i["reminder"]),
        "admin.delete_reminder": lambda: s.admin.delete_reminder(c, i["reminder"]),
        "parties.create_customer": lambda: s.parties.create_customer(c, CustomerDraft("New customer")),
        "parties.update_customer": lambda: s.parties.update_customer(c, i["customer"], CustomerDraft("Renamed customer")),
        "parties.create_product": lambda: s.parties.create_product(c, ProductDraft("New product")),
        "business.update_profile": lambda: s.businesses.update_profile(c, profile),
        "business.complete_setup": lambda: s.businesses.complete_setup(c, profile, ai_enabled=True, fy_start_month=1),
        "business.set_choices": lambda: s.businesses.set_choices(c, ai_enabled=True, share_names=True, fy_start_month=1),
        "business.dismiss_checklist": lambda: s.businesses.dismiss_checklist(c),
        "accounts.create_invite": lambda: s.accounts.create_invite(c, Role.OWNER),
        "accounts.revoke_invite": lambda: s.accounts.revoke_invite(c, i["invite"]),
        "accounts.change_role": lambda: s.accounts.change_role(c, i["owner_id"], Role.VIEWER),
        "accounts.remove_member": lambda: s.accounts.remove_member(c, i["owner_id"]),
        "accounts.reset_member_password": lambda: s.accounts.reset_member_password(c, i["owner_id"]),
        "data.export_business": lambda: data_control.export_business(s, c),
        "data.delete_business": lambda: data_control.delete_business(s, c, "Ravi Traders"),
    }


def snapshot(s, business_id: str) -> dict[str, list]:
    out = {}
    with s.db.transaction() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            columns = [c[1] for c in conn.execute(f"PRAGMA table_info({table})")]
            key = "business_id" if "business_id" in columns else ("id" if table == "businesses" else None)
            if key:
                out[table] = [tuple(r) for r in conn.execute(f"SELECT * FROM {table} WHERE {key} = ? ORDER BY rowid", (business_id,))]  # noqa: S608
    return out


@pytest.mark.parametrize("change", ["downgraded to Viewer", "removed from the business"])
def test_every_write_is_refused_after_the_member_lost_the_right(services, change):
    w = build(services)
    if change == "downgraded to Viewer":
        services.accounts.change_role(w.owner, w.member.principal.user.id, Role.VIEWER)
    else:
        services.accounts.remove_member(w.owner, w.member.principal.user.id)
    before = snapshot(services, w.owner.business.id)
    allowed = []
    for name, write in writes(w).items():
        try:
            write()
        except PermissionDeniedError:
            continue
        allowed.append(name)
    assert allowed == []
    assert snapshot(services, w.owner.business.id) == before  # nothing changed, and nothing was logged as done


def test_a_removed_member_cannot_leave_twice_and_a_viewer_still_can(services):
    from forqen import data_control

    w = build(services)
    services.accounts.change_role(w.owner, w.member.principal.user.id, Role.VIEWER)
    data_control.leave_business(services, w.member)  # leaving needs no permission: any member may leave
    with pytest.raises(PermissionDeniedError):
        data_control.leave_business(services, w.member)  # but only while still a member


def test_the_same_writes_work_while_the_member_keeps_the_right(services):
    """The writes above are real: with the role unchanged, a sample of them goes through (so refusals are not an accident)."""
    w = build(services)
    for name in ("admin.add_staff", "parties.create_customer", "admin.complete_task", "business.dismiss_checklist", "finance.create_invoice"):
        writes(w)[name]()
