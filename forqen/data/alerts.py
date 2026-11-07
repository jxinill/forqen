"""Alert settings, snoozed and dismissed alerts, and the alert history, per business (tables from migration 21).

Settings move the data revision (they change what the rules find). States and history are written while pages load,
so they do not: they are read fresh every time, like the activity log.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from .database import utc_now
from .repositories import TenantScopedRepository


@dataclass(frozen=True)
class StoredSetting:
    enabled: bool
    thresholds: dict[str, int]


@dataclass(frozen=True)
class StoredState:
    key: str
    state: str  # "snoozed" or "dismissed"
    until: date | None  # snoozed: hidden up to and including the day before this date
    signature: str  # dismissed: what the alert looked like (its category and amount)


@dataclass(frozen=True)
class HistoryEntry:
    key: str
    module: str
    severity: str
    title: str
    first_seen: str
    last_seen: str
    resolved_at: str | None


class AlertRepository(TenantScopedRepository):
    def settings(self) -> dict[str, StoredSetting]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT rule_id, enabled, thresholds_json FROM alert_settings WHERE business_id = ?",
                                (self.business_id,)).fetchall()  # fmt: skip
        return {r["rule_id"]: StoredSetting(bool(r["enabled"]), {k: int(v) for k, v in json.loads(r["thresholds_json"]).items()})
                for r in rows}  # fmt: skip

    def save_setting(self, rule_id: str, enabled: bool, thresholds: dict[str, int], user_id: str | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO alert_settings (business_id, rule_id, enabled, thresholds_json, updated_by, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (business_id, rule_id) DO UPDATE SET enabled = excluded.enabled, "
                         "thresholds_json = excluded.thresholds_json, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
                         (self.business_id, rule_id, int(enabled), json.dumps(thresholds, sort_keys=True), user_id, utc_now()))  # fmt: skip

    def states(self) -> dict[str, StoredState]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM alert_states WHERE business_id = ?", (self.business_id,)).fetchall()
        return {r["alert_key"]: StoredState(r["alert_key"], r["state"], date.fromisoformat(r["until"]) if r["until"] else None,
                                            r["signature"]) for r in rows}  # fmt: skip

    def set_state(self, key: str, state: str, *, until: date | None, signature: str, user_id: str | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO alert_states (business_id, alert_key, state, until, signature, user_id, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (business_id, alert_key) DO UPDATE SET state = excluded.state, "
                         "until = excluded.until, signature = excluded.signature, user_id = excluded.user_id, updated_at = excluded.updated_at",
                         (self.business_id, key, state, until.isoformat() if until else None, signature, user_id, utc_now()))  # fmt: skip

    def clear_states(self, keys: list[str]) -> None:
        if not keys:
            return
        with self._db.transaction() as conn:
            conn.executemany("DELETE FROM alert_states WHERE business_id = ? AND alert_key = ?", [(self.business_id, k) for k in keys])

    def open_history(self) -> dict[str, int]:
        """Alert key → history row id, for alerts not yet resolved."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT id, alert_key FROM alert_history WHERE business_id = ? AND resolved_at IS NULL",
                                (self.business_id,)).fetchall()  # fmt: skip
        return {r["alert_key"]: r["id"] for r in rows}

    def open_since(self) -> dict[str, tuple[int, str]]:
        """Alert key → (history row id, when it was first seen), for alerts not yet resolved."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT id, alert_key, first_seen FROM alert_history WHERE business_id = ? AND resolved_at IS NULL",
                                (self.business_id,)).fetchall()  # fmt: skip
        return {r["alert_key"]: (r["id"], r["first_seen"]) for r in rows}

    def read_ids(self, user_id: str) -> set[int]:
        """The alert occurrences (history rows) this person has marked as read, in this business."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT history_id FROM alert_reads WHERE business_id = ? AND user_id = ?",
                                (self.business_id, user_id)).fetchall()  # fmt: skip
        return {r["history_id"] for r in rows}

    def mark_read(self, user_id: str, history_ids: list[int]) -> None:
        """Mark alert occurrences read for one person. Only this business's rows: an id from another business is ignored."""
        if not history_ids:
            return
        now = utc_now()
        with self._db.transaction() as conn:
            conn.executemany("INSERT OR IGNORE INTO alert_reads (business_id, user_id, history_id, read_at) "
                             "SELECT ?, ?, id, ? FROM alert_history WHERE business_id = ? AND id = ?",
                             [(self.business_id, user_id, now, self.business_id, i) for i in history_ids])  # fmt: skip

    def record(self, *, opened: list[tuple[str, str, str, str]], seen: list[int], resolved: list[int]) -> None:
        """New alerts (key, module, severity, title), still-open rows seen again, and rows whose condition cleared."""
        if not (opened or seen or resolved):
            return
        now = utc_now()
        with self._db.transaction() as conn:
            conn.executemany("INSERT INTO alert_history (business_id, alert_key, module, severity, title, first_seen, last_seen) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)", [(self.business_id, *o, now, now) for o in opened])  # fmt: skip
            conn.executemany("UPDATE alert_history SET last_seen = ? WHERE business_id = ? AND id = ?", [(now, self.business_id, i) for i in seen])
            conn.executemany("UPDATE alert_history SET resolved_at = ? WHERE business_id = ? AND id = ?",
                             [(now, self.business_id, i) for i in resolved])  # fmt: skip

    def resolved_since(self, days: int) -> list[HistoryEntry]:
        since = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM alert_history WHERE business_id = ? AND resolved_at IS NOT NULL AND resolved_at >= ? "
                                "ORDER BY resolved_at DESC LIMIT 200", (self.business_id, since)).fetchall()  # fmt: skip
            conn.execute("DELETE FROM alert_history WHERE business_id = ? AND resolved_at IS NOT NULL AND resolved_at < ?",
                         (self.business_id, (datetime.now(UTC) - timedelta(days=90)).isoformat(timespec="seconds")))  # fmt: skip
        return [HistoryEntry(r["alert_key"], r["module"], r["severity"], r["title"], r["first_seen"], r["last_seen"], r["resolved_at"])
                for r in rows]  # fmt: skip


__all__ = ["AlertRepository", "HistoryEntry", "StoredSetting", "StoredState"]
