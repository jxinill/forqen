"""Phase 8.3: Settings and Account. Password reset links (expiry, single use, no account leak, limits), changing the
password signs out other sessions, where you are signed in, the profile photo's limits, role rules on owner-only
settings, and the theme saved per person."""

from __future__ import annotations

import io
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from forqen.config import Environment, Settings
from forqen.data.database import SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType, InvoiceProfile
from forqen.models.identity import Permission, Role
from forqen.services.accounts import AccountService, mask_email
from forqen.services.auth import AccessControl
from forqen.services.security.devices import device_name
from forqen.services.security.passwords import ScryptParams

CHEAP = ScryptParams(n=2**10, r=8, p=1)
PASSWORD = "harbour-lantern-42"
NEW = "monsoon-teacup-77"
SHOP = BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL, "Maharashtra", "Pune")
BASE = "http://localhost:8501"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 22, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class Outbox:
    """A fake email service: keeps what would be sent (tests never send real email)."""

    available = True

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))

    def link(self) -> str:
        return next(line.strip() for line in self.sent[-1][2].splitlines() if "reset-password?token=" in line)

    def token(self) -> str:
        return self.link().split("token=", 1)[1]


@pytest.fixture
def env(tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "accounts.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    seed_demo_data(db)
    clock, outbox = Clock(), Outbox()
    return db, AccountService(db, settings, params=CHEAP, clock=clock, email=outbox), clock, AccessControl(db), outbox, tmp_path


def sign_up(env, email="ravi@example.com", name="Ravi Kumar"):
    _, accounts, _, access, _, _ = env
    signed = accounts.sign_up(email, name, PASSWORD, business=SHOP)
    return signed, access.open_business(signed.principal, access.accessible_businesses(signed.principal)[0][0].id)


def live_sessions(db, user_id: str) -> int:
    with db.transaction() as conn:
        return conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (user_id,)).fetchone()[0]


# ------------------------------------------------------------------ password reset links


def test_a_reset_link_works_once(env):
    db, accounts, _, _, outbox, _ = env
    signed, _ = sign_up(env)
    accounts.request_reset("Ravi@Example.com ", "10.0.0.1", BASE)
    assert len(outbox.sent) == 1 and outbox.sent[0][0] == "ravi@example.com" and outbox.link().startswith(f"{BASE}/reset-password?token=")
    token = outbox.token()
    assert accounts.reset_link_email(token) == mask_email("ravi@example.com")
    accounts.reset_with_link(token, NEW)
    assert accounts.sign_in("ravi@example.com", NEW).principal.user.id == signed.principal.user.id
    with pytest.raises(PermissionDeniedError):
        accounts.reset_with_link(token, "another-pass-99")  # single use
    assert accounts.reset_link_email(token) is None


def test_a_reset_link_expires_after_30_minutes(env):
    _, accounts, clock, _, outbox, _ = env
    sign_up(env)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    token = outbox.token()
    clock.advance(minutes=29)
    assert accounts.reset_link_email(token) is not None
    clock.advance(minutes=2)
    assert accounts.reset_link_email(token) is None
    with pytest.raises(PermissionDeniedError):
        accounts.reset_with_link(token, NEW)
    assert accounts.sign_in("ravi@example.com", PASSWORD)  # the old password still works


def test_only_the_hash_of_a_reset_token_is_stored(env):
    db, accounts, _, _, outbox, _ = env
    sign_up(env)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    with db.transaction() as conn:
        stored = [r["token_hash"] for r in conn.execute("SELECT token_hash FROM password_resets")]
    assert stored and outbox.token() not in stored and all(len(h) == 64 for h in stored)


def test_asking_for_a_reset_never_reveals_whether_an_account_exists(env):
    _, accounts, _, _, outbox, _ = env
    sign_up(env)
    known = accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    unknown = accounts.request_reset("nobody@example.com", "10.0.0.2", BASE)
    assert known - accounts._clock() == unknown - accounts._clock() == timedelta(seconds=60)  # the same answer
    assert [to for to, _, _ in outbox.sent] == ["ravi@example.com"]  # nothing is sent for an unknown email


def test_a_new_link_only_after_60_seconds(env):
    _, accounts, clock, _, outbox, _ = env
    sign_up(env)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    clock.advance(seconds=30)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    assert len(outbox.sent) == 1
    clock.advance(seconds=31)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    assert len(outbox.sent) == 2


def test_reset_requests_are_limited_per_email_and_per_address(env):
    _, accounts, clock, _, outbox, _ = env
    sign_up(env)
    for _ in range(8):
        accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
        clock.advance(seconds=61)
    assert len(outbox.sent) == 5  # per email: 5 an hour
    for n in range(12):
        accounts.request_reset(f"someone{n}@example.com", "10.9.9.9", BASE)
    sign_up(env, "meera@example.com", "Meera Shah")
    accounts.request_reset("meera@example.com", "10.9.9.9", BASE)  # the 13th from this address in the hour
    assert all(to != "meera@example.com" for to, _, _ in outbox.sent)


def test_without_an_email_service_nothing_is_sent(tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "a.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    accounts = AccountService(db, settings, params=CHEAP)  # the default: no email service
    accounts.sign_up("ravi@example.com", "Ravi Kumar", PASSWORD, business=SHOP)
    assert accounts.email_available is False
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0] == 0


def test_a_reset_signs_the_person_out_everywhere(env):
    db, accounts, _, _, outbox, _ = env
    signed, _ = sign_up(env)
    accounts.sign_in("ravi@example.com", PASSWORD)
    assert live_sessions(db, signed.principal.user.id) == 2
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    accounts.reset_with_link(outbox.token(), NEW)
    assert live_sessions(db, signed.principal.user.id) == 0


def test_a_reset_link_keeps_the_password_rules(env):
    _, accounts, _, _, outbox, _ = env
    sign_up(env)
    accounts.request_reset("ravi@example.com", "10.0.0.1", BASE)
    with pytest.raises(ValidationError):
        accounts.reset_with_link(outbox.token(), "short")
    assert accounts.reset_link_email(outbox.token()) is not None  # a refused password does not use the link up


def test_emails_are_masked():
    assert mask_email("jainil@gmail.com") == "ja•••@gmail.com" and mask_email("x") == "•••"


# ------------------------------------------------------------------ password change and sessions


def test_changing_the_password_signs_out_every_other_session(env):
    db, accounts, _, _, _, _ = env
    signed, _ = sign_up(env)
    other = accounts.sign_in("ravi@example.com", PASSWORD)
    third = accounts.sign_in("ravi@example.com", PASSWORD)
    accounts.change_password(signed.principal, PASSWORD, NEW, signed.token)
    assert accounts.principal_for(signed.token) is not None  # this one stays signed in
    assert accounts.principal_for(other.token) is None and accounts.principal_for(third.token) is None


def test_where_you_are_signed_in_lists_real_sessions_and_ends_another(env):
    db, accounts, clock, _, _, _ = env
    signed, _ = sign_up(env)
    accounts.label_session(signed.token, device_name("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537 Edg/130"))
    clock.advance(minutes=5)
    phone = accounts.sign_in("ravi@example.com", PASSWORD)
    accounts.label_session(phone.token, device_name("Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537"))
    listed = accounts.sessions(signed.principal, signed.token)
    assert [s.device for s in listed] == ["Chrome on Android", "Edge on Windows"] and [s.current for s in listed] == [False, True]
    assert not accounts.end_session(signed.principal, signed.token, 1)  # not this tab's own session
    assert accounts.end_session(signed.principal, signed.token, 0)
    assert accounts.principal_for(phone.token) is None and accounts.principal_for(signed.token) is not None


def test_someone_else_cannot_end_my_sessions(env):
    _, accounts, _, _, _, _ = env
    me, _ = sign_up(env)
    them, _ = sign_up(env, "meera@example.com", "Meera Shah")
    assert not accounts.end_session(them.principal, them.token, 5)
    assert all(not s.current for s in accounts.sessions(them.principal, me.token))  # my token is not theirs
    assert accounts.principal_for(me.token) is not None


def test_sign_out_of_all_devices(env):
    db, accounts, _, _, _, _ = env
    signed, _ = sign_up(env)
    accounts.sign_in("ravi@example.com", PASSWORD)
    assert accounts.sign_out_others(signed.principal, signed.token) == 1 and accounts.principal_for(signed.token) is not None
    accounts.sign_out_everywhere(signed.principal)
    assert accounts.principal_for(signed.token) is None


def test_device_names_are_short():
    assert device_name("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Version/17 Mobile Safari/604") == "Safari on iPhone"
    assert device_name("") == "" and device_name(None) == ""


# ------------------------------------------------------------------ profile photo


def _image(fmt: str, size=(600, 400)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, (20, 33, 61)).save(out, fmt)
    return out.getvalue()


def test_a_photo_is_resized_to_256_and_the_old_file_is_deleted(env):
    _, accounts, _, _, _, tmp = env
    signed, _ = sign_up(env)
    accounts.set_photo(signed.principal, _image("PNG"))
    folder = tmp / "profile_photos"
    first = list(folder.iterdir())
    from PIL import Image

    assert len(first) == 1 and Image.open(io.BytesIO(accounts.photo(signed.principal))).size == (256, 256)
    accounts.set_photo(signed.principal, _image("JPEG"))
    second = list(folder.iterdir())
    assert len(second) == 1 and second[0].name != first[0].name  # the old file is gone
    accounts.set_photo(signed.principal, _image("WEBP"))
    accounts.remove_photo(signed.principal)
    assert accounts.photo(signed.principal) is None and not list(folder.iterdir())


@pytest.mark.parametrize("data", [b"", b"not an image", "gif", "big"])
def test_photo_limits(env, data):
    _, accounts, _, _, _, _ = env
    signed, _ = sign_up(env)
    if data == "gif":
        data = _image("GIF")
    elif data == "big":
        data = _image("PNG") + b"\0" * (2 * 1024 * 1024)
    with pytest.raises(ValidationError):
        accounts.set_photo(signed.principal, data)
    assert accounts.photo(signed.principal) is None


def test_a_photo_keeps_no_metadata(env):
    from PIL import Image

    _, accounts, _, _, _, _ = env
    signed, _ = sign_up(env)
    image, out = Image.new("RGB", (300, 300), (1, 2, 3)), io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    image.save(out, "JPEG", exif=exif)
    accounts.set_photo(signed.principal, out.getvalue())
    assert b"SecretCamera" not in accounts.photo(signed.principal)


# ------------------------------------------------------------------ role rules and the theme


def test_owner_only_settings_keep_their_role_rules(env):
    db, accounts, _, access, _, _ = env
    owner, ctx = sign_up(env)
    from forqen.services.business_service import BusinessService

    businesses = BusinessService(db)
    invite, code = accounts.create_invite(ctx, Role.VIEWER)
    member = accounts.sign_up("meera@example.com", "Meera Shah", PASSWORD, invite_code=code)
    viewer = access.open_business(member.principal, ctx.business.id)
    with pytest.raises(PermissionDeniedError):
        businesses.set_invoice_profile(viewer, InvoiceProfile("", "", "", "", "", "", "", "", 15, "", "", ""))
    with pytest.raises(PermissionDeniedError):
        accounts.reset_member_password(viewer, owner.principal.user.id)
    from forqen.frontend.pages.sections import SETTINGS

    tabs = {t.key: t for t in SETTINGS.tabs}
    assert not tabs["invoices"].allowed(viewer) and tabs["invoices"].allowed(ctx)
    assert not tabs["members"].allowed(viewer) and tabs["members"].allowed(ctx)
    assert tabs["account"].allowed(viewer) and tabs["preferences"].allowed(viewer)
    assert ctx.can(Permission.DATA_CONTROL) and not viewer.can(Permission.DATA_CONTROL)


def test_the_theme_is_saved_per_person(env):
    db, accounts, _, access, _, _ = env
    ravi, _ = sign_up(env)
    meera, _ = sign_up(env, "meera@example.com", "Meera Shah")
    accounts.set_appearance(ravi.principal, "dark")
    accounts.set_appearance(meera.principal, "system")
    assert accounts.principal_for(ravi.token).user.appearance == "dark"
    assert accounts.principal_for(meera.token).user.appearance == "system"
    with pytest.raises(ValidationError):
        accounts.set_appearance(ravi.principal, "sepia")


def test_the_only_theme_control_is_in_settings():
    """Phase 8.3: no light/dark switch anywhere but Settings → Preferences → Theme."""
    from pathlib import Path

    pages = Path(__file__).resolve().parent.parent / "forqen" / "frontend" / "pages"
    callers = [p.name for p in pages.rglob("*.py") if "appearance.save(" in p.read_text(encoding="utf-8") and p.name != "appearance.py"]
    assert callers == ["settings_screen.py"]
    assert "switch_button" not in (pages / "appearance.py").read_text(encoding="utf-8")


def test_migration_34_adds_sessions_device_photos_and_resets(env):
    db, *_ = env
    with db.transaction() as conn:
        assert "device" in [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]
        assert "photo" in [r[1] for r in conn.execute("PRAGMA table_info(users)")]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES ('x', 'nobody', 'a', 'b')")
