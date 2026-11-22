"""Account storage: credentials, server-side sessions, invites, security events and team membership changes.

Identity-level tables (like users and memberships), not business-owned data, so not tenant-scoped repositories.
Secrets are never stored: sessions and invites keep only a SHA-256 of their token or code, and passwords only
their scrypt hash.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from forqen.models.identity import Role, User

from .database import Database, utc_now


@dataclass(frozen=True)
class Credentials:
    user: User
    password_hash: str | None
    must_change_password: bool
    failed_logins: int
    first_failed_at: str | None
    locked_until: str | None


@dataclass(frozen=True)
class SessionRow:
    user_id: str
    created_at: str
    last_active_at: str
    expires_at: str
    device: str = ""
    token_hash: str = ""  # stays on the server: never shown, never put in a page


@dataclass(frozen=True)
class ResetRow:
    token_hash: str
    user_id: str
    created_at: str
    expires_at: str
    used_at: str | None


@dataclass(frozen=True)
class InviteRow:
    id: str
    business_id: str
    role: Role
    created_by: str | None
    created_by_name: str
    created_at: str
    expires_at: str
    used_by: str | None
    used_at: str | None
    revoked_at: str | None


@dataclass(frozen=True)
class SecurityEvent:
    id: int
    user_id: str | None
    email: str
    event: str
    details: str
    created_at: str


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class AccountRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------ users and credentials

    def create_user(self, user: User, password_hash: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO users (id, email, display_name, created_at, password_hash, password_changed_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (user.id, user.email.lower(), user.display_name, utc_now(), password_hash, utc_now()),
            )

    def email_exists(self, email: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("SELECT 1 FROM users WHERE email = ?", (email.lower(),)).fetchone() is not None

    def credentials_by_email(self, email: str) -> Credentials | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()
        return _credentials(row) if row else None

    def credentials_by_id(self, user_id: str) -> Credentials | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _credentials(row) if row else None

    def set_language(self, user_id: str, language: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE users SET language = ? WHERE id = ?", (language, user_id))

    # ------------------------------------------------------------------ identities from other sign-in providers (Google)

    def identity_user(self, provider: str, subject: str) -> str | None:
        """The ForQen user linked to this provider's account (Google's "sub"), if any."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT user_id FROM user_identities WHERE provider = ? AND subject = ?", (provider, subject)).fetchone()
        return row["user_id"] if row else None

    def add_identity(self, provider: str, subject: str, user_id: str, email: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO user_identities (provider, subject, user_id, email, linked_at) VALUES (?, ?, ?, ?, ?)",
                         (provider, subject, user_id, email.lower(), utc_now()))  # fmt: skip

    def identities_of(self, user_id: str) -> list[tuple[str, str]]:
        """(provider, email) for every sign-in provider linked to this user."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT provider, email FROM user_identities WHERE user_id = ? ORDER BY provider", (user_id,)).fetchall()
        return [(r["provider"], r["email"]) for r in rows]

    def set_appearance(self, user_id: str, appearance: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE users SET appearance = ? WHERE id = ?", (appearance, user_id))

    def set_display_name(self, user_id: str, display_name: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (display_name, user_id))

    def set_password(self, user_id: str, password_hash: str, *, must_change: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, password_changed_at = ?, must_change_password = ?, failed_logins = 0, "
                "first_failed_at = NULL, locked_until = NULL WHERE id = ?",
                (password_hash, utc_now(), int(must_change), user_id),
            )

    def record_failure(self, user_id: str, failed_logins: int, first_failed_at: str | None, locked_until: str | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE users SET failed_logins = ?, first_failed_at = ?, locked_until = ? WHERE id = ?",
                         (failed_logins, first_failed_at, locked_until, user_id))  # fmt: skip

    def clear_failures(self, user_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE users SET failed_logins = 0, first_failed_at = NULL, locked_until = NULL WHERE id = ?",
                         (user_id,))  # fmt: skip

    # ------------------------------------------------------------------ sessions

    def create_session(self, token_hash: str, user_id: str, now: str, expires_at: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, last_active_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                         (token_hash, user_id, now, now, expires_at))  # fmt: skip

    def session(self, token_hash: str) -> SessionRow | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
        return _session(row) if row else None

    def set_session_device(self, token_hash: str, device: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE sessions SET device = ? WHERE token_hash = ?", (device[:60], token_hash))

    def sessions_list(self, user_id: str) -> list[SessionRow]:
        """Every live session of the user, most recently active first."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM sessions WHERE user_id = ? ORDER BY last_active_at DESC", (user_id,)).fetchall()
        return [_session(r) for r in rows]

    def touch_session(self, token_hash: str, now: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE sessions SET last_active_at = ? WHERE token_hash = ?", (now, token_hash))

    def delete_session(self, token_hash: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,)).rowcount > 0

    def delete_sessions_of(self, user_id: str, *, except_hash: str | None = None) -> int:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash IS NOT ?",
                                (user_id, except_hash)).rowcount  # fmt: skip

    def delete_expired_sessions(self, now: str, idle_cutoff: str) -> int:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM sessions WHERE expires_at <= ? OR last_active_at <= ?", (now, idle_cutoff)).rowcount

    # ------------------------------------------------------------------ profile photo, password changed

    def set_photo(self, user_id: str, file_name: str) -> str:
        """Store the new photo's file name; returns the old one (the caller deletes that file)."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT photo FROM users WHERE id = ?", (user_id,)).fetchone()
            conn.execute("UPDATE users SET photo = ? WHERE id = ?", (file_name, user_id))
        return row["photo"] if row else ""

    def photo(self, user_id: str) -> str:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT photo FROM users WHERE id = ?", (user_id,)).fetchone()
        return row["photo"] if row else ""

    def password_changed_at(self, user_id: str) -> str | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT password_changed_at FROM users WHERE id = ?", (user_id,)).fetchone()
        return row["password_changed_at"] if row else None

    # ------------------------------------------------------------------ password reset links

    def create_reset(self, token_hash: str, user_id: str, now: str, expires_at: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                         (token_hash, user_id, now, expires_at))  # fmt: skip

    def reset(self, token_hash: str) -> ResetRow | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM password_resets WHERE token_hash = ?", (token_hash,)).fetchone()
        return ResetRow(row["token_hash"], row["user_id"], row["created_at"], row["expires_at"], row["used_at"]) if row else None

    def use_reset(self, token_hash: str, now: str) -> bool:
        """Mark a link used; False if it was used already (single use, even when two tabs race)."""
        with self._db.transaction() as conn:
            return conn.execute("UPDATE password_resets SET used_at = ? WHERE token_hash = ? AND used_at IS NULL", (now, token_hash)).rowcount == 1

    def delete_resets_of(self, user_id: str) -> int:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,)).rowcount

    def delete_old_resets(self, before: str) -> int:
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM password_resets WHERE expires_at <= ?", (before,)).rowcount

    def events_of(self, user_id: str, since: str) -> list[SecurityEvent]:
        """This person's own sign-in events since `since` (successful and failed), newest first."""
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM security_events WHERE user_id = ? AND created_at >= ? ORDER BY id DESC LIMIT 100",
                                (user_id, since)).fetchall()  # fmt: skip
        return [SecurityEvent(r["id"], r["user_id"], r["email"], r["event"], r["details"], r["created_at"]) for r in rows]

    def sessions_of(self, user_id: str) -> int:
        with self._db.transaction() as conn:
            return conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (user_id,)).fetchone()[0]

    # ------------------------------------------------------------------ invites

    def create_invite(self, invite_id: str, code_hash: str, business_id: str, role: Role, created_by: str,
                      now: str, expires_at: str) -> None:  # fmt: skip
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO invites (id, code_hash, business_id, role, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (invite_id, code_hash, business_id, role.value, created_by, now, expires_at),
            )

    def invite_by_code(self, code_hash: str) -> InviteRow | None:
        with self._db.transaction() as conn:
            row = conn.execute(_INVITE_SELECT + " WHERE i.code_hash = ?", (code_hash,)).fetchone()
        return _invite(row) if row else None

    def invite(self, business_id: str, invite_id: str) -> InviteRow | None:
        with self._db.transaction() as conn:
            row = conn.execute(_INVITE_SELECT + " WHERE i.business_id = ? AND i.id = ?", (business_id, invite_id)).fetchone()
        return _invite(row) if row else None

    def pending_invites(self, business_id: str, now: str) -> list[InviteRow]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                _INVITE_SELECT + " WHERE i.business_id = ? AND i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > ? "
                "ORDER BY i.created_at DESC", (business_id, now)).fetchall()  # fmt: skip
        return [_invite(row) for row in rows]

    def use_invite(self, invite_id: str, user_id: str, now: str) -> bool:
        """Mark the invite used, only if it is still usable (single use, even with two people at once)."""
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE invites SET used_by = ?, used_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
                (user_id, now, invite_id, now),
            ).rowcount == 1

    def revoke_invite(self, business_id: str, invite_id: str, now: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE invites SET revoked_at = ? WHERE business_id = ? AND id = ? AND used_at IS NULL AND revoked_at IS NULL",
                (now, business_id, invite_id),
            ).rowcount == 1

    # ------------------------------------------------------------------ members of a business

    def members(self, business_id: str) -> list[tuple[User, Role]]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT u.id, u.email, u.display_name, m.role FROM memberships m JOIN users u ON u.id = m.user_id "
                "WHERE m.business_id = ? ORDER BY u.display_name", (business_id,)).fetchall()  # fmt: skip
        return [(User(r["id"], r["email"], r["display_name"]), Role(r["role"])) for r in rows]

    def owners(self, business_id: str) -> int:
        with self._db.transaction() as conn:
            return conn.execute("SELECT COUNT(*) FROM memberships WHERE business_id = ? AND role = ?",
                                (business_id, Role.OWNER.value)).fetchone()[0]  # fmt: skip

    def set_role(self, business_id: str, user_id: str, role: Role) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE memberships SET role = ? WHERE business_id = ? AND user_id = ?", (role.value, business_id, user_id))

    def remove_member(self, business_id: str, user_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM memberships WHERE business_id = ? AND user_id = ?", (business_id, user_id))

    # ------------------------------------------------------------------ security events (no business)

    def delete_invites_of_business(self, business_id: str, conn: sqlite3.Connection) -> int:
        return conn.execute("DELETE FROM invites WHERE business_id = ?", (business_id,)).rowcount

    def delete_user(self, user_id: str) -> bool:
        """The user row; their sessions, memberships and preferences go with it (ON DELETE CASCADE), and records they
        created keep no link to them (ON DELETE SET NULL)."""
        with self._db.transaction() as conn:
            return conn.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount == 1

    def businesses_of(self, user_id: str) -> list[tuple[str, str, Role, int, int]]:
        """(business id, name, role, owners, members) for every business the user belongs to."""
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT b.id, b.name, m.role, "
                "(SELECT COUNT(*) FROM memberships o WHERE o.business_id = b.id AND o.role = 'owner') AS owners, "
                "(SELECT COUNT(*) FROM memberships a WHERE a.business_id = b.id) AS members "
                "FROM memberships m JOIN businesses b ON b.id = m.business_id WHERE m.user_id = ? ORDER BY b.name",
                (user_id,),
            ).fetchall()  # fmt: skip
        return [(r["id"], r["name"], Role(r["role"]), r["owners"], r["members"]) for r in rows]

    def add_event(self, event: str, *, user_id: str | None = None, email: str = "", details: str = "") -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO security_events (user_id, email, event, details, created_at) VALUES (?, ?, ?, ?, ?)",
                         (user_id, email.lower(), event, details, utc_now()))  # fmt: skip

    def events(self, limit: int = 200) -> list[SecurityEvent]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM security_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [SecurityEvent(r["id"], r["user_id"], r["email"], r["event"], r["details"], r["created_at"]) for r in rows]


_INVITE_SELECT = (
    "SELECT i.*, COALESCE(u.display_name, '') AS created_by_name FROM invites i LEFT JOIN users u ON u.id = i.created_by"
)


def _credentials(row: sqlite3.Row) -> Credentials:
    return Credentials(User(row["id"], row["email"], row["display_name"], row["language"], row["appearance"]), row["password_hash"],
                       bool(row["must_change_password"]), row["failed_logins"], row["first_failed_at"], row["locked_until"])  # fmt: skip


def _session(row: sqlite3.Row) -> SessionRow:
    return SessionRow(row["user_id"], row["created_at"], row["last_active_at"], row["expires_at"], row["device"] if "device" in row.keys() else "",
                      row["token_hash"])  # fmt: skip


def _invite(row: sqlite3.Row) -> InviteRow:
    return InviteRow(row["id"], row["business_id"], Role(row["role"]), row["created_by"], row["created_by_name"],
                     row["created_at"], row["expires_at"], row["used_by"], row["used_at"], row["revoked_at"])  # fmt: skip


__all__ = ["AccountRepository", "Credentials", "InviteRow", "ResetRow", "SecurityEvent", "SessionRow", "iso"]
