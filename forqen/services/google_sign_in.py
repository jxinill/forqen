"""Sign in with Google: OpenID Connect, authorization code flow with PKCE (docs/GOOGLE_SIGN_IN.md).

ForQen asks Google only for the person's name and email (scopes "openid email profile"; the profile scope is what carries
the name). The flow:

1. `start` makes a one-time state, a nonce and a PKCE verifier, kept here on the server for ten minutes, plus a binding
   value the browser keeps in a short-lived cookie: the person returning from Google must be the one who left.
2. Google sends the browser back to the redirect address with a code and the state. `finish` checks the state (once
   only, not expired) and the binding, exchanges the code (with the verifier) at Google's token endpoint, and checks
   the ID token's signature, audience, issuer, expiry and nonce (google-auth).
3. Only the identity (subject, email, whether Google verified it, name) leaves this module. The access and ID tokens
   are dropped at once: nothing from Google is stored or logged except the subject and email of a linked account.

The provider is a small interface so tests use a fake one; nothing in the tests talks to Google.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import urlencode

from forqen.config import GoogleSettings
from forqen.errors import ForqenError
from forqen.i18n import lt

from .accounts import AccountService, ExternalIdentity, LinkNeeded, SignedIn

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "openid email profile"
STATE_LIFETIME = timedelta(minutes=10)
MAX_PENDING = 1000
FAILED = lt("services.google_sign_in.google_sign_in_did_not_work")


class GoogleSignInError(ForqenError):
    """Google sign-in did not complete. The message never says why in a way that helps an attacker."""


class IdentityProvider(Protocol):
    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str: ...

    def identity(self, *, code: str, code_verifier: str, nonce: str) -> ExternalIdentity: ...


@dataclass(frozen=True)
class _Pending:
    verifier: str
    nonce: str
    binding_hash: str
    created: datetime
    mode: str


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class Started:
    url: str  # Google's sign-in page for this attempt
    binding: str  # kept by the browser in a short-lived cookie until the person comes back


class GoogleOIDC:
    """The real provider: Google's endpoints over HTTPS, the ID token checked with google-auth."""

    def __init__(self, settings: GoogleSettings, *, http_post: Callable | None = None, verify_token: Callable | None = None) -> None:
        self._settings = settings
        self._post = http_post
        self._verify = verify_token

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        query = {"client_id": self._settings.client_id, "redirect_uri": self._settings.redirect_uri, "response_type": "code",
                 "scope": SCOPES, "state": state, "nonce": nonce, "code_challenge": code_challenge,
                 "code_challenge_method": "S256", "prompt": "select_account"}  # fmt: skip
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    def _exchange(self, code: str, code_verifier: str) -> str:
        """The ID token for the code. The access token in the same response is never kept."""
        form = {"code": code, "client_id": self._settings.client_id, "client_secret": self._settings.client_secret,
                "redirect_uri": self._settings.redirect_uri, "grant_type": "authorization_code", "code_verifier": code_verifier}  # fmt: skip
        if self._post is not None:
            status, body = self._post(TOKEN_URL, form)
        else:
            import httpx

            response = httpx.post(TOKEN_URL, data=form, timeout=10.0)
            status, body = response.status_code, response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        if status != 200 or not isinstance(body, dict) or not body.get("id_token"):
            logger.warning("Google sign-in: the token exchange failed (HTTP %s).", status)  # never the body: it may hold tokens
            raise GoogleSignInError(str(FAILED))
        return str(body["id_token"])

    def _claims(self, id_token: str) -> dict:
        if self._verify is not None:
            return self._verify(id_token, self._settings.client_id)
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token as google_id_token

        # Checks the signature against Google's published keys, the audience (our client id), the issuer and the expiry.
        return google_id_token.verify_oauth2_token(id_token, google_requests.Request(), audience=self._settings.client_id)

    def identity(self, *, code: str, code_verifier: str, nonce: str) -> ExternalIdentity:
        try:
            claims = self._claims(self._exchange(code, code_verifier))
        except GoogleSignInError:
            raise
        except Exception as exc:  # noqa: BLE001  (network, an invalid or expired token): the details stay out of the log
            logger.warning("Google sign-in: the ID token could not be checked (%s).", type(exc).__name__)
            raise GoogleSignInError(str(FAILED)) from None
        if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com") or claims.get("nonce") != nonce:
            logger.warning("Google sign-in: the ID token's issuer or nonce did not match.")
            raise GoogleSignInError(str(FAILED))
        return ExternalIdentity("google", str(claims.get("sub", "")), str(claims.get("email", "")), claims.get("email_verified") is True,
                                str(claims.get("name", "")))  # fmt: skip


class GoogleSignIn:
    """The flow, process-wide: pending attempts are kept in memory for ten minutes and used once."""

    def __init__(self, provider: IdentityProvider, accounts: AccountService, *, clock: Callable[[], datetime] | None = None) -> None:
        self._provider = provider
        self._accounts = accounts
        self._clock = clock or (lambda: datetime.now(UTC))
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def start(self, mode: str = "login") -> Started:
        state, nonce, verifier, binding = (secrets.token_urlsafe(32) for _ in range(4))
        now = self._clock()
        with self._lock:
            self._forget_expired(now)
            if len(self._pending) >= MAX_PENDING:  # never grows without bound
                self._pending.pop(next(iter(self._pending)))
            self._pending[_sha256(state)] = _Pending(verifier, nonce, _sha256(binding), now, mode)
        return Started(self._provider.authorization_url(state=state, nonce=nonce, code_challenge=_challenge(verifier)), binding)

    def _forget_expired(self, now: datetime) -> None:
        for key in [k for k, p in self._pending.items() if now - p.created > STATE_LIFETIME]:
            del self._pending[key]

    def finish(self, *, state: str, code: str, binding: str | None) -> SignedIn | LinkNeeded:
        """Complete a sign-in from Google's redirect. Raises GoogleSignInError (or the account's own refusal)."""
        now = self._clock()
        with self._lock:
            self._forget_expired(now)
            pending = self._pending.pop(_sha256(state or ""), None)  # one use only
        if pending is None:
            self._accounts.record_event("google_failure", details="unknown or expired state")
            raise GoogleSignInError(str(FAILED))
        if not binding or not secrets.compare_digest(_sha256(binding), pending.binding_hash):
            self._accounts.record_event("google_failure", details="returned in a different browser")
            raise GoogleSignInError(str(FAILED))
        if not code:
            self._accounts.record_event("google_failure", details="no code")
            raise GoogleSignInError(str(FAILED))
        try:
            identity = self._provider.identity(code=code, code_verifier=pending.verifier, nonce=pending.nonce)
        except GoogleSignInError:
            self._accounts.record_event("google_failure", details="the provider's answer could not be checked")
            raise
        return self._accounts.external_sign_in(identity)

    def cancelled(self, state: str) -> None:
        """The person cancelled on Google's page (or Google returned an error): forget the attempt."""
        with self._lock:
            self._pending.pop(_sha256(state or ""), None)
        self._accounts.record_event("google_failure", details="cancelled or refused at Google")


def build(settings: GoogleSettings, accounts: AccountService) -> GoogleSignIn | None:
    """The Google sign-in flow, or None when it is not configured (then the button does not appear)."""
    return GoogleSignIn(GoogleOIDC(settings), accounts) if settings.configured else None


__all__ = ["GoogleOIDC", "GoogleSignIn", "GoogleSignInError", "IdentityProvider", "Started", "build"]
