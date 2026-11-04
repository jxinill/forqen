"""SQL for the Finance AI tables. Every query is filtered by this repository's business_id."""

from __future__ import annotations

from forqen.i18n import tr

import sqlite3
import uuid
from collections.abc import Collection
from datetime import date

from forqen.data.database import utc_now
from forqen.data.parties import CustomerRepository, SupplierRepository
from forqen.models.parties import name_key
from forqen.data.recent import remembered
from forqen.data.repositories import TenantScopedRepository
from forqen.errors import NotFoundError, ValidationError

from .bills import Bill, BillCategory, BillDraft, BillPayment
from .followups import FollowUp, FollowUpDraft, FollowUpKind
from .importer import ExistingRecords, ImportPlan, OpenInvoice, PlannedRow
from .models import (
    FinanceDataState,
    ImportBatch,
    ImportResult,
    Invoice,
    InvoiceDraft,
    Payment,
    PaymentDraft,
    PaymentStatus,
    Transaction,
    TransactionDraft,
    TransactionSource,
    TransactionType,
    normalise_key,
)
from .money import format_inr

# Every Finance table, children first (the demo reset deletes a business's records in this order).
FINANCE_TABLES = ("finance_tally_masters", "finance_tally_lines", "finance_tally_records", "finance_tally_vouchers", "finance_tally_mappings", "finance_tally_imports", "finance_link_dismissals", "finance_billing_lines", "finance_billing_docs", "finance_number_series", "finance_balance_entries", "finance_planned_payments", "finance_forecast_settings", "finance_forecast_dismissed",
                  "finance_followups", "finance_bill_payments", "finance_bills", "finance_invoice_payments",
                  "finance_transactions", "finance_import_batches", "finance_invoices", "finance_documents",
                  "finance_saved_metrics")  # fmt: skip


# Value -> member lookups: a dict is several times faster than calling the enum for each of 200,000 rows.
_TXN_TYPES = {t.value: t for t in TransactionType}
_PAYMENT_STATUSES = {s.value: s for s in PaymentStatus}
_SOURCES = {s.value: s for s in TransactionSource}


def _to_transaction(row: sqlite3.Row) -> Transaction:
    return Transaction(
        id=row["id"],
        date=date.fromisoformat(row["txn_date"]),
        description=row["description"],
        category=row["category"],
        txn_type=_TXN_TYPES[row["txn_type"]],
        amount_paise=row["amount_paise"],
        counterparty=row["counterparty"],
        payment_status=_PAYMENT_STATUSES[row["payment_status"]],
        source=_SOURCES[row["source"]],
        is_demo=bool(row["is_demo"]),
        batch_id=row["batch_id"],
        invoice_id=row["invoice_id"],
        invoice_number=row["invoice_number"] or "",
        document_id=row["document_id"],
        document_name=row["document_name"] or "",
        source_ref=row["source_ref"],
        original_description=row["original_description"],
    )


def _to_invoice(row: sqlite3.Row) -> Invoice:
    return Invoice(
        id=row["id"],
        invoice_number=row["invoice_number"],
        customer_name=row["customer_name"],
        issue_date=date.fromisoformat(row["issue_date"]),
        due_date=date.fromisoformat(row["due_date"]),
        amount_paise=row["amount_paise"],
        paid_paise=row["paid_paise"],
        opening=bool(row["opening"]),
        is_demo=bool(row["is_demo"]),
        customer_id=row["customer_id"],
        order_id=row["order_id"],
    )


_INVOICE_SELECT = """
    SELECT i.*, COALESCE((SELECT SUM(p.amount_paise) FROM finance_invoice_payments p
                          WHERE p.invoice_id = i.id AND p.business_id = i.business_id), 0) AS paid_paise
    FROM finance_invoices i
    WHERE i.business_id = ?
"""


class FinanceRepository(TenantScopedRepository):
    # ---------------------------------------------------------------- reads

    def data_state(self) -> FinanceDataState:
        with self._db.transaction() as conn:
            txns = dict(
                conn.execute(
                    "SELECT is_demo, COUNT(*) FROM finance_transactions WHERE business_id = ? GROUP BY is_demo",
                    (self.business_id,),
                ).fetchall()
            )
            invoices = dict(
                conn.execute(
                    "SELECT is_demo, COUNT(*) FROM finance_invoices WHERE business_id = ? GROUP BY is_demo",
                    (self.business_id,),
                ).fetchall()
            )
        return FinanceDataState(txns.get(0, 0), txns.get(1, 0), invoices.get(0, 0), invoices.get(1, 0))

    def list_transactions(self) -> list[Transaction]:
        """Every transaction, oldest first. Kept between page runs until anything changes (forqen/data/recent.py)."""
        return remembered(self._db, ("finance.transactions", self.business_id), self._load_transactions)

    def _load_transactions(self) -> list[Transaction]:
        with self._db.transaction() as conn:
            conn.row_factory = None  # plain tuples: about a third faster for 200,000 rows than sqlite3.Row
            rows = conn.execute(
                """
                SELECT t.id, t.txn_date, t.description, t.category, t.txn_type, t.amount_paise, t.counterparty,
                       t.payment_status, t.source, t.is_demo, t.batch_id, t.invoice_id, i.invoice_number, t.document_id,
                       d.file_name, t.source_ref, t.original_description
                FROM finance_transactions t
                LEFT JOIN finance_invoices i ON i.id = t.invoice_id AND i.business_id = t.business_id
                LEFT JOIN finance_documents d ON d.id = t.document_id AND d.business_id = t.business_id
                WHERE t.business_id = ?
                ORDER BY t.txn_date, t.id
                """,
                (self.business_id,),
            ).fetchall()
        days: dict[str, date] = {}  # each date parsed once (a business has a few hundred distinct days a year)
        return [
            Transaction(tid, days.get(d) or days.setdefault(d, date.fromisoformat(d)), desc, cat, _TXN_TYPES[kind], amount,
                        party, _PAYMENT_STATUSES[status], _SOURCES[source], bool(demo), batch, invoice, number or "",
                        document, document_name or "", ref, original)
            for (tid, d, desc, cat, kind, amount, party, status, source, demo, batch, invoice, number, document,
                 document_name, ref, original) in rows
        ]  # fmt: skip

    def list_invoices(self) -> list[Invoice]:
        with self._db.transaction() as conn:
            rows = conn.execute(_INVOICE_SELECT + " ORDER BY i.issue_date DESC, i.id DESC", (self.business_id,)).fetchall()
        return [_to_invoice(r) for r in rows]

    def get_invoice(self, invoice_id: int, conn: sqlite3.Connection | None = None) -> Invoice:
        def query(c: sqlite3.Connection) -> sqlite3.Row | None:
            return c.execute(_INVOICE_SELECT + " AND i.id = ?", (self.business_id, invoice_id)).fetchone()

        if conn is not None:
            row = query(conn)
        else:
            with self._db.transaction() as c:
                row = query(c)
        if row is None:
            raise NotFoundError(tr("finance.repository.invoice_not_found"))
        return _to_invoice(row)

    def list_all_payments(self) -> dict[int, list[Payment]]:
        """Every payment of the business, by invoice id, in one query (the per-invoice query, run for each invoice, was
        the slowest part of the billing figures)."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_invoice_payments WHERE business_id = ? ORDER BY payment_date, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        out: dict[int, list[Payment]] = {}
        for r in rows:
            out.setdefault(r["invoice_id"], []).append(
                Payment(r["id"], r["invoice_id"], date.fromisoformat(r["payment_date"]), r["amount_paise"], r["note"], r["transaction_id"]))
        return out

    # ------------------------------------------------------------------ supplier bills

    def list_bills(self) -> list[Bill]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_bills WHERE business_id = ? ORDER BY due_date, id", (self.business_id,)).fetchall()
        return [Bill(r["id"], r["supplier_id"], r["supplier_name"], r["bill_number"], date.fromisoformat(r["bill_date"]),
                     date.fromisoformat(r["due_date"]), r["amount_paise"], BillCategory(r["category"]), r["notes"],
                     r["purchase_id"], r["source"], bool(r["is_demo"]), r["supplier_gstin"], r["taxable_paise"], r["cgst_paise"],
                     r["sgst_paise"], r["igst_paise"], r["round_off_paise"], bool(r["opening"])) for r in rows]  # fmt: skip

    def list_bill_payments(self) -> dict[int, list[BillPayment]]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_bill_payments WHERE business_id = ? ORDER BY payment_date, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        out: dict[int, list[BillPayment]] = {}
        for r in rows:
            out.setdefault(r["bill_id"], []).append(BillPayment(r["id"], r["bill_id"], date.fromisoformat(r["payment_date"]),
                                                                r["amount_paise"], r["note"], r["transaction_id"]))  # fmt: skip
        return out

    def bill_keys(self) -> set[tuple[str, str]]:
        """(supplier key, bill number key) of every saved bill, for duplicate checks."""
        with self._db.transaction() as conn:
            return {(r[0], r[1]) for r in conn.execute("SELECT supplier_key, number_key FROM finance_bills WHERE business_id = ?",
                                                       (self.business_id,))}  # fmt: skip

    def insert_bills(self, drafts: list[BillDraft], *, user_id: str | None, source: str = "manual", is_demo: bool = False,
                     purchase_id: int | None = None, opening: bool = False) -> list[int]:  # fmt: skip
        """Save bills in one transaction; suppliers are matched by name or created (shared suppliers table)."""
        suppliers = SupplierRepository(self._db, self.business_id)
        ids = []
        with self._db.transaction() as conn:
            for d in drafts:
                supplier_id, _ = suppliers.find_or_create(d.supplier_name, conn, is_demo=is_demo)
                now = utc_now()
                try:
                    ids.append(int(conn.execute(
                        "INSERT INTO finance_bills (business_id, supplier_id, supplier_name, supplier_key, bill_number, number_key, "
                        "bill_date, due_date, amount_paise, category, notes, purchase_id, source, is_demo, created_by, created_at, "
                        "updated_at, supplier_gstin, taxable_paise, cgst_paise, sgst_paise, igst_paise, round_off_paise, opening) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (self.business_id, supplier_id, d.supplier_name, name_key(d.supplier_name), d.bill_number,
                         name_key(d.bill_number), d.bill_date.isoformat(), d.due_date.isoformat(), d.amount_paise, str(d.category),
                         d.notes, purchase_id, source, int(is_demo), user_id, now, now, d.supplier_gstin, d.taxable_paise,
                         d.cgst_paise, d.sgst_paise, d.igst_paise, d.round_off_paise, int(opening)),
                    ).lastrowid))  # fmt: skip
                except sqlite3.IntegrityError as exc:
                    raise ValidationError(tr("finance.repository.bill_from_is_already_saved", bill_number=d.bill_number, supplier_name=d.supplier_name)) from exc
        return ids

    def transaction_linked_paise(self, transaction_id: int, conn: sqlite3.Connection) -> int:
        return int(conn.execute("SELECT COALESCE(SUM(amount_paise), 0) FROM finance_bill_payments WHERE business_id = ? "
                                "AND transaction_id = ?", (self.business_id, transaction_id)).fetchone()[0])  # fmt: skip

    def add_bill_payment(self, bill_id: int, *, amount_paise: int, payment_date: date, note: str, transaction_id: int | None,
                         user_id: str | None, is_demo: bool = False) -> int:  # fmt: skip
        """One payment on a bill, checked inside the write: never more than the bill's outstanding amount, and a linked
        transaction never covers more than its own amount across all bills (the same money is never counted twice)."""
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            bill = conn.execute("SELECT amount_paise FROM finance_bills WHERE id = ? AND business_id = ?",
                                (bill_id, self.business_id)).fetchone()  # fmt: skip
            if bill is None:
                raise NotFoundError(tr("finance.repository.bill_not_found"))
            paid = conn.execute("SELECT COALESCE(SUM(amount_paise), 0) FROM finance_bill_payments WHERE business_id = ? AND bill_id = ?",
                                (self.business_id, bill_id)).fetchone()[0]  # fmt: skip
            if amount_paise > bill["amount_paise"] - paid:
                raise ValidationError(tr("finance.repository.that_is_more_than_the_still", value=format_inr(bill['amount_paise'] - paid, decimals=2)))
            if transaction_id is not None:
                txn = conn.execute("SELECT amount_paise FROM finance_transactions WHERE id = ? AND business_id = ?",
                                   (transaction_id, self.business_id)).fetchone()  # fmt: skip
                if txn is None:
                    raise NotFoundError(tr("finance.repository.transaction_not_found"))
                free = txn["amount_paise"] - self.transaction_linked_paise(transaction_id, conn)
                if amount_paise > free:
                    raise ValidationError(tr("finance.repository.only_of_that_transaction_is_not", free=format_inr(max(free, 0), decimals=2)))
            return int(conn.execute(
                "INSERT INTO finance_bill_payments (business_id, bill_id, payment_date, amount_paise, note, transaction_id, is_demo, "
                "created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.business_id, bill_id, payment_date.isoformat(), amount_paise, note, transaction_id, int(is_demo), user_id,
                 utc_now()),
            ).lastrowid)  # fmt: skip

    def insert_demo_bill_payments(self, payments: list[tuple[int, date, int, int]]) -> None:
        """DEMO DATA only, in one transaction: (bill id, payment date, amount, transaction id), each a whole bill paid by a
        whole, otherwise unlinked transaction (forqen/demo/bills.py builds them that way)."""
        now = utc_now()
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT INTO finance_bill_payments (business_id, bill_id, payment_date, amount_paise, note, transaction_id, is_demo, "
                "created_by, created_at) VALUES (?, ?, ?, ?, '', ?, 1, NULL, ?)",
                [(self.business_id, bill_id, when.isoformat(), amount, txn, now) for bill_id, when, amount, txn in payments],
            )  # fmt: skip

    def delete_bill(self, bill_id: int) -> bool:
        """The bill and its payments. Linked transactions are kept: they are real money."""
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM finance_bills WHERE id = ? AND business_id = ?", (bill_id, self.business_id)).rowcount == 1

    def delete_bill_payment(self, payment_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM finance_bill_payments WHERE id = ? AND business_id = ?",
                                (payment_id, self.business_id)).rowcount == 1  # fmt: skip

    def linked_by_transaction(self) -> dict[int, int]:
        """Paise of each transaction already linked to bills."""
        with self._db.transaction() as conn:
            return {r[0]: r[1] for r in conn.execute(
                "SELECT transaction_id, SUM(amount_paise) FROM finance_bill_payments WHERE business_id = ? AND transaction_id IS "
                "NOT NULL GROUP BY transaction_id", (self.business_id,))}  # fmt: skip

    # ------------------------------------------------------------------ follow-ups

    def add_followup(self, draft: FollowUpDraft, *, user_id: str | None) -> int:
        with self._db.transaction() as conn:
            return int(conn.execute(
                "INSERT INTO finance_followups (business_id, customer_id, customer_name, invoice_id, followup_date, kind, sent, "
                "note, promised_date, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.business_id, draft.customer_id, draft.customer_name, draft.invoice_id, draft.followup_date.isoformat(),
                 str(draft.kind), int(draft.sent), draft.note,
                 draft.promised_date.isoformat() if draft.promised_date else None, user_id, utc_now()),
            ).lastrowid)  # fmt: skip

    def update_followup(self, followup_id: int, *, sent: bool, promised_date: date | None, note: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE finance_followups SET sent = ?, promised_date = ?, note = ? WHERE id = ? AND business_id = ?",
                (int(sent), promised_date.isoformat() if promised_date else None, note, followup_id, self.business_id),
            ).rowcount == 1  # fmt: skip

    def list_followups(self) -> list[FollowUp]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_followups WHERE business_id = ? ORDER BY followup_date, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [FollowUp(r["id"], r["customer_name"], r["customer_id"], r["invoice_id"], date.fromisoformat(r["followup_date"]),
                         FollowUpKind(r["kind"]), bool(r["sent"]), r["note"],
                         date.fromisoformat(r["promised_date"]) if r["promised_date"] else None, r["created_at"])
                for r in rows]  # fmt: skip

    def list_payments(self, invoice_id: int) -> list[Payment]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT * FROM finance_invoice_payments
                WHERE business_id = ? AND invoice_id = ? ORDER BY payment_date, id
                """,
                (self.business_id, invoice_id),
            ).fetchall()
        return [
            Payment(r["id"], r["invoice_id"], date.fromisoformat(r["payment_date"]), r["amount_paise"], r["note"], r["transaction_id"])
            for r in rows
        ]

    def list_batches(self) -> list[ImportBatch]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT b.*, u.display_name AS created_by_name
                FROM finance_import_batches b LEFT JOIN users u ON u.id = b.created_by
                WHERE b.business_id = ? ORDER BY b.id DESC
                """,
                (self.business_id,),
            ).fetchall()
        return [
            ImportBatch(r["id"], r["source_name"], r["rows_in_file"], r["rows_imported"], bool(r["is_demo"]), r["created_at"], r["created_by_name"])
            for r in rows
        ]

    def existing_records(self) -> ExistingRecords:
        with self._db.transaction() as conn:
            fingerprints = frozenset(
                r[0] for r in conn.execute("SELECT fingerprint FROM finance_transactions WHERE business_id = ?", (self.business_id,))
            )
            payments = {
                (date.fromisoformat(r["payment_date"]), r["amount_paise"]): r["invoice_number"]
                for r in conn.execute(
                    """
                    SELECT p.payment_date, p.amount_paise, i.invoice_number
                    FROM finance_invoice_payments p JOIN finance_invoices i ON i.id = p.invoice_id
                    WHERE p.business_id = ?
                    """,
                    (self.business_id,),
                )
            }
            open_invoices = {
                r["number_key"]: OpenInvoice(r["id"], r["invoice_number"], r["amount_paise"] - r["paid_paise"])
                for r in conn.execute(_INVOICE_SELECT, (self.business_id,))
                if r["amount_paise"] - r["paid_paise"] > 0
            }
        return ExistingRecords(fingerprints, payments, open_invoices)

    # ---------------------------------------------------------------- transactions

    def _insert_transaction(
        self,
        conn: sqlite3.Connection,
        draft: TransactionDraft,
        *,
        fingerprint: str,
        source: TransactionSource,
        is_demo: bool,
        batch_id: int | None = None,
        invoice_id: int | None = None,
        document_id: int | None = None,
        source_ref: str = "",
        original_description: str = "",
    ) -> int:
        cursor = conn.execute(
            """
            INSERT INTO finance_transactions (business_id, txn_date, description, category, txn_type,
                amount_paise, counterparty, payment_status, invoice_id, batch_id, source, fingerprint,
                is_demo, created_at, document_id, source_ref, original_description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.business_id, draft.date.isoformat(), draft.description, draft.category, draft.txn_type.value,
                draft.amount_paise, draft.counterparty, draft.payment_status.value, invoice_id, batch_id,
                source.value, fingerprint, int(is_demo), utc_now(), document_id, source_ref, original_description,
            ),
        )  # fmt: skip
        return int(cursor.lastrowid)

    def _insert_payment(
        self, conn: sqlite3.Connection, invoice_id: int, payment_date: date, amount_paise: int, note: str, transaction_id: int | None
    ) -> int:
        invoice = self.get_invoice(invoice_id, conn)
        outstanding = invoice.amount_paise - invoice.paid_paise
        if amount_paise > outstanding:
            raise ValidationError(
                tr("finance.repository.payment_of_is_more_than_the", amount_paise=format_inr(amount_paise, decimals=2), outstanding=format_inr(outstanding, decimals=2), invoice_number=invoice.invoice_number)
            )
        cursor = conn.execute(
            """
            INSERT INTO finance_invoice_payments (business_id, invoice_id, payment_date, amount_paise, note,
                transaction_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (self.business_id, invoice_id, payment_date.isoformat(), amount_paise, note, transaction_id, utc_now()),
        )
        return int(cursor.lastrowid)

    def insert_import(
        self,
        plan: ImportPlan,
        *,
        user_id: str | None,
        is_demo: bool = False,
        source: TransactionSource = TransactionSource.IMPORT,
    ) -> ImportResult:
        """Save a whole import atomically. Rows whose fingerprint already exists are skipped,
        so importing the same file twice never double-counts."""
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return self._insert_import(conn, plan, user_id=user_id, is_demo=is_demo, source=source)

    def _insert_import(
        self,
        conn: sqlite3.Connection,
        plan: ImportPlan,
        *,
        user_id: str | None,
        is_demo: bool,
        source: TransactionSource,
    ) -> ImportResult:
        batch_id = int(
            conn.execute(
                """
                INSERT INTO finance_import_batches (business_id, source_name, file_sha256, rows_in_file,
                    is_demo, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (self.business_id, plan.source_name, plan.file_sha256, plan.rows_in_file, int(is_demo), user_id, utc_now()),
            ).lastrowid
        )
        existing = {
            r[0] for r in conn.execute("SELECT fingerprint FROM finance_transactions WHERE business_id = ?", (self.business_id,))
        }
        imported = skipped = 0
        for planned in plan.rows:
            if planned.fingerprint in existing:
                skipped += 1
                continue
            txn_id = self._insert_transaction(
                conn, planned.draft, fingerprint=planned.fingerprint, source=source,
                is_demo=is_demo, batch_id=batch_id, invoice_id=planned.invoice_id, document_id=plan.document_id,
                source_ref=planned.source_ref, original_description=planned.original_description,
            )  # fmt: skip
            if planned.invoice_id is not None:
                self._insert_payment(
                    conn, planned.invoice_id, planned.draft.date, planned.draft.amount_paise,
                    tr("finance.repository.from_import", source_name=plan.source_name), txn_id,
                )  # fmt: skip
            existing.add(planned.fingerprint)
            imported += 1
        conn.execute("UPDATE finance_import_batches SET rows_imported = ? WHERE id = ?", (imported, batch_id))
        if imported == 0:
            conn.execute("DELETE FROM finance_import_batches WHERE id = ?", (batch_id,))
        return ImportResult(batch_id, imported, skipped)

    def reclassify(self, transaction_id: int, txn_type: TransactionType, category: str) -> None:
        """Change a transaction's type and category (e.g. classifying a bank movement). The stored
        fingerprint is unchanged, so re-importing the source still recognises it as a duplicate."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT invoice_id, txn_type FROM finance_transactions WHERE business_id = ? AND id = ?",
                (self.business_id, transaction_id),
            ).fetchone()
            if row is None:
                raise NotFoundError(tr("finance.repository.transaction_not_found"))
            if row["invoice_id"] is not None and txn_type is not TransactionType.INCOME:
                raise ValidationError(tr("finance.repository.this_transaction_is_an_invoice_payment"))
            if TransactionType(row["txn_type"]).cash_direction != txn_type.cash_direction:
                raise ValidationError(tr("finance.repository.the_new_type_must_keep_the"))
            conn.execute(
                "UPDATE finance_transactions SET txn_type = ?, category = ? WHERE business_id = ? AND id = ?",
                (txn_type.value, category, self.business_id, transaction_id),
            )

    def delete_batch(self, batch_id: int) -> int:
        with self._db.transaction() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM finance_transactions WHERE business_id = ? AND batch_id = ?",
                (self.business_id, batch_id),
            ).fetchone()[0]
            cursor = conn.execute(
                "DELETE FROM finance_import_batches WHERE business_id = ? AND id = ?", (self.business_id, batch_id)
            )
            if cursor.rowcount == 0:
                raise NotFoundError(tr("finance.repository.import_not_found"))
        return count

    # ---------------------------------------------------------------- invoices

    def create_invoice(self, draft: InvoiceDraft, *, is_demo: bool = False, order_id: int | None = None) -> int:
        """Saves the invoice linked to the shared customer with the same name (ignoring case and extra
        spaces), creating that customer if none exists."""
        with self._db.transaction() as conn:
            return self.insert_invoice(conn, draft, is_demo=is_demo, order_id=order_id)

    def insert_invoice(self, conn: sqlite3.Connection, draft: InvoiceDraft, *, is_demo: bool = False, order_id: int | None = None, opening: bool = False) -> int:
        """create_invoice inside a transaction the caller holds (an invoice issued in Forqen gets its number and its
        receivable in one transaction)."""
        now = utc_now()
        self._ensure_number_free(conn, draft.invoice_number)
        customer_id, _ = CustomerRepository(self._db, self.business_id).find_or_create(draft.customer_name, conn,
                                                                                       is_demo=is_demo)  # fmt: skip
        cursor = conn.execute(
            """
            INSERT INTO finance_invoices (business_id, invoice_number, number_key, customer_name, issue_date,
                due_date, amount_paise, is_demo, created_at, updated_at, customer_id, order_id, opening)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.business_id, draft.invoice_number, normalise_key(draft.invoice_number), draft.customer_name,
                draft.issue_date.isoformat(), draft.due_date.isoformat(), draft.amount_paise, int(is_demo), now, now,
                customer_id, order_id, int(opening),
            ),
        )  # fmt: skip
        return int(cursor.lastrowid)

    def _ensure_number_free(self, conn: sqlite3.Connection, number: str, except_id: int | None = None) -> None:
        row = conn.execute(
            "SELECT id FROM finance_invoices WHERE business_id = ? AND number_key = ?",
            (self.business_id, normalise_key(number)),
        ).fetchone()
        if row and row["id"] != except_id:
            raise ValidationError(tr("finance.repository.invoice_number_already_exists", number=number))

    def update_invoice(self, invoice_id: int, draft: InvoiceDraft) -> None:
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self.get_invoice(invoice_id, conn)
            if draft.amount_paise < current.paid_paise:
                raise ValidationError(
                    tr("finance.repository.the_amount_cannot_be_less_than", paid_paise=format_inr(current.paid_paise, decimals=2))
                )
            self._ensure_number_free(conn, draft.invoice_number, except_id=invoice_id)
            customer_id, _ = CustomerRepository(self._db, self.business_id).find_or_create(draft.customer_name, conn,
                                                                                           is_demo=current.is_demo)  # fmt: skip
            conn.execute(
                """
                UPDATE finance_invoices SET invoice_number = ?, number_key = ?, customer_name = ?, issue_date = ?,
                    due_date = ?, amount_paise = ?, updated_at = ?, customer_id = ?
                WHERE business_id = ? AND id = ?
                """,
                (
                    draft.invoice_number, normalise_key(draft.invoice_number), draft.customer_name,
                    draft.issue_date.isoformat(), draft.due_date.isoformat(), draft.amount_paise, utc_now(),
                    customer_id, self.business_id, invoice_id,
                ),
            )  # fmt: skip

    def delete_invoice(self, invoice_id: int) -> None:
        """Deletes the invoice and its payments. Linked income transactions are kept (they are
        real receipts) but lose their invoice link."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM finance_invoices WHERE business_id = ? AND id = ?", (self.business_id, invoice_id)
            )
            if cursor.rowcount == 0:
                raise NotFoundError(tr("finance.repository.invoice_not_found"))

    def add_payment(self, invoice_id: int, payment: PaymentDraft) -> int:
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            invoice = self.get_invoice(invoice_id, conn)
            txn_id = None
            if payment.add_as_income:
                draft = TransactionDraft(
                    date=payment.payment_date,
                    description=f"Payment received for invoice {invoice.invoice_number}",
                    category=payment.income_category,
                    txn_type=TransactionType.INCOME,
                    amount_paise=payment.amount_paise,
                    counterparty=invoice.customer_name,
                    payment_status=PaymentStatus.PAID,
                    invoice_number=invoice.invoice_number,
                )
                txn_id = self._insert_transaction(
                    conn, draft, fingerprint=f"invoice-payment:{invoice_id}:{uuid.uuid4().hex}",
                    source=TransactionSource.INVOICE_PAYMENT, is_demo=invoice.is_demo, invoice_id=invoice_id,
                )  # fmt: skip
            return self._insert_payment(conn, invoice_id, payment.payment_date, payment.amount_paise, payment.note, txn_id)

    def delete_payment(self, payment_id: int) -> None:
        with self._db.transaction() as conn:
            row = conn.execute(
                """
                SELECT p.transaction_id, t.source FROM finance_invoice_payments p
                LEFT JOIN finance_transactions t ON t.id = p.transaction_id
                WHERE p.business_id = ? AND p.id = ?
                """,
                (self.business_id, payment_id),
            ).fetchone()
            if row is None:
                raise NotFoundError(tr("finance.repository.payment_not_found"))
            conn.execute("DELETE FROM finance_invoice_payments WHERE business_id = ? AND id = ?", (self.business_id, payment_id))
            if row["transaction_id"] is not None:
                if row["source"] == TransactionSource.INVOICE_PAYMENT.value:
                    conn.execute(
                        "DELETE FROM finance_transactions WHERE business_id = ? AND id = ?", (self.business_id, row["transaction_id"])
                    )
                else:  # an imported receipt: keep the transaction, drop only the invoice link
                    conn.execute(
                        "UPDATE finance_transactions SET invoice_id = NULL WHERE business_id = ? AND id = ?",
                        (self.business_id, row["transaction_id"]),
                    )

    def insert_demo_invoice(self, draft: InvoiceDraft, paid_paise: int, payment_date: date, order_id: int | None = None,
                            transaction_id: int | None = None) -> None:  # fmt: skip
        """A DEMO DATA invoice; its payment is linked to the demo receipt that paid it (`transaction_id`), when there is one."""
        invoice_id = self.create_invoice(draft, is_demo=True, order_id=order_id)
        if paid_paise:
            with self._db.transaction() as conn:
                self._insert_payment(conn, invoice_id, payment_date, paid_paise, tr("finance.repository.demo_data_payment"), transaction_id)
                if transaction_id is not None:
                    conn.execute("UPDATE finance_transactions SET invoice_id = ? WHERE business_id = ? AND id = ?",
                                 (invoice_id, self.business_id, transaction_id))  # fmt: skip

    # ------------------------------------------------------------------ payment links

    def invoice_linked_transactions(self) -> set[int]:
        """Transactions already recorded as paying an invoice."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT transaction_id FROM finance_invoice_payments WHERE business_id = ? AND transaction_id IS NOT NULL "
                                "UNION SELECT id FROM finance_transactions WHERE business_id = ? AND invoice_id IS NOT NULL",
                                (self.business_id, self.business_id)).fetchall()  # fmt: skip
        return {r[0] for r in rows}

    def link_receipt(self, invoice_id: int, transaction_id: int) -> int:
        """Record an imported receipt as a payment on an invoice: its date and full amount, never more than is still due,
        and only once per transaction (checked inside the write). Revenue is unchanged: the receipt already counts."""
        with self._db.transaction() as conn:
            txn = conn.execute("SELECT * FROM finance_transactions WHERE business_id = ? AND id = ?",
                               (self.business_id, transaction_id)).fetchone()  # fmt: skip
            if txn is None:
                raise NotFoundError(tr("finance.repository.transaction_not_found"))
            if TransactionType(txn["txn_type"]).cash_direction != "in":
                raise ValidationError(tr("finance.repository.only_money_received_can_pay_an"))
            taken = conn.execute("SELECT 1 FROM finance_invoice_payments WHERE business_id = ? AND transaction_id = ?",
                                 (self.business_id, transaction_id)).fetchone()  # fmt: skip
            if taken or txn["invoice_id"] is not None:
                raise ValidationError(tr("finance.repository.this_transaction_is_already_linked_to"))
            payment_id = self._insert_payment(conn, invoice_id, date.fromisoformat(txn["txn_date"]), txn["amount_paise"],
                                              tr("finance.repository.linked", txn=txn['description'])[:200], transaction_id)  # fmt: skip
            conn.execute("UPDATE finance_transactions SET invoice_id = ? WHERE business_id = ? AND id = ?",
                         (invoice_id, self.business_id, transaction_id))  # fmt: skip
        return payment_id

    def link_dismissals(self) -> set[tuple[str, int, int]]:
        with self._db.transaction() as conn:
            return {(r[0], r[1], r[2]) for r in conn.execute(
                "SELECT kind, transaction_id, target_id FROM finance_link_dismissals WHERE business_id = ?", (self.business_id,))}

    def dismiss_link(self, kind: str, transaction_id: int, target_id: int, user_id: str | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO finance_link_dismissals (business_id, kind, transaction_id, target_id, created_by, "
                         "created_at) VALUES (?, ?, ?, ?, ?, ?)", (self.business_id, kind, transaction_id, target_id, user_id, utc_now()))

    def clear_order_links(self, order_ids: Collection[int]) -> int:
        """Invoices stop pointing at these sales orders (they are being deleted). Returns how many changed."""
        ids = sorted(set(order_ids))
        if not ids:
            return 0
        with self._db.transaction() as conn:
            return conn.execute(
                f"UPDATE finance_invoices SET order_id = NULL WHERE business_id = ? AND order_id IN ({', '.join('?' * len(ids))})",  # noqa: S608
                (self.business_id, *ids),
            ).rowcount

    # ---------------------------------------------------------------- demo data

    def delete_business_records(self, conn: sqlite3.Connection) -> None:
        """Every Finance record of this business, demo or not (used only by the guarded demo reset)."""
        for table in FINANCE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE business_id = ?", (self.business_id,))  # noqa: S608

    def delete_demo_data(self) -> int:
        with self._db.transaction() as conn:
            removed = conn.execute(
                "SELECT COUNT(*) FROM finance_transactions WHERE business_id = ? AND is_demo = 1", (self.business_id,)
            ).fetchone()[0]
            conn.execute("DELETE FROM finance_balance_entries WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_planned_payments WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_bill_payments WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_bills WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_transactions WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_import_batches WHERE business_id = ? AND is_demo = 1", (self.business_id,))
            conn.execute("DELETE FROM finance_invoices WHERE business_id = ? AND is_demo = 1", (self.business_id,))
        return removed


__all__ = ["FinanceRepository", "PlannedRow"]
