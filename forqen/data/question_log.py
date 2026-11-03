"""The question log: one entry per assistant question, with the user's thumbs up or down.

A shared table (written only here), independent of the modules: an entry records how a question was answered, never
the answer itself. The question is stored as the caller hands it over, which must already have customer, supplier and
staff names replaced by labels and task and reminder text removed (forqen/assistant/question_log.py does that). An
entry stays when its author deletes their account, without the link to them (users ON DELETE SET NULL). Entries older
than the retention period are deleted (`delete_older_than`).
"""

from __future__ import annotations

from forqen.i18n import tr

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .database import Database, utc_now
from .repositories import TenantScopedRepository

FEEDBACK_REASONS = ("Wrong period", "Wrong numbers", "Didn't answer my question", "Hard to understand", "Other")


@dataclass(frozen=True)
class LoggedTool:
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict, hash=False)
    period: str = ""  # the named period as the tool showed it, e.g. "Last month (Sep 2026)"
    start: str = ""  # the exact resolved dates, YYYY-MM-DD
    end: str = ""


@dataclass(frozen=True)
class QuestionEntry:
    """What is stored for one question. `question` must already be redacted."""

    question: str
    answer_path: str  # template | verified_figures | ai | ai_rejected | ai_error | ai_general
    grounding: str  # passed | rejected | not_checked
    leak_check: str  # passed | blocked | not_needed (nothing was to be sent to an AI provider)
    latency_ms: int
    intent: str = ""
    modules: tuple[str, ...] = ()
    tools: tuple[LoggedTool, ...] = ()
    failed_figures: tuple[str, ...] = ()
    model: str = ""
    fallback_used: bool = False
    provider_error: str = ""  # the provider's error kinds or codes, e.g. "503" or "timeout,503"


@dataclass(frozen=True)
class LoggedQuestion:
    id: int
    created_at: str
    user_id: str | None
    entry: QuestionEntry
    feedback: str | None
    feedback_reason: str


@dataclass(frozen=True)
class ActivitySummary:
    questions: int
    by_path: dict[str, int]
    rejected: int
    thumbs_up: int
    thumbs_down: int
    down_by_reason: dict[str, int]


def _entry(row: sqlite3.Row) -> LoggedQuestion:
    tools = tuple(LoggedTool(**t) for t in json.loads(row["tools"]))
    entry = QuestionEntry(row["question"], row["answer_path"], row["grounding"], row["leak_check"], row["latency_ms"],
                          row["intent"], tuple(json.loads(row["modules"])), tools, tuple(json.loads(row["failed_figures"])),
                          row["model"], bool(row["fallback_used"]), row["provider_error"])  # fmt: skip
    return LoggedQuestion(row["id"], row["created_at"], row["user_id"], entry, row["feedback"], row["feedback_reason"])


class QuestionLogRepository(TenantScopedRepository):
    def add(self, entry: QuestionEntry, *, user_id: str | None, retention_days: int) -> int:
        """Store one entry and delete this business's entries older than `retention_days`."""
        tools = [{"tool": t.tool, "arguments": t.arguments, "period": t.period, "start": t.start, "end": t.end} for t in entry.tools]
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO question_log (business_id, user_id, created_at, question, answer_path, intent, modules, tools, "
                "grounding, failed_figures, leak_check, latency_ms, model, fallback_used, provider_error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.business_id, user_id, utc_now(), entry.question, entry.answer_path, entry.intent,
                 json.dumps(list(entry.modules)), json.dumps(tools, ensure_ascii=False, default=str), entry.grounding,
                 json.dumps(list(entry.failed_figures), ensure_ascii=False), entry.leak_check, int(entry.latency_ms), entry.model,
                 int(entry.fallback_used), entry.provider_error),
            )  # fmt: skip
            conn.execute("DELETE FROM question_log WHERE business_id = ? AND created_at < ?",
                         (self.business_id, _cutoff(retention_days)))  # fmt: skip
            return int(cursor.lastrowid)

    def set_feedback(self, entry_id: int, user_id: str, feedback: str, reason: str = "") -> bool:
        """Thumbs up or down on the user's own entry; a later choice replaces an earlier one."""
        if feedback not in ("up", "down"):
            raise ValueError(tr("data.question_log.feedback_is_up_or_down"))
        reason = reason if feedback == "down" and reason in FEEDBACK_REASONS else ""
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE question_log SET feedback = ?, feedback_reason = ?, feedback_at = ? "
                "WHERE id = ? AND business_id = ? AND user_id = ?",
                (feedback, reason, utc_now(), entry_id, self.business_id, user_id),
            ).rowcount == 1  # fmt: skip

    def get(self, entry_id: int) -> LoggedQuestion | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM question_log WHERE id = ? AND business_id = ?", (entry_id, self.business_id)).fetchone()
        return _entry(row) if row else None

    def recent(self, limit: int = 50, *, feedback: str | None = None) -> list[LoggedQuestion]:
        sql = "SELECT * FROM question_log WHERE business_id = ?" + (" AND feedback = ?" if feedback else "") + " ORDER BY id DESC LIMIT ?"
        args = (self.business_id, *((feedback,) if feedback else ()), max(1, min(limit, 500)))
        with self._db.transaction() as conn:
            return [_entry(r) for r in conn.execute(sql, args).fetchall()]

    def summary(self) -> ActivitySummary:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT answer_path, grounding, feedback, feedback_reason FROM question_log WHERE business_id = ?",
                                (self.business_id,)).fetchall()  # fmt: skip
        down = [r["feedback_reason"] or "No reason given" for r in rows if r["feedback"] == "down"]
        return ActivitySummary(len(rows), dict(Counter(r["answer_path"] for r in rows)), sum(r["grounding"] == "rejected" for r in rows),
                               sum(r["feedback"] == "up" for r in rows), len(down), dict(Counter(down)))  # fmt: skip

    def delete_business_records(self, conn: sqlite3.Connection) -> int:
        """This business's entries, when the business itself is deleted."""
        return conn.execute("DELETE FROM question_log WHERE business_id = ?", (self.business_id,)).rowcount


def _cutoff(retention_days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=max(1, retention_days))).isoformat(timespec="seconds")


def delete_older_than(db: Database, retention_days: int) -> int:
    """Every business's entries older than `retention_days` (run when the app starts; each new entry also clears its
    own business's old ones)."""
    with db.transaction() as conn:
        return conn.execute("DELETE FROM question_log WHERE created_at < ?", (_cutoff(retention_days),)).rowcount


class NoticeRepository:
    """One-time notices a user has dismissed (per user, not per business)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def seen(self, user_id: str, notice: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("SELECT 1 FROM user_notices WHERE user_id = ? AND notice = ?", (user_id, notice)).fetchone() is not None

    def mark_seen(self, user_id: str, notice: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO user_notices (user_id, notice, seen_at) VALUES (?, ?, ?)", (user_id, notice, utc_now()))


__all__ = ["FEEDBACK_REASONS", "ActivitySummary", "LoggedQuestion", "LoggedTool", "NoticeRepository", "QuestionEntry",
           "QuestionLogRepository", "delete_older_than"]  # fmt: skip
