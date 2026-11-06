"""Reset an account's password on the server, for example an Owner who is locked out.

Run it on the machine where ForQen's database lives (it opens the database directly; it cannot be used remotely):

    .\\.venv\\Scripts\\python.exe tools\\reset_password.py --email owner@example.com

It shows the account, asks you to type RESET to confirm, then prints a one-time password. The person signs in with it
and must choose a new password straight away. All of that account's sessions end, and a lock after failed sign-ins is
cleared. The reset is recorded (without the password) in the security events. Staff and Viewer passwords are reset by
an Owner on the Members page instead.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CONFIRM_WORD = "RESET"


def main(argv: list[str] | None = None, *, ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> int:
    parser = argparse.ArgumentParser(description="Reset a ForQen account's password (run on the server).")
    parser.add_argument("--email", required=True, help="the account's email address")
    args = parser.parse_args(argv)

    from forqen.app_factory import migration_backup_dir
    from forqen.config import load_settings
    from forqen.data.accounts import AccountRepository
    from forqen.data.database import SQLiteDatabase
    from forqen.errors import ForqenError
    from forqen.services.accounts import AccountService, normalise_email

    settings = load_settings()
    db = SQLiteDatabase(settings.database_path)
    db.migrate(backup_dir=migration_backup_dir(settings))
    found = AccountRepository(db).credentials_by_email(normalise_email(args.email))
    if found is None:
        say(f"No account has the email {normalise_email(args.email)}. Nothing was changed.")
        return 1
    say(f"Database: {settings.database_path}")
    say(f"Account:  {found.user.display_name} <{found.user.email}>")
    say("This replaces the password with a one-time password, signs the account out everywhere and clears any lock.")
    if ask(f"Type {CONFIRM_WORD} to continue: ").strip() != CONFIRM_WORD:
        say("Cancelled. Nothing was changed.")
        return 2
    try:
        temporary = AccountService(db, settings).reset_password_from_server(found.user.email)
    except ForqenError as exc:
        say(f"Could not reset the password: {exc.user_message}")
        return 1
    say("")
    say(f"One-time password: {temporary}")
    say("Give it to the person directly. It is shown only now; they must choose a new password when they sign in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
