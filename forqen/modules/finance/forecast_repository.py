"""Finance's cash forecast tables: entered balances, planned payments, forecast settings and dismissed suggestions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from forqen.data.database import utc_now
from forqen.data.repositories import TenantScopedRepository

from .forecast import Frequency, PlannedPayment, PlannedPaymentDraft


@dataclass(frozen=True)
class BalanceEntry:
    id: int
    as_of: date
    bank_paise: int
    cash_paise: int

    @property
    def total_paise(self) -> int:
        return self.bank_paise + self.cash_paise


@dataclass(frozen=True)
class ForecastSettings:
    safety_buffer_paise: int | None = None
    shift_by_history: bool = True
    include_everyday: bool = True


class ForecastRepository(TenantScopedRepository):
    def latest_balance(self) -> BalanceEntry | None:
        with self._db.transaction() as conn:
            r = conn.execute("SELECT * FROM finance_balance_entries WHERE business_id = ? ORDER BY as_of DESC, id DESC LIMIT 1",
                             (self.business_id,)).fetchone()  # fmt: skip
        return BalanceEntry(r["id"], date.fromisoformat(r["as_of"]), r["bank_paise"], r["cash_paise"]) if r else None

    def add_balance(self, as_of: date, bank_paise: int, cash_paise: int, *, user_id: str | None, is_demo: bool = False) -> int:
        with self._db.transaction() as conn:
            return int(conn.execute(
                "INSERT INTO finance_balance_entries (business_id, as_of, bank_paise, cash_paise, is_demo, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (self.business_id, as_of.isoformat(), bank_paise, cash_paise, int(is_demo), user_id, utc_now()),
            ).lastrowid)  # fmt: skip

    def planned(self) -> list[PlannedPayment]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM finance_planned_payments WHERE business_id = ? ORDER BY active DESC, next_date, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [PlannedPayment(r["id"], r["name"], r["category"], r["amount_paise"], Frequency(r["frequency"]),
                               date.fromisoformat(r["next_date"]), bool(r["active"]), r["source"]) for r in rows]  # fmt: skip

    def add_planned(self, draft: PlannedPaymentDraft, *, source: str, user_id: str | None, is_demo: bool = False) -> int:
        now = utc_now()
        with self._db.transaction() as conn:
            return int(conn.execute(
                "INSERT INTO finance_planned_payments (business_id, name, category, amount_paise, frequency, next_date, active, source, "
                "is_demo, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
                (self.business_id, draft.name, draft.category, draft.amount_paise, str(draft.frequency), draft.next_date.isoformat(),
                 source, int(is_demo), user_id, now, now),
            ).lastrowid)  # fmt: skip

    def update_planned(self, planned_id: int, draft: PlannedPaymentDraft, active: bool) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE finance_planned_payments SET name = ?, category = ?, amount_paise = ?, frequency = ?, next_date = ?, active = ?, "
                "updated_at = ? WHERE id = ? AND business_id = ?",
                (draft.name, draft.category, draft.amount_paise, str(draft.frequency), draft.next_date.isoformat(), int(active), utc_now(),
                 planned_id, self.business_id),
            ).rowcount == 1  # fmt: skip

    def delete_planned(self, planned_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM finance_planned_payments WHERE id = ? AND business_id = ?",
                                (planned_id, self.business_id)).rowcount == 1  # fmt: skip

    def settings(self) -> ForecastSettings:
        with self._db.transaction() as conn:
            r = conn.execute("SELECT * FROM finance_forecast_settings WHERE business_id = ?", (self.business_id,)).fetchone()
        return ForecastSettings(r["safety_buffer_paise"], bool(r["shift_by_history"]), bool(r["include_everyday"])) if r else ForecastSettings()

    def save_settings(self, settings: ForecastSettings) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO finance_forecast_settings (business_id, safety_buffer_paise, shift_by_history, include_everyday, updated_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (business_id) DO UPDATE SET safety_buffer_paise = excluded.safety_buffer_paise, "
                "shift_by_history = excluded.shift_by_history, include_everyday = excluded.include_everyday, updated_at = excluded.updated_at",
                (self.business_id, settings.safety_buffer_paise, int(settings.shift_by_history), int(settings.include_everyday), utc_now()),
            )  # fmt: skip

    def dismissed(self) -> set[str]:
        with self._db.transaction() as conn:
            return {r[0] for r in conn.execute("SELECT suggestion_key FROM finance_forecast_dismissed WHERE business_id = ?",
                                               (self.business_id,))}  # fmt: skip

    def dismiss(self, key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO finance_forecast_dismissed (business_id, suggestion_key, created_at) VALUES (?, ?, ?)",
                         (self.business_id, key, utc_now()))  # fmt: skip


__all__ = ["BalanceEntry", "ForecastRepository", "ForecastSettings"]
