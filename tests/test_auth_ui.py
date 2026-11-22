"""The app shell with real accounts (demo mode off) and in demo mode, in a real Streamlit runtime."""

from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT, Environment, Settings
from forqen.data.database import SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.errors import PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role
from forqen.services.accounts import AccountService
from forqen.services.auth import AccessControl
from forqen.services.security.passwords import ScryptParams

APP = str(PROJECT_ROOT / "app.py")
CHEAP = ScryptParams(n=2**10, r=8, p=1)
PASSWORD = "harbour-lantern-42"
TOKEN = "fq_session_token"


@pytest.fixture
def real_mode(tmp_path, monkeypatch):
    """Demo mode off, a temporary database with two real businesses and the demo seed."""
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    st.cache_resource.clear()
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "ui.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    seed_demo_data(db)
    accounts = AccountService(db, settings, params=CHEAP)
    ravi = accounts.sign_up("ravi@example.com", "Ravi Kumar", PASSWORD,
                            business=BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    priya = accounts.sign_up("priya@example.com", "Priya Shah", PASSWORD,
                             business=BusinessProfileInput("Priya Textiles", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    with db.transaction() as conn:  # both finished the first-run setup step (tested on its own elsewhere)
        conn.execute("UPDATE businesses SET setup_done = 1")
    yield accounts, AccessControl(db), ravi, priya
    st.cache_resource.clear()


def run(token: str | None = None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    if token:
        at.session_state[TOKEN] = token
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def open_auth_page(at: AppTest, url_path: str) -> AppTest:
    """Open a signed-out page registered by st.navigation (AppTest only switches to files)."""
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == url_path)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [str(getattr(h, "proto", "")) for h in at.get("html")]
    return "\n".join(parts)


def test_without_a_session_only_the_sign_in_page_exists(real_mode):
    at = run()
    page = text(at)
    assert "Your business," in page and "explained." in page  # Welcome, at the root
    assert {"Log in", "Create account →"} <= {b.label for b in at.button}
    assert "View as demo user" not in page
    login = text(open_auth_page(at, "login"))
    assert "Forgot your password?" in [str(getattr(p.proto, "label", "")) for p in at.get("page_link")]  # Phase 8.3: a link to the reset page
    assert "fq_pages" not in at.session_state  # no protected page was even built for this run
    assert [b.label for b in at.button if b.label == "Log out"] == []


def test_an_unknown_or_ended_session_shows_the_sign_in_page(real_mode):
    accounts, _, ravi, _ = real_mode
    assert "Your business," in text(run("not-a-real-token"))
    accounts.sign_out(ravi.token)
    assert "Your business," in text(run(ravi.token))


def test_signed_in_the_sidebar_shows_the_user_their_role_and_only_their_businesses(real_mode):
    _, _, ravi, _ = real_mode
    at = run(ravi.token)
    page = text(at)
    assert "Ravi Kumar" in page and "Owner in this business" in page
    business = next(s for s in at.selectbox if s.label == "Business")
    assert list(business.options) == ["Ravi Hardware"]  # not Priya's, not the demo ones
    assert "View as demo user" not in page and any(b.label == "Log out" for b in at.button)


def test_log_out_ends_the_session_on_the_server(real_mode):
    accounts, _, ravi, _ = real_mode
    at = run(ravi.token)
    next(b for b in at.button if b.label == "Log out").click().run()
    assert "Your business," in text(at)
    assert accounts.principal_for(ravi.token) is None


def test_a_temporary_password_allows_only_the_change_password_page(real_mode):
    accounts, access, ravi, _ = real_mode
    ctx = access.open_business(ravi.principal, access.accessible_businesses(ravi.principal)[0][0].id)
    _, code = accounts.create_invite(ctx, Role.VIEWER)
    meera = accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code)
    temporary = accounts.reset_member_password(ctx, meera.principal.user.id)
    signed = accounts.sign_in("meera@example.com", temporary)
    page = text(run(signed.token))
    assert "Choose a new password" in page and "Business" not in [s.label for s in run(signed.token).selectbox]


def test_a_viewer_cannot_import_data(real_mode):
    from forqen.app_factory import build_services

    accounts, access, ravi, _ = real_mode
    ctx = access.open_business(ravi.principal, access.accessible_businesses(ravi.principal)[0][0].id)
    _, code = accounts.create_invite(ctx, Role.VIEWER)
    viewer = accounts.sign_up("viewer@example.com", "Vik", PASSWORD, invite_code=code)
    services = build_services()
    viewer_ctx = services.access.open_business(viewer.principal, ctx.business.id)
    with pytest.raises(PermissionDeniedError):
        services.finance.load_demo_data(viewer_ctx, months=1)
    with pytest.raises(PermissionDeniedError):
        services.sales.delete_import(viewer_ctx, "any")


def test_demo_mode_shows_the_banner_on_every_page_and_the_switcher(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "true")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "demo.db"))
    st.cache_resource.clear()
    try:
        at = run()
        page = text(at)
        assert "Demo mode, not secure, synthetic data only" in page and "View as demo user" in [s.label for s in at.selectbox]
        assert "Sign in to ForQen" not in page
    finally:
        st.cache_resource.clear()


def test_every_protected_page_needs_a_session(real_mode):
    """Signed out, the only pages that exist are Welcome (the default), Log in and Create account: any page of the
    signed-in app (home, finance, sales, members, account, ...) shows Log in, and no protected page is built at all."""
    _, _, ravi, _ = real_mode
    signed_in = run(ravi.token)
    protected = set(signed_in.session_state["fq_pages"])
    assert {"", "finance", "finance-import", "sales", "members", "data", "privacy", "settings"} <= protected  # "" = Home
    signed_out = run()
    from forqen.frontend.pages import PUBLIC_PATHS

    assert set(signed_out.session_state["fq_auth_pages"]) == {"welcome", "login", "signup", *PUBLIC_PATHS}  # and the public pages (8.3)
    assert not protected & {"welcome", "login", "signup"} and "fq_pages" not in signed_out.session_state


def test_a_user_can_never_open_another_users_business(real_mode):
    _, access, ravi, priya = real_mode
    priya_business = access.accessible_businesses(priya.principal)[0][0].id
    with pytest.raises(PermissionDeniedError):
        access.open_business(ravi.principal, priya_business)
    with pytest.raises(PermissionDeniedError):
        access.open_business(ravi.principal, "biz_demo_traders")  # nor a demo business
    with pytest.raises(PermissionDeniedError):
        access.remember_business(ravi.principal, priya_business)
