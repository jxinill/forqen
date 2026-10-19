"""Backups: a consistent copy while the app runs, rotation (7 days and 4 weeks with a backup), restore, and the tool."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from forqen.data.backups import Backup, backup_database, backups_in, plan_rotation, restore_backup, rotate
from forqen.data.database import SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.errors import ValidationError


@pytest.fixture
def live(tmp_path) -> SQLiteDatabase:
    db = SQLiteDatabase(tmp_path / "data" / "forqen.db")
    db.migrate()
    seed_demo_data(db)
    return db


def live_ids(db: SQLiteDatabase) -> set[str]:
    with db.transaction() as conn:
        return {r[0] for r in conn.execute("SELECT id FROM businesses")}


def names(backups: list[Backup]) -> list[str]:
    return [b.path.name for b in backups]


def made(folder: Path, *stamps: str, prefix: str = "forqen-backup-") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for stamp in stamps:
        (folder / f"{prefix}{stamp}.db").write_bytes(b"x")


# ---------------------------------------------------------------------------------------------------- rotation


def test_rotation_keeps_seven_days_and_four_weeks_with_backups(tmp_path):
    start = datetime(2026, 8, 1, 2, 0)
    made(tmp_path, *[f"{start + timedelta(days=d):%Y%m%d-%H%M%S}" for d in range(60)])  # 60 daily backups
    made(tmp_path, "20260929-140000")  # a second backup on the newest day
    kept, removed = plan_rotation(backups_in(tmp_path))
    days = sorted({b.day for b in kept}, reverse=True)
    assert days[:7] == [(start + timedelta(days=59 - d)).date() for d in range(7)]  # the last seven days
    assert len({b.week for b in kept}) == 4 and len(kept) == 7 + 2  # four weeks: two of them are older than the 7 days
    assert "forqen-backup-20260929-020000.db" in names(removed)  # the newest of each day only (14:00 is kept)
    assert len(kept) + len(removed) == 61


def test_rotation_counts_days_with_backups_not_calendar_days(tmp_path):
    made(tmp_path, "20250101-020000", "20250301-020000", "20250601-020000")  # a business that rarely backs up
    kept, removed = plan_rotation(backups_in(tmp_path))
    assert len(kept) == 3 and removed == []  # a long quiet spell never empties the folder


def test_rotation_covers_every_kind_of_forqen_backup_and_nothing_else(tmp_path):
    made(tmp_path, "20260101-000000", "20260102-000000")
    made(tmp_path, "20260103-000000", prefix="forqen-pre-migration-v10-to-v11-")
    made(tmp_path, "20260104-000000", prefix="forqen-")  # the demo reset tool's copies
    made(tmp_path, "20260105-000000", prefix="forqen-before-restore-")
    by_hand = [tmp_path / "forqen-before-ai-platform-20261009-235537.db", tmp_path / "keep-forqen-20250101-000000.db",
               tmp_path / "forqen.db", tmp_path / "notes.txt"]  # fmt: skip
    for f in by_hand:
        f.write_bytes(b"mine")
    assert len(backups_in(tmp_path)) == 5
    removed = rotate(tmp_path, keep_daily=2, keep_weekly=1)
    assert sorted(p.name for p in removed) == ["forqen-backup-20260101-000000.db", "forqen-backup-20260102-000000.db",
                                               "forqen-pre-migration-v10-to-v11-20260103-000000.db"]  # fmt: skip
    assert all(f.read_bytes() == b"mine" for f in by_hand)


def test_a_dry_run_removes_nothing(tmp_path):
    made(tmp_path, *[f"202601{d:02d}-000000" for d in range(1, 30)])
    would = rotate(tmp_path, dry_run=True)
    assert would and all(p.exists() for p in would)


# ---------------------------------------------------------------------------------------------------- backup and restore


def test_a_backup_is_a_consistent_copy_taken_while_the_app_writes(live, tmp_path):
    stop = threading.Event()

    def app_keeps_writing():
        while not stop.is_set():
            with live.transaction() as conn:
                conn.execute("UPDATE businesses SET updated_at = ? WHERE id = 'biz_demo_traders'", (datetime.now().isoformat(),))

    writer = threading.Thread(target=app_keeps_writing)
    writer.start()
    try:
        copy = backup_database(live.path, tmp_path / "backups", now=datetime(2026, 10, 18, 2, 0))
    finally:
        stop.set()
        writer.join()
    assert copy.name == "forqen-backup-20261018-020000.db"
    with sqlite3.connect(copy) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0] == len(live_ids(live))
    with pytest.raises(ValidationError, match="already exists"):
        backup_database(live.path, tmp_path / "backups", now=datetime(2026, 10, 18, 2, 0))


def test_a_backup_restored_into_a_new_place_opens_and_has_the_data(live, tmp_path):
    copy = backup_database(live.path, tmp_path / "backups", now=datetime(2026, 10, 18, 2, 0))
    restored_path = tmp_path / "restored" / "forqen.db"
    assert restore_backup(copy, restored_path) is None  # nothing was there to keep
    restored = SQLiteDatabase(restored_path)
    assert restored.migrate() == live.schema_version()  # opens, and is already at the current schema
    with restored.transaction() as conn:
        assert {r[0] for r in conn.execute("SELECT id FROM businesses")} == live_ids(live) != set()


def test_restoring_keeps_the_database_it_replaces(live, tmp_path):
    backups = tmp_path / "backups"
    copy = backup_database(live.path, backups, now=datetime(2026, 10, 18, 2, 0))
    with live.transaction() as conn:
        conn.execute("UPDATE businesses SET name = 'Changed after the backup' WHERE id = 'biz_demo_traders'")
    previous = restore_backup(copy, live.path, now=datetime(2026, 10, 18, 9, 30))
    assert previous == backups / "forqen-before-restore-20261018-093000.db"
    with live.transaction() as conn:
        assert conn.execute("SELECT name FROM businesses WHERE id = 'biz_demo_traders'").fetchone()[0] != "Changed after the backup"
    with sqlite3.connect(previous) as conn:  # the replaced database is not lost
        assert conn.execute("SELECT name FROM businesses WHERE id = 'biz_demo_traders'").fetchone()[0] == "Changed after the backup"


def test_a_damaged_backup_is_not_restored(live, tmp_path):
    broken = tmp_path / "forqen-backup-20261018-020000.db"
    broken.write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
    with pytest.raises((ValidationError, sqlite3.DatabaseError)):
        restore_backup(broken, tmp_path / "x.db")
    assert not (tmp_path / "x.db").exists()


def test_the_tool_backs_up_rotates_and_restores(live, tmp_path, monkeypatch, capsys):
    import tools.backup_db as tool

    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(live.path))
    monkeypatch.setenv("FORQEN_BACKUP_KEEP_DAILY", "2")
    monkeypatch.setenv("FORQEN_BACKUP_KEEP_WEEKLY", "1")
    backups = live.path.parent / "backups"
    made(backups, "20260101-000000", "20260102-000000", "20260103-000000")
    assert tool.main(["--dry-run"]) == 0
    assert "remove  forqen-backup-20260101-000000.db" in capsys.readouterr().out and len(backups_in(backups)) == 3
    assert tool.main([]) == 0
    out = capsys.readouterr().out
    assert "Backed up" in out and "Rotation removed 2 older backup(s)" in out
    newest = backups_in(backups)[0].path
    assert tool.main(["--restore", str(newest)]) == 0
    assert "Restored" in capsys.readouterr().out and SQLiteDatabase(live.path).schema_version() > 0
