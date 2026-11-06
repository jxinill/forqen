"""Sign in with Google (Phase 8.0) with a fake identity provider: nothing here talks to Google.

The button appears only when configured; a new email gets a new account and a business to set up; an email that already
has an account is linked only after the ForQen password; unverified emails are refused; every failure path ends in the
same message; no token reaches the log or the security events.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import ConfigurationError, Environment, GoogleSettings, Settings, load_settings
from forqen.data.accounts import AccountRepository
from forqen.data.database import SQLiteDatabase
from forqen.data.repositories import BusinessRepository
from forqen.errors import PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services.accounts import AccountService, ExternalIdentity, LinkNeeded, SignedIn
from forqen.services.auth import AccessControl
from forqen.services.google_sign_in import GoogleOIDC, GoogleSignIn, GoogleSignInError
from forqen.services.security.passwords import ScryptParams

CHEAP = ScryptParams(n=2**10, r=8, p=1)
PASSWORD = "harbour-lantern-42"
ACCESS_TOKEN, ID_TOKEN, CLIENT_SECRET = "ya29.secret-access-token", "eyJ.secret-id-token", "GOCSPX-secret-client"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 6, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class FakeProvider:
    """Stands in for Google: hands back whatever identity the test sets, or fails."""

    def __init__(self) -> None:
        self.identity_to_return: ExternalIdentity | None = None
        self.fail = False
        self.calls: list[dict] = []

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        self.state, self.nonce = state, nonce
        return f"https://accounts.example.test/auth?state={state}"

    def identity(self, *, code: str, code_verifier: str, nonce: str) -> ExternalIdentity:
        self.calls.append({"code": code, "verifier": code_verifier, "nonce": nonce})
        if self.fail or self.identity_to_return is None:
            raise GoogleSignInError("Google sign-in did not work.")
        return self.identity_to_return


@pytest.fixture
def env(tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "g.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    clock = Clock()
    accounts = AccountService(db, settings, params=CHEAP, clock=clock)
    provider = FakeProvider()
    return db, accounts, provider, GoogleSignIn(provider, accounts, clock=clock), clock


def _identity(email="asha@example.com", *, verified=True, subject="google-sub-1", name="Asha Rao") -> ExternalIdentity:
    return ExternalIdentity("google", subject, email, verified, name)


def _round_trip(flow: GoogleSignIn, provider: FakeProvider, identity: ExternalIdentity, *, binding: str | None = "same"):
    started = flow.start("login")
    provider.identity_to_return = identity
    return flow.finish(state=provider.state, code="auth-code", binding=started.binding if binding == "same" else binding)


def _events(db) -> list[tuple[str, str, str]]:
    return [(e.event, e.email, e.details) for e in AccountRepository(db).events()]


# ---------------------------------------------------------------- configuration


def test_google_sign_in_is_off_until_all_three_settings_are_given():
    assert not load_settings({"FORQEN_ENV": "test"}, env_file=None).google.configured
    full = {"FORQEN_ENV": "test", "FORQEN_GOOGLE_CLIENT_ID": "id.apps.googleusercontent.com", "FORQEN_GOOGLE_CLIENT_SECRET": CLIENT_SECRET,
            "FORQEN_GOOGLE_REDIRECT_URI": "http://localhost:8501/"}  # fmt: skip
    assert load_settings(full, env_file=None).google.configured
    with pytest.raises(ConfigurationError, match="together"):
        load_settings({**full, "FORQEN_GOOGLE_CLIENT_SECRET": ""}, env_file=None)
    with pytest.raises(ConfigurationError, match="https"):
        load_settings({**full, "FORQEN_GOOGLE_REDIRECT_URI": "http://forqen.example.in/"}, env_file=None)
    with pytest.raises(ConfigurationError, match="production"):
        load_settings({**full, "FORQEN_ENV": "production"}, env_file=None)
    assert CLIENT_SECRET not in repr(load_settings(full, env_file=None))


def test_the_authorization_request_asks_only_for_name_and_email_with_pkce():
    url = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/")).authorization_url(state="s", nonce="n", code_challenge="c")
    assert "scope=openid+email+profile" in url and "code_challenge_method=S256" in url and "nonce=n" in url and "state=s" in url
    assert CLIENT_SECRET not in url


# ---------------------------------------------------------------- the three outcomes


def test_a_new_email_creates_an_account_and_a_business_to_set_up(env):
    db, accounts, provider, flow, _ = env
    signed = _round_trip(flow, provider, _identity())
    assert isinstance(signed, SignedIn) and signed.new_account and signed.principal.user.email == "asha@example.com"
    assert signed.principal.user.display_name == "Asha Rao"
    businesses = AccessControl(db).accessible_businesses(signed.principal)
    assert len(businesses) == 1 and not BusinessRepository(db).get(businesses[0][0].id).setup_done  # goes to business setup
    assert AccountRepository(db).credentials_by_id(signed.principal.user.id).password_hash == ""  # no ForQen password
    with pytest.raises(PermissionDeniedError):  # so nobody can log in with an empty password
        accounts.sign_in("asha@example.com", "")
    again = _round_trip(flow, provider, _identity())  # next time: straight in, no second account
    assert isinstance(again, SignedIn) and not again.new_account and again.principal.user.id == signed.principal.user.id
    assert [e for e, *_ in _events(db)].count("google_sign_in") == 2


def test_an_existing_email_links_only_after_the_forqen_password(env):
    db, accounts, provider, flow, _ = env
    accounts.sign_up("ravi@example.com", "Ravi Kumar", PASSWORD, business=BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL))
    outcome = _round_trip(flow, provider, _identity("Ravi@Example.com", subject="google-ravi"))
    assert isinstance(outcome, LinkNeeded)
    assert AccountRepository(db).identity_user("google", "google-ravi") is None  # not linked yet
    with pytest.raises(PermissionDeniedError):
        accounts.link_external(outcome.identity, "wrong-password-123")
    assert AccountRepository(db).identity_user("google", "google-ravi") is None
    signed = accounts.link_external(outcome.identity, PASSWORD)
    assert AccountRepository(db).identity_user("google", "google-ravi") == signed.principal.user.id
    direct = _round_trip(flow, provider, _identity("ravi@example.com", subject="google-ravi"))
    assert isinstance(direct, SignedIn) and direct.principal.user.id == signed.principal.user.id
    events = [e for e, *_ in _events(db)]
    assert "google_link_requested" in events and "google_link" in events and "login_failure" in events


def test_an_unverified_google_email_is_refused(env):
    db, accounts, provider, flow, _ = env
    with pytest.raises(PermissionDeniedError, match="not verified"):
        _round_trip(flow, provider, _identity(verified=False))
    assert not AccountRepository(db).email_exists("asha@example.com")
    assert ("google_failure", "asha@example.com", "email not verified by the provider") in _events(db)


# ---------------------------------------------------------------- failure paths


def test_every_failure_path_ends_in_the_same_message(env):
    db, _, provider, flow, clock = env
    started = flow.start("login")
    provider.identity_to_return = _identity()
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding="another-browser")  # came back in a different browser
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding=started.binding)  # the state was used up by that attempt
    with pytest.raises(GoogleSignInError):
        flow.finish(state="made-up-state", code="c", binding=started.binding)
    late = flow.start("login")
    clock.now += timedelta(minutes=11)
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding=late.binding)  # expired after ten minutes
    provider.fail = True
    failing = flow.start("login")
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding=failing.binding)  # Google's answer could not be checked
    cancelled = flow.start("login")
    flow.cancelled(provider.state)
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding=cancelled.binding)
    details = [d for e, _, d in _events(db) if e == "google_failure"]
    assert "returned in a different browser" in details and "unknown or expired state" in details
    assert "the provider's answer could not be checked" in details and "cancelled or refused at Google" in details


def test_the_real_provider_checks_issuer_and_nonce_and_keeps_no_token(caplog):
    posted = {}

    def post(url, form):
        posted.update(form)
        return 200, {"access_token": ACCESS_TOKEN, "id_token": ID_TOKEN, "token_type": "Bearer"}

    def verify(token, audience):
        assert token == ID_TOKEN and audience == "cid"
        return {"iss": "https://accounts.google.com", "sub": "123", "email": "asha@example.com", "email_verified": True,
                "name": "Asha Rao", "nonce": "the-nonce"}  # fmt: skip

    provider = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/"), http_post=post, verify_token=verify)
    with caplog.at_level(logging.DEBUG):
        identity = provider.identity(code="code", code_verifier="verifier", nonce="the-nonce")
        assert identity == ExternalIdentity("google", "123", "asha@example.com", True, "Asha Rao")
        assert posted["code_verifier"] == "verifier" and posted["grant_type"] == "authorization_code"
        with pytest.raises(GoogleSignInError):
            provider.identity(code="code", code_verifier="verifier", nonce="a-different-nonce")  # a replayed ID token
        bad = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/"), http_post=lambda u, f: (400, {"error": ACCESS_TOKEN}),
                         verify_token=verify)  # fmt: skip
        with pytest.raises(GoogleSignInError):
            bad.identity(code="code", code_verifier="v", nonce="the-nonce")
        broken = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/"), http_post=post,
                            verify_token=lambda t, a: (_ for _ in ()).throw(ValueError(f"bad token {t}")))  # fmt: skip
        with pytest.raises(GoogleSignInError):
            broken.identity(code="code", code_verifier="v", nonce="the-nonce")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert ACCESS_TOKEN not in logged and ID_TOKEN not in logged and CLIENT_SECRET not in logged


def test_no_token_reaches_the_security_events(env):
    db, _, provider, flow, _ = env
    _round_trip(flow, provider, _identity())
    flow.start("login")
    provider.fail = True
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="secret-code-value", binding="x")
    everything = repr(_events(db))
    assert "secret-code-value" not in everything and provider.nonce not in everything and "auth-code" not in everything


# ---------------------------------------------------------------- the pages


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    st.cache_resource.clear()
    yield monkeypatch
    st.cache_resource.clear()


def _login_page() -> None:
    from forqen.frontend.pages.account import render_sign_in
    from forqen.frontend.state import get_services

    render_sign_in(get_services())


def _labels(at: AppTest) -> list[str]:
    return [b.label for b in at.button]


def test_the_google_button_is_hidden_when_not_configured(app_env):
    at = AppTest.from_function(_login_page, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Continue with Google" not in _labels(at)


def test_the_google_button_appears_when_configured(app_env):
    app_env.setenv("FORQEN_GOOGLE_CLIENT_ID", "id.apps.googleusercontent.com")
    app_env.setenv("FORQEN_GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    app_env.setenv("FORQEN_GOOGLE_REDIRECT_URI", "http://localhost:8501/")
    at = AppTest.from_function(_login_page, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Continue with Google" in _labels(at)


def test_the_link_form_asks_for_the_forqen_password_once(app_env, tmp_path):
    settings = Settings(env=Environment.TEST, database_path=tmp_path / "ui.db")
    db = SQLiteDatabase(settings.database_path)
    db.migrate()
    AccountService(db, settings, params=CHEAP).sign_up("ravi@example.com", "Ravi Kumar", PASSWORD,
                                                       business=BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    at = AppTest.from_function(_login_page, default_timeout=60)
    at.session_state["fq_google_link"] = _identity("ravi@example.com", subject="google-ravi")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = "\n".join(str(getattr(h, "proto", "")) for h in at.get("html"))
    assert "Link your Google account" in page and "ravi@example.com already has a ForQen account" in page
    at.text_input[0].input("not-the-password")
    [b for b in at.button if b.label == "Link and log in"][0].click().run()
    assert AccountRepository(db).identity_user("google", "google-ravi") is None
    assert [e.value for e in at.error], "the usual generic message"
    at.text_input[0].input(PASSWORD)
    [b for b in at.button if b.label == "Link and log in"][0].click().run()
    assert AccountRepository(db).identity_user("google", "google-ravi") is not None
    assert at.session_state["fq_session_token"]


# ---------------------------------------------------------------- security of the flow (Phase 8.0 review)


def test_every_sign_in_gets_its_own_random_state_and_nonce_with_pkce(env):
    _, _, provider, flow, _ = env
    seen = set()
    for _ in range(3):
        flow.start("login")
        assert provider.state not in seen and provider.nonce not in seen and len(provider.state) >= 40
        seen |= {provider.state, provider.nonce}
    url = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/")).authorization_url(state="s", nonce="n", code_challenge="c")
    assert "code_challenge=c" in url and "code_challenge_method=S256" in url


def test_a_wrong_or_reused_state_is_refused(env):
    _, _, provider, flow, _ = env
    started = flow.start("login")
    provider.identity_to_return = _identity()
    with pytest.raises(GoogleSignInError):
        flow.finish(state="not-the-state", code="c", binding=started.binding)  # wrong state
    assert isinstance(flow.finish(state=provider.state, code="c", binding=started.binding), SignedIn)  # the real one, once
    with pytest.raises(GoogleSignInError):
        flow.finish(state=provider.state, code="c", binding=started.binding)  # reused


def test_the_redirect_address_comes_only_from_the_settings():
    """Both the sign-in page address and the token exchange use the configured redirect, never one from the request."""
    posted = {}
    provider = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/"),
                          http_post=lambda url, form: (posted.update(form), (400, {}))[1], verify_token=lambda t, a: {})  # fmt: skip
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8501%2F" in provider.authorization_url(state="s", nonce="n", code_challenge="c")
    with pytest.raises(GoogleSignInError):
        provider.identity(code="c", code_verifier="v", nonce="n")
    assert posted["redirect_uri"] == "http://localhost:8501/"
    import inspect

    from forqen.frontend.pages import google_sign_in

    assert "redirect" not in inspect.getsource(google_sign_in.handle_return)  # the return reads only code, state and error


# ---- the real ID token check (google-auth), with a key made here instead of Google's: nothing contacts Google


@pytest.fixture
def signed_tokens(monkeypatch):
    import time

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.auth import crypt, jwt
    from google.oauth2 import id_token as google_id_token

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public_pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = crypt.RSASigner.from_string(private_pem, key_id="test-key")
    monkeypatch.setattr(google_id_token, "_fetch_certs", lambda request, url: {"test-key": public_pem.decode()})

    def make(**overrides) -> str:
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": "cid", "sub": "123", "email": "asha@example.com", "email_verified": True,
                  "name": "Asha Rao", "nonce": "the-nonce", "iat": now, "exp": now + 600, **overrides}  # fmt: skip
        return jwt.encode(signer, claims, header={"kid": "test-key"}).decode()

    return make


def _real_check(token: str, *, nonce: str = "the-nonce") -> ExternalIdentity:
    provider = GoogleOIDC(GoogleSettings("cid", CLIENT_SECRET, "http://localhost:8501/"), http_post=lambda url, form: (200, {"id_token": token}))
    return provider.identity(code="code", code_verifier="verifier", nonce=nonce)  # google-auth checks the token itself


def test_a_good_id_token_passes_the_google_auth_check(signed_tokens):
    assert _real_check(signed_tokens()) == ExternalIdentity("google", "123", "asha@example.com", True, "Asha Rao")


@pytest.mark.parametrize(("claims", "nonce"), [
    ({"aud": "another-client"}, "the-nonce"),  # wrong audience
    ({"exp": 1_000_000_000, "iat": 999_999_000}, "the-nonce"),  # expired
    ({"iss": "https://accounts.example.test"}, "the-nonce"),  # wrong issuer
    ({}, "a-different-nonce"),  # wrong nonce (a token from another sign-in)
], ids=["wrong-audience", "expired", "wrong-issuer", "wrong-nonce"])  # fmt: skip
def test_a_bad_id_token_is_refused(signed_tokens, claims, nonce):
    with pytest.raises(GoogleSignInError):
        _real_check(signed_tokens(**claims), nonce=nonce)


def test_a_token_signed_by_another_key_is_refused(signed_tokens):
    import base64

    good = signed_tokens()
    head, body, signature = good.split(".")
    forged = base64.urlsafe_b64encode(base64.urlsafe_b64decode(body + "==").replace(b"123", b"999")).rstrip(b"=").decode()
    with pytest.raises(GoogleSignInError):
        _real_check(f"{head}.{forged}.{signature}")


def test_the_log_in_error_never_reveals_whether_an_account_exists(env):
    """Unknown email, wrong password, a locked account and a Google-only account (no ForQen password) all get the same
    words, so the page never says whether an email has an account."""
    from forqen.services.accounts import SIGN_IN_FAILED

    db, accounts, provider, flow, _ = env
    accounts.sign_up("ravi@example.com", "Ravi Kumar", PASSWORD, business=BusinessProfileInput("Ravi Hardware", "IN", "INR", BusinessType.RETAIL))
    _round_trip(flow, provider, _identity("asha@example.com"))  # Asha has only Google

    def message(email: str, password: str) -> str:
        with pytest.raises(PermissionDeniedError) as caught:
            accounts.sign_in(email, password)
        return caught.value.user_message

    unknown = message("nobody@example.com", PASSWORD)
    wrong = message("ravi@example.com", "wrong-password-123")
    google_only = message("asha@example.com", PASSWORD)
    for _ in range(6):  # lock Ravi's account
        with pytest.raises(PermissionDeniedError):
            accounts.sign_in("ravi@example.com", "wrong-password-123")
    locked = message("ravi@example.com", PASSWORD)  # the right password, but locked
    assert unknown == wrong == google_only == locked == str(SIGN_IN_FAILED)
