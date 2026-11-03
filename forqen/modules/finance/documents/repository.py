"""Document records and the atomic import of approved transactions from a document."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from forqen.data.database import utc_now

from ..importer import ImportPlan
from ..models import ImportResult, TransactionSource, TransactionType
from ..repository import FinanceRepository
from .models import DocumentType


@dataclass(frozen=True)
class DocumentMeta:
    file_name: str
    sha256: str
    size_bytes: int
    stored_path: str
    doc_type: DocumentType
    currency: str | None
    period_start: date | None
    period_end: date | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    reconciliation: str
    summary: dict


@dataclass(frozen=True)
class StoredDocument:
    id: int
    file_name: str
    doc_type: DocumentType
    currency: str | None
    period_start: date | None
    period_end: date | None
    reconciliation: str
    summary: dict
    records_imported: int
    created_at: str
    created_by: str | None
    closing_balance_paise: int | None = None
    opening_balance_paise: int | None = None


def _paise(value: Decimal | None) -> int | None:
    return None if value is None else int(value * 100)


class DocumentRepository(FinanceRepository):
    def _upsert(self, conn: sqlite3.Connection, meta: DocumentMeta, user_id: str | None) -> int:
        row = conn.execute(
            "SELECT id FROM finance_documents WHERE business_id = ? AND sha256 = ?", (self.business_id, meta.sha256)
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE finance_documents SET doc_type = ?, reconciliation = ?, summary_json = ?, updated_at = ? "
                "WHERE business_id = ? AND id = ?",
                (meta.doc_type.value, meta.reconciliation, json.dumps(meta.summary), utc_now(), self.business_id, row["id"]),
            )
            return int(row["id"])
        now = utc_now()
        cursor = conn.execute(
            """
            INSERT INTO finance_documents (business_id, file_name, sha256, size_bytes, stored_path, doc_type, currency,
                period_start, period_end, opening_balance_paise, closing_balance_paise, reconciliation, summary_json,
                created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.business_id, meta.file_name, meta.sha256, meta.size_bytes, meta.stored_path, meta.doc_type.value,
                meta.currency, meta.period_start.isoformat() if meta.period_start else None,
                meta.period_end.isoformat() if meta.period_end else None, _paise(meta.opening_balance),
                _paise(meta.closing_balance), meta.reconciliation, json.dumps(meta.summary), user_id, now, now,
            ),
        )  # fmt: skip
        return int(cursor.lastrowid)

    def import_document(self, meta: DocumentMeta, plan: ImportPlan, *, user_id: str | None) -> tuple[int, ImportResult]:
        """Save the document record and its approved transactions in one database transaction."""
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            document_id = self._upsert(conn, meta, user_id)
            plan = ImportPlan(plan.source_name, plan.file_sha256, plan.rows_in_file, plan.rows, document_id)
            result = self._insert_import(conn, plan, user_id=user_id, is_demo=False, source=TransactionSource.DOCUMENT)
            conn.execute(
                "UPDATE finance_documents SET records_imported = records_imported + ? WHERE business_id = ? AND id = ?",
                (result.imported, self.business_id, document_id),
            )
        return document_id, result

    def save_reference_document(self, meta: DocumentMeta, *, user_id: str | None) -> int:
        """Keep a document (e.g. a P&L) for reference without creating transactions."""
        with self._db.transaction() as conn:
            return self._upsert(conn, meta, user_id)

    def delete_reference_document(self, sha256: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM finance_documents WHERE business_id = ? AND sha256 = ?", (self.business_id, sha256))

    def find(self, sha256: str) -> StoredDocument | None:
        return next(iter(self.list_documents(sha256)), None)

    def list_documents(self, sha256: str | None = None) -> list[StoredDocument]:
        query = """
            SELECT d.*, u.display_name AS created_by_name FROM finance_documents d
            LEFT JOIN users u ON u.id = d.created_by WHERE d.business_id = ?"""
        params: tuple = (self.business_id,)
        if sha256:
            query, params = query + " AND d.sha256 = ?", (*params, sha256)
        with self._db.transaction() as conn:
            rows = conn.execute(query + " ORDER BY d.id DESC", params).fetchall()
        return [
            StoredDocument(
                r["id"], r["file_name"], DocumentType(r["doc_type"]), r["currency"],
                date.fromisoformat(r["period_start"]) if r["period_start"] else None,
                date.fromisoformat(r["period_end"]) if r["period_end"] else None,
                r["reconciliation"], json.loads(r["summary_json"]),
                r["records_imported"], r["created_at"], r["created_by_name"], r["closing_balance_paise"],
                r["opening_balance_paise"],
            )
            for r in rows
        ]  # fmt: skip

    def existing_movements(self) -> tuple[frozenset[str], dict[tuple[date, int, str], str]]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT fingerprint, txn_date, amount_paise, txn_type, description FROM finance_transactions WHERE business_id = ?",
                (self.business_id,),
            ).fetchall()
        movements: dict[tuple[date, int, str], str] = {}
        for r in rows:
            direction = TransactionType(r["txn_type"]).cash_direction
            if direction:
                movements.setdefault((date.fromisoformat(r["txn_date"]), r["amount_paise"], direction), r["description"])
        return frozenset(r["fingerprint"] for r in rows), movements
