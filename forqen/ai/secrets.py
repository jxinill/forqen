"""Keeping secrets and business data out of provider error details and logs.

* `safe_detail()` turns a provider's error text into something safe to log and show: no API key, no `key=` query
  parameter, no quoted values (which could echo part of a request: a question, a figure, a name), at most 300
  characters, keeping the start and the end of a longer message (the end names an exceeded quota). Field names in
  quotes ("contents[0].parts") are kept, because they are what makes a 400 diagnosable.
* `SecretFilter` removes the configured API keys from every log record, whichever library wrote it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

MAX_DETAIL = 300
_QUERY_KEY = re.compile(r"([?&](?:key|api_key|apikey)=)[^&\s\"']+", re.IGNORECASE)
_GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")  # the shape of a Google API key, configured or not
_QUOTED = re.compile(r"\"([^\"]*)\"|'([^']*)'|“([^”]*)”")
_FIELD_PATH = re.compile(r"^[a-z_][a-z0-9_]*(?:(?:\.[a-z_][a-z0-9_]*)|(?:\[\d+\]))*$", re.IGNORECASE)


def redact(text: str, secrets: Iterable[str | None] = ()) -> str:
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[REDACTED]")
    return _GOOGLE_KEY.sub("[REDACTED]", _QUERY_KEY.sub(r"\1[REDACTED]", text))


def safe_detail(text: str, secrets: Iterable[str | None] = ()) -> str:
    """The provider's error text, safe to keep in logs and answer details."""
    text = redact(" ".join(str(text or "").split()), secrets)

    def keep_field_names(match: re.Match) -> str:
        inner = next(g for g in match.groups() if g is not None)
        return match.group(0) if _FIELD_PATH.match(inner) and not inner.isdigit() else "\"…\""

    text = _QUOTED.sub(keep_field_names, text)
    if len(text) <= MAX_DETAIL:
        return text
    # Keep the start (code and status) and the end (where Google names the exceeded quota, e.g. "...metric:
    # generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20"); drop the middle.
    head = MAX_DETAIL * 2 // 5
    return text[:head].rstrip() + " … " + text[-(MAX_DETAIL - head - 3):].lstrip()


class SecretFilter(logging.Filter):
    """Removes the given secrets (and anything shaped like a Google API key) from log records."""

    def __init__(self, secrets: Iterable[str | None] = ()) -> None:
        super().__init__()
        self.secrets = tuple(s for s in secrets if s)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = redact(message, self.secrets)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True


__all__ = ["SecretFilter", "redact", "safe_detail"]
