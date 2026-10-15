"""Real accounts (Phase 4.0): passwords, lockout, sessions, invites, members, resets, demo-mode gating, secrets.

Most tests hash with cheap scrypt parameters for speed; `test_real_production_parameters_hash_and_verify` uses the
real ones (n=2**15, r=8, p=1, 64 MB maxmem)."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from forqen.config import Environment, Settings
from forqen.data.database import SQLiteDatabase
from forqen.data.repositories import AuditLogRepository
from forqen.data.seed import seed_demo_data
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role
from forqen.services.accounts import INVITE_INVALID, SIGN_IN_FAILED, AccountService
from forqen.services.auth import AccessControl, create_auth_provider
from forqen.services.security.passwords import (
    PRODUCTION,
    ScryptParams,
    check_password_rules,
    hash_password,
    verify_password,
)

CHEAP = ScryptParams(n=2**10, r=8, p=1)
PASSWORD = "harbour-lantern-42"
SHOP = BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL, "Maharashtra", "Pune")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 15, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def env(tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "accounts.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    seed_demo_data(db)
    clock = Clock()
    return db, AccountService(db, settings, params=CHEAP, clock=clock), clock, AccessControl(db)


def owner(env, email="ravi@example.com", name="Ravi Kumar"):
    _, accounts, _, access = env
    signed = accounts.sign_up(email, name, PASSWORD, business=SHOP)
    business = access.accessible_businesses(signed.principal)[0][0]
    return signed, access.open_business(signed.principal, business.id)


def sessions(db) -> list[sqlite3.Row]:
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM sessions").fetchall()


# ------------------------------------------------------------------ hashing and password rules


def test_real_production_parameters_hash_and_verify():
    """The real parameters need about 32 MB, more than Python's default maxmem: an explicit limit is passed."""
    assert (PRODUCTION.n, PRODUCTION.r, PRODUCTION.p) == (2**15, 8, 1) and PRODUCTION.maxmem >= 64 * 1024 * 1024
    stored = hash_password(PASSWORD)
    scheme, n, r, p, salt, digest = stored.split("$")
    assert (scheme, n, r, p) == ("scrypt", "32768", "8", "1")
    assert verify_password(PASSWORD, stored) and not verify_password(PASSWORD + "x", stored)
    assert hash_password(PASSWORD) != stored  # a fresh random salt every time


def test_verification_never_raises_on_damaged_hashes():
    assert not verify_password(PASSWORD, None) and not verify_password(PASSWORD, "garbage") and not verify_password(PASSWORD, "md5$1$2$3$x$y")


@pytest.mark.parametrize("bad, reason", [
    ("short1234", "at least 10 characters"),
    ("Password@123", "too common"),  # case-insensitive
    ("1234567890", "too common"),
    ("ravi@example.com", "cannot be your email"),
])  # fmt: skip
def test_password_rules(bad, reason):
    with pytest.raises(ValidationError, match=reason):
        check_password_rules(bad, "ravi@example.com")


def test_a_long_unusual_password_is_accepted_with_no_composition_rules():
    check_password_rules("monsoon chai on the balcony", "ravi@example.com")


# ------------------------------------------------------------------ sign-up and sign-in


def test_sign_up_creates_the_user_their_business_and_owner_membership(env):
    db, accounts, _, access = env
    signed = accounts.sign_up("  Ravi@Example.COM ", "Ravi Kumar", PASSWORD, business=SHOP)
    assert signed.principal.user.email == "ravi@example.com" and signed.principal.authenticated
    [(business, role)] = access.accessible_businesses(signed.principal)
    assert business.name == "Ravi Hardware" and role is Role.OWNER and not business.is_demo
    with pytest.raises(ValidationError, match="already exists"):
        accounts.sign_up("RAVI@example.com", "Someone", PASSWORD, business=SHOP)


def test_sign_up_records_both_signup_and_login_success(env):
    _, accounts, _, _ = env
    signed = accounts.sign_up("ravi@example.com", "Ravi Kumar", PASSWORD, business=SHOP)
    events = [e.event for e in reversed(accounts.events()) if e.user_id == signed.principal.user.id]
    assert events == ["signup", "login_success"]  # signing up also signs the user in


def test_sign_in_gives_a_new_token_every_time_and_failures_never_reveal_whether_the_email_exists(env):
    db, accounts, _, _ = env
    first, _ = owner(env)
    second = accounts.sign_in("ravi@example.com", PASSWORD)
    third = accounts.sign_in("RAVI@example.com", PASSWORD)
    assert len({first.token, second.token, third.token}) == 3 and len(sessions(db)) == 3
    messages = []
    for email, password in (("ravi@example.com", "wrong-password-1"), ("nobody@example.com", PASSWORD),
                            ("asha.owner@example.com", PASSWORD)):  # a demo user: no password, can never sign in
        with pytest.raises(PermissionDeniedError) as raised:
            accounts.sign_in(email, password)
        messages.append(raised.value.user_message)
    assert set(messages) == {SIGN_IN_FAILED}


def test_five_failures_within_15_minutes_lock_the_account_for_15_minutes(env):
    db, accounts, clock, _ = env
    owner(env)
    for _ in range(5):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
        clock.advance(minutes=2)
    with pytest.raises(PermissionDeniedError) as raised:  # locked: even the right password is refused, same message
        accounts.sign_in("ravi@example.com", PASSWORD)
    assert raised.value.user_message == SIGN_IN_FAILED
    assert "lockout" in [e.event for e in accounts.events()]
    clock.advance(minutes=16)  # the lock ends
    assert accounts.sign_in("ravi@example.com", PASSWORD).token


def test_failures_spread_over_more_than_15_minutes_do_not_lock(env):
    _, accounts, clock, _ = env
    owner(env)
    for _ in range(4):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
    clock.advance(minutes=16)  # the window has passed: counting starts again
    for _ in range(4):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
    assert accounts.sign_in("ravi@example.com", PASSWORD).token


def test_a_successful_sign_in_resets_the_failure_count(env):
    _, accounts, _, _ = env
    owner(env)
    for _ in range(4):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
    accounts.sign_in("ravi@example.com", PASSWORD)
    for _ in range(4):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
    assert accounts.sign_in("ravi@example.com", PASSWORD).token  # never 5 in a row: not locked


# ------------------------------------------------------------------ sessions


def test_sessions_are_stored_only_as_a_hash(env):
    db, accounts, _, _ = env
    signed, _ = owner(env)
    [row] = sessions(db)
    assert signed.token not in str(dict(row)) and len(row["token_hash"]) == 64
    assert accounts.principal_for(signed.token).user.id == signed.principal.user.id
    assert accounts.principal_for("not-a-real-token") is None and accounts.principal_for(None) is None


def test_idle_timeout_ends_a_session_and_activity_keeps_it_alive(env):
    db, accounts, clock, _ = env
    signed, _ = owner(env)
    clock.advance(minutes=119)
    assert accounts.principal_for(signed.token) is not None  # activity: the idle clock restarts
    clock.advance(minutes=119)
    assert accounts.principal_for(signed.token) is not None
    clock.advance(minutes=121)
    assert accounts.principal_for(signed.token) is None and sessions(db) == []  # expired and cleaned up


@pytest.mark.slow
def test_absolute_expiry_ends_even_an_active_session_after_7_days(env):
    _, accounts, clock, _ = env
    signed, _ = owner(env)
    for _ in range(7 * 24 - 1):
        clock.advance(hours=1)
        assert accounts.principal_for(signed.token) is not None
    clock.advance(hours=1)
    assert accounts.principal_for(signed.token) is None


def test_logout_ends_the_session_on_the_server(env):
    db, accounts, _, _ = env
    signed, _ = owner(env)
    accounts.sign_out(signed.token)
    assert accounts.principal_for(signed.token) is None and sessions(db) == []
    assert "logout" in [e.event for e in accounts.events()]


def test_changing_the_password_ends_every_other_session(env):
    db, accounts, _, _ = env
    phone, _ = owner(env)
    laptop = accounts.sign_in("ravi@example.com", PASSWORD)
    with pytest.raises(PermissionDeniedError, match="current password is not correct"):
        accounts.change_password(laptop.principal, "wrong-password-1", "new-harbour-lantern-7", laptop.token)
    accounts.change_password(laptop.principal, PASSWORD, "new-harbour-lantern-7", laptop.token)
    assert accounts.principal_for(laptop.token) is not None and accounts.principal_for(phone.token) is None
    assert accounts.sign_in("ravi@example.com", "new-harbour-lantern-7").token
    with pytest.raises(PermissionDeniedError):
        accounts.sign_in("ravi@example.com", PASSWORD)


# ------------------------------------------------------------------ invites


def test_invite_codes_are_single_use_hashed_and_join_with_their_role(env):
    db, accounts, _, access = env
    _, ctx = owner(env)
    invite, code = accounts.create_invite(ctx, Role.VIEWER)
    with db.transaction() as conn:
        stored = [dict(r) for r in conn.execute("SELECT * FROM invites")]
    assert code.replace("-", "") not in str(stored) and code not in str(stored)
    assert [i.id for i in accounts.pending_invites(ctx)] == [invite.id]
    meera = accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code.lower())  # case and dashes forgiven
    assert access.open_business(meera.principal, ctx.business.id).role is Role.VIEWER
    assert accounts.pending_invites(ctx) == []
    with pytest.raises(ValidationError, match="not valid"):
        accounts.sign_up("someone@example.com", "Someone", PASSWORD, invite_code=code)  # used once already


def test_an_invite_expires_after_7_days(env):
    _, accounts, clock, _ = env
    _, ctx = owner(env)
    _, code = accounts.create_invite(ctx, Role.ACCOUNTANT)
    clock.advance(days=7, minutes=1)
    with pytest.raises(ValidationError) as raised:
        accounts.sign_up("late@example.com", "Late", PASSWORD, invite_code=code)
    assert raised.value.user_message == INVITE_INVALID and accounts.pending_invites(ctx) == []


def test_a_revoked_invite_cannot_be_used(env):
    _, accounts, _, _ = env
    _, ctx = owner(env)
    invite, code = accounts.create_invite(ctx, Role.VIEWER)
    accounts.revoke_invite(ctx, invite.id)
    with pytest.raises(ValidationError, match="not valid"):
        accounts.sign_up("x@example.com", "X", PASSWORD, invite_code=code)
    with pytest.raises(ValidationError, match="no longer pending"):
        accounts.revoke_invite(ctx, invite.id)


def test_a_signed_in_user_joins_a_second_business_and_sees_only_their_businesses(env):
    _, accounts, _, access = env
    _, ravi_ctx = owner(env)
    priya, priya_ctx = owner(env, "priya@example.com", "Priya Shah")
    _, code = accounts.create_invite(ravi_ctx, Role.ACCOUNTANT)
    accounts.join_with_invite(priya.principal, code)
    names = sorted(b.name for b, _ in access.accessible_businesses(priya.principal))
    assert names == ["Ravi Hardware", "Ravi Hardware"]  # her own (same profile) and Ravi's
    assert {b.id for b, _ in access.accessible_businesses(priya.principal)} == {ravi_ctx.business.id, priya_ctx.business.id}
    assert all(not b.is_demo for b, _ in access.accessible_businesses(priya.principal))  # never the demo businesses


def test_only_owners_manage_members_admins_no_longer_can(env):
    _, accounts, _, access = env
    _, ctx = owner(env)
    _, code = accounts.create_invite(ctx, Role.ADMIN)
    admin = accounts.sign_up("admin@example.com", "Admin", PASSWORD, invite_code=code)
    admin_ctx = access.open_business(admin.principal, ctx.business.id)
    assert Permission.MEMBERS_MANAGE not in ROLE_PERMISSIONS[Role.ADMIN]
    for action in (lambda: accounts.create_invite(admin_ctx, Role.VIEWER), lambda: accounts.members(admin_ctx),
                   lambda: accounts.change_role(admin_ctx, admin.principal.user.id, Role.OWNER)):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            action()


# ------------------------------------------------------------------ members and roles


def test_roles_change_members_are_removed_and_the_last_owner_is_protected(env):
    _, accounts, _, access = env
    signed, ctx = owner(env)
    me = signed.principal.user.id
    with pytest.raises(ValidationError, match="at least one Owner"):
        accounts.change_role(ctx, me, Role.VIEWER)
    with pytest.raises(ValidationError, match="at least one Owner"):
        accounts.remove_member(ctx, me)
    _, code = accounts.create_invite(ctx, Role.VIEWER)
    meera = accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code)
    accounts.change_role(ctx, meera.principal.user.id, Role.OWNER)
    accounts.change_role(ctx, me, Role.ACCOUNTANT)  # now allowed: Meera is an Owner
    meera_ctx = access.open_business(meera.principal, ctx.business.id)
    accounts.remove_member(meera_ctx, me)
    with pytest.raises(PermissionDeniedError):
        access.open_business(signed.principal, ctx.business.id)
    actions = [e.action for e in AuditLogRepository(env[0], ctx.business.id).recent(50)]
    assert {"invite.created", "invite.used", "member.role_changed", "member.removed"} <= set(actions)


def test_remember_last_business_respects_membership(env):
    _, accounts, _, access = env
    _, ravi_ctx = owner(env)
    priya, priya_ctx = owner(env, "priya@example.com", "Priya Shah")
    _, code = accounts.create_invite(ravi_ctx, Role.VIEWER)
    accounts.join_with_invite(priya.principal, code)
    access.remember_business(priya.principal, ravi_ctx.business.id)
    assert access.preferred_business(priya.principal) == ravi_ctx.business.id
    accounts.remove_member(ravi_ctx, priya.principal.user.id)
    assert access.preferred_business(priya.principal) == priya_ctx.business.id  # never a business she left


# ------------------------------------------------------------------ password resets


def test_an_owner_resets_a_member_who_must_then_choose_a_new_password(env):
    _, accounts, _, _ = env
    _, ctx = owner(env)
    _, code = accounts.create_invite(ctx, Role.VIEWER)
    meera = accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code)
    temporary = accounts.reset_member_password(ctx, meera.principal.user.id)
    assert accounts.principal_for(meera.token) is None  # her sessions ended
    signed = accounts.sign_in("meera@example.com", temporary)
    assert signed.must_change_password and accounts.must_change_password(signed.principal)
    accounts.change_password(signed.principal, temporary, "meera-new-password-9", signed.token)
    assert not accounts.must_change_password(signed.principal)
    with pytest.raises(PermissionDeniedError):
        accounts.sign_in("meera@example.com", temporary)  # one time only


def test_an_owner_password_cannot_be_reset_from_the_app(env):
    _, accounts, _, _ = env
    signed, ctx = owner(env)
    with pytest.raises(PermissionDeniedError, match="reset_password.py"):
        accounts.reset_member_password(ctx, signed.principal.user.id)


def test_the_server_reset_tool_needs_confirmation(env, monkeypatch, tmp_path):
    from tools.reset_password import main

    db, accounts, _, _ = env
    owner(env)
    for _ in range(5):  # lock the Owner out
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-1")
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(db.path))
    out: list[str] = []
    assert main(["--email", "RAVI@example.com"], ask=lambda prompt: "no", say=out.append) == 2
    assert "Nothing was changed" in out[-1]
    with pytest.raises(PermissionDeniedError):
        accounts.sign_in("ravi@example.com", PASSWORD)  # still locked: nothing happened
    out.clear()
    assert main(["--email", "ravi@example.com"], ask=lambda prompt: "RESET", say=out.append) == 0
    temporary = next(line for line in out if line.startswith("One-time password: ")).split(": ", 1)[1]
    signed = accounts.sign_in("ravi@example.com", temporary)  # the lock is cleared too
    assert signed.must_change_password
    assert main(["--email", "nobody@example.com"], ask=lambda prompt: "RESET", say=out.append) == 1


# ------------------------------------------------------------------ secrets never recorded


def test_no_password_token_or_invite_code_ever_appears_in_logs_audit_or_security_events(env, caplog):
    db, accounts, clock, _ = env
    secrets_seen: list[str] = [PASSWORD]
    with caplog.at_level(logging.DEBUG):
        signed, ctx = owner(env)
        secrets_seen.append(signed.token)
        invite, code = accounts.create_invite(ctx, Role.VIEWER)
        secrets_seen += [code, code.replace("-", "")]
        meera = accounts.sign_up("meera@example.com", "Meera", "meera-password-12", invite_code=code)
        secrets_seen += ["meera-password-12", meera.token]
        temporary = accounts.reset_member_password(ctx, meera.principal.user.id)
        secrets_seen.append(temporary)
        for _ in range(6):
            with pytest.raises(PermissionDeniedError):
                accounts.sign_in("ravi@example.com", "typo-password-77")
        secrets_seen.append("typo-password-77")
        _, revoked_code = accounts.create_invite(ctx, Role.ADMIN)
        accounts.revoke_invite(ctx, accounts.pending_invites(ctx)[0].id)
        secrets_seen.append(revoked_code)
        accounts.sign_out(signed.token)
        clock.advance(minutes=16)  # the lock from the typos ends
        again = accounts.sign_in("ravi@example.com", PASSWORD)
        secrets_seen.append(again.token)
        accounts.change_password(again.principal, PASSWORD, "ravi-new-password-5", again.token)
        secrets_seen.append("ravi-new-password-5")
    with db.transaction() as conn:
        recorded = str([dict(r) for r in conn.execute("SELECT * FROM audit_log")])
        recorded += str([dict(r) for r in conn.execute("SELECT * FROM security_events")])
    recorded += caplog.text
    leaked = [s for s in secrets_seen if s in recorded]
    assert leaked == []
    events = {e.event for e in accounts.events()}
    assert {"signup", "login_success", "login_failure", "lockout", "logout", "password_change", "password_reset",
            "invite_used"} <= events


# ------------------------------------------------------------------ demo mode gating


def test_the_demo_switcher_exists_only_in_demo_mode(tmp_path):
    db = SQLiteDatabase(tmp_path / "d.db")
    db.migrate()
    assert create_auth_provider(Settings(env=Environment.DEVELOPMENT), db) is None
    assert create_auth_provider(Settings(env=Environment.DEVELOPMENT, demo_mode=True), db) is not None
