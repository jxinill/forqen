"""Password hashing and password rules. Python standard library only (hashlib.scrypt, hmac, secrets).

* Hashes use scrypt with n=2**15, r=8, p=1 and a 64-byte key: about 32 MB of memory per hash, which exceeds Python's
  default `maxmem`, so an explicit limit (64 MB, or more for stronger stored parameters) is always passed.
* Each password gets its own 16-byte random salt. The parameters are stored with the salt and hash
  ("scrypt$n$r$p$salt$hash", base64), so the cost can be raised later: old hashes still verify with their own
  parameters, and `needs_rehash` tells the caller to store a stronger hash at the next successful sign-in.
* Comparisons use hmac.compare_digest.
* Rules: at least 10 characters, not a common password (bundled list), not the email address. Nothing else.
"""

from __future__ import annotations

from forqen.i18n import tr

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from forqen.errors import ValidationError

MIN_LENGTH = 10
MAX_LENGTH = 1024  # far beyond any real password; stops a huge input from being hashed
COMMON_PASSWORDS_FILE = Path(__file__).with_name("common_passwords.txt")


@dataclass(frozen=True)
class ScryptParams:
    n: int = 2**15
    r: int = 8
    p: int = 1
    dklen: int = 64
    salt_bytes: int = 16

    @property
    def maxmem(self) -> int:
        """Memory limit to pass to hashlib.scrypt: scrypt needs about 128 * n * r * p bytes."""
        return max(64 * 1024 * 1024, 2 * 128 * self.n * self.r * self.p)


PRODUCTION = ScryptParams()


def hash_password(password: str, params: ScryptParams = PRODUCTION) -> str:
    salt = secrets.token_bytes(params.salt_bytes)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=params.n, r=params.r, p=params.p,
                            maxmem=params.maxmem, dklen=params.dklen)  # fmt: skip
    return "$".join(("scrypt", str(params.n), str(params.r), str(params.p), _b64(salt), _b64(digest)))


def verify_password(password: str, stored: str | None) -> bool:
    """True if `password` matches `stored`. Uses the parameters stored with the hash. Never raises for bad input."""
    try:
        scheme, n, r, p, salt, expected = (stored or "").split("$")
        if scheme != "scrypt":
            return False
        params = ScryptParams(int(n), int(r), int(p), len(_unb64(expected)))
        digest = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), n=params.n, r=params.r, p=params.p,
                                maxmem=params.maxmem, dklen=params.dklen)  # fmt: skip
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, _unb64(expected))


def needs_rehash(stored: str, params: ScryptParams = PRODUCTION) -> bool:
    try:
        _, n, r, p, _, _ = stored.split("$")
    except ValueError:
        return True
    return (int(n), int(r), int(p)) < (params.n, params.r, params.p)


def burn_time(params: ScryptParams = PRODUCTION) -> None:
    """Spend the time of one verification (for an unknown email), so sign-in timing does not reveal which exist."""
    hashlib.scrypt(b"forqen", salt=b"\0" * params.salt_bytes, n=params.n, r=params.r, p=params.p,
                   maxmem=params.maxmem, dklen=params.dklen)  # fmt: skip


def check_password_rules(password: str, email: str = "") -> None:
    """Raise ValidationError (with a message for the user) if the password may not be used."""
    if len(password) < MIN_LENGTH:
        raise ValidationError(tr("services.security.passwords.use_at_least_characters_for_your", MIN_LENGTH=MIN_LENGTH))
    if len(password) > MAX_LENGTH:
        raise ValidationError(tr("services.security.passwords.that_password_is_too_long"))
    if password.strip().lower() in _common_passwords():
        raise ValidationError(tr("services.security.passwords.that_password_is_too_common_and"))
    if email and password.strip().lower() == email.strip().lower():
        raise ValidationError(tr("services.security.passwords.your_password_cannot_be_your_email"))


def temporary_password() -> str:
    """A one-time password for a reset: 16 characters from a URL-safe alphabet (about 96 bits)."""
    return secrets.token_urlsafe(12)


@cache
def _common_passwords() -> frozenset[str]:
    lines = COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


__all__ = ["PRODUCTION", "ScryptParams", "burn_time", "check_password_rules", "hash_password", "needs_rehash",
           "temporary_password", "verify_password"]  # fmt: skip
