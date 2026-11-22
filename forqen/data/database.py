"""Database abstraction.

Repositories depend on the `Database` interface rather than on SQLite directly. SQLite is
the free, zero-setup default; a PostgreSQL implementation can be added later behind the
same interface (it would also need `?` placeholders translated to `%s`).

Multi-business data separation rule: every table that holds business data has a
non-null `business_id` column, and is only read or written through a
`TenantScopedRepository` (see repositories.py), which always filters on it.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import sys
import tempfile
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from forqen.errors import DatabaseError

logger = logging.getLogger(__name__)

def _link_invoice_customers(conn: sqlite3.Connection) -> None:
    """Create one shared customer per distinct exact invoice customer name in each business and link those
    invoices to it. Names that differ only by case or spacing stay separate customers (no guessing);
    `forqen.services.parties.customer_link_report` lists them for review. Recorded in each audit log."""
    now = utc_now()
    rows = conn.execute(
        "SELECT business_id, customer_name, MIN(is_demo) AS all_demo, COUNT(*) AS n FROM finance_invoices "
        "GROUP BY business_id, customer_name ORDER BY business_id, customer_name"
    ).fetchall()
    per_business: dict[str, list[int]] = {}
    for business_id, name, all_demo, n in rows:
        conn.execute(
            "INSERT INTO customers (business_id, name, name_key, customer_type, is_demo, created_at, updated_at) "
            "VALUES (?, ?, ?, 'not_set', ?, ?, ?)",
            (business_id, name, " ".join(name.split()).casefold(), all_demo, now, now),
        )
        counts = per_business.setdefault(business_id, [0, 0])
        counts[0] += 1
        counts[1] += n
    conn.execute(
        "UPDATE finance_invoices SET customer_id = (SELECT c.id FROM customers c WHERE c.business_id = "
        "finance_invoices.business_id AND c.name = finance_invoices.customer_name) WHERE customer_id IS NULL"
    )
    for business_id, (customers, invoices) in per_business.items():
        conn.execute(
            "INSERT INTO audit_log (business_id, user_id, action, details, created_at) VALUES (?, NULL, ?, ?, ?)",
            (business_id, "customers.linked_from_invoices",
             f"Created {customers} customer record(s) from existing invoice names (exact match) and linked "
             f"{invoices} invoice(s). Customer type set to Not set.", now),
        )  # fmt: skip


# Each migration is (version, steps). A step is an SQL statement or a function taking the connection.
# Never edit an applied migration; add a new one.
MIGRATIONS: tuple[tuple[int, tuple[str | Callable[[sqlite3.Connection], None], ...]], ...] = (
    (
        1,
        (
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE businesses (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                country_code TEXT NOT NULL,
                currency_code TEXT NOT NULL,
                business_type TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE memberships (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, business_id)
            )
            """,
            """
            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX idx_audit_log_business ON audit_log (business_id, id)",
        ),
    ),
    (
        2,  # Finance AI. Amounts are integer paise. Dates are ISO yyyy-mm-dd text.
        (
            """
            CREATE TABLE finance_import_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                source_name TEXT NOT NULL,
                file_sha256 TEXT NOT NULL DEFAULT '',
                rows_in_file INTEGER NOT NULL,
                rows_imported INTEGER NOT NULL DEFAULT 0,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE finance_invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                invoice_number TEXT NOT NULL,
                number_key TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                issue_date TEXT NOT NULL,
                due_date TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, number_key)
            )
            """,
            """
            CREATE TABLE finance_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                txn_date TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL,
                txn_type TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                counterparty TEXT NOT NULL DEFAULT '',
                payment_status TEXT NOT NULL,
                invoice_id INTEGER REFERENCES finance_invoices(id) ON DELETE SET NULL,
                batch_id INTEGER REFERENCES finance_import_batches(id) ON DELETE CASCADE,
                source TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, fingerprint)
            )
            """,
            "CREATE INDEX idx_finance_txn_business_date ON finance_transactions (business_id, txn_date)",
            """
            CREATE TABLE finance_invoice_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                invoice_id INTEGER NOT NULL REFERENCES finance_invoices(id) ON DELETE CASCADE,
                payment_date TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                note TEXT NOT NULL DEFAULT '',
                transaction_id INTEGER UNIQUE REFERENCES finance_transactions(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX idx_finance_payments_invoice ON finance_invoice_payments (business_id, invoice_id)",
        ),
    ),
    (
        3,  # Per-user preferences, e.g. the last business used, so it survives app restarts.
        (
            """
            CREATE TABLE user_preferences (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                pref_key TEXT NOT NULL,
                pref_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, pref_key)
            )
            """,
        ),
    ),
    (
        4,  # Metrics Center saved calculations. Names are unique per business and never overwritten.
        (
            """
            CREATE TABLE finance_saved_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                metric_key TEXT NOT NULL,
                inputs_json TEXT NOT NULL,
                confirmations_json TEXT NOT NULL DEFAULT '{}',
                result_status TEXT NOT NULL,
                result_value TEXT,
                result_display TEXT NOT NULL,
                result_text TEXT NOT NULL DEFAULT '',
                currency TEXT NOT NULL,
                period_start TEXT,
                period_end TEXT,
                channel TEXT NOT NULL DEFAULT '',
                data_source TEXT NOT NULL,
                is_estimate INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, name_key)
            )
            """,
        ),
    ),
    (
        5,  # Uploaded financial documents, linked to the transactions imported from them.
        (
            """
            CREATE TABLE finance_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                file_name TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                stored_path TEXT NOT NULL,
                doc_type TEXT NOT NULL,
                currency TEXT,
                period_start TEXT,
                period_end TEXT,
                opening_balance_paise INTEGER,
                closing_balance_paise INTEGER,
                reconciliation TEXT NOT NULL DEFAULT '',
                summary_json TEXT NOT NULL DEFAULT '{}',
                records_imported INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, sha256)
            )
            """,
            "ALTER TABLE finance_transactions ADD COLUMN document_id INTEGER REFERENCES finance_documents(id) ON DELETE SET NULL",
            "ALTER TABLE finance_transactions ADD COLUMN source_ref TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE finance_transactions ADD COLUMN original_description TEXT NOT NULL DEFAULT ''",
        ),
    ),
    (
        6,  # Customers and products: shared, business-owned records (Sales, Finance, later Inventory).
        (
            """
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                customer_type TEXT NOT NULL DEFAULT 'not_set',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, name)
            )
            """,
            "CREATE INDEX customers_by_key ON customers (business_id, name_key)",
            """
            CREATE TABLE products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                sku TEXT NOT NULL DEFAULT '',
                unit TEXT NOT NULL DEFAULT 'piece',
                category TEXT NOT NULL DEFAULT '',
                default_price_paise INTEGER CHECK (default_price_paise IS NULL OR default_price_paise >= 0),
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, name)
            )
            """,
            "CREATE INDEX products_by_key ON products (business_id, name_key)",
        ),
    ),
    (
        7,  # Sales orders and lines; invoices can point to their customer and order.
        (
            """
            CREATE TABLE sales_import_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                source_name TEXT NOT NULL,
                file_sha256 TEXT NOT NULL DEFAULT '',
                shape TEXT NOT NULL,
                rows_in_file INTEGER NOT NULL,
                orders_imported INTEGER NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE sales_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                order_date TEXT NOT NULL,
                channel TEXT NOT NULL,
                status TEXT NOT NULL,
                reference TEXT NOT NULL DEFAULT '',
                total_paise INTEGER NOT NULL CHECK (total_paise >= 0),
                has_lines INTEGER NOT NULL,
                fingerprint TEXT NOT NULL,
                batch_id INTEGER REFERENCES sales_import_batches(id) ON DELETE CASCADE,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, fingerprint)
            )
            """,
            "CREATE INDEX sales_orders_by_date ON sales_orders (business_id, order_date)",
            """
            CREATE TABLE sales_order_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                order_id INTEGER NOT NULL REFERENCES sales_orders(id) ON DELETE CASCADE,
                line_no INTEGER NOT NULL,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                quantity TEXT NOT NULL,
                unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
                line_total_paise INTEGER NOT NULL CHECK (line_total_paise >= 0),
                UNIQUE (order_id, line_no)
            )
            """,
            "ALTER TABLE finance_invoices ADD COLUMN customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL",
            "ALTER TABLE finance_invoices ADD COLUMN order_id INTEGER REFERENCES sales_orders(id) ON DELETE SET NULL",
        ),
    ),
    (
        8,  # Link existing invoices to shared customers (exact names; variants are reported, never merged).
        (_link_invoice_customers,),
    ),
    (
        9,  # Real accounts: passwords, server-side sessions, invites and security events (Phase 4.0).
        (
            # password_hash holds the scrypt parameters with the salt and hash ("scrypt$n$r$p$salt$hash"), so the
            # cost can be raised later. NULL = no password (demo users), which can never sign in with one.
            "ALTER TABLE users ADD COLUMN password_hash TEXT",
            "ALTER TABLE users ADD COLUMN password_changed_at TEXT",
            "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN failed_logins INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN first_failed_at TEXT",
            "ALTER TABLE users ADD COLUMN locked_until TEXT",
            """
            CREATE TABLE sessions (
                token_hash TEXT PRIMARY KEY,  -- SHA-256 of the random token; the token itself is never stored
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                last_active_at TEXT NOT NULL,
                expires_at TEXT NOT NULL  -- absolute expiry; the idle timeout is checked against last_active_at
            )
            """,
            "CREATE INDEX idx_sessions_user ON sessions (user_id)",
            """
            CREATE TABLE invites (
                id TEXT PRIMARY KEY,
                code_hash TEXT NOT NULL UNIQUE,  -- SHA-256 of the code; the code itself is never stored
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                used_at TEXT,
                revoked_at TEXT
            )
            """,
            "CREATE INDEX idx_invites_business ON invites (business_id)",
            """
            CREATE TABLE security_events (  -- sign-in events, which belong to no business
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                email TEXT NOT NULL DEFAULT '',
                event TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX idx_security_events_user ON security_events (user_id, id)",
        ),
    ),
    (
        10,  # Inventory: stock settings on shared products, shared suppliers, purchases, counts and adjustments.
        (
            # kind: 'stock' (bought and used, e.g. ingredients), 'sold' (sold only, e.g. menu items) or 'both'.
            # Existing products stay sold items that do not track stock, so nothing changes for them.
            "ALTER TABLE products ADD COLUMN kind TEXT NOT NULL DEFAULT 'sold'",
            "ALTER TABLE products ADD COLUMN tracks_stock INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE products ADD COLUMN reorder_level TEXT",  # Decimal as text; NULL = no reorder level
            """
            CREATE TABLE suppliers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, name)
            )
            """,
            "CREATE INDEX suppliers_by_key ON suppliers (business_id, name_key)",
            """
            CREATE TABLE inventory_import_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,  -- 'purchases' or 'counts'
                source_name TEXT NOT NULL,
                file_sha256 TEXT NOT NULL DEFAULT '',
                rows_in_file INTEGER NOT NULL,
                records_imported INTEGER NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE inventory_purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                purchase_date TEXT NOT NULL,
                supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
                reference TEXT NOT NULL DEFAULT '',
                total_paise INTEGER NOT NULL CHECK (total_paise >= 0),
                fingerprint TEXT NOT NULL,
                batch_id INTEGER REFERENCES inventory_import_batches(id) ON DELETE CASCADE,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, fingerprint)
            )
            """,
            "CREATE INDEX inventory_purchases_by_date ON inventory_purchases (business_id, purchase_date)",
            """
            CREATE TABLE inventory_purchase_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                purchase_id INTEGER NOT NULL REFERENCES inventory_purchases(id) ON DELETE CASCADE,
                line_no INTEGER NOT NULL,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                quantity TEXT NOT NULL,
                unit_cost_paise INTEGER NOT NULL CHECK (unit_cost_paise >= 0),
                line_total_paise INTEGER NOT NULL CHECK (line_total_paise >= 0),
                UNIQUE (purchase_id, line_no)
            )
            """,
            "CREATE INDEX inventory_purchase_lines_by_product ON inventory_purchase_lines (business_id, product_id)",
            """
            CREATE TABLE inventory_counts (  -- rows are only ever added: a recount is a new row, the latest one counts
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                count_date TEXT NOT NULL,
                counted_quantity TEXT NOT NULL,
                expected_quantity TEXT,  -- expected stock just before this count; NULL = nothing to compare with
                variance TEXT,  -- counted - expected; NULL for a first count
                counted_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                counted_by_name TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL,  -- 'entry', 'import' or 'demo'
                fingerprint TEXT NOT NULL DEFAULT '',
                batch_id INTEGER REFERENCES inventory_import_batches(id) ON DELETE CASCADE,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX inventory_counts_by_product ON inventory_counts (business_id, product_id, count_date)",
            """
            CREATE TABLE inventory_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                adjustment_date TEXT NOT NULL,
                quantity_change TEXT NOT NULL,  -- Decimal as text, never zero
                reason TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_by_name TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX inventory_adjustments_by_product ON inventory_adjustments (business_id, product_id, adjustment_date)",
        ),
    ),
    (
        11,
        (  # Admin: staff directory, tasks and reminders (forqen/modules/admin). No salary or payment data.
            """
            CREATE TABLE admin_staff (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                job_title TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                joined_on TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                member_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,  -- optional link to an app member
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_staff_by_business ON admin_staff (business_id, active)",
            """
            CREATE TABLE admin_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                assignee_staff_id INTEGER REFERENCES admin_staff(id) ON DELETE SET NULL,
                assignee_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                due_date TEXT,
                priority TEXT NOT NULL DEFAULT 'normal',  -- normal | high
                status TEXT NOT NULL DEFAULT 'open',  -- open | done
                completed_on TEXT,
                completed_by_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                completed_by_name TEXT NOT NULL DEFAULT '',
                link_kind TEXT,  -- customer | supplier | product (a shared record), or NULL
                link_id INTEGER,
                created_by_user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_by_name TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK (assignee_staff_id IS NULL OR assignee_user_id IS NULL)
            )
            """,
            "CREATE INDEX admin_tasks_by_due ON admin_tasks (business_id, status, due_date)",
            """
            CREATE TABLE admin_reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                due_date TEXT NOT NULL,
                repeat TEXT NOT NULL DEFAULT 'none',  -- none | weekly | monthly | yearly
                repeat_day INTEGER,  -- monthly: the day of the month (1-31, the month's last day when shorter)
                anchor_date TEXT,  -- yearly: the first due date (29 Feb comes back in leap years)
                status TEXT NOT NULL DEFAULT 'open',  -- open | done
                completed_on TEXT,
                completed_by_name TEXT NOT NULL DEFAULT '',
                series_id INTEGER,  -- every occurrence of a repeating reminder shares the first one's id
                created_by_name TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_reminders_by_due ON admin_reminders (business_id, status, due_date)",
        ),
    ),
    (
        12,
        (  # Onboarding and data control: per-business choices and sample businesses.
            "ALTER TABLE businesses ADD COLUMN is_sample INTEGER NOT NULL DEFAULT 0",  # a sample business (synthetic data only)
            "ALTER TABLE businesses ADD COLUMN ai_enabled INTEGER NOT NULL DEFAULT 0",  # AI explanations: off unless chosen
            "UPDATE businesses SET ai_enabled = is_demo",  # the seeded demo businesses keep AI on; real ones start off
            "ALTER TABLE businesses ADD COLUMN share_names INTEGER NOT NULL DEFAULT 0",  # names hidden from the AI by default
            "ALTER TABLE businesses ADD COLUMN fy_start_month INTEGER NOT NULL DEFAULT 4",  # financial year start (April)
            "ALTER TABLE businesses ADD COLUMN setup_done INTEGER NOT NULL DEFAULT 1",  # existing businesses are set up
            "ALTER TABLE businesses ADD COLUMN checklist_dismissed INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    (
        13,
        (  # Hardening: a revision number for business records (forqen/data/recent.py), and the items' missing indexes.
            "CREATE TABLE data_revision (id INTEGER PRIMARY KEY CHECK (id = 1), n INTEGER NOT NULL)",
            "INSERT INTO data_revision (id, n) VALUES (1, 0)",
            *(f"CREATE TRIGGER {table}_{op.lower()}_revision AFTER {op} ON {table} BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for table in ("admin_reminders", "admin_staff", "admin_tasks", "businesses", "customers", "finance_documents",
                            "finance_import_batches", "finance_invoice_payments", "finance_invoices", "finance_saved_metrics",
                            "finance_transactions", "inventory_adjustments", "inventory_counts", "inventory_import_batches",
                            "inventory_purchase_lines", "inventory_purchases", "products", "sales_import_batches",
                            "sales_order_lines", "sales_orders", "suppliers")
              for op in ("INSERT", "UPDATE", "DELETE")),  # fmt: skip
            "CREATE INDEX sales_order_lines_by_order ON sales_order_lines (business_id, order_id, line_no)",
            "CREATE INDEX sales_order_lines_by_product ON sales_order_lines (business_id, product_id)",
        ),
    ),
    (
        14,
        (  # The product index of migration 13 let SQLite join every order with every item of a product (stock figures
            # took minutes on three years of orders). With the order in the index each lookup is exact.
            "DROP INDEX sales_order_lines_by_product",
            "CREATE INDEX sales_order_lines_by_product ON sales_order_lines (business_id, product_id, order_id)",
        ),
    ),
    (
        15,
        (  # Question log and feedback (forqen/data/question_log.py). The question is stored with customer, supplier and
            # staff names replaced by labels; the AI's answer text and task or reminder text are never stored. Entries
            # stay when their author deletes their account, without the link to them.
            """
            CREATE TABLE question_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                question TEXT NOT NULL,
                answer_path TEXT NOT NULL,
                intent TEXT NOT NULL DEFAULT '',
                modules TEXT NOT NULL DEFAULT '[]',
                tools TEXT NOT NULL DEFAULT '[]',
                grounding TEXT NOT NULL,
                failed_figures TEXT NOT NULL DEFAULT '[]',
                leak_check TEXT NOT NULL,
                latency_ms INTEGER NOT NULL,
                model TEXT NOT NULL DEFAULT '',
                fallback_used INTEGER NOT NULL DEFAULT 0,
                provider_error TEXT NOT NULL DEFAULT '',
                feedback TEXT CHECK (feedback IN ('up', 'down')),
                feedback_reason TEXT NOT NULL DEFAULT '',
                feedback_at TEXT
            )
            """,
            "CREATE INDEX question_log_by_business ON question_log (business_id, created_at)",
            "CREATE INDEX question_log_by_time ON question_log (created_at)",
            """
            CREATE TABLE user_notices (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                notice TEXT NOT NULL,
                seen_at TEXT NOT NULL,
                PRIMARY KEY (user_id, notice)
            )
            """,
        ),
    ),
    (
        16,
        (  # Payment follow-ups: a customer's WhatsApp number (normalised "+91XXXXXXXXXX"), the business's UPI ID and the
            # name shown for payments, and Finance's follow-up records. A follow-up's note is free text that is never
            # sent to an AI provider.
            "ALTER TABLE customers ADD COLUMN whatsapp TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN upi_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN payee_name TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE finance_followups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                customer_name TEXT NOT NULL,
                invoice_id INTEGER REFERENCES finance_invoices(id) ON DELETE SET NULL,
                followup_date TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('whatsapp_opened', 'call', 'visit', 'other')),
                sent INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                promised_date TEXT,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX finance_followups_by_customer ON finance_followups (business_id, customer_name, followup_date)",
            *(f"CREATE TRIGGER finance_followups_{op.lower()}_revision AFTER {op} ON finance_followups BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        17,
        (  # Supplier bills and payables (Finance). A bill is paid only by real payments: one recorded by hand on the bill,
            # or a link to a Finance expense transaction (at most the transaction's amount across all bills). Inventory
            # purchases record whether they were paid now or bought on credit; existing purchases were paid now. A
            # supplier may have default credit days, used to suggest a bill's due date. Bill notes are free text that is
            # never sent to an AI provider.
            "ALTER TABLE suppliers ADD COLUMN credit_days INTEGER CHECK (credit_days IS NULL OR credit_days BETWEEN 0 AND 365)",
            "ALTER TABLE inventory_purchases ADD COLUMN on_credit INTEGER NOT NULL DEFAULT 0",
            """
            CREATE TABLE finance_bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
                supplier_name TEXT NOT NULL,
                supplier_key TEXT NOT NULL,
                bill_number TEXT NOT NULL,
                number_key TEXT NOT NULL,
                bill_date TEXT NOT NULL,
                due_date TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                category TEXT NOT NULL CHECK (category IN ('stock_purchases', 'rent', 'utilities', 'transport', 'services', 'other')),
                notes TEXT NOT NULL DEFAULT '',
                purchase_id INTEGER,
                source TEXT NOT NULL DEFAULT 'manual',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, supplier_key, number_key)
            )
            """,
            "CREATE INDEX finance_bills_by_due ON finance_bills (business_id, due_date)",
            """
            CREATE TABLE finance_bill_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                bill_id INTEGER NOT NULL REFERENCES finance_bills(id) ON DELETE CASCADE,
                payment_date TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                note TEXT NOT NULL DEFAULT '',
                transaction_id INTEGER REFERENCES finance_transactions(id) ON DELETE CASCADE,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX finance_bill_payments_by_bill ON finance_bill_payments (business_id, bill_id)",
            "CREATE INDEX finance_bill_payments_by_transaction ON finance_bill_payments (business_id, transaction_id)",
            *(f"CREATE TRIGGER {table}_{op.lower()}_revision AFTER {op} ON {table} BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for table in ("finance_bills", "finance_bill_payments") for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        18,
        (  # Cash forecast (Finance): balances the owner entered, planned recurring payments, forecast settings and
            # dismissed suggestions. A suggestion is never stored as a planned payment until the owner confirms it.
            """
            CREATE TABLE finance_balance_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                as_of TEXT NOT NULL,
                bank_paise INTEGER NOT NULL,
                cash_paise INTEGER NOT NULL DEFAULT 0 CHECK (cash_paise >= 0),
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX finance_balance_entries_by_date ON finance_balance_entries (business_id, as_of)",
            """
            CREATE TABLE finance_planned_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                frequency TEXT NOT NULL CHECK (frequency IN ('weekly', 'monthly', 'quarterly', 'yearly')),
                next_date TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'manual',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE finance_forecast_settings (
                business_id TEXT PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,
                safety_buffer_paise INTEGER CHECK (safety_buffer_paise IS NULL OR safety_buffer_paise >= 0),
                shift_by_history INTEGER NOT NULL DEFAULT 1,
                include_everyday INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE finance_forecast_dismissed (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                suggestion_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (business_id, suggestion_key)
            )
            """,
            *(f"CREATE TRIGGER {table}_{op.lower()}_revision AFTER {op} ON {table} BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for table in ("finance_balance_entries", "finance_planned_payments", "finance_forecast_settings",
                            "finance_forecast_dismissed") for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        19,
        (  # Invoicing (Finance): the business's invoice details and logo, customers' billing details, invoices and
            # quotations made in ForQen with their lines, and gap-free number series per financial year. An issued invoice
            # also becomes an ordinary Finance invoice (finance_invoices), so receivables work exactly as before.
            "ALTER TABLE businesses ADD COLUMN legal_name TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN address TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN gstin TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN bank_account_name TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN bank_account_number TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN bank_ifsc TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN bank_name TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN payment_terms_days INTEGER NOT NULL DEFAULT 15",
            "ALTER TABLE businesses ADD COLUMN invoice_notes TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN invoice_prefix TEXT NOT NULL DEFAULT 'INV'",
            "ALTER TABLE businesses ADD COLUMN quotation_prefix TEXT NOT NULL DEFAULT 'QT'",
            """
            CREATE TABLE business_logos (
                business_id TEXT PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,
                image BLOB NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "ALTER TABLE customers ADD COLUMN billing_address TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN state TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE customers ADD COLUMN gstin TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE finance_billing_docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK (kind IN ('invoice', 'quotation')),
                status TEXT NOT NULL CHECK (status IN ('draft', 'issued', 'cancelled', 'sent', 'accepted', 'declined')),
                number TEXT,
                number_key TEXT,
                financial_year TEXT,
                seq INTEGER,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                customer_name TEXT NOT NULL,
                customer_address TEXT NOT NULL DEFAULT '',
                customer_state TEXT NOT NULL DEFAULT '',
                customer_gstin TEXT NOT NULL DEFAULT '',
                doc_date TEXT NOT NULL,
                due_date TEXT NOT NULL,
                gst_mode TEXT NOT NULL CHECK (gst_mode IN ('none', 'intra', 'inter')),
                subtotal_paise INTEGER NOT NULL,
                discount_paise INTEGER NOT NULL,
                taxable_paise INTEGER NOT NULL,
                cgst_paise INTEGER NOT NULL,
                sgst_paise INTEGER NOT NULL,
                igst_paise INTEGER NOT NULL,
                total_paise INTEGER NOT NULL CHECK (total_paise >= 0),
                notes TEXT NOT NULL DEFAULT '',
                terms TEXT NOT NULL DEFAULT '',
                cancel_reason TEXT NOT NULL DEFAULT '',
                finance_invoice_id INTEGER REFERENCES finance_invoices(id) ON DELETE SET NULL,
                order_id INTEGER,
                quotation_id INTEGER REFERENCES finance_billing_docs(id) ON DELETE SET NULL,
                converted_kind TEXT NOT NULL DEFAULT '',
                converted_id INTEGER,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                issued_at TEXT,
                UNIQUE (business_id, kind, number_key)
            )
            """,
            "CREATE INDEX finance_billing_docs_by_date ON finance_billing_docs (business_id, kind, doc_date)",
            """
            CREATE TABLE finance_billing_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                doc_id INTEGER NOT NULL REFERENCES finance_billing_docs(id) ON DELETE CASCADE,
                line_no INTEGER NOT NULL,
                product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
                description TEXT NOT NULL,
                hsn_sac TEXT NOT NULL DEFAULT '',
                quantity TEXT NOT NULL,
                unit TEXT NOT NULL DEFAULT '',
                rate_paise INTEGER NOT NULL CHECK (rate_paise >= 0),
                discount_paise INTEGER NOT NULL DEFAULT 0 CHECK (discount_paise >= 0),
                gst_rate TEXT NOT NULL DEFAULT '0',
                amount_paise INTEGER NOT NULL,
                taxable_paise INTEGER NOT NULL,
                cgst_paise INTEGER NOT NULL DEFAULT 0,
                sgst_paise INTEGER NOT NULL DEFAULT 0,
                igst_paise INTEGER NOT NULL DEFAULT 0,
                total_paise INTEGER NOT NULL,
                UNIQUE (doc_id, line_no)
            )
            """,
            """
            CREATE TABLE finance_number_series (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                financial_year TEXT NOT NULL,
                last_seq INTEGER NOT NULL,
                PRIMARY KEY (business_id, kind, financial_year)
            )
            """,
            *(f"CREATE TRIGGER {table}_{op.lower()}_revision AFTER {op} ON {table} BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for table in ("finance_billing_docs", "finance_billing_lines", "finance_number_series", "business_logos")
              for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        20,
        (  # Supplier bill GST (Finance, optional): the supplier's GSTIN and the bill's taxable value and tax. NULL means
            # "not recorded" (every existing bill), never zero tax; when recorded, taxable + CGST + SGST + IGST = amount.
            "ALTER TABLE finance_bills ADD COLUMN supplier_gstin TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE finance_bills ADD COLUMN taxable_paise INTEGER CHECK (taxable_paise IS NULL OR taxable_paise >= 0)",
            "ALTER TABLE finance_bills ADD COLUMN cgst_paise INTEGER CHECK (cgst_paise IS NULL OR cgst_paise >= 0)",
            "ALTER TABLE finance_bills ADD COLUMN sgst_paise INTEGER CHECK (sgst_paise IS NULL OR sgst_paise >= 0)",
            "ALTER TABLE finance_bills ADD COLUMN igst_paise INTEGER CHECK (igst_paise IS NULL OR igst_paise >= 0)",
        ),
    ),
    (
        21,
        (  # Payment link suggestions the owner rejected ("Not this one"), and alerts (forqen/services/alerts.py): each
            # rule's on/off and thresholds per business, snoozed or dismissed alerts, and a short history. Alert states and
            # history are written while pages load, so they do not move the data revision (read fresh, like the audit log).
            """
            CREATE TABLE finance_link_dismissals (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK (kind IN ('invoice', 'bill')),
                transaction_id INTEGER NOT NULL REFERENCES finance_transactions(id) ON DELETE CASCADE,
                target_id INTEGER NOT NULL,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (business_id, kind, transaction_id, target_id)
            )
            """,
            *(f"CREATE TRIGGER finance_link_dismissals_{op.lower()}_revision AFTER {op} ON finance_link_dismissals BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
            """
            CREATE TABLE alert_settings (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                rule_id TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                thresholds_json TEXT NOT NULL DEFAULT '{}',
                updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (business_id, rule_id)
            )
            """,
            *(f"CREATE TRIGGER alert_settings_{op.lower()}_revision AFTER {op} ON alert_settings BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
            """
            CREATE TABLE alert_states (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                alert_key TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('snoozed', 'dismissed')),
                until TEXT,
                signature TEXT NOT NULL DEFAULT '',
                user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (business_id, alert_key)
            )
            """,
            """
            CREATE TABLE alert_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                alert_key TEXT NOT NULL,
                module TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                resolved_at TEXT
            )
            """,
            "CREATE INDEX alert_history_open ON alert_history (business_id, resolved_at)",
        ),
    ),
    (
        22,
        (  # Supplier prices and expiry (Inventory). A purchase line keeps the unit it was bought in when one was stated (NULL:
            # the product's unit), so costs are compared only unit for unit; and an optional batch and expiry date. Products
            # choose to track expiry (off by default). Batch counts replace the estimate for one batch; an adjustment can
            # name the batch it came from.
            "ALTER TABLE products ADD COLUMN tracks_expiry INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE products ADD COLUMN expiry_window_days INTEGER CHECK (expiry_window_days IS NULL OR expiry_window_days BETWEEN 1 AND 365)",
            "ALTER TABLE inventory_purchase_lines ADD COLUMN unit TEXT",
            "ALTER TABLE inventory_purchase_lines ADD COLUMN batch_ref TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE inventory_purchase_lines ADD COLUMN expiry_date TEXT",
            "ALTER TABLE inventory_adjustments ADD COLUMN batch_ref TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE inventory_batch_counts (  -- rows are only ever added: a recount is a new row, the latest one counts
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                batch_ref TEXT NOT NULL,
                count_date TEXT NOT NULL,
                counted_quantity TEXT NOT NULL,
                counted_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                counted_by_name TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX inventory_batch_counts_by_product ON inventory_batch_counts (business_id, product_id, count_date)",
            *(f"CREATE TRIGGER inventory_batch_counts_{op.lower()}_revision AFTER {op} ON inventory_batch_counts BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        23,
        (  # Supplier price alerts per product: what a price is compared with (NULL: the default, by whether it tracks expiry),
            # its own threshold (NULL: the alert rule's) and a switch that mutes the alert.
            "ALTER TABLE products ADD COLUMN price_compare TEXT CHECK (price_compare IS NULL OR price_compare IN ('last', 'average'))",
            "ALTER TABLE products ADD COLUMN price_threshold INTEGER CHECK (price_threshold IS NULL OR price_threshold BETWEEN 1 AND 100)",
            "ALTER TABLE products ADD COLUMN price_alerts_muted INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    (
        24,
        (  # Payroll (Admin). Pay, advances and payslips need PAYROLL_VIEW; attendance carries no amounts. Finalised months keep a
            # snapshot of their figures in admin_payroll_lines. A payment points at the Finance transaction that stands for it.
            """
            CREATE TABLE admin_payroll_settings (
                business_id TEXT PRIMARY KEY REFERENCES businesses(id) ON DELETE CASCADE,
                proration TEXT CHECK (proration IS NULL OR proration IN ('calendar', 'fixed_30', 'fixed_26')),  -- NULL: the default
                pay_day INTEGER CHECK (pay_day IS NULL OR pay_day BETWEEN 1 AND 31),  -- NULL: the month's last day
                is_demo INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE admin_pay_setups (  -- one row per person and effective date: a pay change keeps the history
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                staff_id INTEGER NOT NULL REFERENCES admin_staff(id) ON DELETE RESTRICT,
                pay_type TEXT NOT NULL CHECK (pay_type IN ('monthly', 'daily')),
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                weekly_off TEXT NOT NULL DEFAULT '',  -- weekday numbers, Monday = 0
                effective_from TEXT NOT NULL,
                payment_details TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE (staff_id, effective_from)
            )
            """,
            "CREATE INDEX admin_pay_setups_by_business ON admin_pay_setups (business_id, staff_id)",
            """
            CREATE TABLE admin_attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                staff_id INTEGER NOT NULL REFERENCES admin_staff(id) ON DELETE RESTRICT,
                day TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('present', 'absent', 'half_day', 'paid_leave', 'unpaid_leave', 'holiday', 'weekly_off')),
                marked_by_name TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE (staff_id, day)
            )
            """,
            "CREATE INDEX admin_attendance_by_day ON admin_attendance (business_id, day)",
            """
            CREATE TABLE admin_advances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                staff_id INTEGER NOT NULL REFERENCES admin_staff(id) ON DELETE RESTRICT,
                given_on TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                reason TEXT NOT NULL DEFAULT '',
                plan TEXT NOT NULL CHECK (plan IN ('monthly', 'one_time')),
                monthly_paise INTEGER,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_advances_by_business ON admin_advances (business_id, staff_id)",
            """
            CREATE TABLE admin_payroll_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                month TEXT NOT NULL,
                staff_id INTEGER NOT NULL REFERENCES admin_staff(id) ON DELETE RESTRICT,
                kind TEXT NOT NULL CHECK (kind IN ('addition', 'deduction')),
                label TEXT NOT NULL,
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_payroll_items_by_month ON admin_payroll_items (business_id, month)",
            """
            CREATE TABLE admin_payroll_months (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                month TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('draft', 'finalised')),
                proration TEXT,
                assumption TEXT NOT NULL DEFAULT '',
                accepted_days TEXT NOT NULL DEFAULT '[]',
                finalised_by_name TEXT NOT NULL DEFAULT '',
                finalised_at TEXT,
                is_demo INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, month)
            )
            """,
            """
            CREATE TABLE admin_payroll_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                month TEXT NOT NULL,
                staff_id INTEGER REFERENCES admin_staff(id) ON DELETE SET NULL,
                staff_name TEXT NOT NULL,
                job_title TEXT NOT NULL DEFAULT '',
                pay_type TEXT NOT NULL,
                rate_paise INTEGER NOT NULL,
                paid_days TEXT NOT NULL,
                gross_paise INTEGER NOT NULL,
                additions_paise INTEGER NOT NULL,
                deductions_paise INTEGER NOT NULL,
                advance_recovered_paise INTEGER NOT NULL,
                advance_balance_paise INTEGER NOT NULL,
                net_paise INTEGER NOT NULL,
                items TEXT NOT NULL DEFAULT '[]',
                unmarked_days INTEGER NOT NULL DEFAULT 0,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_payroll_lines_by_month ON admin_payroll_lines (business_id, month)",
            """
            CREATE TABLE admin_payroll_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                line_id INTEGER NOT NULL REFERENCES admin_payroll_lines(id) ON DELETE CASCADE,
                txn_id INTEGER NOT NULL REFERENCES finance_transactions(id) ON DELETE CASCADE,  -- deleted in Finance: unpaid again
                amount_paise INTEGER NOT NULL,
                paid_on TEXT NOT NULL,
                method TEXT NOT NULL DEFAULT '',
                created_txn INTEGER NOT NULL DEFAULT 0,  -- 1: payroll created the transaction; 0: an existing one was linked
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX admin_payroll_payments_by_txn ON admin_payroll_payments (business_id, txn_id)",
            """
            CREATE TABLE admin_payroll_dismissed (  -- "this transaction is not this month's salaries"
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                month TEXT NOT NULL,
                txn_id INTEGER NOT NULL REFERENCES finance_transactions(id) ON DELETE CASCADE,
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, month, txn_id)
            )
            """,
            *(f"CREATE TRIGGER {table}_{op.lower()}_revision AFTER {op} ON {table} BEGIN UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for table in ("admin_payroll_settings", "admin_pay_setups", "admin_attendance", "admin_advances", "admin_payroll_items", "admin_payroll_months", "admin_payroll_lines", "admin_payroll_payments", "admin_payroll_dismissed")
              for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        25,
        (  # Payroll follow ups: staff not paid through payroll, and the Finance transaction that stands for an advance.
            "ALTER TABLE admin_staff ADD COLUMN not_on_payroll INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE admin_advances ADD COLUMN txn_id INTEGER REFERENCES finance_transactions(id) ON DELETE SET NULL",
            "ALTER TABLE admin_advances ADD COLUMN created_txn INTEGER NOT NULL DEFAULT 0",
        ),
    ),
    (
        26,
        (  # Bill photos (Inventory). A purchase keeps what its printed bill totalled and its photo's document; the log holds counts only,
            # never a value from a bill, to measure extraction quality.
            "ALTER TABLE inventory_purchases ADD COLUMN bill_total_paise INTEGER",
            "ALTER TABLE inventory_purchases ADD COLUMN document_id INTEGER REFERENCES finance_documents(id) ON DELETE SET NULL",
            """
            CREATE TABLE inventory_photo_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                path TEXT NOT NULL,  -- read | read_failed | saved | discarded
                model TEXT NOT NULL DEFAULT '',
                latency_ms INTEGER NOT NULL DEFAULT 0,
                fields_read INTEGER NOT NULL DEFAULT 0,
                fields_empty INTEGER NOT NULL DEFAULT 0,
                fields_edited INTEGER NOT NULL DEFAULT 0,
                lines INTEGER NOT NULL DEFAULT 0,
                checks_failed INTEGER NOT NULL DEFAULT 0,
                provider_error TEXT NOT NULL DEFAULT ''
            )
            """,
            "CREATE INDEX inventory_photo_log_by_business ON inventory_photo_log (business_id, created_at)",
            *(f"CREATE TRIGGER inventory_photo_log_{op.lower()}_revision AFTER {op} ON inventory_photo_log BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        27,
        (  # Bills keep their round off, so a rounded bill keeps its tax. A purchase paid now says how, and may point at its Finance transaction.
            "ALTER TABLE finance_bills ADD COLUMN round_off_paise INTEGER NOT NULL DEFAULT 0 CHECK (round_off_paise BETWEEN -100 AND 100)",
            "ALTER TABLE inventory_purchases ADD COLUMN payment_method TEXT NOT NULL DEFAULT '' CHECK (payment_method IN ('', 'cash', 'bank'))",
            "ALTER TABLE inventory_purchases ADD COLUMN txn_id INTEGER REFERENCES finance_transactions(id) ON DELETE SET NULL",
            "ALTER TABLE inventory_purchases ADD COLUMN created_txn INTEGER NOT NULL DEFAULT 0",
            "CREATE UNIQUE INDEX inventory_purchases_one_txn ON inventory_purchases (business_id, txn_id) WHERE txn_id IS NOT NULL",
            """
            CREATE TABLE inventory_purchase_dismissed (  -- "this bank line is not this purchase"
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                purchase_id INTEGER NOT NULL REFERENCES inventory_purchases(id) ON DELETE CASCADE,
                txn_id INTEGER NOT NULL REFERENCES finance_transactions(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                UNIQUE (business_id, purchase_id, txn_id)
            )
            """,
            *(f"CREATE TRIGGER inventory_purchase_dismissed_{op.lower()}_revision AFTER {op} ON inventory_purchase_dismissed BEGIN "
              "UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        28,
        (  # Import from Tally: every voucher seen, by Tally's identifier, the records it became, its stock lines, and the ledger mappings remembered.
            "ALTER TABLE products ADD COLUMN hsn TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE finance_tally_vouchers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                voucher_key TEXT NOT NULL,
                base TEXT NOT NULL,
                number TEXT NOT NULL DEFAULT '',
                day TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                amount_paise INTEGER NOT NULL,  -- what Tally says now
                imported_paise INTEGER,  -- what ForQen imported
                file_sha TEXT NOT NULL DEFAULT '',
                ref_names TEXT NOT NULL DEFAULT '[]',  -- what Tally's bill wise entries call it
                taxable_paise INTEGER,
                cgst_paise INTEGER,
                sgst_paise INTEGER,
                igst_paise INTEGER,
                round_off_paise INTEGER,
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, voucher_key)
            )
            """,
            """
            CREATE TABLE finance_tally_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                voucher_id INTEGER NOT NULL REFERENCES finance_tally_vouchers(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                record_id INTEGER NOT NULL,
                amount_paise INTEGER NOT NULL,
                counted INTEGER NOT NULL DEFAULT 1
            )
            """,
            "CREATE INDEX finance_tally_records_voucher ON finance_tally_records (business_id, voucher_id)",
            """
            CREATE TABLE finance_tally_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                voucher_id INTEGER NOT NULL REFERENCES finance_tally_vouchers(id) ON DELETE CASCADE,
                product TEXT NOT NULL,
                quantity TEXT NOT NULL DEFAULT '',
                unit TEXT NOT NULL DEFAULT '',
                rate_paise INTEGER,
                amount_paise INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE finance_tally_mappings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                ledger_key TEXT NOT NULL,
                ledger_name TEXT NOT NULL,
                role TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE (business_id, ledger_key)
            )
            """,
            """
            CREATE TABLE finance_tally_imports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                file_name TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                document_id INTEGER,
                created INTEGER NOT NULL,
                already INTEGER NOT NULL,
                not_created INTEGER NOT NULL,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
            *(f"CREATE TRIGGER {t}_{op.lower()}_revision AFTER {op} ON {t} BEGIN UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for t in ("finance_tally_vouchers", "finance_tally_records", "finance_tally_lines", "finance_tally_mappings", "finance_tally_imports") for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        29,
        (  # Opening balances from Tally are marked, so no register reads them as this period's. An import can be undone: it knows what it created.
            "ALTER TABLE finance_invoices ADD COLUMN opening INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE finance_bills ADD COLUMN opening INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE finance_tally_vouchers ADD COLUMN import_id INTEGER",
            "ALTER TABLE finance_tally_records ADD COLUMN snapshot TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE finance_tally_imports ADD COLUMN batch_id INTEGER",
            """
            CREATE TABLE finance_tally_masters (  -- customers, suppliers and products an import created
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                import_id INTEGER NOT NULL REFERENCES finance_tally_imports(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                record_id INTEGER NOT NULL,
                name TEXT NOT NULL
            )
            """,
            *(f"CREATE TRIGGER finance_tally_masters_{op.lower()}_revision AFTER {op} ON finance_tally_masters BEGIN UPDATE data_revision SET n = n + 1 WHERE id = 1; END" for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        30,
        (  # Each person's language, and the business's default for members who have not chosen one.
            "ALTER TABLE users ADD COLUMN language TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE businesses ADD COLUMN default_language TEXT NOT NULL DEFAULT 'en'",
        ),
    ),
    (
        31,
        (  # Printed documents in a language: payslips by the staff member's (blank: the business's), invoices and quotations their own.
            "ALTER TABLE admin_staff ADD COLUMN language TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE finance_billing_docs ADD COLUMN language TEXT NOT NULL DEFAULT 'en'",
        ),
    ),
    (
        32,
        (  # Each person's appearance (light, dark, or follow the device), and Google sign-in identities linked to accounts.
            "ALTER TABLE users ADD COLUMN appearance TEXT NOT NULL DEFAULT 'light'",
            """
            CREATE TABLE user_identities (
                provider TEXT NOT NULL,
                subject TEXT NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                email TEXT NOT NULL,
                linked_at TEXT NOT NULL,
                PRIMARY KEY (provider, subject)
            )
            """,
            "CREATE INDEX user_identities_user ON user_identities (user_id)",
        ),
    ),
    (
        33,
        (  # Phase 8.1: which alerts each person has read (one row per alert occurrence: an alert that clears and comes back
            # is unread again), and a photo per product, stored with the business and deleted with it.
            """
            CREATE TABLE alert_reads (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                history_id INTEGER NOT NULL REFERENCES alert_history(id) ON DELETE CASCADE,
                read_at TEXT NOT NULL,
                PRIMARY KEY (user_id, history_id)
            )
            """,
            "CREATE INDEX alert_reads_business ON alert_reads (business_id, user_id)",
            """
            CREATE TABLE product_photos (
                business_id TEXT NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                image BLOB NOT NULL,
                mime TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                background_removed INTEGER NOT NULL DEFAULT 0,
                updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (business_id, product_id)
            )
            """,
            *(f"CREATE TRIGGER product_photos_{op.lower()}_revision AFTER {op} ON product_photos BEGIN UPDATE data_revision SET n = n + 1 WHERE id = 1; END"
              for op in ("INSERT", "UPDATE", "DELETE")),
        ),
    ),
    (
        34,
        (  # Phase 8.3: where each person is signed in (a short device name such as "Edge on Windows", never the full
            # browser string), their profile photo (a file name in the data folder's profile_photos), and password reset
            # links: a random token stored only as its SHA-256, single use, valid for 30 minutes.
            "ALTER TABLE sessions ADD COLUMN device TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN photo TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE password_resets (
                token_hash TEXT PRIMARY KEY,  -- SHA-256 of the random token; the token itself is never stored
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            )
            """,
            "CREATE INDEX idx_password_resets_user ON password_resets (user_id)",
        ),
    ),
)

LATEST_SCHEMA_VERSION = MIGRATIONS[-1][0]
MIGRATION_BACKUP_PREFIX = "forqen-pre-migration-"


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Database(ABC):
    """A transactional database. `transaction()` commits on success, rolls back on error."""

    @abstractmethod
    def transaction(self) -> AbstractContextManager[sqlite3.Connection]: ...

    @abstractmethod
    def migrate(self, *, backup_dir: Path | None = None, keep: tuple[int, int] | None = None) -> int:
        """Apply pending migrations and return the resulting schema version.

        With `backup_dir`, an existing database that has data is backed up there before any pending
        migration runs (see `backup_before_migrating`); `keep` is the rotation's (daily, weekly) counts."""

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable engine + location, for display (no credentials)."""

    def change_stamp(self) -> tuple | None:
        """Something that changes whenever the stored data may have changed (None: unknown, never reuse reads)."""
        return None


_WRITE_LISTENERS: list[Callable[[], None]] = []


def on_write(listener: Callable[[], None]) -> None:
    """Call `listener` after every transaction that changed something (used to forget cached reads)."""
    if listener not in _WRITE_LISTENERS:
        _WRITE_LISTENERS.append(listener)


class TestOpenedRealDatabase(RuntimeError):
    """A test tried to open a database outside the temporary directory (for example the real data/forqen.db)."""


def _under_pytest() -> bool:
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def guard_database_path(path: Path | str) -> None:
    """Under pytest, refuse at once any database outside the system temporary directory, where pytest's per-test
    folders and the test session's throwaway database live. A test must never open, create or migrate a real database
    (on 17 Oct 2026 one migrated data/forqen.db). Outside pytest this does nothing."""
    if not _under_pytest() or str(path) == ":memory:":
        return
    resolved = Path(path).resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if not resolved.is_relative_to(temp):
        raise TestOpenedRealDatabase(
            f"Tests may open only databases inside the temporary directory ({temp}), not {resolved}. Give the test its own "
            "database path (tmp_path), or rely on the session default set in tests/conftest.py."
        )


class SQLiteDatabase(Database):
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        guard_database_path(self.path)  # before anything touches the file
        self._shared = threading.local()  # the connection of an atomic() block, for this thread
        self._guarded = self.path  # the path last checked: the check is repeated only if the path changes
        self._folder_ready = False

    @property
    def description(self) -> str:
        return f"SQLite · {self.path}"

    def change_stamp(self) -> tuple | None:
        """The business records' revision number: database triggers add one on every insert, update or delete of a
        business record, by this app or any other program (sign-ins and the activity log do not count)."""
        try:
            conn = self._connect()
            try:
                row = conn.execute("SELECT n FROM data_revision WHERE id = 1").fetchone()
            finally:
                conn.close()
        except (OSError, sqlite3.Error):  # not migrated yet, or unreadable: never reuse reads
            return None
        return (row[0],) if row else None

    def _connect(self) -> sqlite3.Connection:
        if self.path != self._guarded:  # the path attribute was changed after construction: check it again
            guard_database_path(self.path)  # (resolving the path on every connection cost ~1 ms each)
            self._guarded = self.path
        if not self._folder_ready:  # once, not on every query (it was a third of the cost of opening a connection)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._folder_ready = True
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def atomic(self) -> Iterator[sqlite3.Connection]:
        """Everything inside commits together or not at all, across repositories: transaction() joins this connection."""
        if getattr(self._shared, "conn", None) is not None:
            yield self._shared.conn
            return
        conn = self._connect()
        self._shared.conn = conn
        try:
            with conn:
                yield conn
            for listener in _WRITE_LISTENERS:
                listener()
        except sqlite3.IntegrityError as exc:
            logger.warning("Integrity error: %s", exc)
            raise DatabaseError("That change conflicts with existing data.") from exc
        except sqlite3.Error as exc:
            logger.exception("Database error")
            raise DatabaseError() from exc
        finally:
            self._shared.conn = None
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if getattr(self._shared, "conn", None) is not None:
            yield self._shared.conn
            return
        try:
            conn = self._connect()
        except (OSError, sqlite3.Error) as exc:
            logger.exception("Could not open database at %s", self.path)
            raise DatabaseError("Could not open the database.") from exc
        try:
            with conn:  # commits, or rolls back if the block raises
                yield conn
            if conn.total_changes:  # something was written: reads cached earlier in this page run may be out of date
                for listener in _WRITE_LISTENERS:
                    listener()
        except sqlite3.IntegrityError as exc:
            logger.warning("Integrity error: %s", exc)
            raise DatabaseError("That change conflicts with existing data.") from exc
        except sqlite3.Error as exc:
            logger.exception("Database error")
            raise DatabaseError() from exc
        finally:
            conn.close()

    def schema_version(self) -> int:
        """Current schema version without changing anything (0 for a new or empty file)."""
        if not self.path.is_file():
            return 0
        with self.transaction() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'").fetchone():
                return 0
            return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]

    def _has_data(self) -> bool:
        with self.transaction() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'businesses'").fetchone():
                return False
            return conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0] > 0

    def backup_before_migrating(self, backup_dir: Path, *, now: datetime | None = None,
                                keep: tuple[int, int] | None = None) -> Path | None:  # fmt: skip
        """Copy the database to `backup_dir` if it has data and migrations are pending. Returns the copy's path.

        Afterwards the backup folder is rotated (forqen/data/backups.py: the last 7 days and 4 weeks with a backup, or
        `keep`); files other than ForQen's own backup copies are never touched."""
        current, latest = self.schema_version(), MIGRATIONS[-1][0]
        if current == 0 or current >= latest or not self._has_data():
            return None
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        target = backup_dir / f"{MIGRATION_BACKUP_PREFIX}v{current}-to-v{latest}-{stamp}.db"
        guard_database_path(target)
        source, copy = sqlite3.connect(self.path), sqlite3.connect(target)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        logger.warning("Backed up the database before migrating from schema %s to %s: %s", current, latest, target)
        from .backups import KEEP_DAILY, KEEP_WEEKLY, rotate

        daily, weekly = keep or (KEEP_DAILY, KEEP_WEEKLY)
        rotate(backup_dir, keep_daily=daily, keep_weekly=weekly)
        return target

    def migrate(self, *, backup_dir: Path | None = None, keep: tuple[int, int] | None = None) -> int:
        if backup_dir is not None:
            self.backup_before_migrating(backup_dir, keep=keep)
        with self.transaction() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
            for version, statements in MIGRATIONS:
                if version <= current:
                    continue
                for statement in statements:
                    if callable(statement):
                        statement(conn)
                    else:
                        conn.execute(statement)
                conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
                logger.info("Applied database migration %s", version)
                current = version
            return current
