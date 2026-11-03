"""SQL for sales orders and lines, always scoped to one business."""

from __future__ import annotations

from forqen.i18n import tr

import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from forqen.data.database import utc_now
from forqen.data.parties import CustomerRepository, ProductRepository
from forqen.data.recent import remembered
from forqen.data.repositories import TenantScopedRepository
from forqen.errors import ValidationError
from forqen.models.parties import CustomerDraft, ProductDraft, Unit, name_key
from forqen.services.sold_quantities import SoldQuantity

from .models import Channel, Order, OrderDraft, OrderLine, OrderStatus, SalesDataState, SalesImportBatch


@dataclass(frozen=True)
class PlannedOrder:
    draft: OrderDraft
    fingerprint: str
    source_row: int = 0
    invoice_number: str = ""  # demo data: the Finance invoice that bills this order


@dataclass(frozen=True)
class InsertResult:
    batch_id: int
    orders: int
    new_customers: tuple[str, ...]
    new_products: tuple[str, ...]
    order_ids: dict[str, int]  # fingerprint -> order id


class SalesRepository(TenantScopedRepository):
    # ---------------------------------------------------------------- reads

    def data_state(self) -> SalesDataState:
        with self._db.transaction() as conn:
            counts = dict(conn.execute("SELECT is_demo, COUNT(*) FROM sales_orders WHERE business_id = ? GROUP BY is_demo",
                                       (self.business_id,)).fetchall())  # fmt: skip
        return SalesDataState(counts.get(0, 0), counts.get(1, 0))

    def date_bounds(self) -> tuple[date, date] | None:
        with self._db.transaction() as conn:
            low, high = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM sales_orders WHERE business_id = ?",
                                     (self.business_id,)).fetchone()  # fmt: skip
        return (date.fromisoformat(low), date.fromisoformat(high)) if low else None

    def orders(self, start: date | None = None, end: date | None = None) -> list[Order]:
        """Orders (newest first) with their items, from the full list kept between page runs until a record changes
        (forqen/data/recent.py); a period is a filter on that list."""
        everything = remembered(self._db, ("sales.orders", self.business_id), self._load_orders)
        if start is None and end is None:
            return everything
        return [o for o in everything if (start is None or o.order_date >= start) and (end is None or o.order_date <= end)]

    def _load_orders(self, start: date | None = None, end: date | None = None) -> list[Order]:
        where, args = [tr("sales.repository.o_business_id")], [self.business_id]
        if start:
            where.append(tr("sales.repository.o_order_date"))
            args.append(start.isoformat())
        if end:
            where.append(tr("sales.repository.o_order_date_2"))
            args.append(end.isoformat())
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT o.*, c.name AS customer_name FROM sales_orders o LEFT JOIN customers c "  # noqa: S608
                "ON c.id = o.customer_id AND c.business_id = o.business_id "
                f"WHERE {' AND '.join(where)} ORDER BY o.order_date DESC, o.id DESC", args,
            ).fetchall()  # fmt: skip
            # Only the items of the orders above (a period's orders need not load every item ever sold).
            line_rows = conn.execute(
                "SELECT l.*, p.name AS product_name, p.unit AS unit FROM sales_order_lines l JOIN products p "  # noqa: S608
                "ON p.id = l.product_id AND p.business_id = l.business_id WHERE l.business_id = ? AND l.order_id IN "
                f"(SELECT o.id FROM sales_orders o WHERE {' AND '.join(where)}) ORDER BY l.order_id, l.line_no",
                [self.business_id, *args],
            ).fetchall()  # fmt: skip
        lines: dict[int, list[OrderLine]] = {}
        for r in line_rows:
            lines.setdefault(r["order_id"], []).append(OrderLine(r["line_no"], r["product_id"], r["product_name"], Unit(r["unit"]),
                                                                 Decimal(r["quantity"]), r["unit_price_paise"], r["line_total_paise"]))  # fmt: skip
        return [
            Order(r["id"], date.fromisoformat(r["order_date"]), Channel(r["channel"]), OrderStatus(r["status"]), r["reference"],
                  r["customer_id"], r["customer_name"] or "", r["total_paise"], bool(r["has_lines"]), bool(r["is_demo"]),
                  r["batch_id"], tuple(lines.get(r["id"], ())))  # fmt: skip
            for r in rows
        ]

    def sold_quantities(self, product_ids: Collection[int] | None = None, start: date | None = None,
                        end: date | None = None) -> list[SoldQuantity]:  # fmt: skip
        """Quantity sold per product per day, from completed orders' items (Decimal sums, never floats). Computed from
        the orders kept between page runs, so stock pages do not query every item each time."""
        wanted = None if product_ids is None else set(product_ids)
        if wanted is not None and not wanted:
            return []
        totals: dict[tuple[int, date], Decimal] = {}
        for order in self.orders(start, end):
            if order.status is not OrderStatus.COMPLETED:
                continue
            for line in order.lines:
                if wanted is None or line.product_id in wanted:
                    key = (line.product_id, order.order_date)
                    totals[key] = totals.get(key, Decimal(0)) + line.quantity
        return [SoldQuantity(pid, day, qty) for (pid, day), qty in sorted(totals.items())]

    def fingerprints(self) -> set[str]:
        with self._db.transaction() as conn:
            return {r[0] for r in conn.execute("SELECT fingerprint FROM sales_orders WHERE business_id = ?", (self.business_id,))}

    def import_batches(self) -> list[SalesImportBatch]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM sales_import_batches WHERE business_id = ? ORDER BY id DESC", (self.business_id,)).fetchall()
        return [SalesImportBatch(r["id"], r["source_name"], r["shape"], r["rows_in_file"], r["orders_imported"], bool(r["is_demo"]),
                                 r["created_at"]) for r in rows]  # fmt: skip

    # ---------------------------------------------------------------- writes

    def insert_orders(
        self,
        planned: Sequence[PlannedOrder],
        *,
        source_name: str,
        shape: str,
        rows_in_file: int,
        user_id: str | None,
        file_sha256: str = "",
        is_demo: bool = False,
        create_missing: bool = False,
    ) -> InsertResult:
        """Saves the orders in one transaction (all or nothing). Customers and products are matched by name
        ignoring case and extra spaces; unknown ones are created only when `create_missing` (after review)."""
        customers = CustomerRepository(self._db, self.business_id)
        products = ProductRepository(self._db, self.business_id)
        new_customers: list[str] = []
        new_products: list[str] = []
        order_ids: dict[str, int] = {}
        customer_ids: dict[str, int] = {}  # name key -> id, so each name is looked up once per import
        product_ids: dict[str, int] = {}
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO sales_import_batches (business_id, source_name, file_sha256, shape, rows_in_file, orders_imported, "
                "is_demo, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.business_id, source_name, file_sha256, shape, rows_in_file, len(planned), int(is_demo), user_id, utc_now()),
            )  # fmt: skip
            batch_id = int(cursor.lastrowid)
            for item in planned:
                d = item.draft
                customer_id = None
                if d.customer_name:
                    key = name_key(d.customer_name)
                    if key not in customer_ids:
                        found = customers.find(d.customer_name, conn)
                        if found is None:
                            if not create_missing:
                                raise ValidationError(tr("sales.repository.customer_is_new_review_and_confirm", customer_name=d.customer_name))
                            customer_ids[key] = customers.create(CustomerDraft(d.customer_name).validated(), is_demo=is_demo, conn=conn)
                            new_customers.append(d.customer_name)
                        else:
                            customer_ids[key] = found.id
                    customer_id = customer_ids[key]
                order_id = int(conn.execute(
                    "INSERT INTO sales_orders (business_id, customer_id, order_date, channel, status, reference, total_paise, "
                    "has_lines, fingerprint, batch_id, is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.business_id, customer_id, d.order_date.isoformat(), d.channel.value, d.status.value, d.reference,
                     d.total_paise, int(d.has_lines), item.fingerprint, batch_id, int(is_demo), utc_now()),
                ).lastrowid)  # fmt: skip
                order_ids[item.fingerprint] = order_id
                line_rows = []
                for n, line in enumerate(d.lines, start=1):
                    key = name_key(line.product_name)
                    if key not in product_ids:
                        product = products.find(line.product_name, conn)
                        if product is None:
                            if not create_missing:
                                raise ValidationError(tr("sales.repository.product_is_new_review_and_confirm", product_name=line.product_name))
                            product_ids[key] = products.create(ProductDraft(line.product_name, line.unit, default_price_paise=line.unit_price_paise)
                                                               .validated(), is_demo=is_demo, conn=conn)  # fmt: skip
                            new_products.append(line.product_name)
                        else:
                            product_ids[key] = product.id
                    line_rows.append((self.business_id, order_id, n, product_ids[key], str(line.quantity), line.unit_price_paise,
                                      line.line_total_paise))  # fmt: skip
                conn.executemany(
                    "INSERT INTO sales_order_lines (business_id, order_id, line_no, product_id, quantity, unit_price_paise, "
                    "line_total_paise) VALUES (?, ?, ?, ?, ?, ?, ?)", line_rows,
                )  # fmt: skip
        return InsertResult(batch_id, len(planned), tuple(new_customers), tuple(new_products), order_ids)

    def batch_of_order(self, order_id: int) -> int | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT batch_id FROM sales_orders WHERE business_id = ? AND id = ?", (self.business_id, order_id)).fetchone()
        return row[0] if row else None

    def batch_order_ids(self, batch_id: int) -> list[int]:
        with self._db.transaction() as conn:
            return [r[0] for r in conn.execute("SELECT id FROM sales_orders WHERE business_id = ? AND batch_id = ?",
                                               (self.business_id, batch_id))]  # fmt: skip

    def delete_batch(self, batch_id: int) -> int:
        """Deletes the import and its orders. Invoice links to them are cleared by Finance (through the order-links
        port) before this is called; the database's foreign key would clear them too."""
        with self._db.transaction() as conn:
            removed = conn.execute("SELECT COUNT(*) FROM sales_orders WHERE business_id = ? AND batch_id = ?",
                                   (self.business_id, batch_id)).fetchone()[0]  # fmt: skip
            conn.execute("DELETE FROM sales_import_batches WHERE business_id = ? AND id = ?", (self.business_id, batch_id))
        return removed

    def delete_business_records(self, conn: sqlite3.Connection) -> None:
        """Every Sales record of this business, demo or not (used only by the guarded demo reset)."""
        for table in ("sales_order_lines", "sales_orders", "sales_import_batches"):
            conn.execute(f"DELETE FROM {table} WHERE business_id = ?", (self.business_id,))  # noqa: S608

    def delete_demo_data(self, conn: sqlite3.Connection) -> int:
        removed = conn.execute("SELECT COUNT(*) FROM sales_orders WHERE business_id = ? AND is_demo = 1", (self.business_id,)).fetchone()[0]
        conn.execute("DELETE FROM sales_import_batches WHERE business_id = ? AND is_demo = 1", (self.business_id,))
        conn.execute("DELETE FROM sales_orders WHERE business_id = ? AND is_demo = 1", (self.business_id,))
        return removed


__all__ = ["InsertResult", "PlannedOrder", "SalesRepository"]
