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
* Phase 8.3: each session keeps a short device name ("Edge on Windows") so people can see where they are signed in and
  end any other session. A profile photo is a 256 px square file in the data folder (profile_photos), rebuilt from its
  pixels only; the old file is deleted when it is replaced. Forgot password: a random link, stored only as its SHA-256,
  works once and for 30 minutes; it can be asked for again only after 60 seconds, requests are limited per email and per
  network address, and the answer is the same whether or not an account exists. Without an email service nothing is
  sent (forqen/services/email.py) and the page tells people to ask their business owner.
"""

from __future__ import annotations

from forqen.i18n import LANGUAGES, lt, tr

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
from forqen.models.identity import APPEARANCES, Permission, Role, User

from .auth import BusinessContext, Principal
from .email import NO_EMAIL, EmailSender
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
SIGN_IN_FAILED = (lt("services.accounts.that_email_and_password_do_not"))  # fmt: skip
INVITE_INVALID = lt("services.accounts.that_invite_code_is_not_valid")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, easy to read out
RESET_LIFETIME = timedelta(minutes=30)
RESET_RESEND_AFTER = timedelta(seconds=60)
RESET_PER_EMAIL = (5, timedelta(hours=1))  # at most 5 links an hour for one email
RESET_PER_ADDRESS = (10, timedelta(hours=1))  # and 10 requests an hour from one network address
PHOTO_MAX_BYTES = 2 * 1024 * 1024
PHOTO_SIDE = 256
PHOTO_FORMATS = ("PNG", "JPEG", "WEBP")


@dataclass(frozen=True)
class SessionInfo:
    """One place the person is signed in. `ref` is a position in this list, used by the page to end a session; the
    session's own token never leaves the server."""

    ref: int
    device: str
    created_at: datetime
    last_active_at: datetime
    current: bool


def mask_email(email: str) -> str:
    """ja•••@gmail.com: enough to recognise your own address, not enough to read someone else's."""
    local, _, domain = (email or "").partition("@")
    return f"{local[:2]}•••@{domain}" if domain else "•••"


@dataclass(frozen=True)
class SignedIn:
    token: str  # give this to the browser tab only; it is never stored or logged
    principal: Principal
    must_change_password: bool
    new_account: bool = False  # created just now (Sign in with Google: the Owner goes to business setup)


@dataclass(frozen=True)
class ExternalIdentity:
    """Who another sign-in provider says the person is: only what ForQen asks for (name and email), never a token."""

    provider: str  # "google"
    subject: str  # the provider's stable id for the account ("sub")
    email: str
    email_verified: bool
    name: str = ""


@dataclass(frozen=True)
class LinkNeeded:
    """The verified email already has a ForQen account: the person confirms with their ForQen password once."""

    identity: ExternalIdentity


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


TOO_MANY_SIGN_INS = lt("services.accounts.too_many_sign_in_attempts_on")
TOO_MANY_SIGN_UPS = lt("services.accounts.too_many_new_accounts_were_created")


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
                 clock: Callable[[], datetime] | None = None, email: EmailSender = NO_EMAIL) -> None:  # fmt: skip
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
        self._email = email
        self._photos = settings.database_path.parent / "profile_photos"  # the data folder, next to the database
        self._reset_windows: dict[str, RateLimit] = {}
        self._reset_last: dict[str, datetime] = {}
        self._reset_lock = threading.Lock()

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
            raise ValidationError(tr("services.accounts.enter_a_valid_email_address"))
        if not 1 <= len(display_name) <= 80:
            raise ValidationError(tr("services.accounts.enter_your_name_up_to_80"))
        check_password_rules(password, email)
        if business is None and not invite_code.strip():
            raise ValidationError(tr("services.accounts.name_your_business_or_enter_an"))
        profile = business.validated() if business is not None else None
        invite = self._usable_invite(invite_code) if profile is None else None
        if self._repo.email_exists(email):
            raise ValidationError(tr("services.accounts.an_account_with_this_email_already"))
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

    # ------------------------------------------------------------------ Sign in with Google

    def external_sign_in(self, identity: ExternalIdentity) -> SignedIn | LinkNeeded:
        """A sign-in from Google. A linked account signs in; a verified email that already has an account must be linked
        with the ForQen password first; a new email gets a new account and a new business to set up. Unverified emails
        are refused. Security events record each outcome, never a token."""
        email = normalise_email(identity.email)
        if not identity.email_verified or not EMAIL.match(email):
            self._repo.add_event(f"{identity.provider}_failure", email=email, details="email not verified by the provider")
            raise PermissionDeniedError(tr("services.accounts.google_email_not_verified"))
        linked = self._repo.identity_user(identity.provider, identity.subject)
        if linked is not None:
            found = self._repo.credentials_by_id(linked)
            if found is None:
                raise PermissionDeniedError(SIGN_IN_FAILED)
            self._repo.add_event(f"{identity.provider}_sign_in", user_id=found.user.id)
            return self._start_session(found.user, must_change=False)
        if self._repo.email_exists(email):
            self._repo.add_event(f"{identity.provider}_link_requested", email=email)
            return LinkNeeded(identity)
        self._limit(self._sign_ups, "sign-up", TOO_MANY_SIGN_UPS)
        name = " ".join((identity.name or "").split())[:80] or email.split("@")[0]
        user = User(new_id("usr"), email, name)
        self._repo.create_user(user, "")  # no ForQen password: this account signs in with Google
        self._repo.add_identity(identity.provider, identity.subject, user.id, email)
        business_id = new_id("biz")
        profile = BusinessProfileInput(tr("services.accounts.my_business"), "IN", "INR", "other").validated()
        self._businesses.create(business_id, profile, setup_done=False)  # the Owner sets it up first
        self._memberships.add(user.id, business_id, Role.OWNER)
        AuditLogRepository(self._db, business_id).record("business.created", user_id=user.id,
                                                         details=f"{name} signed up with {identity.provider} and created a business.")  # fmt: skip
        self._repo.add_event("signup", user_id=user.id, details=f"with {identity.provider}")
        self._repo.add_event(f"{identity.provider}_sign_in", user_id=user.id, details="new account")
        signed_in = self._start_session(user, must_change=False)
        return SignedIn(signed_in.token, signed_in.principal, False, new_account=True)

    def link_external(self, identity: ExternalIdentity, password: str) -> SignedIn:
        """Link a provider account to the ForQen account with the same verified email, after the ForQen password is
        confirmed (with the usual lockout and the same generic message on failure)."""
        signed_in = self.sign_in(identity.email, password)
        if self._repo.identity_user(identity.provider, identity.subject) is None:
            self._repo.add_identity(identity.provider, identity.subject, signed_in.principal.user.id, identity.email)
        self._repo.add_event(f"{identity.provider}_link", user_id=signed_in.principal.user.id)
        return signed_in

    def record_event(self, event: str, *, details: str = "") -> None:
        """A security event without a user (a Google sign-in that failed before anyone was known). Never a token."""
        self._repo.add_event(event, details=details)

    def linked_providers(self, principal: Principal) -> list[tuple[str, str]]:
        return self._repo.identities_of(principal.user.id)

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
            raise ValidationError(tr("services.accounts.enter_your_name_up_to_80"))
        self._repo.set_display_name(principal.user.id, name)
        self._repo.add_event("name_changed", user_id=principal.user.id)
        return name

    def set_language(self, principal: Principal, language: str) -> None:
        """This person's own language. "" means they follow the business's default."""
        if language and language not in LANGUAGES:
            raise ValidationError(tr("services.accounts.choose_a_language"))
        self._repo.set_language(principal.user.id, language)
        self._repo.add_event("language_changed", user_id=principal.user.id)

    def set_appearance(self, principal: Principal, appearance: str) -> None:
        """Light, dark or "system" (follow the device), saved for this person and applied on every page."""
        if appearance not in APPEARANCES:
            raise ValidationError(tr("services.accounts.choose_an_appearance"))
        self._repo.set_appearance(principal.user.id, appearance)

    # ------------------------------------------------------------------ passwords

    def change_password(self, principal: Principal, current: str, new: str, token: str | None) -> None:
        """Change the user's own password. Ends every other session of theirs; this one stays signed in."""
        found = self._repo.credentials_by_id(principal.user.id)
        if found is None or not verify_password(current, found.password_hash):
            raise PermissionDeniedError(tr("services.accounts.your_current_password_is_not_correct"))
        check_password_rules(new, found.user.email)
        if verify_password(new, found.password_hash):
            raise ValidationError(tr("services.accounts.choose_a_password_different_from_your"))
        self._repo.set_password(found.user.id, hash_password(new, self._params), must_change=False)
        ended = self._repo.delete_sessions_of(found.user.id, except_hash=_hash(token) if token else None)
        self._repo.add_event("password_change", user_id=found.user.id, details=f"{ended} other session(s) ended")

    def reset_member_password(self, ctx: BusinessContext, user_id: str) -> str:
        """An Owner resets a non-Owner member's password. Returns a one-time temporary password (show it once) that
        must be changed at the next sign-in. Ends all of that member's sessions."""
        ctx.require(Permission.MEMBERS_MANAGE)
        role = self._memberships.get_role(user_id, ctx.business.id)
        if role is None:
            raise PermissionDeniedError(tr("services.accounts.that_person_is_not_a_member"))
        if role is Role.OWNER:
            raise PermissionDeniedError(tr("services.accounts.an_owner_s_password_cannot_be"))  # fmt: skip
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
            raise ValidationError(tr("services.accounts.no_account_has_that_email_address"))
        temporary = temporary_password()
        self._repo.set_password(found.user.id, hash_password(temporary, self._params), must_change=True)
        self._repo.delete_sessions_of(found.user.id)
        self._repo.add_event("password_reset", user_id=found.user.id, details="by the server reset tool")
        return temporary


    # ------------------------------------------------------------------ where you are signed in (Phase 8.3)

    def label_session(self, token: str | None, device: str) -> None:
        """Remember a short device name for this session ("Edge on Windows"), shown in Settings."""
        if token:
            self._repo.set_session_device(_hash(token), device)

    def sessions(self, principal: Principal, token: str | None) -> list[SessionInfo]:
        """Every place this person is signed in, most recent first; `current` marks this browser tab."""
        mine = _hash(token) if token else None
        return [SessionInfo(n, row.device, datetime.fromisoformat(row.created_at), datetime.fromisoformat(row.last_active_at), row.token_hash == mine)
                for n, row in enumerate(self._repo.sessions_list(principal.user.id))]  # fmt: skip

    def end_session(self, principal: Principal, token: str | None, ref: int) -> bool:
        """Sign out one of this person's other sessions, chosen by its position in `sessions()`."""
        rows = self._repo.sessions_list(principal.user.id)
        if not 0 <= ref < len(rows) or (token and rows[ref].token_hash == _hash(token)):
            return False
        ended = self._repo.delete_session(rows[ref].token_hash)
        if ended:
            self._repo.add_event("session_ended", user_id=principal.user.id, details=f"signed out {rows[ref].device or 'a session'} from Settings")
        return ended

    def sign_out_others(self, principal: Principal, token: str | None) -> int:
        """End every session of this person except this one."""
        ended = self._repo.delete_sessions_of(principal.user.id, except_hash=_hash(token) if token else None)
        self._repo.add_event("sessions_ended", user_id=principal.user.id, details=f"{ended} other session(s) ended from Settings")
        return ended

    def sign_out_everywhere(self, principal: Principal) -> int:
        """End every session of this person, this one included."""
        ended = self._repo.delete_sessions_of(principal.user.id)
        self._repo.add_event("sessions_ended", user_id=principal.user.id, details=f"signed out everywhere ({ended} session(s))")
        return ended

    def password_changed_at(self, principal: Principal) -> datetime | None:
        changed = self._repo.password_changed_at(principal.user.id)
        return datetime.fromisoformat(changed) if changed else None

    def recent_sign_ins(self, principal: Principal, days: int = 30):
        """This person's successful and failed sign-ins in the last `days` days."""
        since = iso(self._clock() - timedelta(days=days))
        return [e for e in self._repo.events_of(principal.user.id, since) if e.event in ("login_success", "login_failure", "lockout")]

    # ------------------------------------------------------------------ profile photo (Phase 8.3)

    def photo(self, principal: Principal) -> bytes | None:
        name = self._repo.photo(principal.user.id)
        path = self._photos / name if name else None
        return path.read_bytes() if path and path.is_file() else None

    def set_photo(self, principal: Principal, data: bytes) -> None:
        """PNG, JPEG or WEBP up to 2 MB, cropped square and resized to 256 px, saved as PNG from its pixels only (no
        location or camera details). The old photo's file is deleted."""
        import io

        from PIL import Image, ImageOps, UnidentifiedImageError

        if not data:
            raise ValidationError(tr("services.accounts.photo_choose"))
        if len(data) > PHOTO_MAX_BYTES:
            raise ValidationError(tr("services.accounts.photo_too_big"))
        try:
            image = Image.open(io.BytesIO(data))
            if image.format not in PHOTO_FORMATS:
                raise ValidationError(tr("services.accounts.photo_kind"))
            if image.width * image.height > 40_000_000:
                raise ValidationError(tr("services.accounts.photo_kind"))
            image.load()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValidationError(tr("services.accounts.photo_kind")) from exc
        square = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGBA"), (PHOTO_SIDE, PHOTO_SIDE), centering=(0.5, 0.5))
        clean = Image.frombytes("RGBA", square.size, square.tobytes())  # only the pixels
        out = io.BytesIO()
        clean.save(out, "PNG", optimize=True)
        self._photos.mkdir(parents=True, exist_ok=True)
        name = f"{principal.user.id}-{secrets.token_hex(6)}.png"
        (self._photos / name).write_bytes(out.getvalue())
        old = self._repo.set_photo(principal.user.id, name)
        self._delete_photo_file(old)
        self._repo.add_event("photo_changed", user_id=principal.user.id)

    def remove_photo(self, principal: Principal) -> None:
        self._delete_photo_file(self._repo.set_photo(principal.user.id, ""))

    def _delete_photo_file(self, name: str) -> None:
        if name and "/" not in name and "\\" not in name and ".." not in name:
            (self._photos / name).unlink(missing_ok=True)

    # ------------------------------------------------------------------ forgot password (Phase 8.3)

    @property
    def email_available(self) -> bool:
        """True when an email service is set up, so reset links can be sent."""
        return bool(getattr(self._email, "available", False))

    def _reset_allowed(self, key: str, limit: tuple[int, timedelta], now: datetime) -> bool:
        with self._reset_lock:
            window = self._reset_windows.setdefault(key, RateLimit(*limit))
        return window.allow(now)

    def request_reset(self, email: str, address: str, link_base: str) -> datetime:
        """Ask for a reset link. Always answers the same way, whether or not an account uses `email`: it returns when the
        next link may be asked for (60 seconds on). A link is made and sent only for a real account with a password,
        within the limits, and when an email service is set up."""
        now = self._clock()
        email = normalise_email(email)
        resend_at = now + RESET_RESEND_AFTER
        with self._reset_lock:
            last = self._reset_last.get(email)
            too_soon = last is not None and now - last < RESET_RESEND_AFTER
            if not too_soon:
                self._reset_last[email] = now
        if too_soon:
            return last + RESET_RESEND_AFTER
        if not (self._reset_allowed(f"email:{email}", RESET_PER_EMAIL, now) and self._reset_allowed(f"ip:{address}", RESET_PER_ADDRESS, now)):
            self._repo.add_event("rate_limited", email=email, details="password reset")
            return resend_at
        self._repo.delete_old_resets(iso(now - timedelta(days=1)))
        found = self._repo.credentials_by_email(email)
        if found is None or not found.password_hash or not self.email_available:
            self._repo.add_event("reset_requested", email=email, details="no link sent")
            return resend_at
        token = secrets.token_urlsafe(32)
        self._repo.create_reset(_hash(token), found.user.id, iso(now), iso(now + RESET_LIFETIME))
        link = f"{link_base.rstrip('/')}/reset-password?token={token}"
        try:
            self._email.send(found.user.email, tr("services.accounts.reset_email_subject"), tr("services.accounts.reset_email_body", link=link))
        except Exception:  # noqa: BLE001  (never tell the page; the log has it)
            logger.warning("A password reset email could not be sent.", exc_info=True)
        self._repo.add_event("reset_requested", user_id=found.user.id, details="link sent")
        return resend_at

    def reset_link_email(self, token: str) -> str | None:
        """The masked email a still usable link is for, or None (unknown, used or expired)."""
        row = self._repo.reset(_hash(token or ""))
        if row is None or row.used_at or datetime.fromisoformat(row.expires_at) <= self._clock():
            return None
        found = self._repo.credentials_by_id(row.user_id)
        return mask_email(found.user.email) if found else None

    def reset_with_link(self, token: str, new_password: str) -> None:
        """Set a new password from a reset link: once only, within 30 minutes. Signs the person out everywhere."""
        now = self._clock()
        row = self._repo.reset(_hash(token or ""))
        if row is None or row.used_at or datetime.fromisoformat(row.expires_at) <= now:
            raise PermissionDeniedError(tr("services.accounts.reset_link_expired"))
        found = self._repo.credentials_by_id(row.user_id)
        if found is None:
            raise PermissionDeniedError(tr("services.accounts.reset_link_expired"))
        check_password_rules(new_password, found.user.email)
        if not self._repo.use_reset(row.token_hash, iso(now)):
            raise PermissionDeniedError(tr("services.accounts.reset_link_expired"))
        self._repo.set_password(found.user.id, hash_password(new_password, self._params), must_change=False)
        ended = self._repo.delete_sessions_of(found.user.id)
        self._repo.delete_resets_of(found.user.id)
        self._repo.add_event("password_reset", user_id=found.user.id, details=f"by email link; {ended} session(s) ended")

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
        return (tr("services.accounts.you_re_invited_to_join_on", business_name=business_name, label=role.label, code=code, expires_at=expires_at))  # fmt: skip

    def pending_invites(self, ctx: BusinessContext) -> list[Invite]:
        ctx.require(Permission.MEMBERS_MANAGE)
        return [_to_invite(row) for row in self._repo.pending_invites(ctx.business.id, iso(self._clock()))]

    def revoke_invite(self, ctx: BusinessContext, invite_id: str) -> None:
        ctx.require(Permission.MEMBERS_MANAGE)
        row = self._repo.invite(ctx.business.id, invite_id)
        if row is None or not self._repo.revoke_invite(ctx.business.id, invite_id, iso(self._clock())):
            raise ValidationError(tr("services.accounts.that_invite_is_no_longer_pending"))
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
            raise ValidationError(tr("services.accounts.you_are_already_a_member_of"))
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
            raise ValidationError(tr("services.accounts.a_business_must_keep_at_least"))
        self._repo.set_role(ctx.business.id, user_id, role)
        name = self._name(user_id)
        ctx.audit_log().record("member.role_changed", user_id=ctx.principal.user.id,
                               details=f"{name}: {current.label} → {role.label}.")  # fmt: skip

    def remove_member(self, ctx: BusinessContext, user_id: str) -> None:
        ctx.require(Permission.MEMBERS_MANAGE)
        current = self._member_role(ctx, user_id)
        if current is Role.OWNER and self._repo.owners(ctx.business.id) <= 1:
            raise ValidationError(tr("services.accounts.a_business_must_keep_at_least"))
        name = self._name(user_id)
        self._repo.remove_member(ctx.business.id, user_id)
        ctx.audit_log().record("member.removed", user_id=ctx.principal.user.id, details=f"{name} ({current.label}) removed.")

    def _member_role(self, ctx: BusinessContext, user_id: str) -> Role:
        role = self._memberships.get_role(user_id, ctx.business.id)
        if role is None:
            raise PermissionDeniedError(tr("services.accounts.that_person_is_not_a_member"))
        return role

    def _name(self, user_id: str) -> str:
        found = self._repo.credentials_by_id(user_id)
        return found.user.display_name if found else user_id

    def events(self, limit: int = 200):
        return self._repo.events(limit)


def _to_invite(row: InviteRow) -> Invite:
    return Invite(row.id, row.role, row.created_by_name, datetime.fromisoformat(row.created_at), datetime.fromisoformat(row.expires_at))


__all__ = ["INVITE_INVALID", "SIGN_IN_FAILED", "AccountService", "Invite", "SignedIn", "normalise_code", "normalise_email"]
