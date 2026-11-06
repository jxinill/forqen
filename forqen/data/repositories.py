"""Repositories: the only code that writes SQL.

Two kinds:
* Platform repositories (users, businesses, memberships) look records up by explicit id.
  Services call them only after an access check (see services/auth.py).
* Tenant-scoped repositories hold data that belongs to one business. They are bound to a
  single `business_id` at construction and every query filters on it, so code holding one
  cannot read or write another business's records.
"""

from __future__ import annotations

from forqen.i18n import tr


import sqlite3

from forqen.data.database import Database, utc_now
from forqen.errors import NotFoundError, ValidationError
from forqen.models.audit import AuditEntry
from forqen.models.business import BusinessProfile, BusinessProfileInput, BusinessType
from forqen.models.identity import Role, User


def _to_business(row: sqlite3.Row) -> BusinessProfile:
    return BusinessProfile(
        id=row["id"],
        name=row["name"],
        country_code=row["country_code"],
        currency_code=row["currency_code"],
        business_type=BusinessType(row["business_type"]),
        state=row["state"],
        city=row["city"],
        is_demo=bool(row["is_demo"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        is_sample=bool(row["is_sample"]),
        default_language=row["default_language"],
        ai_enabled=bool(row["ai_enabled"]),
        share_names=bool(row["share_names"]),
        fy_start_month=int(row["fy_start_month"]),
        setup_done=bool(row["setup_done"]),
        checklist_dismissed=bool(row["checklist_dismissed"]),
        upi_id=row["upi_id"] if "upi_id" in row.keys() else "",
        payee_name=row["payee_name"] if "payee_name" in row.keys() else "",
        **({k: row[k] for k in ("legal_name", "address", "gstin", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name",
                                "payment_terms_days", "invoice_notes", "invoice_prefix", "quotation_prefix")}
           if "legal_name" in row.keys() else {}),
    )  # fmt: skip


def _to_user(row: sqlite3.Row) -> User:
    return User(id=row["id"], email=row["email"], display_name=row["display_name"], language=row["language"], appearance=row["appearance"])


class UserRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, user: User) -> User:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO users (id, email, display_name, created_at) VALUES (?, ?, ?, ?)",
                (user.id, user.email.lower(), user.display_name, utc_now()),
            )
        return user

    def get(self, user_id: str) -> User:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise NotFoundError(tr("data.repositories.user_not_found"))
        return _to_user(row)

    def list_all(self) -> list[User]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY display_name").fetchall()
        return [_to_user(row) for row in rows]


class BusinessRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, business_id: str, data: BusinessProfileInput, *, is_demo: bool = False, is_sample: bool = False,
               setup_done: bool = True) -> BusinessProfile:  # fmt: skip
        """AI starts on only for the seeded demo businesses (development); every real or sample business starts with
        AI off until its Owner chooses otherwise."""
        clean = data.validated()
        now = utc_now()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO businesses (id, name, country_code, currency_code, business_type,
                                        state, city, is_demo, created_at, updated_at, is_sample, ai_enabled, setup_done)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    business_id, clean.name, clean.country_code, clean.currency_code,
                    str(clean.business_type), clean.state, clean.city, int(is_demo), now, now,
                    int(is_sample), int(is_demo), int(setup_done),
                ),
            )  # fmt: skip
        return self.get(business_id)

    def set_default_language(self, business_id: str, language: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE businesses SET default_language = ?, updated_at = ? WHERE id = ?", (language, utc_now(), business_id))

    def set_choices(self, business_id: str, *, ai_enabled: bool, share_names: bool, fy_start_month: int) -> None:
        if not 1 <= fy_start_month <= 12:
            raise ValidationError(tr("data.repositories.choose_the_month_the_financial_year"))
        with self._db.transaction() as conn:
            conn.execute("UPDATE businesses SET ai_enabled = ?, share_names = ?, fy_start_month = ?, updated_at = ? WHERE id = ?",
                         (int(ai_enabled), int(share_names), fy_start_month, utc_now(), business_id))  # fmt: skip

    def set_invoice_profile(self, business_id: str, profile) -> None:
        """`profile` is a validated forqen.models.business.InvoiceProfile."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE businesses SET legal_name = ?, address = ?, state = ?, gstin = ?, bank_account_name = ?, bank_account_number = ?, "
                "bank_ifsc = ?, bank_name = ?, payment_terms_days = ?, invoice_notes = ?, invoice_prefix = ?, quotation_prefix = ?, "
                "updated_at = ? WHERE id = ?",
                (profile.legal_name, profile.address, profile.state, profile.gstin, profile.bank_account_name, profile.bank_account_number,
                 profile.bank_ifsc, profile.bank_name, profile.payment_terms_days, profile.invoice_notes, profile.invoice_prefix,
                 profile.quotation_prefix, utc_now(), business_id),
            )  # fmt: skip

    def logo(self, business_id: str) -> bytes | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT image FROM business_logos WHERE business_id = ?", (business_id,)).fetchone()
        return bytes(row["image"]) if row else None

    def set_logo(self, business_id: str, image: bytes | None) -> None:
        with self._db.transaction() as conn:
            if image is None:
                conn.execute("DELETE FROM business_logos WHERE business_id = ?", (business_id,))
            else:
                conn.execute("INSERT INTO business_logos (business_id, image, updated_at) VALUES (?, ?, ?) ON CONFLICT (business_id) "
                             "DO UPDATE SET image = excluded.image, updated_at = excluded.updated_at", (business_id, image, utc_now()))  # fmt: skip

    def set_payment_details(self, business_id: str, *, upi_id: str, payee_name: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE businesses SET upi_id = ?, payee_name = ?, updated_at = ? WHERE id = ?",
                         (upi_id, payee_name, utc_now(), business_id))  # fmt: skip

    def mark_setup_done(self, business_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE businesses SET setup_done = 1, updated_at = ? WHERE id = ?", (utc_now(), business_id))

    def dismiss_checklist(self, business_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE businesses SET checklist_dismissed = 1, updated_at = ? WHERE id = ?", (utc_now(), business_id))

    def delete(self, business_id: str, conn: sqlite3.Connection) -> int:
        """The business row itself (its records are deleted first, by their owners)."""
        return conn.execute("DELETE FROM businesses WHERE id = ?", (business_id,)).rowcount

    def get(self, business_id: str) -> BusinessProfile:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM businesses WHERE id = ?", (business_id,)).fetchone()
        if row is None:
            raise NotFoundError(tr("data.repositories.business_not_found"))
        return _to_business(row)

    def update(self, business_id: str, data: BusinessProfileInput) -> BusinessProfile:
        clean = data.validated()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE businesses
                SET name = ?, country_code = ?, currency_code = ?, business_type = ?,
                    state = ?, city = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    clean.name, clean.country_code, clean.currency_code, str(clean.business_type),
                    clean.state, clean.city, utc_now(), business_id,
                ),
            )  # fmt: skip
        if cursor.rowcount == 0:
            raise NotFoundError(tr("data.repositories.business_not_found"))
        return self.get(business_id)

    def count(self) -> int:
        with self._db.transaction() as conn:
            return conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]

    def exists(self, business_id: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute("SELECT 1 FROM businesses WHERE id = ?", (business_id,)).fetchone() is not None


class MembershipRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, user_id: str, business_id: str, role: Role) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO memberships (user_id, business_id, role, created_at) VALUES (?, ?, ?, ?)",
                (user_id, business_id, str(role), utc_now()),
            )

    def get_role(self, user_id: str, business_id: str) -> Role | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT role FROM memberships WHERE user_id = ? AND business_id = ?",
                (user_id, business_id),
            ).fetchone()
        return Role(row["role"]) if row else None

    def delete_for_business(self, business_id: str, conn: sqlite3.Connection) -> int:
        return conn.execute("DELETE FROM memberships WHERE business_id = ?", (business_id,)).rowcount

    def most_recently_active_business(self, user_id: str) -> str | None:
        """The business where this user last did something (per the audit log), among their memberships."""
        with self._db.transaction() as conn:
            row = conn.execute(
                """
                SELECT a.business_id FROM audit_log a
                JOIN memberships m ON m.business_id = a.business_id AND m.user_id = a.user_id
                WHERE a.user_id = ?
                ORDER BY a.id DESC LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        return row["business_id"] if row else None

    def businesses_for_user(self, user_id: str) -> list[tuple[BusinessProfile, Role]]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT b.*, m.role AS member_role
                FROM memberships m JOIN businesses b ON b.id = m.business_id
                WHERE m.user_id = ?
                ORDER BY b.name
                """,
                (user_id,),
            ).fetchall()
        return [(_to_business(row), Role(row["member_role"])) for row in rows]


class UserPreferenceRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def forget_value(self, value: str, conn: sqlite3.Connection) -> int:
        """Remove every preference pointing at `value` (a deleted business id, e.g. the last business used)."""
        return conn.execute("DELETE FROM user_preferences WHERE pref_value = ?", (value,)).rowcount

    def get(self, user_id: str, key: str) -> str | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT pref_value FROM user_preferences WHERE user_id = ? AND pref_key = ?", (user_id, key)
            ).fetchone()
        return row["pref_value"] if row else None

    def set(self, user_id: str, key: str, value: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences (user_id, pref_key, pref_value, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT (user_id, pref_key) DO UPDATE SET pref_value = excluded.pref_value,
                    updated_at = excluded.updated_at
                """,
                (user_id, key, value, utc_now()),
            )


class TenantScopedRepository:
    """Base class for repositories of business-owned data.

    Subclasses must include `business_id = ?` (bound to `self.business_id`) in every query.
    Obtain instances through `BusinessContext`, which is only issued after an access check.
    """

    def __init__(self, db: Database, business_id: str) -> None:
        if not business_id:
            raise ValueError(tr("data.repositories.a_tenant_scoped_repository_requires_a"))
        self._db = db
        self.business_id = business_id


class MemberDirectory(TenantScopedRepository):
    """The business's app members as (user id, display name), for choosing who a task is assigned to. Read-only;
    managing members (roles, invites) stays with the accounts service and needs MEMBERS_MANAGE."""

    def members(self) -> list[tuple[str, str]]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT u.id, u.display_name FROM memberships m JOIN users u ON u.id = m.user_id "
                                "WHERE m.business_id = ? ORDER BY u.display_name", (self.business_id,)).fetchall()  # fmt: skip
        return [(r["id"], r["display_name"]) for r in rows]


class BusinessExportReader(TenantScopedRepository):
    """Read-only: every row of this business, table by table, for the Owner's data export."""

    def tables(self) -> list[str]:
        """Every table with a business_id column, in name order."""
        with self._db.transaction() as conn:
            names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                                "ORDER BY name")]  # fmt: skip
            return [t for t in names if any(c[1] == "business_id" for c in conn.execute(f"PRAGMA table_info({t})"))]

    def rows(self, table: str) -> tuple[list[str], list[tuple]]:
        if table not in self.tables():
            raise ValueError(tr("data.repositories.not_a_business_table", table=table))
        with self._db.transaction() as conn:
            cursor = conn.execute(f"SELECT * FROM {table} WHERE business_id = ? ORDER BY rowid", (self.business_id,))  # noqa: S608
            return [d[0] for d in cursor.description], [tuple(r) for r in cursor.fetchall()]

    def business(self) -> tuple[list[str], list[tuple]]:
        with self._db.transaction() as conn:
            cursor = conn.execute("SELECT * FROM businesses WHERE id = ?", (self.business_id,))
            return [d[0] for d in cursor.description], [tuple(r) for r in cursor.fetchall()]

    def members(self) -> tuple[list[str], list[tuple]]:
        with self._db.transaction() as conn:
            cursor = conn.execute("SELECT u.display_name AS name, u.email, m.role, m.created_at AS member_since FROM memberships m "
                                  "JOIN users u ON u.id = m.user_id WHERE m.business_id = ? ORDER BY u.display_name",
                                  (self.business_id,))  # fmt: skip
            return [d[0] for d in cursor.description], [tuple(r) for r in cursor.fetchall()]

    def remaining_rows(self) -> dict[str, int]:
        """Rows of this business left in each table (used to confirm a deletion was complete)."""
        counts = {}
        with self._db.transaction() as conn:
            for t in self.tables():
                counts[t] = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE business_id = ?", (self.business_id,)).fetchone()[0]  # noqa: S608
            counts["businesses"] = conn.execute("SELECT COUNT(*) FROM businesses WHERE id = ?", (self.business_id,)).fetchone()[0]
        return counts


class AuditLogRepository(TenantScopedRepository):
    def delete_all(self, conn: sqlite3.Connection) -> int:
        """This business's activity log, when the business itself is deleted."""
        return conn.execute("DELETE FROM audit_log WHERE business_id = ?", (self.business_id,)).rowcount

    def record(self, action: str, *, user_id: str | None = None, details: str = "") -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO audit_log (business_id, user_id, action, details, created_at) VALUES (?, ?, ?, ?, ?)",
                (self.business_id, user_id, action, details, utc_now()),
            )

    def since(self, day: str, actions: tuple[str, ...], limit: int = 5000) -> list[AuditEntry]:
        """Entries on or after a day for these actions, oldest first."""
        marks = ", ".join("?" for _ in actions)
        with self._db.transaction() as conn:
            rows = conn.execute(
                f"""
                SELECT a.*, u.display_name AS actor_name
                FROM audit_log a LEFT JOIN users u ON u.id = a.user_id
                WHERE a.business_id = ? AND a.created_at >= ? AND a.action IN ({marks})
                ORDER BY a.id LIMIT ?
                """,
                (self.business_id, day, *actions, limit),
            ).fetchall()
        return [AuditEntry(id=row["id"], business_id=row["business_id"], user_id=row["user_id"], action=row["action"], details=row["details"],
                           created_at=row["created_at"], actor_name=row["actor_name"]) for row in rows]  # fmt: skip

    def recent(self, limit: int = 10) -> list[AuditEntry]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT a.*, u.display_name AS actor_name
                FROM audit_log a LEFT JOIN users u ON u.id = a.user_id
                WHERE a.business_id = ?
                ORDER BY a.id DESC LIMIT ?
                """,
                (self.business_id, max(1, min(limit, 100))),
            ).fetchall()
        return [
            AuditEntry(
                id=row["id"],
                business_id=row["business_id"],
                user_id=row["user_id"],
                action=row["action"],
                details=row["details"],
                created_at=row["created_at"],
                actor_name=row["actor_name"],
            )
            for row in rows
        ]
