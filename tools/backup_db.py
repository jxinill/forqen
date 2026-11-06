"""Back up ForQen's database, safely, even while the app is running.

    python tools/backup_db.py                    # a timestamped copy in data/backups, then rotation
    python tools/backup_db.py --dry-run          # show what the rotation would remove; copy and remove nothing
    python tools/backup_db.py --no-rotate        # only make the copy
    python tools/backup_db.py --restore data/backups/forqen-backup-20261018-020000.db
                                                 # put a backup back (stop the app first; the current file is kept)

The copy uses SQLite's online backup API, so it is one consistent moment even if someone saves while it runs, and it is
checked with SQLite's integrity check before it is kept. Rotation keeps the newest copy of each of the last 7 days and of
each of the last 4 weeks that have a backup (FORQEN_BACKUP_KEEP_DAILY / FORQEN_BACKUP_KEEP_WEEKLY in .env); it removes
only ForQen's own backup copies, never a file someone put in the folder by hand.

To back up every day, schedule this command with Windows Task Scheduler (or cron), for example at 02:00.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forqen.config import load_settings  # noqa: E402
from forqen.data.backups import backup_database, backups_in, plan_rotation, restore_backup, rotate  # noqa: E402
from forqen.errors import ForqenError  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--to", type=Path, help="backup folder (default: data/backups next to the database)")
    parser.add_argument("--dry-run", action="store_true", help="show what rotation would remove; change nothing")
    parser.add_argument("--no-rotate", action="store_true", help="make the copy but remove nothing")
    parser.add_argument("--restore", type=Path, help="put this backup back as the database (stop the app first)")
    args = parser.parse_args(argv)

    settings = load_settings()
    database = Path(settings.database_path)
    folder = args.to or database.parent / "backups"
    keep = dict(keep_daily=settings.backup_keep_daily, keep_weekly=settings.backup_keep_weekly)
    try:
        if args.restore:
            previous = restore_backup(args.restore, database)
            print(f"Restored {database} from {args.restore}.")
            if previous:
                print(f"The database it replaced was kept as {previous}.")
            return 0
        if args.dry_run:
            kept, removed = plan_rotation(backups_in(folder), **keep)
            print(f"{len(kept)} backup(s) would be kept in {folder}:")
            for b in kept:
                print(f"  keep    {b.path.name}")
            for b in removed:
                print(f"  remove  {b.path.name}")
            print("Nothing was copied or removed (dry run).")
            return 0
        target = backup_database(database, folder)
        print(f"Backed up {database} to {target} ({target.stat().st_size / 1_048_576:.1f} MB).")
        if not args.no_rotate:
            removed = rotate(folder, **keep)
            print(f"Rotation removed {len(removed)} older backup(s)" + (": " + ", ".join(p.name for p in removed) if removed else "."))
    except ForqenError as exc:
        print(f"Backup failed: {exc.user_message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
