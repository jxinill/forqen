"""Replace the demo businesses' finance, sales, inventory and admin records (and their customers, products and
suppliers) with fresh demo data.

Used by `tools/reset_demo_data.py`. Guardrails:
- Only businesses that are positively identified as seeded demo businesses are touched: the id is
  one of the seeded demo ids, the row is flagged `is_demo`, and the name is still the seeded name.
  If any target fails that check, nothing is changed (`ResetRefused`).
- `plan_reset` only reads. `apply_reset` re-checks the plan, makes a timestamped backup first, then
  deletes and re-inserts inside the demo businesses only, and records the reset in each audit log.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from forqen.config import Settings
from forqen.data.backups import KEEP_DAILY, KEEP_WEEKLY, rotate
from forqen.data.backups import backup_database as make_backup
from forqen.data.database import guard_database_path
from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.data.repositories import AuditLogRepository
from forqen.data.seed import DEMO_BUSINESSES, DEMO_FINANCE_BUSINESSES, DEMO_OWNER, EMPTY_DEMO_BUSINESS
from forqen.demo.admin import admin_demo
from forqen.demo.profiles import generate, profile_for
from forqen.modules.admin.repository import AdminRepository
from forqen.modules.finance.repository import FinanceRepository
from forqen.modules.inventory.repository import InventoryRepository
from forqen.modules.sales.repository import SalesRepository

logger = logging.getLogger(__name__)

# The per-business Finance, Sales and Inventory tables and the shared customers, products and suppliers whose rows the
# dry run counts. Applying deletes them through each module's repository and the shared data layer, never directly.
RESET_TABLES = (
    "admin_payroll_payments", "admin_payroll_dismissed", "admin_payroll_lines", "admin_payroll_months", "admin_payroll_items",
    "admin_advances", "admin_attendance", "admin_pay_setups", "admin_payroll_settings",
    "admin_tasks", "admin_reminders", "admin_staff",
    "inventory_batch_counts", "inventory_purchase_lines", "inventory_counts", "inventory_adjustments", "inventory_purchases", "inventory_import_batches",
    "sales_order_lines", "finance_invoice_payments", "finance_transactions", "finance_import_batches", "finance_invoices",
    "sales_orders", "sales_import_batches", "finance_documents", "finance_saved_metrics", "customers", "products", "suppliers",
)  # fmt: skip
TARGETS = (*DEMO_FINANCE_BUSINESSES, EMPTY_DEMO_BUSINESS)
_SEEDED = dict(DEMO_BUSINESSES)


class ResetRefused(Exception):
    """The reset would touch something that is not positively a demo business."""


@dataclass(frozen=True)
class BusinessReset:
    business_id: str
    name: str
    exists: bool
    delete_counts: dict[str, int] = field(default_factory=dict)
    insert_transactions: int = 0
    insert_invoices: int = 0
    insert_orders: int = 0
    insert_customers: int = 0
    insert_products: int = 0
    insert_purchases: int = 0
    insert_counts: int = 0
    insert_adjustments: int = 0
    insert_staff: int = 0
    insert_tasks: int = 0
    insert_reminders: int = 0

    @property
    def rows_to_delete(self) -> int:
        return sum(self.delete_counts.values())


@dataclass(frozen=True)
class ResetPlan:
    database: Path
    as_of: date
    businesses: tuple[BusinessReset, ...]

    def describe(self) -> str:
        lines = [f"Database: {self.database}", f"Demo data dated up to: {self.as_of:%d %b %Y}", ""]
        for b in self.businesses:
            state = "" if b.exists else " (missing: will be created by the demo seed)"
            lines.append(f"{b.name} [{b.business_id}]{state}")
            deletions = ", ".join(f"{n} {_table_label(t)}" for t, n in b.delete_counts.items() if n) or "nothing"
            lines.append(f"  delete: {deletions}  ({b.rows_to_delete} rows)")
            lines.append(f"  insert: {b.insert_transactions} transactions, {b.insert_invoices} invoices, {b.insert_orders} sales orders, "
                         f"{b.insert_customers} customers, {b.insert_products} products, {b.insert_purchases} purchases, "
                         f"{b.insert_counts} stock counts, {b.insert_adjustments} stock adjustments, {b.insert_staff} staff, "
                         f"{b.insert_tasks} tasks, {b.insert_reminders} reminders"
                         + ("  (left empty on purpose)" if b.business_id == EMPTY_DEMO_BUSINESS else ""))  # fmt: skip
        lines.append("")
        lines.append("Every other business is left exactly as it is.")
        return "\n".join(lines)


def _table_label(table: str) -> str:
    """'finance_invoices' -> 'invoices', 'inventory_purchases' -> 'inventory purchases'."""
    return table.removeprefix("finance_").replace("inventory_", "inventory ").replace("admin_", "admin ")


def plan_reset(database: Path, as_of: date) -> ResetPlan:
    """Read-only: what a reset would delete and insert. Raises ResetRefused if a target is not positively demo."""
    database = Path(database)
    guard_database_path(database)  # under pytest: temporary databases only
    if not database.is_file():
        raise ResetRefused(f"No database at {database}.")
    conn = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        plans = []
        for business_id in TARGETS:
            seeded = _SEEDED[business_id]
            row = conn.execute("SELECT id, name, is_demo, business_type FROM businesses WHERE id = ?", (business_id,)).fetchone()
            if row is None:
                plans.append(_planned(business_id, seeded.name, str(seeded.business_type), as_of, exists=False, counts={}))
                continue
            if not row["is_demo"] or row["name"] != seeded.name:
                raise ResetRefused(
                    f"Refusing to reset: business {business_id!r} ({row['name']!r}) cannot be positively identified as a "
                    f"seeded demo business (demo flag: {bool(row['is_demo'])}, expected name {seeded.name!r}). Nothing was changed."
                )
            # A table that does not exist yet (a database before the migration that adds it) has nothing to delete: the
            # dry run only reads, so it never migrates; applying migrates first (with its own backup).
            existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE business_id = ?", (business_id,)).fetchone()[0]  # noqa: S608
                      if t in existing else 0 for t in RESET_TABLES}  # fmt: skip
            plans.append(_planned(business_id, row["name"], row["business_type"], as_of, exists=True, counts=counts))
    finally:
        conn.close()
    return ResetPlan(database, as_of, tuple(plans))


def _planned(business_id: str, name: str, business_type: str, as_of: date, *, exists: bool, counts: dict[str, int]) -> BusinessReset:
    if business_id == EMPTY_DEMO_BUSINESS:
        return BusinessReset(business_id, name, exists, counts)
    dataset = generate(profile_for(business_type), as_of)
    admin = admin_demo(dataset.profile, as_of)
    return BusinessReset(business_id, name, exists, counts, len(dataset.transactions), len(dataset.invoices), len(dataset.orders),
                         len(dataset.customers), len(dataset.products), len(dataset.purchases), len(dataset.counts),
                         len(dataset.adjustments), len(admin.staff), len(admin.tasks), len(admin.reminders))  # fmt: skip


def backup_database(database: Path, backup_dir: Path, now: datetime | None = None, *,
                    keep: tuple[int, int] = (KEEP_DAILY, KEEP_WEEKLY)) -> Path:  # fmt: skip
    """A consistent copy (SQLite backup API) named forqen-YYYYMMDD-HHMMSS.db, then the backup folder's rotation."""
    target = backup_dir / f"forqen-{(now or datetime.now()):%Y%m%d-%H%M%S}.db"
    if target.exists():
        raise ResetRefused(f"Backup {target} already exists; try again in a second.")
    copy = make_backup(database, backup_dir, now=now, prefix="forqen-")
    rotate(backup_dir, keep_daily=keep[0], keep_weekly=keep[1])
    return copy


def apply_reset(plan: ResetPlan, settings: Settings, *, backup_dir: Path, now: datetime | None = None) -> Path:
    """Back up, then replace the demo businesses' finance, sales, inventory and admin records. Returns the backup path."""
    from forqen.app_factory import build_services
    from forqen.demo.loader import load_demo

    if not settings.demo_mode:
        raise ResetRefused("Demo data can only be reset in demo mode. Set FORQEN_DEMO_MODE=true and run it again.")
    current = plan_reset(plan.database, plan.as_of)  # re-check: refuses if anything changed since the dry run
    if current != plan:
        raise ResetRefused("The database changed since the dry run. Run the dry run again, then apply.")
    backup = backup_database(plan.database, backup_dir, now, keep=(settings.backup_keep_daily, settings.backup_keep_weekly))

    services = build_services(replace(settings, database_path=plan.database, seed_demo_data=True, seed_demo_finance=False))
    with services.db.transaction() as conn:  # each module deletes its own records; shared records through the data layer
        for b in plan.businesses:
            if b.exists:
                AdminRepository(services.db, b.business_id).delete_business_records(conn)  # tasks link to shared records
                InventoryRepository(services.db, b.business_id).delete_business_records(conn)
                SalesRepository(services.db, b.business_id).delete_business_records(conn)
                FinanceRepository(services.db, b.business_id).delete_business_records(conn)
                for shared in (CustomerRepository, ProductRepository, SupplierRepository):
                    shared(services.db, b.business_id).delete_all(conn, demo_only=False)
    services.finance._clock = lambda: plan.as_of
    owner = services.auth.sign_in(DEMO_OWNER)
    for b in plan.businesses:
        ctx = services.access.open_business(owner, b.business_id)
        if b.business_id != EMPTY_DEMO_BUSINESS:
            load_demo(services, ctx)
        AuditLogRepository(services.db, b.business_id).record(
            "demo.reset", user_id=None,
            details=f"Demo data reset by tools/reset_demo_data.py: removed {b.rows_to_delete} rows, loaded "
                    f"{b.insert_transactions} transactions, {b.insert_invoices} invoices, {b.insert_orders} sales orders, "
                    f"{b.insert_customers} customers, {b.insert_products} products, {b.insert_purchases} purchases, "
                    f"{b.insert_counts} stock counts, {b.insert_adjustments} stock adjustments, {b.insert_staff} staff, "
                    f"{b.insert_tasks} tasks and {b.insert_reminders} reminders (up to {plan.as_of:%d %b %Y}). "
                    f"Backup: {backup.name}.",
        )  # fmt: skip
    logger.info("Demo data reset applied; backup at %s", backup)
    return backup


__all__ = ["BusinessReset", "ResetPlan", "ResetRefused", "apply_reset", "backup_database", "plan_reset"]
