"""App-wide limits on sign-in and sign-up attempts, on top of each account's own lockout."""

from __future__ import annotations

from datetime import timedelta

import pytest

from forqen.config import Environment, Settings, load_settings
from forqen.data.database import SQLiteDatabase
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services import accounts as accounts_module
from forqen.services.accounts import SIGN_IN_FAILED, TOO_MANY_SIGN_INS, TOO_MANY_SIGN_UPS, AccountService

from .test_accounts import CHEAP, PASSWORD, Clock

SHOP = BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL)


@pytest.fixture
def limited(tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "limits.db", sign_in_attempts_per_minute=3, sign_ups_per_hour=2)
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    clock = Clock()
    return AccountService(db, settings, params=CHEAP, clock=clock), clock


def test_sign_in_attempts_are_limited_across_all_accounts(limited):
    accounts, clock = limited
    accounts.sign_up("ravi@example.com", "Ravi", PASSWORD, business=SHOP)
    for email in ("a@example.com", "b@example.com", "ravi@example.com"):  # three different accounts, three attempts
        with pytest.raises(PermissionDeniedError, match=SIGN_IN_FAILED):
            accounts.sign_in(email, "wrong-password-1")
    with pytest.raises(PermissionDeniedError, match=TOO_MANY_SIGN_INS):
        accounts.sign_in("ravi@example.com", PASSWORD)  # even the right password waits
    clock.advance(seconds=61)
    assert accounts.sign_in("ravi@example.com", PASSWORD).token  # the window has moved on
    assert [e.details for e in accounts.events() if e.event == "rate_limited"] == ["sign-in"]


def test_the_limit_is_checked_before_any_password_work(limited, monkeypatch):
    accounts, _ = limited
    for _ in range(3):
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("nobody@example.com", "x")
    monkeypatch.setattr(accounts_module, "burn_time", lambda *a: pytest.fail("password hashing ran while limited"))
    monkeypatch.setattr(accounts_module, "verify_password", lambda *a: pytest.fail("password hashing ran while limited"))
    with pytest.raises(PermissionDeniedError, match=TOO_MANY_SIGN_INS):
        accounts.sign_in("nobody@example.com", "x")


def test_sign_ups_are_limited_per_hour(limited):
    accounts, clock = limited
    accounts.sign_up("one@example.com", "One", PASSWORD, business=SHOP)
    with pytest.raises(ValidationError):
        accounts.sign_up("bad-email", "Two", PASSWORD, business=SHOP)  # a failed attempt counts too
    with pytest.raises(PermissionDeniedError, match=TOO_MANY_SIGN_UPS):
        accounts.sign_up("three@example.com", "Three", PASSWORD, business=SHOP)
    clock.advance(minutes=61)
    assert accounts.sign_up("three@example.com", "Three", PASSWORD, business=SHOP).token


def test_the_limits_are_configurable(monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_SIGN_IN_ATTEMPTS_PER_MINUTE", "12")
    monkeypatch.setenv("FORQEN_SIGN_UPS_PER_HOUR", "4")
    settings = load_settings()
    assert (settings.sign_in_attempts_per_minute, settings.sign_ups_per_hour) == (12, 4)
    monkeypatch.delenv("FORQEN_SIGN_IN_ATTEMPTS_PER_MINUTE")
    monkeypatch.delenv("FORQEN_SIGN_UPS_PER_HOUR")
    assert (load_settings().sign_in_attempts_per_minute, load_settings().sign_ups_per_hour) == (30, 20)


def test_the_window_slides(limited):
    accounts, clock = limited
    start = clock.now
    for seconds in (0, 20, 40):  # three attempts in the first 40 seconds
        clock.now = start + timedelta(seconds=seconds)
        with pytest.raises(PermissionDeniedError, match=SIGN_IN_FAILED):
            accounts.sign_in("x@example.com", "y")
    clock.now = start + timedelta(seconds=60)  # the first attempt has left the one-minute window; two remain
    with pytest.raises(PermissionDeniedError, match=SIGN_IN_FAILED):
        accounts.sign_in("x@example.com", "y")
    with pytest.raises(PermissionDeniedError, match=TOO_MANY_SIGN_INS):
        accounts.sign_in("x@example.com", "y")
