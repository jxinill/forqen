"""Replace the demo businesses' finance and sales data (and their customers and products) with fresh demo data.

Dry run by default: prints which businesses would change and how many rows would be deleted and
inserted, and changes nothing. Add --apply to make the change; a timestamped backup is written to
data/backups/ first. Only seeded demo businesses (Demo Traders, Demo Spice Kitchen, Demo New Shop)
are touched; if any of them cannot be positively identified as a demo business, it refuses.

Stop the Forqen app before applying.

    .\\.venv\\Scripts\\python.exe tools\\reset_demo_data.py            # dry run
    .\\.venv\\Scripts\\python.exe tools\\reset_demo_data.py --apply    # back up, then reset
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from forqen.config import load_settings  # noqa: E402
from forqen.demo_reset import ResetRefused, apply_reset, plan_reset  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="make the change (default: dry run only)")
    parser.add_argument("--database", type=Path, help="SQLite file (default: FORQEN_DATABASE_PATH or data/forqen.db)")
    parser.add_argument("--as-of", type=date.fromisoformat, default=None, help="last date of the demo data (default: today)")
    args = parser.parse_args(argv)

    settings = load_settings()
    database = args.database or settings.database_path
    as_of = args.as_of or date.today()
    try:
        plan = plan_reset(database, as_of)
        print(("APPLYING" if args.apply else "DRY RUN — nothing will be changed") + "\n")
        print(plan.describe())
        if not args.apply:
            print("\nRun again with --apply to back up the database and make these changes.")
            return 0
        backup = apply_reset(plan, settings, backup_dir=Path(database).parent / "backups")
    except ResetRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"\nBackup written to: {backup}")
    print("Done. The reset is recorded in each business's activity log.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
