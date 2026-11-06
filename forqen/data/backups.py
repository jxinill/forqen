"""Database backups: consistent copies, rotation and restore.

* `backup_database` copies the database with SQLite's online backup API, which is safe while the app is running (the
  copy is one consistent moment even if someone saves while it runs), then checks the copy's integrity.
* `rotate` keeps the newest copy of each of the last KEEP_DAILY days that have a backup and the newest copy of each of
  the last KEEP_WEEKLY weeks; it removes the other backup copies. It counts days and weeks that have backups, not
  calendar days, so a business that stops using ForQen for a while still keeps its last copies. Rotation runs after
  every backup (the backup tool, the copy taken before a database update, and the demo reset tool).
* Only ForQen's own backup copies are rotated: forqen-backup-..., forqen-pre-migration-... and the demo reset tool's
  forqen-YYYYMMDD-HHMMSS.db. Any other file in the folder (a copy someone made by hand) is never touched.
* `restore_backup` writes a backup back as a database file, keeping the file it replaces as a backup first.
"""

from __future__ import annotations

from forqen.i18n import tr

import logging
import re
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from forqen.errors import ValidationError

from .database import guard_database_path

logger = logging.getLogger(__name__)

KEEP_DAILY = 7
KEEP_WEEKLY = 4
BACKUP_PREFIX = "forqen-backup-"
# ForQen's own backup copies, with the moment each was taken (from its name).
_NAMES = re.compile(r"^forqen-(?:backup-|pre-migration-v\d+-to-v\d+-|before-restore-)?(\d{8}-\d{6})\.db$")


@dataclass(frozen=True)
class Backup:
    path: Path
    taken: datetime

    @property
    def day(self) -> date:
        return self.taken.date()

    @property
    def week(self) -> tuple[int, int]:
        year, week, _ = self.taken.isocalendar()
        return year, week


def backups_in(folder: Path) -> list[Backup]:
    """ForQen's own backup copies in `folder`, newest first. Other files are ignored."""
    found = []
    for path in folder.glob("forqen-*.db") if folder.is_dir() else ():
        if match := _NAMES.match(path.name):
            found.append(Backup(path, datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")))
    return sorted(found, key=lambda b: (b.taken, b.path.name), reverse=True)


def plan_rotation(backups: list[Backup], *, keep_daily: int = KEEP_DAILY, keep_weekly: int = KEEP_WEEKLY) -> tuple[list[Backup], list[Backup]]:
    """(kept, removed): the newest copy of each of the last `keep_daily` days with a backup, and the newest copy of each
    of the last `keep_weekly` weeks with a backup. Everything else is removed."""
    newest = sorted(backups, key=lambda b: (b.taken, b.path.name), reverse=True)
    kept: dict[Path, Backup] = {}
    days: set[date] = set()
    weeks: set[tuple[int, int]] = set()
    for backup in newest:
        if backup.day not in days and len(days) < keep_daily:
            days.add(backup.day)
            kept[backup.path] = backup
        if backup.week not in weeks and len(weeks) < keep_weekly:
            weeks.add(backup.week)
            kept[backup.path] = backup
    return [b for b in newest if b.path in kept], [b for b in newest if b.path not in kept]


def rotate(folder: Path, *, keep_daily: int = KEEP_DAILY, keep_weekly: int = KEEP_WEEKLY, dry_run: bool = False) -> list[Path]:
    """Remove the backup copies the rotation does not keep. Returns the removed (or, with dry_run, removable) paths."""
    _, removed = plan_rotation(backups_in(folder), keep_daily=keep_daily, keep_weekly=keep_weekly)
    for backup in removed:
        if not dry_run:
            backup.path.unlink()
            logger.info("Rotation removed the backup %s", backup.path.name)
    return [b.path for b in removed]


def _copy(source: Path, target: Path) -> None:
    guard_database_path(source)
    guard_database_path(target)
    src, dst = sqlite3.connect(source, timeout=30), sqlite3.connect(target)
    try:
        src.backup(dst, pages=512)  # in steps, so the app can keep writing between them; the copy is still consistent
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if result != "ok":
        target.unlink(missing_ok=True)
        raise ValidationError(tr("data.backups.the_backup_copy_failed_its_integrity", result=result))


def backup_database(database: Path, folder: Path, *, now: datetime | None = None, prefix: str = BACKUP_PREFIX) -> Path:
    """A consistent copy of `database` in `folder`, named forqen-backup-YYYYMMDD-HHMMSS.db. Safe while the app runs."""
    if not Path(database).is_file():
        raise ValidationError(tr("data.backups.there_is_no_database_at", database=database))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{prefix}{(now or datetime.now()):%Y%m%d-%H%M%S}.db"
    if target.exists():
        raise ValidationError(tr("data.backups.the_backup_already_exists_try_again", name=target.name))
    _copy(Path(database), target)
    logger.info("Backed up the database to %s", target)
    return target


def restore_backup(backup: Path, database: Path, *, now: datetime | None = None) -> Path | None:
    """Write `backup` back as the database at `database`. The file it replaces (if any) is first copied next to the
    backups as forqen-before-restore-YYYYMMDD-HHMMSS.db; that copy's path is returned. Stop the app before restoring."""
    if not Path(backup).is_file():
        raise ValidationError(tr("data.backups.there_is_no_backup_at", backup=backup))
    check = sqlite3.connect(f"file:{Path(backup).as_posix()}?mode=ro", uri=True)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValidationError(tr("data.backups.is_damaged_choose_another_backup", name=Path(backup).name))
    finally:
        check.close()
    previous = None
    if Path(database).exists():
        previous = backup_database(database, Path(backup).parent, now=now, prefix="forqen-before-restore-")
    guard_database_path(database)
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm", "-journal"):  # leftovers of the replaced file would not match the restored one
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(backup, database)
    logger.warning("Restored %s from %s", database, backup)
    return previous


__all__ = ["BACKUP_PREFIX", "KEEP_DAILY", "KEEP_WEEKLY", "Backup", "backup_database", "backups_in", "plan_rotation",
           "restore_backup", "rotate"]  # fmt: skip
