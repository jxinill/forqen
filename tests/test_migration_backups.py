"""Automatic backups before migrating an existing database, with retention, never for test or temporary databases."""

import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

from forqen.app_factory import migration_backup_dir
from forqen.config import Environment, Settings
from forqen.data import database as dbmod
from forqen.data.database import MIGRATION_BACKUP_PREFIX, SQLiteDatabase
from forqen.data.seed import seed_demo_data

NEXT = dbmod.MIGRATIONS[-1][0] + 1


@pytest.fixture
def existing(tmp_path):
    """A database at the current schema that has data."""
    db = SQLiteDatabase(tmp_path / "forqen.db")
    db.migrate()
    seed_demo_data(db)
    return db


@pytest.fixture
def pending(monkeypatch):
    """Pretend a new release adds one more migration."""
    monkeypatch.setattr(dbmod, "MIGRATIONS", (*dbmod.MIGRATIONS, (NEXT, ("CREATE TABLE future_feature (id INTEGER)",))))


def test_backs_up_an_existing_database_before_migrating(existing, pending, tmp_path, caplog):
    backups = tmp_path / "backups"
    with caplog.at_level("WARNING"):
        assert existing.migrate(backup_dir=backups) == NEXT
    [copy] = backups.glob(f"{MIGRATION_BACKUP_PREFIX}*.db")
    assert copy.name.startswith(f"{MIGRATION_BACKUP_PREFIX}v{NEXT - 1}-to-v{NEXT}-")
    assert str(copy) in caplog.text
    with sqlite3.connect(copy) as conn:  # the copy is the database as it was before migrating
        assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == NEXT - 1
        assert conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0] > 0
    assert existing.migrate(backup_dir=backups) == NEXT  # nothing pending now: no second backup
    assert len(list(backups.glob("*.db"))) == 1


def test_the_backup_folder_is_rotated_and_other_files_are_never_touched(existing, pending, tmp_path):
    """After the copy, the folder's rotation runs (forqen/data/backups.py, tested in detail in tests/test_backups.py):
    the last 7 days and 4 weeks with a backup are kept, older copies of every kind go, files made by hand stay."""
    backups = tmp_path / "backups"
    backups.mkdir()
    for n in range(20):  # twenty older pre-migration and demo-reset backups, one a day in January
        name = f"{MIGRATION_BACKUP_PREFIX}v1-to-v2-202601{n + 10:02d}-000000.db" if n % 2 else f"forqen-202601{n + 10:02d}-000000.db"
        (backups / name).write_bytes(b"old")
    by_hand = [backups / "forqen-before-ai-platform-20261009-235537.db", backups / "my-copy.db"]
    for other in by_hand:
        other.write_bytes(b"keep me")

    made = existing.backup_before_migrating(backups, now=datetime(2026, 10, 12, 11, 0, 0))
    remaining = sorted(p.name for p in backups.glob("*.db"))
    # kept: the 2 files made by hand, the new copy, 6 more days (24-29 Jan), and 18 Jan (the newest of an older week)
    assert made.name in remaining and len(remaining) == 2 + 1 + 6 + 1
    assert "forqen-20260110-000000.db" not in remaining  # the oldest went
    assert all(o.exists() and o.read_bytes() == b"keep me" for o in by_hand)


def test_no_backup_for_new_empty_or_up_to_date_databases(tmp_path, pending):
    backups = tmp_path / "backups"
    fresh = SQLiteDatabase(tmp_path / "new.db")
    assert fresh.backup_before_migrating(backups) is None  # file does not exist yet
    fresh.migrate(backup_dir=backups)  # creates the schema; nothing to back up
    empty = SQLiteDatabase(tmp_path / "empty.db")
    with sqlite3.connect(empty.path) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        conn.execute("INSERT INTO schema_version VALUES (1)")
    assert empty.backup_before_migrating(backups) is None  # no businesses: no data to protect
    assert not backups.exists()


def test_never_backs_up_test_or_temporary_databases(tmp_path):
    assert migration_backup_dir(Settings(env=Environment.TEST, database_path=Path("C:/forqen/data/forqen.db"))) is None
    in_temp = Path(tempfile.gettempdir()) / "forqen-check" / "forqen.db"
    assert migration_backup_dir(Settings(env=Environment.DEVELOPMENT, database_path=in_temp)) is None
    real = Path.home() / "forqen-data" / "forqen.db"
    assert migration_backup_dir(Settings(env=Environment.DEVELOPMENT, database_path=real)) == real.resolve().parent / "backups"
