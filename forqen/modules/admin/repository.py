"""SQL for staff, tasks and reminders, always scoped to one business. Admin writes only its own admin_* tables; links
to customers, suppliers and products are read through the shared data layer."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date

from forqen.data.database import utc_now
from forqen.data.repositories import TenantScopedRepository

from .models import AdminDataState, LinkKind, Priority, Reminder, ReminderDraft, Repeat, Staff, StaffDraft, Status, Task, TaskDraft

ADMIN_TABLES = ("admin_tasks", "admin_reminders", "admin_staff")  # deletion order: tasks point at staff


def _d(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _staff(r: sqlite3.Row) -> Staff:
    return Staff(r["id"], r["name"], r["job_title"], r["phone"], _d(r["joined_on"]), bool(r["active"]), r["member_user_id"],
                 bool(r["is_demo"]), bool(r["not_on_payroll"]), r["language"])  # fmt: skip


def _task(r: sqlite3.Row) -> Task:
    return Task(r["id"], r["title"], r["notes"], r["assignee_staff_id"], r["assignee_user_id"], _d(r["due_date"]),
                Priority(r["priority"]), Status(r["status"]), _d(r["completed_on"]), r["completed_by_name"],
                LinkKind(r["link_kind"]) if r["link_kind"] else None, r["link_id"], r["created_by_name"], bool(r["is_demo"]))  # fmt: skip


def _reminder(r: sqlite3.Row) -> Reminder:
    return Reminder(r["id"], r["title"], r["notes"], date.fromisoformat(r["due_date"]), Repeat(r["repeat"]), r["repeat_day"],
                    _d(r["anchor_date"]), Status(r["status"]), _d(r["completed_on"]), r["completed_by_name"], r["series_id"],
                    bool(r["is_demo"]))  # fmt: skip


class AdminRepository(TenantScopedRepository):
    # ---------------------------------------------------------------- reads

    def data_state(self) -> AdminDataState:
        counts = {0: 0, 1: 0}
        with self._db.transaction() as conn:
            for table in ADMIN_TABLES:
                for is_demo, n in conn.execute(f"SELECT is_demo, COUNT(*) FROM {table} WHERE business_id = ? GROUP BY is_demo",  # noqa: S608
                                               (self.business_id,)):  # fmt: skip
                    counts[is_demo] += n
        return AdminDataState(counts[0], counts[1])

    def staff(self) -> list[Staff]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM admin_staff WHERE business_id = ? ORDER BY active DESC, name COLLATE NOCASE, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [_staff(r) for r in rows]

    def tasks(self) -> list[Task]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM admin_tasks WHERE business_id = ? ORDER BY due_date IS NULL, due_date, id",
                                (self.business_id,)).fetchall()  # fmt: skip
        return [_task(r) for r in rows]

    def task(self, task_id: int) -> Task | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM admin_tasks WHERE business_id = ? AND id = ?", (self.business_id, task_id)).fetchone()
        return _task(row) if row else None

    def reminders(self) -> list[Reminder]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM admin_reminders WHERE business_id = ? ORDER BY due_date, id", (self.business_id,)).fetchall()
        return [_reminder(r) for r in rows]

    def reminder(self, reminder_id: int) -> Reminder | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM admin_reminders WHERE business_id = ? AND id = ?",
                               (self.business_id, reminder_id)).fetchone()  # fmt: skip
        return _reminder(row) if row else None

    # ---------------------------------------------------------------- staff

    def add_staff(self, draft: StaffDraft, *, is_demo: bool = False, conn: sqlite3.Connection | None = None) -> int:
        now = utc_now()
        sql = ("INSERT INTO admin_staff (business_id, name, job_title, phone, joined_on, active, member_user_id, is_demo, "
               "created_at, updated_at, not_on_payroll, language) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        values = (self.business_id, draft.name, draft.job_title, draft.phone, draft.joined_on.isoformat() if draft.joined_on else None,
                  int(draft.active), draft.member_user_id, int(is_demo), now, now, int(draft.not_on_payroll), draft.language)  # fmt: skip
        return self._insert(sql, values, conn)

    def update_staff(self, staff_id: int, draft: StaffDraft) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE admin_staff SET name = ?, job_title = ?, phone = ?, joined_on = ?, active = ?, member_user_id = ?, "
                "not_on_payroll = ?, language = ?, updated_at = ? WHERE business_id = ? AND id = ?",
                (draft.name, draft.job_title, draft.phone, draft.joined_on.isoformat() if draft.joined_on else None,
                 int(draft.active), draft.member_user_id, int(draft.not_on_payroll), draft.language, utc_now(), self.business_id, staff_id),
            ).rowcount == 1  # fmt: skip

    def delete_staff(self, staff_id: int) -> bool:
        with self._db.transaction() as conn:  # their tasks stay, unassigned (ON DELETE SET NULL)
            return conn.execute("DELETE FROM admin_staff WHERE business_id = ? AND id = ?", (self.business_id, staff_id)).rowcount == 1

    # ---------------------------------------------------------------- tasks

    def add_task(self, draft: TaskDraft, *, created_by: tuple[str | None, str], status: Status = Status.OPEN,
                 completed: tuple[date, str | None, str] | None = None, is_demo: bool = False,
                 conn: sqlite3.Connection | None = None) -> int:  # fmt: skip
        now = utc_now()
        done_on, done_by_id, done_by_name = completed or (None, None, "")
        sql = ("INSERT INTO admin_tasks (business_id, title, notes, assignee_staff_id, assignee_user_id, due_date, priority, status, "
               "completed_on, completed_by_user_id, completed_by_name, link_kind, link_id, created_by_user_id, created_by_name, "
               "is_demo, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        values = (self.business_id, draft.title, draft.notes, draft.assignee_staff_id, draft.assignee_user_id,
                  draft.due_date.isoformat() if draft.due_date else None, draft.priority.value, status.value,
                  done_on.isoformat() if done_on else None, done_by_id, done_by_name,
                  draft.link_kind.value if draft.link_kind else None, draft.link_id, created_by[0], created_by[1], int(is_demo), now, now)  # fmt: skip
        return self._insert(sql, values, conn)

    def update_task(self, task_id: int, draft: TaskDraft) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE admin_tasks SET title = ?, notes = ?, assignee_staff_id = ?, assignee_user_id = ?, due_date = ?, "
                "priority = ?, link_kind = ?, link_id = ?, updated_at = ? WHERE business_id = ? AND id = ?",
                (draft.title, draft.notes, draft.assignee_staff_id, draft.assignee_user_id,
                 draft.due_date.isoformat() if draft.due_date else None, draft.priority.value,
                 draft.link_kind.value if draft.link_kind else None, draft.link_id, utc_now(), self.business_id, task_id),
            ).rowcount == 1  # fmt: skip

    def set_task_status(self, task_id: int, status: Status, *, on: date | None, by_user: str | None, by_name: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE admin_tasks SET status = ?, completed_on = ?, completed_by_user_id = ?, completed_by_name = ?, updated_at = ? "
                "WHERE business_id = ? AND id = ?",
                (status.value, on.isoformat() if on else None, by_user, by_name, utc_now(), self.business_id, task_id),
            ).rowcount == 1  # fmt: skip

    def delete_task(self, task_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM admin_tasks WHERE business_id = ? AND id = ?", (self.business_id, task_id)).rowcount == 1

    # ---------------------------------------------------------------- reminders

    def add_reminder(self, draft: ReminderDraft, *, repeat_day: int | None, anchor: date | None, series_id: int | None,
                     created_by_name: str, status: Status = Status.OPEN, completed: tuple[date, str] | None = None,
                     is_demo: bool = False, conn: sqlite3.Connection | None = None) -> int:  # fmt: skip
        now = utc_now()
        sql = ("INSERT INTO admin_reminders (business_id, title, notes, due_date, repeat, repeat_day, anchor_date, status, "
               "completed_on, completed_by_name, series_id, created_by_name, is_demo, created_at, updated_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")  # fmt: skip
        values = (self.business_id, draft.title, draft.notes, draft.due_date.isoformat(), draft.repeat.value, repeat_day,
                  anchor.isoformat() if anchor else None, status.value, completed[0].isoformat() if completed else None,
                  completed[1] if completed else "", series_id, created_by_name, int(is_demo), now, now)  # fmt: skip

        def run(c: sqlite3.Connection) -> int:
            new_id = int(c.execute(sql, values).lastrowid)
            if series_id is None and draft.repeat is not Repeat.NONE:  # the first occurrence names its series
                c.execute("UPDATE admin_reminders SET series_id = ? WHERE business_id = ? AND id = ?", (new_id, self.business_id, new_id))
            return new_id

        if conn is not None:
            return run(conn)
        with self._db.transaction() as c:
            return run(c)

    def update_reminder(self, reminder_id: int, draft: ReminderDraft, *, repeat_day: int | None, anchor: date | None) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE admin_reminders SET title = ?, notes = ?, due_date = ?, repeat = ?, repeat_day = ?, anchor_date = ?, "
                "updated_at = ? WHERE business_id = ? AND id = ?",
                (draft.title, draft.notes, draft.due_date.isoformat(), draft.repeat.value, repeat_day,
                 anchor.isoformat() if anchor else None, utc_now(), self.business_id, reminder_id),
            ).rowcount == 1  # fmt: skip

    def complete_reminder(self, reminder_id: int, *, on: date, by_name: str, conn: sqlite3.Connection) -> bool:
        return conn.execute(
            "UPDATE admin_reminders SET status = 'done', completed_on = ?, completed_by_name = ?, updated_at = ? "
            "WHERE business_id = ? AND id = ? AND status = 'open'",
            (on.isoformat(), by_name, utc_now(), self.business_id, reminder_id),
        ).rowcount == 1  # fmt: skip

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM admin_reminders WHERE business_id = ? AND id = ?",
                                (self.business_id, reminder_id)).rowcount == 1  # fmt: skip

    # ---------------------------------------------------------------- whole-business removal (demo reset / remove demo)

    def delete_business_records(self, conn: sqlite3.Connection) -> int:
        return sum(conn.execute(f"DELETE FROM {t} WHERE business_id = ?", (self.business_id,)).rowcount for t in ADMIN_TABLES)  # noqa: S608

    def delete_demo_data(self, conn: sqlite3.Connection) -> int:
        return sum(conn.execute(f"DELETE FROM {t} WHERE business_id = ? AND is_demo = 1", (self.business_id,)).rowcount  # noqa: S608
                   for t in ADMIN_TABLES)  # fmt: skip

    # ---------------------------------------------------------------- helpers

    def transaction(self):
        """One transaction for several writes (completing a reminder and adding its next occurrence; demo data)."""
        return self._db.transaction()

    def _insert(self, sql: str, values: Sequence, conn: sqlite3.Connection | None) -> int:
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with self._db.transaction() as c:
            return int(c.execute(sql, values).lastrowid)


__all__ = ["ADMIN_TABLES", "AdminRepository"]
