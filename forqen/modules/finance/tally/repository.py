"""SQL for the Tally import, always scoped to one business. Every voucher seen is kept with Tally's identifier, imported or not, so importing a file
again creates nothing and the reconciliation can always say what the file held."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from forqen.data.repositories import TenantScopedRepository, utc_now

from ..models import normalise_key
from .plan import Role

IMPORTED = "imported"


@dataclass(frozen=True)
class RecordRef:
    kind: str  # invoice, bill, transaction, invoice_payment, bill_payment, order, purchase
    record_id: int
    amount_paise: int
    counted: bool = True  # it stands for the voucher in the reconciliation; a settled sale's own transaction does not


@dataclass(frozen=True)
class SeenVoucher:
    key: str
    base: str
    number: str
    day: date
    amount_paise: int
    status: str
    reason: str = ""
    file_sha: str = ""
    ref_names: tuple[str, ...] = ()
    tax: tuple[int, int, int, int, int] | None = None


@dataclass(frozen=True)
class TallyImport:
    id: int
    file_name: str
    created_at: str
    created: int
    already: int
    not_created: int


class TallyRepository(TenantScopedRepository):
    def mappings(self) -> dict[str, tuple[Role, str]]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT ledger_key, role, category FROM finance_tally_mappings WHERE business_id = ?", (self.business_id,)).fetchall()
        return {r["ledger_key"]: (Role(r["role"]), r["category"]) for r in rows}

    def save_mappings(self, rows: Iterable[tuple[str, Role, str]]) -> None:
        with self._db.transaction() as conn:
            conn.executemany("INSERT INTO finance_tally_mappings (business_id, ledger_key, ledger_name, role, category, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                             "ON CONFLICT (business_id, ledger_key) DO UPDATE SET ledger_name = excluded.ledger_name, role = excluded.role, category = excluded.category, updated_at = excluded.updated_at",
                             [(self.business_id, normalise_key(name), name, role.value, category, utc_now()) for name, role, category in rows])  # fmt: skip

    def voucher_state(self) -> dict[str, tuple[str, int]]:
        """Each voucher seen before: (status, the amount Forqen imported, or what the file said)."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT voucher_key, status, amount_paise, imported_paise FROM finance_tally_vouchers WHERE business_id = ?", (self.business_id,)).fetchall()
        return {r["voucher_key"]: (r["status"], r["amount_paise"] if r["imported_paise"] is None else r["imported_paise"]) for r in rows}

    def reference_names(self, kind: str) -> dict[str, int]:
        """What Tally calls each invoice or bill imported before -> its record id."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT v.ref_names, r.record_id FROM finance_tally_records r JOIN finance_tally_vouchers v ON v.id = r.voucher_id "
                                "WHERE r.business_id = ? AND r.kind = ?", (self.business_id, kind)).fetchall()  # fmt: skip
        return {normalise_key(name): r["record_id"] for r in rows for name in json.loads(r["ref_names"])}

    def open_batch(self, source_name: str, sha256: str, rows_in_file: int, user_id: str | None) -> int:
        with self._db.transaction() as conn:
            return int(conn.execute("INSERT INTO finance_import_batches (business_id, source_name, file_sha256, rows_in_file, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                                    (self.business_id, source_name, sha256, rows_in_file, user_id, utc_now())).lastrowid)  # fmt: skip

    def close_batch(self, batch_id: int, imported: int) -> None:
        with self._db.transaction() as conn:
            if imported:
                conn.execute("UPDATE finance_import_batches SET rows_imported = ? WHERE business_id = ? AND id = ?", (imported, self.business_id, batch_id))
            else:
                conn.execute("DELETE FROM finance_import_batches WHERE business_id = ? AND id = ?", (self.business_id, batch_id))

    def save_voucher(self, seen: SeenVoucher, records: Iterable[RecordRef] = (), lines: Iterable[tuple] = ()) -> int:
        """A voucher as this import left it, with the records it became."""
        tax = seen.tax or (None, None, None, None, None)
        imported = seen.amount_paise if seen.status == IMPORTED else None
        now = utc_now()
        with self._db.transaction() as conn:
            row = conn.execute("SELECT id FROM finance_tally_vouchers WHERE business_id = ? AND voucher_key = ?", (self.business_id, seen.key)).fetchone()
            if row:
                voucher_id = row["id"]
                conn.execute("UPDATE finance_tally_vouchers SET status = ?, reason = ?, amount_paise = ?, imported_paise = ?, file_sha = ?, ref_names = ?, taxable_paise = ?, "
                             "cgst_paise = ?, sgst_paise = ?, igst_paise = ?, round_off_paise = ?, updated_at = ? WHERE id = ?",
                             (seen.status, seen.reason, seen.amount_paise, imported, seen.file_sha, json.dumps(seen.ref_names), *tax, now, voucher_id))  # fmt: skip
            else:
                voucher_id = int(conn.execute("INSERT INTO finance_tally_vouchers (business_id, voucher_key, base, number, day, status, reason, amount_paise, imported_paise, file_sha, ref_names, "
                                              "taxable_paise, cgst_paise, sgst_paise, igst_paise, round_off_paise, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                              (self.business_id, seen.key, seen.base, seen.number, seen.day.isoformat(), seen.status, seen.reason, seen.amount_paise, imported, seen.file_sha,
                                               json.dumps(seen.ref_names), *tax, now)).lastrowid)  # fmt: skip
            conn.executemany("INSERT INTO finance_tally_records (business_id, voucher_id, kind, record_id, amount_paise, counted) VALUES (?, ?, ?, ?, ?, ?)",
                             [(self.business_id, voucher_id, r.kind, r.record_id, r.amount_paise, int(r.counted)) for r in records])  # fmt: skip
            conn.executemany("INSERT INTO finance_tally_lines (business_id, voucher_id, product, quantity, unit, rate_paise, amount_paise) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             [(self.business_id, voucher_id, *line) for line in lines])  # fmt: skip
        return voucher_id

    def note_change(self, key: str, amount_paise: int, reason: str) -> None:
        """Imported before, and Tally now says something else. The records stay; the new figure shows beside them."""
        with self._db.transaction() as conn:
            conn.execute("UPDATE finance_tally_vouchers SET amount_paise = ?, reason = ?, updated_at = ? WHERE business_id = ? AND voucher_key = ?",
                         (amount_paise, reason, utc_now(), self.business_id, key))  # fmt: skip

    def add_import(self, file_name: str, sha256: str, document_id: int | None, *, created: int, already: int, not_created: int, user_id: str | None) -> int:
        with self._db.transaction() as conn:
            return int(conn.execute("INSERT INTO finance_tally_imports (business_id, file_name, sha256, document_id, created, already, not_created, created_by, created_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (self.business_id, file_name, sha256, document_id, created, already, not_created, user_id, utc_now())).lastrowid)  # fmt: skip

    def imports(self) -> list[TallyImport]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_tally_imports WHERE business_id = ? ORDER BY id DESC", (self.business_id,)).fetchall()
        return [TallyImport(r["id"], r["file_name"], r["created_at"], r["created"], r["already"], r["not_created"]) for r in rows]

    def invoice_tax(self) -> dict[int, tuple[int, int, int, int]]:
        """Tax from Tally's ledger entries, for each imported invoice that has it (the CA pack's sales register)."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT r.record_id, v.taxable_paise, v.cgst_paise, v.sgst_paise, v.igst_paise FROM finance_tally_records r JOIN finance_tally_vouchers v ON v.id = r.voucher_id "
                                "WHERE r.business_id = ? AND r.kind = 'invoice' AND v.taxable_paise IS NOT NULL", (self.business_id,)).fetchall()  # fmt: skip
        return {r["record_id"]: (r["taxable_paise"], r["cgst_paise"], r["sgst_paise"], r["igst_paise"]) for r in rows}

    def reconciliation_rows(self) -> list[dict]:
        """Per voucher, what Tally said and what its records hold now: a record deleted or changed since shows as a difference."""
        with self._db.transaction() as conn:
            live = {kind: {r[0]: r[1] for r in conn.execute(f"SELECT id, amount_paise FROM {table} WHERE business_id = ?", (self.business_id,))}  # noqa: S608
                    for kind, table in (("invoice", "finance_invoices"), ("bill", "finance_bills"), ("transaction", "finance_transactions"),
                                        ("invoice_payment", "finance_invoice_payments"), ("bill_payment", "finance_bill_payments"))}  # fmt: skip
            records = defaultdict(int)
            for r in conn.execute("SELECT voucher_id, kind, record_id FROM finance_tally_records WHERE business_id = ? AND counted = 1", (self.business_id,)):
                records[r["voucher_id"]] += live.get(r["kind"], {}).get(r["record_id"], 0)
            rows = conn.execute("SELECT id, base, day, amount_paise, status, reason FROM finance_tally_vouchers WHERE business_id = ?", (self.business_id,)).fetchall()
        return [{"base": r["base"], "month": r["day"][:7], "tally": r["amount_paise"], "forqen": records.get(r["id"], 0), "status": r["status"], "reason": r["reason"]} for r in rows]


__all__ = ["IMPORTED", "RecordRef", "SeenVoucher", "TallyImport", "TallyRepository"]
