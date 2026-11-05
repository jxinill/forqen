"""Finance's invoice and quotation tables: documents, lines and the gap-free number series."""

from __future__ import annotations

from forqen.i18n import tr

import sqlite3
from datetime import date
from decimal import Decimal

from forqen.data.database import utc_now
from forqen.errors import NotFoundError, ValidationError

from .billing import BillingDoc, BillingLine, DocDraft, DocKind, DocStatus, DocTotals, GstMode, document_number
from .models import InvoiceDraft, normalise_key
from .repository import FinanceRepository


def _doc(r: sqlite3.Row, lines: tuple[BillingLine, ...]) -> BillingDoc:
    return BillingDoc(
        r["id"], DocKind(r["kind"]), DocStatus(r["status"]), r["number"], r["financial_year"], r["customer_id"], r["customer_name"],
        r["customer_address"], r["customer_state"], r["customer_gstin"], date.fromisoformat(r["doc_date"]), date.fromisoformat(r["due_date"]),
        GstMode(r["gst_mode"]), r["subtotal_paise"], r["discount_paise"], r["taxable_paise"], r["cgst_paise"], r["sgst_paise"],
        r["igst_paise"], r["total_paise"], r["notes"], r["terms"], r["cancel_reason"], r["finance_invoice_id"], r["order_id"],
        r["quotation_id"], r["converted_kind"], r["converted_id"], lines, r["language"],
    )  # fmt: skip


def _line(r: sqlite3.Row) -> BillingLine:
    return BillingLine(r["line_no"], r["description"], r["hsn_sac"], Decimal(r["quantity"]), r["unit"], r["rate_paise"], r["discount_paise"],
                       Decimal(r["gst_rate"]), r["amount_paise"], r["taxable_paise"], r["cgst_paise"], r["sgst_paise"], r["igst_paise"],
                       r["total_paise"], r["product_id"])  # fmt: skip


class BillingRepository(FinanceRepository):
    def docs(self, kind: DocKind | None = None) -> list[BillingDoc]:
        with self._db.transaction() as conn:
            sql = "SELECT * FROM finance_billing_docs WHERE business_id = ?" + (" AND kind = ?" if kind else "") + " ORDER BY doc_date DESC, id DESC"
            rows = conn.execute(sql, (self.business_id, *((str(kind),) if kind else ()))).fetchall()
            line_rows = conn.execute("SELECT * FROM finance_billing_lines WHERE business_id = ? ORDER BY doc_id, line_no",
                                     (self.business_id,)).fetchall()  # fmt: skip
        lines: dict[int, list[BillingLine]] = {}
        for r in line_rows:
            lines.setdefault(r["doc_id"], []).append(_line(r))
        return [_doc(r, tuple(lines.get(r["id"], ()))) for r in rows]

    def doc(self, doc_id: int) -> BillingDoc:
        found = next((d for d in self.docs() if d.id == doc_id), None)
        if found is None:
            raise NotFoundError(tr("finance.billing_repository.that_invoice_or_quotation_was_not"))
        return found

    def save_draft(self, doc_id: int | None, draft: DocDraft, totals: DocTotals, *, customer: tuple[str, str, str],
                   user_id: str | None) -> int:  # fmt: skip
        """Insert a new draft, or replace a draft's details and lines. Only drafts can be edited."""
        address, state, gstin = customer
        now = utc_now()
        values = (draft.customer_id, draft.customer_name, address, state, gstin, draft.doc_date.isoformat(), draft.due_date.isoformat(),
                  str(totals.mode), totals.subtotal_paise, totals.discount_paise, totals.taxable_paise, totals.cgst_paise, totals.sgst_paise,
                  totals.igst_paise, totals.total_paise, draft.notes, draft.terms, draft.order_id, draft.quotation_id, draft.language)  # fmt: skip
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if doc_id is None:
                doc_id = int(conn.execute(
                    "INSERT INTO finance_billing_docs (business_id, kind, status, customer_id, customer_name, customer_address, "
                    "customer_state, customer_gstin, doc_date, due_date, gst_mode, subtotal_paise, discount_paise, taxable_paise, "
                    "cgst_paise, sgst_paise, igst_paise, total_paise, notes, terms, order_id, quotation_id, language, created_by, created_at, "
                    "updated_at) VALUES (?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.business_id, str(draft.kind), *values, user_id, now, now),
                ).lastrowid)  # fmt: skip
            else:
                row = conn.execute("SELECT status FROM finance_billing_docs WHERE id = ? AND business_id = ?", (doc_id, self.business_id)).fetchone()
                if row is None:
                    raise NotFoundError(tr("finance.billing_repository.that_invoice_or_quotation_was_not"))
                if row["status"] != "draft":
                    raise ValidationError(tr("finance.billing_repository.only_drafts_can_be_changed"))
                conn.execute(
                    "UPDATE finance_billing_docs SET customer_id = ?, customer_name = ?, customer_address = ?, customer_state = ?, "
                    "customer_gstin = ?, doc_date = ?, due_date = ?, gst_mode = ?, subtotal_paise = ?, discount_paise = ?, taxable_paise = ?, "
                    "cgst_paise = ?, sgst_paise = ?, igst_paise = ?, total_paise = ?, notes = ?, terms = ?, order_id = ?, quotation_id = ?, language = ?, "
                    "updated_at = ? WHERE id = ? AND business_id = ?", (*values, now, doc_id, self.business_id),
                )  # fmt: skip
                conn.execute("DELETE FROM finance_billing_lines WHERE doc_id = ? AND business_id = ?", (doc_id, self.business_id))
            conn.executemany(
                "INSERT INTO finance_billing_lines (business_id, doc_id, line_no, product_id, description, hsn_sac, quantity, unit, rate_paise, "
                "discount_paise, gst_rate, amount_paise, taxable_paise, cgst_paise, sgst_paise, igst_paise, total_paise) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(self.business_id, doc_id, n, t.line.product_id, t.line.description, t.line.hsn_sac, str(t.line.quantity), t.line.unit,
                  t.line.rate_paise, t.line.discount_paise, str(t.line.gst_rate), t.amount_paise, t.taxable_paise, t.cgst_paise,
                  t.sgst_paise, t.igst_paise, t.total_paise) for n, t in enumerate(totals.lines, start=1)],
            )  # fmt: skip
        return doc_id

    def _next_number(self, conn: sqlite3.Connection, kind: DocKind, fy: str, prefix: str) -> tuple[int, str]:
        row = conn.execute("SELECT last_seq FROM finance_number_series WHERE business_id = ? AND kind = ? AND financial_year = ?",
                           (self.business_id, str(kind), fy)).fetchone()  # fmt: skip
        seq = (row["last_seq"] if row else 0) + 1
        conn.execute("INSERT INTO finance_number_series (business_id, kind, financial_year, last_seq) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (business_id, kind, financial_year) DO UPDATE SET last_seq = excluded.last_seq",
                     (self.business_id, str(kind), fy, seq))  # fmt: skip
        return seq, document_number(prefix, fy, seq)

    def issue(self, doc_id: int, *, fy: str, prefix: str, status: DocStatus, is_demo: bool = False) -> str:
        """Give a draft its number and its new status in one transaction: the next number of the series (no gaps). An
        invoice also becomes a Finance invoice (receivables) in the same transaction, so a failure leaves nothing behind."""
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM finance_billing_docs WHERE id = ? AND business_id = ?", (doc_id, self.business_id)).fetchone()
            if row is None:
                raise NotFoundError(tr("finance.billing_repository.that_invoice_or_quotation_was_not"))
            if row["status"] != "draft":
                raise ValidationError(tr("finance.billing_repository.only_a_draft_can_be_issued"))
            kind = DocKind(row["kind"])
            seq, number = self._next_number(conn, kind, fy, prefix)
            finance_invoice_id = None
            if kind is DocKind.INVOICE:
                finance_invoice_id = self.insert_invoice(conn, InvoiceDraft(number, row["customer_name"], date.fromisoformat(row["doc_date"]),
                                                                            date.fromisoformat(row["due_date"]), row["total_paise"]).validated(),
                                                         is_demo=is_demo, order_id=row["order_id"])  # fmt: skip
            conn.execute("UPDATE finance_billing_docs SET status = ?, number = ?, number_key = ?, financial_year = ?, seq = ?, "
                         "finance_invoice_id = ?, issued_at = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                         (str(status), number, normalise_key(number), fy, seq, finance_invoice_id, utc_now(), utc_now(), doc_id,
                          self.business_id))  # fmt: skip
        return number

    def set_status(self, doc_id: int, status: DocStatus, *, reason: str = "") -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE finance_billing_docs SET status = ?, cancel_reason = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                         (str(status), reason, utc_now(), doc_id, self.business_id))  # fmt: skip

    def cancel_invoice(self, doc_id: int, reason: str) -> None:
        """Cancelled, keeping its number; its receivable is removed in the same transaction (refused once paid)."""
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM finance_billing_docs WHERE id = ? AND business_id = ?", (doc_id, self.business_id)).fetchone()
            if row is None:
                raise NotFoundError(tr("finance.billing_repository.that_invoice_was_not_found"))
            if row["kind"] != "invoice" or row["status"] != "issued":
                raise ValidationError(tr("finance.billing_repository.only_an_issued_invoice_can_be"))
            if row["finance_invoice_id"] is not None:
                paid = conn.execute("SELECT COUNT(*) FROM finance_invoice_payments WHERE business_id = ? AND invoice_id = ?",
                                    (self.business_id, row["finance_invoice_id"])).fetchone()[0]  # fmt: skip
                if paid:
                    raise ValidationError(tr("finance.billing_repository.this_invoice_has_payments_recorded_remove"))
                conn.execute("DELETE FROM finance_invoices WHERE id = ? AND business_id = ?", (row["finance_invoice_id"], self.business_id))
            conn.execute("UPDATE finance_billing_docs SET status = 'cancelled', cancel_reason = ?, finance_invoice_id = NULL, updated_at = ? "
                         "WHERE id = ? AND business_id = ?", (reason, utc_now(), doc_id, self.business_id))  # fmt: skip

    def set_converted(self, doc_id: int, kind: str, target_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE finance_billing_docs SET converted_kind = ?, converted_id = ?, updated_at = ? WHERE id = ? AND business_id = ?",
                         (kind, target_id, utc_now(), doc_id, self.business_id))  # fmt: skip

    def made_in_forqen(self, finance_invoice_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("SELECT 1 FROM finance_billing_docs WHERE business_id = ? AND finance_invoice_id = ?",
                                (self.business_id, finance_invoice_id)).fetchone() is not None  # fmt: skip


__all__ = ["BillingRepository"]
