"""Use cases for the assistant question log (forqen/data/question_log.py).

Any member who can ask the assistant records their own questions and gives feedback on their own answers. Only an
Owner (DATA_CONTROL) sees the business's log. Entries are deleted after `retention_days`.
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.data.database import Database
from forqen.data.question_log import (
    FEEDBACK_REASONS,
    ActivitySummary,
    LoggedQuestion,
    NoticeRepository,
    QuestionEntry,
    QuestionLogRepository,
    delete_older_than,
)
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext, Principal

LOG_NOTICE = "assistant_question_log"  # the one-time notice on the Assistant page


class QuestionLogService:
    def __init__(self, db: Database, retention_days: int = 180) -> None:
        self._db = db
        self.retention_days = retention_days

    def purge_expired(self) -> int:
        return delete_older_than(self._db, self.retention_days)

    def record(self, ctx: BusinessContext, entry: QuestionEntry) -> int:
        """Store one question this member asked (the entry must already be redacted)."""
        return ctx.repository(QuestionLogRepository).add(entry, user_id=ctx.principal.user.id, retention_days=self.retention_days)

    def feedback(self, ctx: BusinessContext, entry_id: int, value: str, reason: str = "") -> None:
        """Thumbs up or down on one of the member's own answers."""
        if value not in ("up", "down"):
            raise ValidationError(tr("services.question_log.choose_thumbs_up_or_thumbs_down"))
        if reason and reason not in FEEDBACK_REASONS:
            raise ValidationError(tr("services.question_log.choose_one_of_the_listed_reasons"))
        if not ctx.repository(QuestionLogRepository).set_feedback(entry_id, ctx.principal.user.id, value, reason):
            raise NotFoundError(tr("services.question_log.that_answer_is_no_longer_in"))

    def summary(self, ctx: BusinessContext) -> ActivitySummary:
        ctx.require(Permission.DATA_CONTROL)
        return ctx.repository(QuestionLogRepository).summary()

    def thumbs_down(self, ctx: BusinessContext, limit: int = 50) -> list[LoggedQuestion]:
        ctx.require(Permission.DATA_CONTROL)
        return ctx.repository(QuestionLogRepository).recent(limit, feedback="down")

    def notice_seen(self, principal: Principal) -> bool:
        return NoticeRepository(self._db).seen(principal.user.id, LOG_NOTICE)

    def dismiss_notice(self, principal: Principal) -> None:
        NoticeRepository(self._db).mark_seen(principal.user.id, LOG_NOTICE)


__all__ = ["FEEDBACK_REASONS", "LOG_NOTICE", "QuestionLogService"]
