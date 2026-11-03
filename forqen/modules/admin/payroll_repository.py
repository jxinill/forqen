"""SQL for payroll, always scoped to one business. Admin writes only its own admin_* tables; a payment points at a Finance
transaction by id (the database clears the payment if that transaction is deleted)."""

from __future__ import annotations

from forqen.i18n import tr

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal

from forqen.data.database import utc_now
from forqen.data.repositories import TenantScopedRepository

from .payroll import Advance, AdvanceDraft, AdvancePlan, Attendance, ItemKind, PayItem, PayLine, Payment, PaySetup, PaySetupDraft, PayType, Proration

# Deletion order: payments point at lines; everything else stands alone.
PAYROLL_TABLES = ("admin_payroll_payments", "admin_payroll_dismissed", "admin_payroll_lines", "admin_payroll_months", "admin_payroll_items",
                  "admin_advances", "admin_attendance", "admin_pay_setups", "admin_payroll_settings")  # fmt: skip


def _setup(r: sqlite3.Row) -> PaySetup:
    off = tuple(int(x) for x in r["weekly_off"].split(",") if x != "")
    return PaySetup(r["id"], r["staff_id"], PayType(r["pay_type"]), r["amount_paise"], date.fromisoformat(r["effective_from"]), off, r["payment_details"])


def _advance(r: sqlite3.Row) -> Advance:
    return Advance(r["id"], r["staff_id"], date.fromisoformat(r["given_on"]), r["amount_paise"], r["reason"], AdvancePlan(r["plan"]), r["monthly_paise"], r["txn_id"], bool(r["created_txn"]))


class PayrollRepository(TenantScopedRepository):
    # ---------------------------------------------------------------- settings

    def settings(self) -> tuple[Proration | None, int | None]:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT proration, pay_day FROM admin_payroll_settings WHERE business_id = ?", (self.business_id,)).fetchone()
        return (Proration(row["proration"]) if row and row["proration"] else None, row["pay_day"] if row else None)

    def save_settings(self, proration: Proration | None, pay_day: int | None, *, is_demo: bool = False) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO admin_payroll_settings (business_id, proration, pay_day, is_demo, updated_at) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT (business_id) DO UPDATE SET proration = excluded.proration, pay_day = excluded.pay_day, "
                         "updated_at = excluded.updated_at",
                         (self.business_id, proration.value if proration else None, pay_day, int(is_demo), utc_now()))  # fmt: skip

    # ---------------------------------------------------------------- pay setup

    def setups(self) -> list[PaySetup]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM admin_pay_setups WHERE business_id = ? ORDER BY staff_id, effective_from", (self.business_id,)).fetchall()
        return [_setup(r) for r in rows]

    def save_setup(self, draft: PaySetupDraft, *, is_demo: bool = False) -> None:
        """One row per person and effective date: a change from a new date keeps the history."""
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO admin_pay_setups (business_id, staff_id, pay_type, amount_paise, weekly_off, effective_from, payment_details, "
                         "is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (staff_id, effective_from) DO UPDATE SET "
                         "pay_type = excluded.pay_type, amount_paise = excluded.amount_paise, weekly_off = excluded.weekly_off, "
                         "payment_details = excluded.payment_details",
                         (self.business_id, draft.staff_id, draft.pay_type.value, draft.amount_paise, ",".join(map(str, draft.weekly_off)),
                          draft.effective_from.isoformat(), draft.payment_details, int(is_demo), utc_now()))  # fmt: skip

    # ---------------------------------------------------------------- attendance

    def attendance(self, start: date, end: date) -> dict[int, dict[date, Attendance]]:
        out: dict[int, dict[date, Attendance]] = {}
        with self._db.transaction() as conn:
            for r in conn.execute("SELECT staff_id, day, status FROM admin_attendance WHERE business_id = ? AND day BETWEEN ? AND ?",
                                  (self.business_id, start.isoformat(), end.isoformat())):  # fmt: skip
                out.setdefault(r["staff_id"], {})[date.fromisoformat(r["day"])] = Attendance(r["status"])
        return out

    def has_attendance(self) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("SELECT 1 FROM admin_attendance WHERE business_id = ? LIMIT 1", (self.business_id,)).fetchone() is not None

    def mark(self, staff_id: int, day: date, status: Attendance | None, *, who: str, is_demo: bool = False) -> None:
        with self._db.transaction() as conn:
            if status is None:
                conn.execute("DELETE FROM admin_attendance WHERE business_id = ? AND staff_id = ? AND day = ?",
                             (self.business_id, staff_id, day.isoformat()))  # fmt: skip
                return
            conn.execute("INSERT INTO admin_attendance (business_id, staff_id, day, status, marked_by_name, is_demo, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                         "ON CONFLICT (staff_id, day) DO UPDATE SET status = excluded.status, marked_by_name = excluded.marked_by_name, "
                         "updated_at = excluded.updated_at", (self.business_id, staff_id, day.isoformat(), status.value, who, int(is_demo), utc_now()))  # fmt: skip

    def mark_many(self, rows: Iterable[tuple[int, date, Attendance]], *, is_demo: bool = False) -> None:
        now = utc_now()
        with self._db.transaction() as conn:
            conn.executemany("INSERT INTO admin_attendance (business_id, staff_id, day, status, marked_by_name, is_demo, updated_at) VALUES (?, ?, ?, ?, '', ?, ?)",
                             [(self.business_id, s, d.isoformat(), a.value, int(is_demo), now) for s, d, a in rows])  # fmt: skip

    # ---------------------------------------------------------------- advances

    def advances(self) -> list[Advance]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM admin_advances WHERE business_id = ? ORDER BY given_on, id", (self.business_id,)).fetchall()
        return [_advance(r) for r in rows]

    def add_advance(self, draft: AdvanceDraft, *, is_demo: bool = False) -> int:
        with self._db.transaction() as conn:
            return int(conn.execute("INSERT INTO admin_advances (business_id, staff_id, given_on, amount_paise, reason, plan, monthly_paise, is_demo, created_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (self.business_id, draft.staff_id, draft.given_on.isoformat(), draft.amount_paise, draft.reason,
                                                                          draft.plan.value, draft.monthly_paise, int(is_demo), utc_now())).lastrowid)  # fmt: skip

    def link_advance(self, advance_id: int, txn_id: int, *, created: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE admin_advances SET txn_id = ?, created_txn = ? WHERE business_id = ? AND id = ?",
                         (txn_id, int(created), self.business_id, advance_id))  # fmt: skip

    def delete_advance(self, advance_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM admin_advances WHERE business_id = ? AND id = ?", (self.business_id, advance_id)).rowcount > 0

    def recovered_by_staff(self, *, except_month: str | None = None) -> dict[int, int]:
        """Recovered from finalised payroll, per person."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT staff_id, SUM(advance_recovered_paise) AS n FROM admin_payroll_lines WHERE business_id = ? AND month != ? "
                                "AND staff_id IS NOT NULL GROUP BY staff_id", (self.business_id, except_month or "")).fetchall()  # fmt: skip
        return {r["staff_id"]: r["n"] for r in rows}

    def last_recovery_month(self, staff_id: int) -> str | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT MAX(month) AS m FROM admin_payroll_lines WHERE business_id = ? AND staff_id = ? AND advance_recovered_paise > 0",
                               (self.business_id, staff_id)).fetchone()  # fmt: skip
        return row["m"] if row else None

    # ---------------------------------------------------------------- additions and deductions

    def items(self, month: str) -> dict[int, list[PayItem]]:
        out: dict[int, list[PayItem]] = {}
        with self._db.transaction() as conn:
            for r in conn.execute("SELECT * FROM admin_payroll_items WHERE business_id = ? AND month = ? ORDER BY id", (self.business_id, month)):
                out.setdefault(r["staff_id"], []).append(PayItem(ItemKind(r["kind"]), r["label"], r["amount_paise"], r["id"]))
        return out

    def add_item(self, month: str, staff_id: int, kind: ItemKind, label: str, amount_paise: int, *, is_demo: bool = False) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO admin_payroll_items (business_id, month, staff_id, kind, label, amount_paise, is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (self.business_id, month, staff_id, kind.value, label, amount_paise, int(is_demo), utc_now()))  # fmt: skip

    def delete_item(self, item_id: int, month: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM admin_payroll_items WHERE business_id = ? AND id = ? AND month = ?", (self.business_id, item_id, month)).rowcount > 0

    # ---------------------------------------------------------------- months and lines

    def month_row(self, month: str) -> sqlite3.Row | None:
        with self._db.transaction() as conn:
            return conn.execute("SELECT * FROM admin_payroll_months WHERE business_id = ? AND month = ?", (self.business_id, month)).fetchone()

    def month_rows(self) -> list[sqlite3.Row]:
        with self._db.transaction() as conn:
            return conn.execute("SELECT * FROM admin_payroll_months WHERE business_id = ? ORDER BY month", (self.business_id,)).fetchall()

    def accept_unmarked(self, month: str, accepted: Sequence[tuple[int, date]], assumption: str) -> None:
        days = json.dumps([[s, d.isoformat()] for s, d in accepted])
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO admin_payroll_months (business_id, month, status, assumption, accepted_days, updated_at) VALUES (?, ?, 'draft', ?, ?, ?) "
                         "ON CONFLICT (business_id, month) DO UPDATE SET assumption = excluded.assumption, accepted_days = excluded.accepted_days, "
                         "updated_at = excluded.updated_at", (self.business_id, month, assumption, days, utc_now()))  # fmt: skip

    def finalise(self, month: str, proration: Proration, lines: Sequence[PayLine], assumption: str, who: str, *, is_demo: bool = False) -> None:
        now = utc_now()
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO admin_payroll_months (business_id, month, status, proration, assumption, finalised_by_name, finalised_at, is_demo, updated_at) "
                         "VALUES (?, ?, 'finalised', ?, ?, ?, ?, ?, ?) ON CONFLICT (business_id, month) DO UPDATE SET status = 'finalised', "
                         "proration = excluded.proration, assumption = excluded.assumption, finalised_by_name = excluded.finalised_by_name, "
                         "finalised_at = excluded.finalised_at, updated_at = excluded.updated_at",
                         (self.business_id, month, proration.value, assumption, who, now, int(is_demo), now))  # fmt: skip
            for x in lines:
                items = json.dumps([[i.kind.value, i.label, i.amount_paise] for i in x.items], ensure_ascii=False)
                conn.execute("INSERT INTO admin_payroll_lines (business_id, month, staff_id, staff_name, job_title, pay_type, rate_paise, paid_days, gross_paise, "
                             "additions_paise, deductions_paise, advance_recovered_paise, advance_balance_paise, net_paise, items, unmarked_days, is_demo, created_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (self.business_id, month, x.staff_id, x.staff_name, x.job_title, x.pay_type.value, x.rate_paise, str(x.paid_days), x.gross_paise,
                              x.additions_paise, x.deductions_paise, x.advance_recovered_paise, x.advance_balance_paise, x.net_paise, items,
                              len(x.unmarked), int(is_demo), now))  # fmt: skip

    def reopen(self, month: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM admin_payroll_lines WHERE business_id = ? AND month = ?", (self.business_id, month))
            conn.execute("DELETE FROM admin_payroll_dismissed WHERE business_id = ? AND month = ?", (self.business_id, month))
            conn.execute("UPDATE admin_payroll_months SET status = 'draft', assumption = '', accepted_days = '[]', updated_at = ? WHERE business_id = ? AND month = ?",
                         (utc_now(), self.business_id, month))  # fmt: skip

    def lines(self, month: str | None = None) -> list[PayLine]:
        where, values = tr("admin.payroll_repository.business_id"), [self.business_id]
        if month is not None:
            where, values = where + " AND month = ?", [*values, month]
        with self._db.transaction() as conn:
            rows = conn.execute(f"SELECT * FROM admin_payroll_lines WHERE {where} ORDER BY staff_name COLLATE NOCASE, id", values).fetchall()  # noqa: S608
            pays = conn.execute("SELECT * FROM admin_payroll_payments WHERE business_id = ? ORDER BY id", (self.business_id,)).fetchall()
        by_line: dict[int, list[Payment]] = {}
        for p in pays:
            by_line.setdefault(p["line_id"], []).append(Payment(p["id"], p["txn_id"], p["amount_paise"], date.fromisoformat(p["paid_on"]), p["method"], bool(p["created_txn"])))
        return [PayLine(r["staff_id"], r["staff_name"], r["job_title"], PayType(r["pay_type"]), r["rate_paise"], Decimal(r["paid_days"]), r["gross_paise"],
                        tuple(PayItem(ItemKind(k), label, amount) for k, label, amount in json.loads(r["items"])), r["advance_recovered_paise"],
                        r["advance_balance_paise"], (), tuple(by_line.get(r["id"], ())), r["id"]) for r in rows]  # fmt: skip

    def month_of_line_months(self) -> dict[int, str]:
        with self._db.transaction() as conn:
            return {r["id"]: r["month"] for r in conn.execute("SELECT id, month FROM admin_payroll_lines WHERE business_id = ?", (self.business_id,))}

    def lines_in_months(self, start: str, end: str) -> list[tuple[str, PayLine]]:
        months = self.month_of_line_months()
        return [(months[x.id], x) for x in self.lines() if start <= months[x.id] <= end]

    # ---------------------------------------------------------------- payments

    def add_payments(self, rows: Sequence[tuple[int, int, int, date, str, bool]], *, is_demo: bool = False) -> None:
        """(line id, transaction id, amount, date, method, whether Forqen created the transaction)."""
        now = utc_now()
        with self._db.transaction() as conn:
            conn.executemany("INSERT INTO admin_payroll_payments (business_id, line_id, txn_id, amount_paise, paid_on, method, created_txn, is_demo, created_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [(self.business_id, line, txn, amount, day.isoformat(), method, int(created), int(is_demo), now)
                                                                    for line, txn, amount, day, method, created in rows])  # fmt: skip

    def delete_payment_of_transaction(self, txn_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM admin_payroll_payments WHERE business_id = ? AND txn_id = ?", (self.business_id, txn_id))

    def linked_transactions(self) -> set[int]:
        with self._db.transaction() as conn:
            pay = {r["txn_id"] for r in conn.execute("SELECT DISTINCT txn_id FROM admin_payroll_payments WHERE business_id = ?", (self.business_id,))}
            return pay | {r["txn_id"] for r in conn.execute("SELECT txn_id FROM admin_advances WHERE business_id = ? AND txn_id IS NOT NULL", (self.business_id,))}

    def dismissed(self, month: str) -> set[int]:
        with self._db.transaction() as conn:
            return {r["txn_id"] for r in conn.execute("SELECT txn_id FROM admin_payroll_dismissed WHERE business_id = ? AND month = ?", (self.business_id, month))}

    def dismiss(self, month: str, txn_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO admin_payroll_dismissed (business_id, month, txn_id, created_at) VALUES (?, ?, ?, ?)",
                         (self.business_id, month, txn_id, utc_now()))  # fmt: skip

    def has_records_for_staff(self, staff_id: int) -> bool:
        with self._db.transaction() as conn:
            return any(conn.execute(f"SELECT 1 FROM {t} WHERE business_id = ? AND staff_id = ? LIMIT 1", (self.business_id, staff_id)).fetchone()  # noqa: S608
                       for t in ("admin_pay_setups", "admin_advances", "admin_payroll_lines", "admin_attendance", "admin_payroll_items"))  # fmt: skip

    def delete_business_records(self, conn: sqlite3.Connection) -> int:
        return sum(conn.execute(f"DELETE FROM {t} WHERE business_id = ?", (self.business_id,)).rowcount for t in PAYROLL_TABLES)  # noqa: S608

    def delete_demo_data(self, conn: sqlite3.Connection) -> int:
        return sum(conn.execute(f"DELETE FROM {t} WHERE business_id = ? AND is_demo = 1", (self.business_id,)).rowcount for t in PAYROLL_TABLES)  # noqa: S608


__all__ = ["PAYROLL_TABLES", "PayrollRepository"]
