"""An Owner's control over a business's data, and a member's over their own account.

* Export: every row of the business, one CSV per table (human-readable columns, money in rupees with paise, ISO
  dates), the uploaded documents, and a README. Cells that a spreadsheet would run as a formula (starting with =, +,
  -, @, a tab or a carriage return) get a leading apostrophe, so they are read as text; numbers stay plain numbers.
* Delete a business: Owner only, after typing the business's exact name. Each module deletes its own records through
  its own repository (table ownership), then the shared records, activity log, invites, memberships, preferences that
  point at it and the business row; its uploaded files go too. A security event records the deletion, without its data.
* Leave a business: any member except the last Owner. Delete my account: refused while the user is the last Owner of a
  business (hand it over or delete it first), so no business is ever left without an Owner. Nothing sends email.

Backups: database backup files (data/backups) are copies taken by tools/backup_db.py, before database updates and
before demo resets. They can still contain deleted data until the rotation removes them (forqen/data/backups.py: the
newest copy of each of the last 7 days and 4 weeks that have a backup is kept; it runs whenever a backup is made).
"""

from __future__ import annotations

import csv
import io
import shutil
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from forqen.data.accounts import AccountRepository
from forqen.data.backups import KEEP_DAILY, KEEP_WEEKLY
from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.data.question_log import QuestionLogRepository
from forqen.data.repositories import (
    AuditLogRepository,
    BusinessExportReader,
    BusinessRepository,
    MembershipRepository,
    UserPreferenceRepository,
)
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.cells import FORMULA_STARTS, NUMBER, safe_cell  # noqa: F401 (re-exported for callers)
from forqen.models.identity import Permission, Role
from forqen.models.money import rupees_text
from forqen.modules.admin.payroll_repository import PAYROLL_TABLES, PayrollRepository
from forqen.modules.admin.repository import AdminRepository
from forqen.modules.finance.repository import FinanceRepository
from forqen.modules.inventory.repository import InventoryRepository
from forqen.modules.sales.repository import SalesRepository

if TYPE_CHECKING:
    from forqen.app_factory import AppServices
    from forqen.services.auth import BusinessContext, Principal


def backups_note(keep_daily: int = KEEP_DAILY, keep_weekly: int = KEEP_WEEKLY) -> str:
    """What happens to deleted data in backups, with this copy of Forqen's rotation settings."""
    return (f"Backup copies of the database (in the data/backups folder on the computer running Forqen) can still contain "
            f"deleted data until they are removed. Each time a backup is made, older copies are removed except the newest "
            f"copy of each of the last {keep_daily} days and of each of the last {keep_weekly} weeks that have a backup, so "
            f"deleted data stays in backups for about {keep_weekly} weeks after the last backup that contained it, as long "
            f"as backups keep being made. Copies someone made by hand are kept until they delete them.")  # fmt: skip


BACKUPS_NOTE = backups_note()  # with the default rotation
SKIP_COLUMNS = {"business_id", "code_hash", "fingerprint", "number_key", "name_key",  # internal keys, no meaning for a reader
                "image"}  # the logo's bytes: saved as logo.png in the export instead
HEADER_NAMES = {"is_demo": "Demo data", "is_sample": "Sample business", "txn_date": "Date", "txn_type": "Type",
                "ai_enabled": "AI explanations on", "share_names": "Names shared with AI",
                "fy_start_month": "Financial year starts (month)"}  # fmt: skip
FLAG_COLUMNS = {"ai_enabled", "share_names", "setup_done", "checklist_dismissed", "active"}  # stored as 0/1, shown as no/yes
TABLE_NOTES = {
    "finance_transactions": "Income, expenses and other money movements you imported or entered.",
    "finance_invoices": "Invoices issued to customers.",
    "finance_invoice_payments": "Payments received against invoices.",
    "finance_import_batches": "Each file imported into Finance.",
    "finance_documents": "Uploaded bank statements and documents (the files themselves are in the documents folder).",
    "finance_saved_metrics": "Calculations saved in the Metrics Center.",
    "sales_orders": "Sales orders (Sales booked).", "sales_order_lines": "The items of each sales order.",
    "sales_import_batches": "Each file imported into Sales.",
    "finance_tally_vouchers": "Each voucher seen in a Tally file, with Tally's identifier, whether it was imported, and why not.",
    "finance_tally_records": "Which Forqen records each Tally voucher became.",
    "finance_tally_lines": "Stock lines of the vouchers imported from Tally.",
    "finance_tally_mappings": "How you chose to read each Tally ledger, remembered for next time.",
    "finance_tally_imports": "Each Tally file imported.",
    "finance_tally_masters": "Customers, suppliers and products that a Tally import created.",
    "inventory_purchase_dismissed": "Bank lines you said were not a given purchase.",
    "inventory_photo_log": "Bills read from photos: counts of fields only, never a value from a bill.",
    "inventory_batch_counts": "Stock counts of one batch.", "inventory_purchases": "Stock purchases.", "inventory_purchase_lines": "The items of each stock purchase.",
    "inventory_counts": "Stock counts.", "inventory_adjustments": "Stock adjustments with their reasons.",
    "inventory_import_batches": "Each file imported into Inventory.",
    "customers": "Customers.", "products": "Products and their stock settings.", "suppliers": "Suppliers.",
    "admin_staff": "Staff directory.", "admin_tasks": "Tasks.", "admin_reminders": "Reminders.",
    "admin_payroll_settings": "How monthly salary is prorated, and the pay day.", "admin_pay_setups": "Pay of each staff member, with its history.",
    "admin_attendance": "Attendance per staff member per day.", "admin_advances": "Advances given to staff.",
    "admin_payroll_items": "Additions and deductions in payroll.", "admin_payroll_months": "Payroll months and their status.",
    "admin_payroll_lines": "Finalised payroll, one line per staff member per month.", "admin_payroll_payments": "Payments of finalised payroll.",
    "admin_payroll_dismissed": "Finance transactions rejected as a month's salaries.",
    "audit_log": "The activity log: who did what, and when.", "invites": "Invitations to join the business (codes are not included).",
    "memberships": "Who has access, by user id (see members.csv for names).",
    "business_logos": "When the logo was last changed (the logo itself is logo.png).",
    "finance_billing_docs": "Invoices and quotations made in Forqen (numbers, customer details, totals, status).",
    "finance_billing_lines": "The lines of each invoice and quotation made in Forqen.",
    "finance_number_series": "The last number used for invoices and quotations in each financial year.",
    "question_log": "Questions asked to the assistant (names replaced by labels), how each was answered, the tools and exact "
                    "dates used, and thumbs up or down. Answer texts are not kept.",
}  # fmt: skip


# ---------------------------------------------------------------------------------------------------- export


def _header(column: str) -> str:
    if column.endswith("_paise"):
        return column.removesuffix("_paise").replace("_", " ").capitalize() + " (₹)"
    return HEADER_NAMES.get(column, column.replace("_", " ").capitalize())


def _value(column: str, value: object) -> object:
    if value is None:
        return ""
    if column.endswith("_paise") and isinstance(value, int):
        return rupees_text(value)  # rupees with paise, e.g. 1818.75
    if (column.startswith("is_") or column in FLAG_COLUMNS) and isinstance(value, int):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def _csv(columns: list[str], rows: list[tuple]) -> str:
    keep = [i for i, c in enumerate(columns) if c not in SKIP_COLUMNS]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([safe_cell(_header(columns[i])) for i in keep])
    for row in rows:
        writer.writerow([safe_cell(_value(columns[i], row[i])) for i in keep])
    return out.getvalue()


def export_business(services: AppServices, ctx: BusinessContext) -> bytes:
    """A ZIP of every record of this business. Owner only; recorded in the activity log."""
    ctx.require(Permission.DATA_CONTROL)
    reader = ctx.repository(BusinessExportReader)
    files: dict[str, str] = {"business.csv": _csv(*reader.business()), "members.csv": _csv(*reader.members())}
    counts = {}
    for table in reader.tables():
        if table in PAYROLL_TABLES and not ctx.can(Permission.PAYROLL_VIEW):
            continue
        columns, rows = reader.rows(table)
        files[f"{table}.csv"] = _csv(columns, rows)
        counts[table] = len(rows)
    if (logo := services.businesses.logo(ctx)) is not None:
        files_logo = logo
    else:
        files_logo = None
    documents = _documents_folder(services, ctx.business.id)
    files_on_disk = sorted(p for p in documents.iterdir() if p.is_file()) if documents and documents.is_dir() else []
    now = datetime.now(UTC)
    readme = [f"Forqen export of {ctx.business.name}", f"Made {now:%Y-%m-%d %H:%M} UTC by {ctx.principal.user.display_name}.", "",
              "Each CSV file is one kind of record. Money is in rupees with paise (for example 1818.75). Dates are "
              "YYYY-MM-DD; times are in UTC. \"yes\"/\"no\" columns are flags (Demo data marks synthetic records).",
              "Numbers, including negative ones such as -12.50, are plain numbers that spreadsheet sums can use. A text cell that "
              "starts with =, +, -, @ or a tab has a leading apostrophe so that spreadsheet programs show it as text and never "
              "run it as a formula.", "",
              "Files:", "business.csv: the business profile and its settings.", "members.csv: who has access (name, email, role)."]  # fmt: skip
    readme += [f"{table}.csv ({n} rows): {TABLE_NOTES.get(table, 'Records of this business.')}" for table, n in counts.items()]
    readme += ["documents/: the uploaded files." if files_on_disk else "No uploaded files.", "",
               backups_note(services.settings.backup_keep_daily, services.settings.backup_keep_weekly)]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.txt", "\n".join(readme) + "\n")
        for name, text in files.items():
            zf.writestr(name, "﻿" + text)  # a byte-order mark so spreadsheet programs read ₹ and names as UTF-8
        if files_logo is not None:
            zf.writestr("logo.png", files_logo)
        for path in files_on_disk:
            zf.write(path, f"documents/{path.name}")
    ctx.audit_log().record("data.exported", user_id=ctx.principal.user.id,
                           details=f"Exported all records ({sum(counts.values())} rows in {len(counts)} tables).")  # fmt: skip
    return buffer.getvalue()


# ---------------------------------------------------------------------------------------------------- delete a business


def _documents_folder(services: AppServices, business_id: str) -> Path | None:
    root = (services.settings.database_path.parent / "documents").resolve()
    folder = (root / business_id).resolve()
    return folder if root in folder.parents else None  # never outside the documents root


def delete_business(services: AppServices, ctx: BusinessContext, typed_name: str) -> None:
    """Delete the business and every record of it. Owner only, after typing its exact name. Seeded demo businesses
    are refused (development uses tools/reset_demo_data.py instead)."""
    ctx.require(Permission.DATA_CONTROL)
    business = ctx.business
    if business.is_demo:
        raise ValidationError("A seeded demo business cannot be deleted here; reset it with tools/reset_demo_data.py.")
    if " ".join((typed_name or "").split()) != business.name:
        raise ValidationError("Type the business name exactly as shown to confirm.")
    db, bid = services.db, business.id
    with db.transaction() as conn:  # each owner deletes its own records, in one transaction
        PayrollRepository(db, bid).delete_business_records(conn)  # payroll points at staff and at Finance transactions
        AdminRepository(db, bid).delete_business_records(conn)  # tasks link to customers, suppliers and products
        InventoryRepository(db, bid).delete_business_records(conn)
        SalesRepository(db, bid).delete_business_records(conn)
        FinanceRepository(db, bid).delete_business_records(conn)
        for shared in (CustomerRepository, ProductRepository, SupplierRepository):
            shared(db, bid).delete_all(conn, demo_only=False)
        AuditLogRepository(db, bid).delete_all(conn)
        QuestionLogRepository(db, bid).delete_business_records(conn)
        AccountRepository(db).delete_invites_of_business(bid, conn)
        MembershipRepository(db).delete_for_business(bid, conn)
        UserPreferenceRepository(db).forget_value(bid, conn)
        BusinessRepository(db).delete(bid, conn)
    folder = _documents_folder(services, bid)
    if folder is not None and folder.is_dir():
        shutil.rmtree(folder)
    AccountRepository(db).add_event("business_deleted", user_id=ctx.principal.user.id,
                                    details=f"Business {bid} was deleted with all its records.")  # fmt: skip


# ---------------------------------------------------------------------------------------------------- members and accounts


def leave_business(services: AppServices, ctx: BusinessContext) -> None:
    """Leave this business. The last Owner cannot leave (hand ownership over, or delete the business)."""
    repo = AccountRepository(services.db)
    role = ctx.current_role()
    if role is None:
        raise PermissionDeniedError("You are no longer a member of this business.")
    if role is Role.OWNER and repo.owners(ctx.business.id) <= 1:
        raise ValidationError("You are the only Owner. Make another member an Owner first, or delete the business.")
    user = ctx.principal.user
    ctx.audit_log().record("member.left", user_id=user.id, details=f"{user.display_name} left the business.")
    repo.remove_member(ctx.business.id, user.id)
    repo.add_event("left_business", user_id=user.id, details=f"Left business {ctx.business.id}.")


def account_blockers(services: AppServices, principal: Principal) -> list[str]:
    """Businesses the user is the last Owner of: their account cannot be deleted until each is handed over or deleted."""
    return [name for _, name, role, owners, _members in AccountRepository(services.db).businesses_of(principal.user.id)
            if role is Role.OWNER and owners <= 1]  # fmt: skip


def delete_account(services: AppServices, principal: Principal, password: str) -> None:
    """Delete the signed-in user's account (their sessions, memberships and preferences go with it). Refused while they
    are the last Owner of any business. The password confirms it is really them."""
    if not principal.authenticated:
        raise PermissionDeniedError("Demo users have no account to delete.")
    if blockers := account_blockers(services, principal):
        raise ValidationError("You are the only Owner of " + ", ".join(blockers) + ". Make another member an Owner, or delete "
                              "the business, before deleting your account.")  # fmt: skip
    if not services.accounts.check_password(principal, password):
        raise ValidationError("That password is not correct.")
    repo = AccountRepository(services.db)
    repo.add_event("account_deleted", user_id=principal.user.id, details="The user deleted their account.")
    repo.delete_user(principal.user.id)


__all__ = [
    "BACKUPS_NOTE", "FORMULA_STARTS", "backups_note", "NUMBER", "account_blockers", "delete_account", "delete_business", "export_business",
    "leave_business", "safe_cell",
]  # fmt: skip
