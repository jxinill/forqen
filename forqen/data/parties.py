"""Tenant-scoped storage for the shared customer, product and supplier records."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from decimal import Decimal

from forqen.models.parties import (
    Customer,
    CustomerDraft,
    CustomerType,
    Product,
    ProductDraft,
    ProductKind,
    Supplier,
    SupplierDraft,
    Unit,
    name_key,
)

from .database import utc_now
from .repositories import TenantScopedRepository


def _customer(row: sqlite3.Row) -> Customer:
    return Customer(row["id"], row["name"], row["phone"], row["city"], CustomerType(row["customer_type"]), row["created_at"],
                    bool(row["is_demo"]), row["whatsapp"], row["billing_address"], row["state"], row["gstin"])  # fmt: skip


def _product(row: sqlite3.Row) -> Product:
    level = row["reorder_level"]
    return Product(row["id"], row["name"], row["sku"], Unit(row["unit"]), row["category"], row["default_price_paise"],
                   row["created_at"], bool(row["is_demo"]), ProductKind(row["kind"]), bool(row["tracks_stock"]),
                   Decimal(level) if level is not None else None, bool(row["tracks_expiry"]), row["expiry_window_days"],
                   row["price_compare"], row["price_threshold"], bool(row["price_alerts_muted"]), row["hsn"])  # fmt: skip


def _supplier(row: sqlite3.Row) -> Supplier:
    return Supplier(row["id"], row["name"], row["created_at"], bool(row["is_demo"]), row["credit_days"])


class CustomerRepository(TenantScopedRepository):
    def list(self) -> list[Customer]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM customers WHERE business_id = ? ORDER BY name COLLATE NOCASE, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [_customer(r) for r in rows]

    def get(self, customer_id: int) -> Customer | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM customers WHERE business_id = ? AND id = ?", (self.business_id, customer_id)).fetchone()
        return _customer(row) if row else None

    def find(self, name: str, conn: sqlite3.Connection | None = None) -> Customer | None:
        """The customer with this name, ignoring case and extra spaces. An exact-name match wins; otherwise the
        oldest of the normalised matches (several can exist after migrating invoice names that differed in case)."""

        def run(c: sqlite3.Connection) -> Customer | None:
            row = c.execute(
                "SELECT * FROM customers WHERE business_id = ? AND name_key = ? ORDER BY (name = ? OR name = ?) DESC, id LIMIT 1",
                (self.business_id, name_key(name), name or "", " ".join((name or "").split())),
            ).fetchone()
            return _customer(row) if row else None

        if conn is not None:
            return run(conn)
        with self._db.transaction() as c:
            return run(c)

    def create(self, draft: CustomerDraft, *, is_demo: bool = False, conn: sqlite3.Connection | None = None) -> int:
        now = utc_now()
        sql = ("INSERT INTO customers (business_id, name, name_key, phone, city, customer_type, is_demo, created_at, updated_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        values = (self.business_id, draft.name, name_key(draft.name), draft.phone, draft.city, str(draft.customer_type),
                  int(is_demo), now, now)  # fmt: skip
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with self._db.transaction() as c:
            return int(c.execute(sql, values).lastrowid)

    def find_or_create(self, name: str, conn: sqlite3.Connection, *, is_demo: bool = False) -> tuple[int, bool]:
        """(customer id, created?) using normalised name matching. No fuzzy matching."""
        existing = self.find(name, conn)
        if existing:
            return existing.id, False
        return self.create(CustomerDraft(name).validated(), is_demo=is_demo, conn=conn), True

    def delete(self, customer_id: int, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM customers WHERE business_id = ? AND id = ?", (self.business_id, customer_id))

    def set_billing(self, customer_id: int, *, address: str, state: str, gstin: str) -> bool:
        """Already validated (forqen/models/gst.py)."""
        with self._db.transaction() as conn:
            return conn.execute("UPDATE customers SET billing_address = ?, state = ?, gstin = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                                (address, state, gstin, utc_now(), customer_id, self.business_id)).rowcount == 1  # fmt: skip

    def set_whatsapp(self, customer_id: int, number: str) -> bool:
        """`number` must already be normalised (forqen/models/payments.py)."""
        with self._db.transaction() as conn:
            return conn.execute("UPDATE customers SET whatsapp = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                                (number, utc_now(), customer_id, self.business_id)).rowcount == 1  # fmt: skip

    def update(self, customer_id: int, draft: CustomerDraft) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE customers SET name = ?, name_key = ?, phone = ?, city = ?, customer_type = ?, updated_at = ? "
                "WHERE business_id = ? AND id = ?",
                (draft.name, name_key(draft.name), draft.phone, draft.city, str(draft.customer_type), utc_now(),
                 self.business_id, customer_id),
            )  # fmt: skip

    def name_variants(self) -> list[list[Customer]]:
        """Groups of customers whose names differ only by case or spacing (not merged automatically)."""
        groups: dict[str, list[Customer]] = {}
        for customer in self.list():
            groups.setdefault(name_key(customer.name), []).append(customer)
        return [g for g in groups.values() if len(g) > 1]

    def unlinked_invoice_numbers(self) -> list[str]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT invoice_number FROM finance_invoices WHERE business_id = ? AND customer_id IS NULL "
                                "ORDER BY invoice_number", (self.business_id,)).fetchall()  # fmt: skip
        return [r[0] for r in rows]

    def delete_all(self, conn: sqlite3.Connection, *, demo_only: bool = True) -> int:
        where = "business_id = ?" + (" AND is_demo = 1" if demo_only else "")
        return conn.execute(f"DELETE FROM customers WHERE {where}", (self.business_id,)).rowcount  # noqa: S608


class ProductRepository(TenantScopedRepository):
    def list(self) -> list[Product]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM products WHERE business_id = ? ORDER BY name COLLATE NOCASE, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [_product(r) for r in rows]

    def find(self, name: str, conn: sqlite3.Connection | None = None) -> Product | None:
        def run(c: sqlite3.Connection) -> Product | None:
            row = c.execute(
                "SELECT * FROM products WHERE business_id = ? AND name_key = ? ORDER BY (name = ?) DESC, id LIMIT 1",
                (self.business_id, name_key(name), " ".join((name or "").split())),
            ).fetchone()
            return _product(row) if row else None

        if conn is not None:
            return run(conn)
        with self._db.transaction() as c:
            return run(c)

    def create(self, draft: ProductDraft, *, is_demo: bool = False, conn: sqlite3.Connection | None = None) -> int:
        now = utc_now()
        sql = ("INSERT INTO products (business_id, name, name_key, sku, unit, category, default_price_paise, kind, "
               "tracks_stock, reorder_level, is_demo, created_at, updated_at, tracks_expiry, expiry_window_days, hsn) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        level = None if draft.reorder_level is None else str(draft.reorder_level)
        values = (self.business_id, draft.name, name_key(draft.name), draft.sku, str(draft.unit), draft.category,
                  draft.default_price_paise, str(draft.kind), int(draft.tracks_stock), level, int(is_demo), now, now,
                  int(draft.tracks_expiry), draft.expiry_window_days, draft.hsn)  # fmt: skip
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with self._db.transaction() as c:
            return int(c.execute(sql, values).lastrowid)

    def delete(self, product_id: int, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM products WHERE business_id = ? AND id = ?", (self.business_id, product_id))

    def fill_hsn(self, name: str, hsn: str, conn: sqlite3.Connection) -> None:
        """Only where none is recorded yet: an existing product keeps what the owner gave it."""
        conn.execute("UPDATE products SET hsn = ?, updated_at = ? WHERE business_id = ? AND name = ? AND hsn = ''", (hsn, utc_now(), self.business_id, name))

    def create_many(self, drafts: Iterable[ProductDraft], conn: sqlite3.Connection, *, is_demo: bool = False) -> dict[str, int]:
        return {d.name: self.create(d, is_demo=is_demo, conn=conn) for d in drafts}

    def get(self, product_id: int) -> Product | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM products WHERE business_id = ? AND id = ?", (self.business_id, product_id)).fetchone()
        return _product(row) if row else None

    def set_stock_settings(self, product_id: int, kind: ProductKind, tracks_stock: bool, reorder_level: Decimal | None,
                           conn: sqlite3.Connection | None = None) -> None:  # fmt: skip
        sql = "UPDATE products SET kind = ?, tracks_stock = ?, reorder_level = ?, updated_at = ? WHERE business_id = ? AND id = ?"
        values = (str(kind), int(tracks_stock), None if reorder_level is None else str(reorder_level), utc_now(),
                  self.business_id, product_id)  # fmt: skip
        if conn is not None:
            conn.execute(sql, values)
            return
        with self._db.transaction() as c:
            c.execute(sql, values)

    def set_expiry_settings(self, product_id: int, tracks_expiry: bool, window_days: int | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE products SET tracks_expiry = ?, expiry_window_days = ?, updated_at = ? WHERE business_id = ? AND id = ?",
                         (int(tracks_expiry), window_days, utc_now(), self.business_id, product_id))  # fmt: skip

    def set_price_alert_settings(self, product_id: int, compare: str | None, threshold: int | None, muted: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE products SET price_compare = ?, price_threshold = ?, price_alerts_muted = ?, updated_at = ? "
                         "WHERE business_id = ? AND id = ?", (compare, threshold, int(muted), utc_now(), self.business_id, product_id))  # fmt: skip

    def delete_all(self, conn: sqlite3.Connection, *, demo_only: bool = True) -> int:
        where = "business_id = ?" + (" AND is_demo = 1" if demo_only else "")
        return conn.execute(f"DELETE FROM products WHERE {where}", (self.business_id,)).rowcount  # noqa: S608


class SupplierRepository(TenantScopedRepository):
    def set_credit_days(self, supplier_id: int, days: int | None) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("UPDATE suppliers SET credit_days = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                                (days, utc_now(), supplier_id, self.business_id)).rowcount == 1  # fmt: skip

    def list(self) -> list[Supplier]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM suppliers WHERE business_id = ? ORDER BY name COLLATE NOCASE, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [_supplier(r) for r in rows]

    def get(self, supplier_id: int) -> Supplier | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM suppliers WHERE business_id = ? AND id = ?", (self.business_id, supplier_id)).fetchone()
        return _supplier(row) if row else None

    def find(self, name: str, conn: sqlite3.Connection | None = None) -> Supplier | None:
        """The supplier with this name, ignoring case and extra spaces (an exact-name match wins). No fuzzy matching."""

        def run(c: sqlite3.Connection) -> Supplier | None:
            row = c.execute(
                "SELECT * FROM suppliers WHERE business_id = ? AND name_key = ? ORDER BY (name = ?) DESC, id LIMIT 1",
                (self.business_id, name_key(name), " ".join((name or "").split())),
            ).fetchone()
            return _supplier(row) if row else None

        if conn is not None:
            return run(conn)
        with self._db.transaction() as c:
            return run(c)

    def delete(self, supplier_id: int, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM suppliers WHERE business_id = ? AND id = ?", (self.business_id, supplier_id))

    def create(self, draft: SupplierDraft, *, is_demo: bool = False, conn: sqlite3.Connection | None = None) -> int:
        now = utc_now()
        sql = "INSERT INTO suppliers (business_id, name, name_key, is_demo, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        values = (self.business_id, draft.name, name_key(draft.name), int(is_demo), now, now)
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with self._db.transaction() as c:
            return int(c.execute(sql, values).lastrowid)

    def find_or_create(self, name: str, conn: sqlite3.Connection, *, is_demo: bool = False) -> tuple[int, bool]:
        """(supplier id, created?) using normalised name matching. No fuzzy matching."""
        existing = self.find(name, conn)
        if existing:
            return existing.id, False
        return self.create(SupplierDraft(name).validated(), is_demo=is_demo, conn=conn), True

    def names(self) -> list[str]:
        with self._db.transaction() as conn:
            return [r[0] for r in conn.execute("SELECT name FROM suppliers WHERE business_id = ?", (self.business_id,))]

    def delete_all(self, conn: sqlite3.Connection, *, demo_only: bool = True) -> int:
        where = "business_id = ?" + (" AND is_demo = 1" if demo_only else "")
        return conn.execute(f"DELETE FROM suppliers WHERE {where}", (self.business_id,)).rowcount  # noqa: S608


__all__ = ["CustomerRepository", "ProductRepository", "SupplierRepository"]
