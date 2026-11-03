"""SQL for purchases, stock counts and adjustments, always scoped to one business. Quantities are stored as text and
read back as Decimal; money is integer paise."""

from __future__ import annotations

from forqen.i18n import tr

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from forqen.data.database import utc_now
from forqen.data.parties import ProductRepository, SupplierRepository
from forqen.data.repositories import TenantScopedRepository
from forqen.errors import ValidationError
from forqen.models.parties import ProductDraft, ProductKind, SupplierDraft, Unit, name_key

from .calculations import Movement, MovementKind
from .expiry import PurchaseLot
from .models import (
    Adjustment,
    AdjustmentDraft,
    AdjustmentReason,
    BatchCount,
    CountSource,
    InventoryDataState,
    InventoryImportBatch,
    Purchase,
    PurchaseDraft,
    PurchaseLine,
    StockCount,
)


@dataclass(frozen=True)
class PlannedPurchase:
    draft: PurchaseDraft
    fingerprint: str
    source_row: int = 0


@dataclass(frozen=True)
class PlannedCount:
    product_name: str
    unit: Unit
    count_date: date
    counted: Decimal
    expected: Decimal | None
    variance: Decimal | None
    fingerprint: str = ""


@dataclass(frozen=True)
class PurchaseInsertResult:
    batch_id: int
    purchases: int
    new_products: tuple[str, ...]
    new_suppliers: tuple[str, ...]
    started_tracking: tuple[str, ...]
    purchase_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class CountInsertResult:
    batch_id: int | None
    counts: int
    new_products: tuple[str, ...]


def _count(r: sqlite3.Row) -> StockCount:
    return StockCount(r["id"], r["product_id"], date.fromisoformat(r["count_date"]), Decimal(r["counted_quantity"]),
                      None if r["expected_quantity"] is None else Decimal(r["expected_quantity"]),
                      None if r["variance"] is None else Decimal(r["variance"]), r["counted_by_name"], CountSource(r["source"]),
                      bool(r["is_demo"]), r["created_at"])  # fmt: skip


def _adjustment(r: sqlite3.Row) -> Adjustment:
    return Adjustment(r["id"], r["product_id"], date.fromisoformat(r["adjustment_date"]), Decimal(r["quantity_change"]),
                      AdjustmentReason(r["reason"]), r["note"], r["created_by_name"], bool(r["is_demo"]), r["batch_ref"])  # fmt: skip


class InventoryRepository(TenantScopedRepository):
    # ---------------------------------------------------------------- reads

    def data_state(self) -> InventoryDataState:
        with self._db.transaction() as conn:
            counts = {0: 0, 1: 0}
            for table in ("inventory_purchases", "inventory_counts", "inventory_adjustments"):
                for is_demo, n in conn.execute(f"SELECT is_demo, COUNT(*) FROM {table} WHERE business_id = ? GROUP BY is_demo",  # noqa: S608
                                               (self.business_id,)):  # fmt: skip
                    counts[is_demo] += n
        return InventoryDataState(counts[0], counts[1])

    def movements(self) -> dict[int, list[Movement]]:
        """Purchases, counts and adjustments per product id (sales come from the sold-quantities port)."""
        out: dict[int, list[Movement]] = {}
        with self._db.transaction() as conn:
            for r in conn.execute(
                "SELECT l.product_id, p.purchase_date, l.quantity, l.line_total_paise, p.id, p.reference, s.name AS supplier "
                "FROM inventory_purchase_lines l JOIN inventory_purchases p ON p.id = l.purchase_id AND p.business_id = l.business_id "
                "LEFT JOIN suppliers s ON s.id = p.supplier_id AND s.business_id = p.business_id WHERE l.business_id = ?",
                (self.business_id,),
            ):  # fmt: skip
                detail = " · ".join(x for x in (r["supplier"] or "", r["reference"]) if x)
                out.setdefault(r["product_id"], []).append(Movement(MovementKind.PURCHASE, date.fromisoformat(r["purchase_date"]),
                                                                    Decimal(r["quantity"]), r[4], detail, r["line_total_paise"]))  # fmt: skip
            for r in conn.execute("SELECT * FROM inventory_counts WHERE business_id = ?", (self.business_id,)):
                out.setdefault(r["product_id"], []).append(Movement(MovementKind.COUNT, date.fromisoformat(r["count_date"]),
                                                                    Decimal(r["counted_quantity"]), r["id"], r["counted_by_name"]))  # fmt: skip
            for r in conn.execute("SELECT * FROM inventory_adjustments WHERE business_id = ?", (self.business_id,)):
                reason = AdjustmentReason(r["reason"]).label + (f": {r['note']}" if r["note"] else "")
                out.setdefault(r["product_id"], []).append(Movement(MovementKind.ADJUSTMENT, date.fromisoformat(r["adjustment_date"]),
                                                                    Decimal(r["quantity_change"]), r["id"], reason,
                                                                    batch_ref=r["batch_ref"]))  # fmt: skip
        return out

    def purchase_lots(self, product_ids: Sequence[int]) -> dict[int, list[PurchaseLot]]:
        """Every purchase line of these products as a lot (its batch and expiry date, when given), oldest first."""
        if not product_ids:
            return {}
        marks = ",".join("?" * len(product_ids))
        out: dict[int, list[PurchaseLot]] = {}
        with self._db.transaction() as conn:
            for r in conn.execute(
                "SELECT l.*, p.purchase_date FROM inventory_purchase_lines l JOIN inventory_purchases p ON p.id = l.purchase_id "  # noqa: S608
                f"AND p.business_id = l.business_id WHERE l.business_id = ? AND l.product_id IN ({marks}) "
                "ORDER BY p.purchase_date, l.purchase_id, l.line_no", (self.business_id, *product_ids),
            ):  # fmt: skip
                out.setdefault(r["product_id"], []).append(PurchaseLot(date.fromisoformat(r["purchase_date"]), r["batch_ref"],
                                                                       date.fromisoformat(r["expiry_date"]) if r["expiry_date"] else None,
                                                                       Decimal(r["quantity"]), r["line_total_paise"]))  # fmt: skip
        return out

    def batch_counts(self, product_id: int | None = None) -> list[BatchCount]:
        sql, args = "SELECT * FROM inventory_batch_counts WHERE business_id = ?", [self.business_id]
        if product_id is not None:
            sql += " AND product_id = ?"
            args.append(product_id)
        with self._db.transaction() as conn:
            rows = conn.execute(sql + " ORDER BY count_date, id", args).fetchall()
        return [BatchCount(r["id"], r["product_id"], r["batch_ref"], date.fromisoformat(r["count_date"]), Decimal(r["counted_quantity"]),
                           r["counted_by_name"], bool(r["is_demo"])) for r in rows]  # fmt: skip

    def insert_batch_counts(self, product_id: int, counts: Sequence[tuple[str, Decimal]], count_date: date, *, user_id: str | None,
                            user_name: str, is_demo: bool = False) -> None:  # fmt: skip
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT INTO inventory_batch_counts (business_id, product_id, batch_ref, count_date, counted_quantity, counted_by, "
                "counted_by_name, is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(self.business_id, product_id, ref, count_date.isoformat(), str(q), user_id, user_name, int(is_demo), utc_now())
                 for ref, q in counts],
            )  # fmt: skip

    def purchases(self, start: date | None = None, end: date | None = None) -> list[Purchase]:
        where, args = [tr("inventory.repository.p_business_id")], [self.business_id]
        if start:
            where.append(tr("inventory.repository.p_purchase_date"))
            args.append(start.isoformat())
        if end:
            where.append(tr("inventory.repository.p_purchase_date_2"))
            args.append(end.isoformat())
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT p.*, s.name AS supplier_name FROM inventory_purchases p LEFT JOIN suppliers s "  # noqa: S608
                f"ON s.id = p.supplier_id AND s.business_id = p.business_id WHERE {' AND '.join(where)} "
                "ORDER BY p.purchase_date DESC, p.id DESC", args,
            ).fetchall()  # fmt: skip
            line_rows = conn.execute(
                "SELECT l.*, pr.name AS product_name, COALESCE(l.unit, pr.unit) AS line_unit FROM inventory_purchase_lines l JOIN products pr "
                "ON pr.id = l.product_id AND pr.business_id = l.business_id WHERE l.business_id = ? ORDER BY l.purchase_id, l.line_no",
                (self.business_id,),
            ).fetchall()  # fmt: skip
        lines: dict[int, list[PurchaseLine]] = {}
        for r in line_rows:
            lines.setdefault(r["purchase_id"], []).append(PurchaseLine(r["line_no"], r["product_id"], r["product_name"], Unit(r["line_unit"]),
                                                                       Decimal(r["quantity"]), r["unit_cost_paise"], r["line_total_paise"],
                                                                       r["batch_ref"],
                                                                       date.fromisoformat(r["expiry_date"]) if r["expiry_date"] else None))  # fmt: skip
        return [Purchase(r["id"], date.fromisoformat(r["purchase_date"]), r["supplier_id"], r["supplier_name"] or "", r["reference"],
                         r["total_paise"], bool(r["is_demo"]), r["batch_id"], tuple(lines.get(r["id"], ())), bool(r["on_credit"]), r["bill_total_paise"], r["payment_method"], r["txn_id"], bool(r["created_txn"]))
                for r in rows]  # fmt: skip

    def counts(self, product_id: int | None = None) -> list[StockCount]:
        sql, args = "SELECT * FROM inventory_counts WHERE business_id = ?", [self.business_id]
        if product_id is not None:
            sql += " AND product_id = ?"
            args.append(product_id)
        with self._db.transaction() as conn:
            rows = conn.execute(sql + " ORDER BY count_date DESC, id DESC", args).fetchall()
        return [_count(r) for r in rows]

    def adjustments(self, product_id: int | None = None) -> list[Adjustment]:
        sql, args = "SELECT * FROM inventory_adjustments WHERE business_id = ?", [self.business_id]
        if product_id is not None:
            sql += " AND product_id = ?"
            args.append(product_id)
        with self._db.transaction() as conn:
            rows = conn.execute(sql + " ORDER BY adjustment_date DESC, id DESC", args).fetchall()
        return [_adjustment(r) for r in rows]

    def purchase_fingerprints(self) -> set[str]:
        with self._db.transaction() as conn:
            return {r[0] for r in conn.execute("SELECT fingerprint FROM inventory_purchases WHERE business_id = ?", (self.business_id,))}

    def count_fingerprints(self) -> set[str]:
        with self._db.transaction() as conn:
            return {r[0] for r in conn.execute("SELECT fingerprint FROM inventory_counts WHERE business_id = ? AND fingerprint != ''",
                                               (self.business_id,))}  # fmt: skip

    def import_batches(self) -> list[InventoryImportBatch]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM inventory_import_batches WHERE business_id = ? ORDER BY id DESC", (self.business_id,)).fetchall()
        return [InventoryImportBatch(r["id"], r["kind"], r["source_name"], r["rows_in_file"], r["records_imported"], bool(r["is_demo"]),
                                     r["created_at"]) for r in rows]  # fmt: skip

    # ---------------------------------------------------------------- writes

    def _batch(self, conn: sqlite3.Connection, kind: str, source_name: str, rows_in_file: int, records: int, user_id: str | None,
               file_sha256: str, is_demo: bool) -> int:  # fmt: skip
        return int(conn.execute(
            "INSERT INTO inventory_import_batches (business_id, kind, source_name, file_sha256, rows_in_file, records_imported, "
            "is_demo, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (self.business_id, kind, source_name, file_sha256, rows_in_file, records, int(is_demo), user_id, utc_now()),
        ).lastrowid)  # fmt: skip

    def insert_purchases(self, planned: Sequence[PlannedPurchase], *, source_name: str, rows_in_file: int, user_id: str | None,
                         file_sha256: str = "", is_demo: bool = False, create_missing: bool = False,
                         start_tracking: bool = False) -> PurchaseInsertResult:  # fmt: skip
        """Saves purchases in one transaction (all or nothing). Products and suppliers are matched by name ignoring
        case and extra spaces; unknown ones are created only with `create_missing` (after review). New products are
        stock items that track stock. Existing products that do not track stock yet are switched to tracking only
        with `start_tracking` (also shown in the review); otherwise the import is refused."""
        products = ProductRepository(self._db, self.business_id)
        suppliers = SupplierRepository(self._db, self.business_id)
        new_products: list[str] = []
        new_suppliers: list[str] = []
        started: list[str] = []
        purchase_ids: list[int] = []
        product_ids: dict[str, int] = {}
        supplier_ids: dict[str, int] = {}
        with self._db.transaction() as conn:
            batch_id = self._batch(conn, "purchases", source_name, rows_in_file, len(planned), user_id, file_sha256, is_demo)
            for item in planned:
                d = item.draft
                supplier_id = None
                if d.supplier_name:
                    key = name_key(d.supplier_name)
                    if key not in supplier_ids:
                        found = suppliers.find(d.supplier_name, conn)
                        if found is None:
                            if not create_missing:
                                raise ValidationError(tr("inventory.repository.supplier_is_new_review_and_confirm", supplier_name=d.supplier_name))
                            supplier_ids[key] = suppliers.create(SupplierDraft(d.supplier_name).validated(), is_demo=is_demo, conn=conn)
                            new_suppliers.append(d.supplier_name)
                        else:
                            supplier_ids[key] = found.id
                    supplier_id = supplier_ids[key]
                purchase_id = int(conn.execute(
                    "INSERT INTO inventory_purchases (business_id, purchase_date, supplier_id, reference, total_paise, fingerprint, "
                    "batch_id, is_demo, created_by, created_at, payment_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.business_id, d.purchase_date.isoformat(), supplier_id, d.reference, d.total_paise, item.fingerprint,
                     batch_id, int(is_demo), user_id, utc_now(), d.payment_method),
                ).lastrowid)  # fmt: skip
                purchase_ids.append(purchase_id)
                rows = []
                for n, line in enumerate(d.lines, start=1):
                    key = name_key(line.product_name)
                    if key not in product_ids:
                        product = products.find(line.product_name, conn)
                        if product is None:
                            if not create_missing:
                                raise ValidationError(tr("inventory.repository.product_is_new_review_and_confirm", product_name=line.product_name))
                            draft = ProductDraft(line.product_name, line.unit, kind=ProductKind.STOCK, tracks_stock=True).validated()
                            product_ids[key] = products.create(draft, is_demo=is_demo, conn=conn)
                            new_products.append(line.product_name)
                        else:
                            if not product.tracks_stock:
                                if not start_tracking:
                                    raise ValidationError(tr("inventory.repository.does_not_track_stock_yet_confirm", name=product.name))
                                kind = ProductKind.BOTH if product.kind is ProductKind.SOLD else product.kind
                                products.set_stock_settings(product.id, kind, True, product.reorder_level, conn=conn)
                                started.append(product.name)
                            product_ids[key] = product.id
                    rows.append((self.business_id, purchase_id, n, product_ids[key], str(line.quantity), line.unit_cost_paise,
                                 line.line_total_paise, str(line.stated_unit) if line.stated_unit else None, line.batch_ref,
                                 line.expiry_date.isoformat() if line.expiry_date else None))  # fmt: skip
                conn.executemany(
                    "INSERT INTO inventory_purchase_lines (business_id, purchase_id, line_no, product_id, quantity, unit_cost_paise, "
                    "line_total_paise, unit, batch_ref, expiry_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows,
                )  # fmt: skip
        return PurchaseInsertResult(batch_id, len(planned), tuple(new_products), tuple(new_suppliers), tuple(started),
                                    tuple(purchase_ids))

    def insert_counts(self, planned: Sequence[PlannedCount], *, source: CountSource, user_id: str | None, user_name: str,
                      source_name: str = "", rows_in_file: int = 0, file_sha256: str = "", is_demo: bool = False,
                      create_missing: bool = False) -> CountInsertResult:  # fmt: skip
        """Adds counts (never overwrites one). Imports get a batch; unknown products are created as stock items only
        with `create_missing` (after review)."""
        products = ProductRepository(self._db, self.business_id)
        new_products: list[str] = []
        product_ids: dict[str, int] = {}
        with self._db.transaction() as conn:
            batch_id = None
            if source is not CountSource.ENTRY:
                batch_id = self._batch(conn, "counts", source_name, rows_in_file, len(planned), user_id, file_sha256, is_demo)
            for item in planned:
                key = name_key(item.product_name)
                if key not in product_ids:
                    product = products.find(item.product_name, conn)
                    if product is None:
                        if not create_missing:
                            raise ValidationError(tr("inventory.repository.product_is_new_review_and_confirm", product_name=item.product_name))
                        draft = ProductDraft(item.product_name, item.unit, kind=ProductKind.STOCK, tracks_stock=True).validated()
                        product_ids[key] = products.create(draft, is_demo=is_demo, conn=conn)
                        new_products.append(item.product_name)
                    elif not product.tracks_stock:
                        raise ValidationError(tr("inventory.repository.does_not_track_stock_turn_on", name=product.name))
                    else:
                        product_ids[key] = product.id
                conn.execute(
                    "INSERT INTO inventory_counts (business_id, product_id, count_date, counted_quantity, expected_quantity, variance, "
                    "counted_by, counted_by_name, source, fingerprint, batch_id, is_demo, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.business_id, product_ids[key], item.count_date.isoformat(), str(item.counted),
                     None if item.expected is None else str(item.expected), None if item.variance is None else str(item.variance),
                     user_id, user_name, source.value, item.fingerprint, batch_id, int(is_demo), utc_now()),
                )  # fmt: skip
        return CountInsertResult(batch_id, len(planned), tuple(new_products))

    def insert_adjustment(self, draft: AdjustmentDraft, *, user_id: str | None, user_name: str, is_demo: bool = False,
                          conn: sqlite3.Connection | None = None) -> int:  # fmt: skip
        sql = ("INSERT INTO inventory_adjustments (business_id, product_id, adjustment_date, quantity_change, reason, note, created_by, "
               "created_by_name, is_demo, created_at, batch_ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        values = (self.business_id, draft.product_id, draft.adjustment_date.isoformat(), str(draft.quantity_change),
                  AdjustmentReason(draft.reason).value, draft.note, user_id, user_name, int(is_demo), utc_now(), draft.batch_ref)  # fmt: skip
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with self._db.transaction() as c:
            return int(c.execute(sql, values).lastrowid)

    def mark_on_credit(self, purchase_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE inventory_purchases SET on_credit = 1 WHERE id = ? AND business_id = ?", (purchase_id, self.business_id))

    def delete_batch(self, batch_id: int) -> tuple[str, int]:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT kind FROM inventory_import_batches WHERE business_id = ? AND id = ?",
                               (self.business_id, batch_id)).fetchone()  # fmt: skip
            if row is None:
                raise ValidationError(tr("inventory.repository.that_import_no_longer_exists"))
            table = "inventory_purchases" if row[0] == "purchases" else "inventory_counts"
            removed = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ? AND batch_id = ?",  # noqa: S608
                                   (self.business_id, batch_id)).fetchone()[0]  # fmt: skip
            conn.execute("DELETE FROM inventory_import_batches WHERE business_id = ? AND id = ?", (self.business_id, batch_id))
        return row[0], removed

    def log_photo(self, path: str, *, user_id: str | None, model: str = "", latency_ms: int = 0, fields_read: int = 0, fields_empty: int = 0, fields_edited: int = 0,
                  lines: int = 0, checks_failed: int = 0, provider_error: str = "") -> None:  # fmt: skip
        """Counts only, never a value from a bill."""
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO inventory_photo_log (business_id, user_id, created_at, path, model, latency_ms, fields_read, fields_empty, fields_edited, lines, "
                         "checks_failed, provider_error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (self.business_id, user_id, utc_now(), path, model, latency_ms, fields_read, fields_empty, fields_edited, lines, checks_failed, provider_error))  # fmt: skip

    def photo_log(self) -> list[dict]:
        with self._db.transaction() as conn:
            return [dict(r) for r in conn.execute("SELECT path, model, latency_ms, fields_read, fields_empty, fields_edited, lines, checks_failed, provider_error, created_at "
                                                  "FROM inventory_photo_log WHERE business_id = ? ORDER BY id", (self.business_id,))]  # fmt: skip

    def set_purchase_payment(self, purchase_id: int, txn_id: int | None, *, created: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE inventory_purchases SET txn_id = ?, created_txn = ? WHERE business_id = ? AND id = ?", (txn_id, int(created), self.business_id, purchase_id))

    def linked_payment_transactions(self) -> set[int]:
        with self._db.transaction() as conn:
            return {r[0] for r in conn.execute("SELECT txn_id FROM inventory_purchases WHERE business_id = ? AND txn_id IS NOT NULL", (self.business_id,))}

    def dismissed_payments(self) -> set[tuple[int, int]]:
        with self._db.transaction() as conn:
            return {(r[0], r[1]) for r in conn.execute("SELECT purchase_id, txn_id FROM inventory_purchase_dismissed WHERE business_id = ?", (self.business_id,))}

    def dismiss_payment(self, purchase_id: int, txn_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO inventory_purchase_dismissed (business_id, purchase_id, txn_id, created_at) VALUES (?, ?, ?, ?)",
                         (self.business_id, purchase_id, txn_id, utc_now()))  # fmt: skip

    def created_payment_transactions(self, batch_id: int) -> list[int]:
        with self._db.transaction() as conn:
            return [r[0] for r in conn.execute("SELECT txn_id FROM inventory_purchases WHERE business_id = ? AND batch_id = ? AND created_txn = 1 AND txn_id IS NOT NULL",
                                               (self.business_id, batch_id))]  # fmt: skip

    def set_bill_details(self, purchase_id: int, *, bill_total_paise: int | None, document_id: int | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE inventory_purchases SET bill_total_paise = ?, document_id = ? WHERE business_id = ? AND id = ?",
                         (bill_total_paise, document_id, self.business_id, purchase_id))  # fmt: skip

    def delete_business_records(self, conn: sqlite3.Connection) -> None:
        """Every Inventory record of this business, demo or not (used only by the guarded demo reset)."""
        for table in ("inventory_photo_log", "inventory_purchase_dismissed", "inventory_batch_counts", "inventory_purchase_lines", "inventory_counts", "inventory_adjustments",
                      "inventory_purchases", "inventory_import_batches"):  # fmt: skip
            conn.execute(f"DELETE FROM {table} WHERE business_id = ?", (self.business_id,))  # noqa: S608

    def delete_demo_data(self, conn: sqlite3.Connection) -> int:
        removed = 0
        for table in ("inventory_purchases", "inventory_counts", "inventory_adjustments"):
            removed += conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ? AND is_demo = 1",  # noqa: S608
                                    (self.business_id,)).fetchone()[0]  # fmt: skip
        conn.execute("DELETE FROM inventory_import_batches WHERE business_id = ? AND is_demo = 1", (self.business_id,))
        for table in ("inventory_batch_counts", "inventory_purchases", "inventory_counts", "inventory_adjustments"):
            conn.execute(f"DELETE FROM {table} WHERE business_id = ? AND is_demo = 1", (self.business_id,))  # noqa: S608
        return removed


__all__ = ["CountInsertResult", "InventoryRepository", "PlannedCount", "PlannedPurchase", "PurchaseInsertResult"]
