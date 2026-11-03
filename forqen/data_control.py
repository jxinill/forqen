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

from forqen.i18n import lt, tr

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
    return (tr("data_control.backup_copies_of_the_database_in", keep_daily=keep_daily, keep_weekly=keep_weekly))  # fmt: skip


BACKUPS_NOTE = backups_note()  # with the default rotation
SKIP_COLUMNS = {"business_id", "code_hash", "fingerprint", "number_key", "name_key",  # internal keys, no meaning for a reader
                "image"}  # the logo's bytes: saved as logo.png in the export instead
HEADER_NAMES = {"is_demo": lt("data_control.demo_data"), "is_sample": lt("data_control.sample_business"), "txn_date": lt("data_control.date"), "txn_type": lt("data_control.type"),
                "ai_enabled": lt("data_control.ai_explanations_on"), "share_names": lt("data_control.names_shared_with_ai"),
                "fy_start_month": lt("data_control.financial_year_starts_month")}  # fmt: skip
FLAG_COLUMNS = {"ai_enabled", "share_names", "setup_done", "checklist_dismissed", "active"}  # stored as 0/1, shown as no/yes
TABLE_NOTES = {
    "finance_transactions": lt("data_control.income_expenses_and_other_money_movements"),
    "finance_invoices": lt("data_control.invoices_issued_to_customers"),
    "finance_invoice_payments": lt("data_control.payments_received_against_invoices"),
    "finance_import_batches": lt("data_control.each_file_imported_into_finance"),
    "finance_documents": lt("data_control.uploaded_bank_statements_and_documents_the"),
    "finance_saved_metrics": lt("data_control.calculations_saved_in_the_metrics_center"),
    "sales_orders": lt("data_control.sales_orders_sales_booked"), "sales_order_lines": lt("data_control.the_items_of_each_sales_order"),
    "sales_import_batches": lt("data_control.each_file_imported_into_sales"),
    "finance_tally_vouchers": lt("data_control.each_voucher_seen_in_a_tally"),
    "finance_tally_records": lt("data_control.which_forqen_records_each_tally_voucher"),
    "finance_tally_lines": lt("data_control.stock_lines_of_the_vouchers_imported"),
    "finance_tally_mappings": lt("data_control.how_you_chose_to_read_each"),
    "finance_tally_imports": lt("data_control.each_tally_file_imported"),
    "finance_tally_masters": lt("data_control.customers_suppliers_and_products_that_a"),
    "inventory_purchase_dismissed": lt("data_control.bank_lines_you_said_were_not"),
    "inventory_photo_log": lt("data_control.bills_read_from_photos_counts_of"),
    "inventory_batch_counts": lt("data_control.stock_counts_of_one_batch"), "inventory_purchases": lt("data_control.stock_purchases"), "inventory_purchase_lines": lt("data_control.the_items_of_each_stock_purchase"),
    "inventory_counts": lt("data_control.stock_counts"), "inventory_adjustments": lt("data_control.stock_adjustments_with_their_reasons"),
    "inventory_import_batches": lt("data_control.each_file_imported_into_inventory"),
    "customers": lt("data_control.customers"), "products": lt("data_control.products_and_their_stock_settings"), "suppliers": lt("data_control.suppliers"),
    "admin_staff": lt("data_control.staff_directory"), "admin_tasks": lt("data_control.tasks"), "admin_reminders": lt("data_control.reminders"),
    "admin_payroll_settings": lt("data_control.how_monthly_salary_is_prorated_and"), "admin_pay_setups": lt("data_control.pay_of_each_staff_member_with"),
    "admin_attendance": lt("data_control.attendance_per_staff_member_per_day"), "admin_advances": lt("data_control.advances_given_to_staff"),
    "admin_payroll_items": lt("data_control.additions_and_deductions_in_payroll"), "admin_payroll_months": lt("data_control.payroll_months_and_their_status"),
    "admin_payroll_lines": lt("data_control.finalised_payroll_one_line_per_staff"), "admin_payroll_payments": lt("data_control.payments_of_finalised_payroll"),
    "admin_payroll_dismissed": lt("data_control.finance_transactions_rejected_as_a_month"),
    "audit_log": lt("data_control.the_activity_log_who_did_what"), "invites": lt("data_control.invitations_to_join_the_business_codes"),
    "memberships": lt("data_control.who_has_access_by_user_id"),
    "business_logos": lt("data_control.when_the_logo_was_last_changed"),
    "finance_billing_docs": lt("data_control.invoices_and_quotations_made_in_forqen"),
    "finance_billing_lines": lt("data_control.the_lines_of_each_invoice_and"),
    "finance_number_series": lt("data_control.the_last_number_used_for_invoices"),
    "question_log": lt("data_control.questions_asked_to_the_assistant_names"),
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
    readme = [tr("data_control.forqen_export_of", name=ctx.business.name), tr("data_control.made_utc_by", now=now, display_name=ctx.principal.user.display_name), "",
              tr("data_control.each_csv_file_is_one_kind"),
              tr("data_control.numbers_including_negative_ones_such_as"), "",
              tr("data_control.files"), tr("data_control.business_csv_the_business_profile_and"), tr("data_control.members_csv_who_has_access_name")]  # fmt: skip
    readme += [tr("data_control.csv_rows", table=table, n=n, table2=TABLE_NOTES.get(table, 'Records of this business.')) for table, n in counts.items()]
    readme += [tr("data_control.documents_the_uploaded_files") if files_on_disk else tr("data_control.no_uploaded_files"), "",
               backups_note(services.settings.backup_keep_daily, services.settings.backup_keep_weekly)]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(tr("data_control.readme_txt"), "\n".join(readme) + "\n")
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
        raise ValidationError(tr("data_control.a_seeded_demo_business_cannot_be"))
    if " ".join((typed_name or "").split()) != business.name:
        raise ValidationError(tr("data_control.type_the_business_name_exactly_as"))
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
        raise PermissionDeniedError(tr("data_control.you_are_no_longer_a_member"))
    if role is Role.OWNER and repo.owners(ctx.business.id) <= 1:
        raise ValidationError(tr("data_control.you_are_the_only_owner_make"))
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
        raise PermissionDeniedError(tr("data_control.demo_users_have_no_account_to"))
    if blockers := account_blockers(services, principal):
        raise ValidationError(tr("data_control.you_are_the_only_owner_of") + ", ".join(blockers) + ". Make another member an Owner, or delete "
                              "the business, before deleting your account.")  # fmt: skip
    if not services.accounts.check_password(principal, password):
        raise ValidationError(tr("data_control.that_password_is_not_correct"))
    repo = AccountRepository(services.db)
    repo.add_event("account_deleted", user_id=principal.user.id, details="The user deleted their account.")
    repo.delete_user(principal.user.id)


__all__ = [
    "BACKUPS_NOTE", "FORMULA_STARTS", "backups_note", "NUMBER", "account_blockers", "delete_account", "delete_business", "export_business",
    "leave_business", "safe_cell",
]  # fmt: skip
