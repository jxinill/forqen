"""Real accounts: sign-up, sign-in, server-side sessions, invites, team members and password resets.

* Users are identified by email (stored lower-case) and sign in with a password (forqen/services/security/passwords.py).
* After 5 failed sign-ins within 15 minutes an account is locked for 15 minutes. Every failure, for any reason (unknown
  email, wrong password, locked account), gets the same message, so it never reveals whether an email exists.
* Sessions are server-side: a random token from `secrets` is handed to the browser tab; only its SHA-256 is stored.
  A session ends after the idle timeout (default 2 hours without activity) or the absolute expiry (default 7 days),
  on logout, and when the user changes their password (their other sessions). Each sign-in gets a new token.
* Invites: an Owner creates a single-use code for a role, valid for 7 days, stored only as a hash; it can be revoked.
* Only Owners manage members (Permission.MEMBERS_MANAGE). A business always keeps at least one Owner.
* Events are recorded without secrets: sign-in events in `security_events`, business events in the audit log.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from forqen.config import AuthMode, Settings
from forqen.data.accounts import AccountRepository, InviteRow, iso
from forqen.data.database import Database, new_id
from forqen.data.repositories import AuditLogRepository, BusinessRepository, MembershipRepository
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput
from forqen.models.identity import Permission, Role, User

from .auth import BusinessContext, Principal
from .security.passwords import (
    PRODUCTION,
    ScryptParams,
    burn_time,
    check_password_rules,
    hash_password,
    needs_rehash,
    temporary_password,
    verify_password,
)

logger = logging.getLogger(__name__)

MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_DURATION = timedelta(minutes=15)
INVITE_LIFETIME = timedelta(days=7)
SIGN_IN_FAILED = ("That email and password do not match, or the account is temporarily locked after too many attempts. "
                  "Check them and try again in a few minutes. If you have forgotten your password, ask the Owner of your "
                  "business to reset it.")  # fmt: skip
INVITE_INVALID = "That invite code is not valid: it may be mistyped, used, revoked or expired. Ask the Owner for a new one."
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, easy to read out


@dataclass(frozen=True)
class SignedIn:
    token: str  # give this to the browser tab only; it is never stored or logged
    principal: Principal
    must_change_password: bool


@dataclass(frozen=True)
class Invite:
    id: str
    role: Role
    created_by: str
    created_at: datetime
    expires_at: datetime


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def normalise_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


TOO_MANY_SIGN_INS = "Too many sign-in attempts on this Forqen right now. Wait a minute and try again."
TOO_MANY_SIGN_UPS = "Too many new accounts were created on this Forqen in the last hour. Try again later."


class RateLimit:
    """At most `limit` events in any `window` (a sliding window, in memory)."""

    def __init__(self, limit: int, window: timedelta) -> None:
        self.limit, self.window = limit, window
        self._times: deque[datetime] = deque()
        self._lock = threading.Lock()

    def allow(self, now: datetime) -> bool:
        with self._lock:
            while self._times and now - self._times[0] >= self.window:
                self._times.popleft()
            if len(self._times) >= self.limit:
                return False
            self._times.append(now)
            return True


class AccountService:
    def __init__(self, db: Database, settings: Settings, *, params: ScryptParams = PRODUCTION,
                 clock: Callable[[], datetime] | None = None) -> None:  # fmt: skip
        self._db = db
        self._repo = AccountRepository(db)
        self._businesses = BusinessRepository(db)
        self._memberships = MembershipRepository(db)
        self._params = params
        self._clock = clock or (lambda: datetime.now(UTC))
        self.idle_timeout = timedelta(minutes=settings.session_idle_minutes)
        self.max_age = timedelta(days=settings.session_max_days)
        # App-wide limits (one app process serves everyone, so these windows see every attempt; they restart with the app).
        self._sign_ins = RateLimit(settings.sign_in_attempts_per_minute, timedelta(minutes=1))
        self._sign_ups = RateLimit(settings.sign_ups_per_hour, timedelta(hours=1))

    def _limit(self, window: RateLimit, kind: str, message: str) -> None:
        if not window.allow(self._clock()):
            self._repo.add_event("rate_limited", details=kind)
            raise PermissionDeniedError(message)

    # ------------------------------------------------------------------ sign-up and sign-in

    def sign_up(self, email: str, display_name: str, password: str, *, business: BusinessProfileInput | None = None,
                invite_code: str = "") -> SignedIn:  # fmt: skip
        """Create an account, then either a first business (the user is its Owner) or join one with an invite."""
        self._limit(self._sign_ups, "sign-up", TOO_MANY_SIGN_UPS)
        email, display_name = normalise_email(email), " ".join((display_name or "").split())
        if not EMAIL.match(email):
            raise ValidationError("Enter a valid email address.")
        if not 1 <= len(display_name) <= 80:
            raise ValidationError("Enter your name (up to 80 characters).")
        check_password_rules(password, email)
        if business is None and not invite_code.strip():
            raise ValidationError("Name your business, or enter an invite code to join one.")
        profile = business.validated() if business is not None else None
        invite = self._usable_invite(invite_code) if profile is None else None
        if self._repo.email_exists(email):
            raise ValidationError("An account with this email already exists. Sign in instead.")
        user = User(new_id("usr"), email, display_name)
        self._repo.create_user(user, hash_password(password, self._params))
        self._repo.add_event("signup", user_id=user.id)
        if profile is not None:
            business_id = new_id("biz")
            self._businesses.create(business_id, profile, setup_done=False)  # the Owner finishes setup on first sign-in
            self._memberships.add(user.id, business_id, Role.OWNER)
            AuditLogRepository(self._db, business_id).record("business.created", user_id=user.id,
                                                             details=f"{display_name} signed up and created {profile.name}.")  # fmt: skip
        else:
            self._join(user, invite)
        self._repo.add_event("login_success", user_id=user.id, details="signed in at signup")  # signup starts a session
        return self._start_session(user, must_change=False)

    def sign_in(self, email: str, password: str) -> SignedIn:
        self._limit(self._sign_ins, "sign-in", TOO_MANY_SIGN_INS)  # before any password work
        email = normalise_email(email)
        now = self._clock()
        found = self._repo.credentials_by_email(email)
        if found is None or not found.password_hash:
            burn_time(self._params)  # the same time as a real check, so timing does not reveal the email exists
            self._repo.add_event("login_failure", email=email, details="unknown account")
            raise PermissionDeniedError(SIGN_IN_FAILED)
        if found.locked_until and datetime.fromisoformat(found.locked_until) > now:
            burn_time(self._params)
            self._repo.add_event("login_failure", user_id=found.user.id, details="account locked")
            raise PermissionDeniedError(SIGN_IN_FAILED)
        if not verify_password(password, found.password_hash):
            self._failed(found, now)
            raise PermissionDeniedError(SIGN_IN_FAILED)
        self._repo.clear_failures(found.user.id)
        if needs_rehash(found.password_hash, self._params):
            self._repo.set_password(found.user.id, hash_password(password, self._params), must_change=found.must_change_password)
        self._repo.add_event("login_success", user_id=found.user.id)
        return self._start_session(found.user, must_change=found.must_change_password)

    def check_password(self, principal: Principal, password: str) -> bool:
        """Re-confirm the signed-in user's password before a destructive step (deleting their account). A wrong password
        counts as a failed sign-in, so it is rate limited like one."""
        found = self._repo.credentials_by_id(principal.user.id)
        if found is None or not found.password_hash:
            burn_time(self._params)
            return False
        if verify_password(password, found.password_hash):
            return True
        self._failed(found, self._clock())
        return False

    def _failed(self, found, now: datetime) -> None:
        first = datetime.fromisoformat(found.first_failed_at) if found.first_failed_at else None
        if first is None or now - first > FAILURE_WINDOW:
            count, first = 1, now
        else:
            count = found.failed_logins + 1
        self._repo.add_event("login_failure", user_id=found.user.id, details="wrong password")
        if count >= MAX_FAILURES:
            self._repo.record_failure(found.user.id, 0, None, iso(now + LOCK_DURATION))
            self._repo.add_event("lockout", user_id=found.user.id,
                                 details=f"locked for {int(LOCK_DURATION.total_seconds() // 60)} minutes after {count} failed sign-ins")  # fmt: skip
        else:
            self._repo.record_failure(found.user.id, count, iso(first), None)

    def _start_session(self, user: User, *, must_change: bool) -> SignedIn:
        now = self._clock()
        self._cleanup(now)
        token = secrets.token_urlsafe(32)
        self._repo.create_session(_hash(token), user.id, iso(now), iso(now + self.max_age))
        return SignedIn(token, Principal(user=user, authenticated=True, auth_mode=AuthMode.PASSWORD), must_change)

    # ------------------------------------------------------------------ sessions

    def principal_for(self, token: str | None) -> Principal | None:
        """The signed-in user for a session token, or None if it is unknown, idle too long or expired."""
        if not token:
            return None
        now = self._clock()
        self._cleanup(now)
        session = self._repo.session(_hash(token))
        if session is None:
            return None
        self._repo.touch_session(_hash(token), iso(now))
        found = self._repo.credentials_by_id(session.user_id)
        if found is None:
            return None
        return Principal(user=found.user, authenticated=True, auth_mode=AuthMode.PASSWORD)

    def must_change_password(self, principal: Principal) -> bool:
        found = self._repo.credentials_by_id(principal.user.id)
        return bool(found and found.must_change_password)

    def sign_out(self, token: str | None) -> None:
        if token:
            session = self._repo.session(_hash(token))
            if self._repo.delete_session(_hash(token)) and session:
                self._repo.add_event("logout", user_id=session.user_id)

    def _cleanup(self, now: datetime) -> None:
        self._repo.delete_expired_sessions(iso(now), iso(now - self.idle_timeout))

    def rename(self, principal: Principal, display_name: str) -> str:
        """Change the signed-in user's own name. Returns the cleaned name."""
        name = " ".join((display_name or "").split())
        if not 1 <= len(name) <= 80:
            raise ValidationError("Enter your name (up to 80 characters).")
        self._repo.set_display_name(principal.user.id, name)
        self._repo.add_event("name_changed", user_id=principal.user.id)
        return name

    # ------------------------------------------------------------------ passwords

    def change_password(self, principal: Principal, current: str, new: str, token: str | None) -> None:
        """Change the user's own password. Ends every other session of theirs; this one stays signed in."""
        found = self._repo.credentials_by_id(principal.user.id)
        if found is None or not verify_password(current, found.password_hash):
            raise PermissionDeniedError("Your current password is not correct.")
        check_password_rules(new, found.user.email)
        if verify_password(new, found.password_hash):
            raise ValidationError("Choose a password different from your current one.")
        self._repo.set_password(found.user.id, hash_password(new, self._params), must_change=False)
        ended = self._repo.delete_sessions_of(found.user.id, except_hash=_hash(token) if token else None)
        self._repo.add_event("password_change", user_id=found.user.id, details=f"{ended} other session(s) ended")

    def reset_member_password(self, ctx: BusinessContext, user_id: str) -> str:
        """An Owner resets a non-Owner member's password. Returns a one-time temporary password (show it once) that
        must be changed at the next sign-in. Ends all of that member's sessions."""
        ctx.require(Permission.MEMBERS_MANAGE)
        role = self._memberships.get_role(user_id, ctx.business.id)
        if role is None:
            raise PermissionDeniedError("That person is not a member of this business.")
        if role is Role.OWNER:
            raise PermissionDeniedError("An Owner's password cannot be reset here. A locked-out Owner uses the "
                                        "tools/reset_password.py command on the server.")  # fmt: skip
        member = self._repo.credentials_by_id(user_id)
        temporary = temporary_password()
        self._repo.set_password(user_id, hash_password(temporary, self._params), must_change=True)
        self._repo.delete_sessions_of(user_id)
        self._repo.add_event("password_reset", user_id=user_id, details=f"by Owner {ctx.principal.user.display_name}")
        ctx.audit_log().record("member.password_reset", user_id=ctx.principal.user.id,
                               details=f"Temporary password issued for {member.user.display_name}; they must change it at next sign-in.")  # fmt: skip
        return temporary

    def reset_password_from_server(self, email: str) -> str:
        """For tools/reset_password.py only (run on the server): reset any account, e.g. a locked-out Owner."""
        found = self._repo.credentials_by_email(normalise_email(email))
        if found is None:
            raise ValidationError("No account has that email address.")
        temporary = temporary_password()
        self._repo.set_password(found.user.id, hash_password(temporary, self._params), must_change=True)
        self._repo.delete_sessions_of(found.user.id)
        self._repo.add_event("password_reset", user_id=found.user.id, details="by the server reset tool")
        return temporary

    # ------------------------------------------------------------------ invites

    def create_invite(self, ctx: BusinessContext, role: Role) -> tuple[Invite, str]:
        """A single-use invite for `role`, valid for 7 days. Returns it with the code: show the code once."""
        ctx.require(Permission.MEMBERS_MANAGE)
        now = self._clock()
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))  # about 60 bits
        code = f"FQ-{raw[:4]}-{raw[4:8]}-{raw[8:]}"
        invite_id = new_id("inv")
        expires = now + INVITE_LIFETIME
        self._repo.create_invite(invite_id, _hash(normalise_code(code)), ctx.business.id, role, ctx.principal.user.id,
                                 iso(now), iso(expires))  # fmt: skip
        ctx.audit_log().record("invite.created", user_id=ctx.principal.user.id,
                               details=f"Invite for the {role.label} role, valid until {expires:%d %b %Y}.")  # fmt: skip
        return Invite(invite_id, role, ctx.principal.user.display_name, now, expires), code

    @staticmethod
    def share_message(business_name: str, code: str, role: Role, expires_at: datetime) -> str:
        """A ready-to-copy message for WhatsApp."""
        return (f"You're invited to join {business_name} on Forqen as {role.label}. Sign up (or sign in) and enter this "
                f"invite code: {code}. It works once and expires on {expires_at:%d %b %Y}.")  # fmt: skip

    def pending_invites(self, ctx: BusinessContext) -> list[Invite]:
        ctx.require(Permission.MEMBERS_MANAGE)
        return [_to_invite(row) for row in self._repo.pending_invites(ctx.business.id, iso(self._clock()))]

    def revoke_invite(self, ctx: BusinessContext, invite_id: str) -> None:
        ctx.require(Permission.MEMBERS_MANAGE)
        row = self._repo.invite(ctx.business.id, invite_id)
        if row is None or not self._repo.revoke_invite(ctx.business.id, invite_id, iso(self._clock())):
            raise ValidationError("That invite is no longer pending.")
        ctx.audit_log().record("invite.revoked", user_id=ctx.principal.user.id, details=f"Invite for the {row.role.label} role revoked.")

    def join_with_invite(self, principal: Principal, code: str) -> str:
        """Add the signed-in user to the invite's business. Returns the business id."""
        invite = self._usable_invite(code)
        self._join(principal.user, invite)
        return invite.business_id

    def _usable_invite(self, code: str) -> InviteRow:
        row = self._repo.invite_by_code(_hash(normalise_code(code)))
        now = iso(self._clock())
        if row is None or row.used_at or row.revoked_at or row.expires_at <= now:
            raise ValidationError(INVITE_INVALID)
        return row

    def _join(self, user: User, invite: InviteRow) -> None:
        if self._memberships.get_role(user.id, invite.business_id) is not None:
            raise ValidationError("You are already a member of that business.")
        if not self._repo.use_invite(invite.id, user.id, iso(self._clock())):
            raise ValidationError(INVITE_INVALID)
        self._memberships.add(user.id, invite.business_id, invite.role)
        AuditLogRepository(self._db, invite.business_id).record(
            "invite.used", user_id=user.id, details=f"{user.display_name} joined as {invite.role.label} with an invite.")
        self._repo.add_event("invite_used", user_id=user.id, details=f"joined {invite.business_id} as {invite.role.value}")

    # ------------------------------------------------------------------ members

    def owner_count(self, ctx: BusinessContext) -> int:
        """How many Owners the business has (any member may know, to see whether they can leave)."""
        return self._repo.owners(ctx.business.id)

    def members(self, ctx: BusinessContext) -> list[tuple[User, Role]]:
        ctx.require(Permission.MEMBERS_MANAGE)
        return self._repo.members(ctx.business.id)

    def change_role(self, ctx: BusinessContext, user_id: str, role: Role) -> None:
        ctx.require(Permission.MEMBERS_MANAGE)
        current = self._member_role(ctx, user_id)
        if current is role:
            return
        if current is Role.OWNER and self._repo.owners(ctx.business.id) <= 1:
            raise ValidationError("A business must keep at least one Owner. Make someone else an Owner first.")
        self._repo.set_role(ctx.business.id, user_id, role)
        name = self._name(user_id)
        ctx.audit_log().record("member.role_changed", user_id=ctx.principal.user.id,
                               details=f"{name}: {current.label} → {role.label}.")  # fmt: skip

    def remove_member(self, ctx: BusinessContext, user_id: str) -> None:
        ctx.require(Permission.MEMBERS_MANAGE)
        current = self._member_role(ctx, user_id)
        if current is Role.OWNER and self._repo.owners(ctx.business.id) <= 1:
            raise ValidationError("A business must keep at least one Owner. Make someone else an Owner first.")
        name = self._name(user_id)
        self._repo.remove_member(ctx.business.id, user_id)
        ctx.audit_log().record("member.removed", user_id=ctx.principal.user.id, details=f"{name} ({current.label}) removed.")

    def _member_role(self, ctx: BusinessContext, user_id: str) -> Role:
        role = self._memberships.get_role(user_id, ctx.business.id)
        if role is None:
            raise PermissionDeniedError("That person is not a member of this business.")
        return role

    def _name(self, user_id: str) -> str:
        found = self._repo.credentials_by_id(user_id)
        return found.user.display_name if found else user_id

    def events(self, limit: int = 200):
        return self._repo.events(limit)


def _to_invite(row: InviteRow) -> Invite:
    return Invite(row.id, row.role, row.created_by_name, datetime.fromisoformat(row.created_at), datetime.fromisoformat(row.expires_at))


__all__ = ["INVITE_INVALID", "SIGN_IN_FAILED", "AccountService", "Invite", "SignedIn", "normalise_code", "normalise_email"]
