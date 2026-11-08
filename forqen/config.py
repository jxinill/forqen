"""Application settings, loaded from environment variables and an optional `.env` file.

Precedence: real environment variables > `.env` file > built-in defaults.
API keys are read only from the environment or `.env` (which is git-ignored), never from
code, and are excluded from `repr()` so they cannot leak into logs or the UI.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from forqen.errors import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "forqen.db"
DEFAULT_BACKGROUND_MODEL = PROJECT_ROOT / "data" / "models" / "u2netp.onnx"

_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class AuthMode(StrEnum):
    DEMO = "demo"  # FORQEN_DEMO_MODE=true: pick a synthetic user, no authentication. Local development only.
    PASSWORD = "password"  # Real accounts: email and password, server-side sessions (the default).


class AIProviderName(StrEnum):
    NONE = "none"
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"
    GEMINI = "gemini"

    @property
    def label(self) -> str:
        return {"none": "None", "ollama": "Ollama (local)", "openai_compatible": "OpenAI-compatible",
                "gemini": "Google Gemini"}[self.value]  # fmt: skip


_DEFAULT_AI_BASE_URLS = {AIProviderName.OLLAMA: "http://localhost:11434"}
# Google's current stable Flash model (Gemini API models page, Oct 2026). Override with FORQEN_AI_MODEL.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"


@dataclass(frozen=True)
class AISettings:
    provider: AIProviderName = AIProviderName.NONE
    model: str = ""
    base_url: str = ""
    api_key: str | None = field(default=None, repr=False)
    timeout_seconds: float = 30.0
    share_names: bool = False  # send customer/supplier names to the AI provider (off by default)
    # Resilience (forqen/ai/resilience.py)
    fallback_model: str = ""  # tried once when the main model still fails after its retries
    time_budget_seconds: float = 20.0  # most a user question may wait for the AI before verified figures are shown
    breaker_failures: int = 3  # consecutive failed questions that pause AI calls...
    breaker_cooldown_seconds: float = 120.0  # ...for this long
    image_budget_seconds: float = 60.0  # reading a photo takes longer than answering a question, and someone is watching it being read
    free_tier: bool = True  # on a provider's free tier: bill photos say not to use real bills yet (FORQEN_AI_FREE_TIER=false when paid)

    @property
    def enabled(self) -> bool:
        return self.provider is not AIProviderName.NONE

    @property
    def missing_requirement(self) -> str | None:
        """Why a selected provider cannot run yet (e.g. no API key), or None."""
        if self.provider is AIProviderName.GEMINI and not self.api_key:
            return "Gemini is selected but GEMINI_API_KEY is not set. Add it to your .env file and restart ForQen."
        return None

    def safe_summary(self) -> dict[str, str]:
        """Settings suitable for display. The API key is reported only as set / not set."""
        return {
            "Provider": self.provider.value,
            "Model": self.model or "—",
            "Base URL": self.base_url or "—",
            "API key": "set" if self.api_key else "not set",
            "Timeout": f"{self.timeout_seconds:g} s",
            "Fallback model": self.fallback_model or "—",
            "Time budget per question": f"{self.time_budget_seconds:g} s",
        }


@dataclass(frozen=True)
class GoogleSettings:
    """Sign in with Google (OpenID Connect). Without all three values, the Google button does not appear."""

    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    redirect_uri: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.redirect_uri)


def _load_google_settings(values: Mapping[str, str], env: Environment) -> GoogleSettings:
    client_id = values.get("FORQEN_GOOGLE_CLIENT_ID", "").strip()
    secret = values.get("FORQEN_GOOGLE_CLIENT_SECRET", "").strip()
    redirect = values.get("FORQEN_GOOGLE_REDIRECT_URI", "").strip()
    given = [bool(client_id), bool(secret), bool(redirect)]
    if any(given) and not all(given):
        raise ConfigurationError("Sign in with Google needs FORQEN_GOOGLE_CLIENT_ID, FORQEN_GOOGLE_CLIENT_SECRET and "
                                 "FORQEN_GOOGLE_REDIRECT_URI together (see docs/GOOGLE_SIGN_IN.md), or none of them.")  # fmt: skip
    if redirect:
        from urllib.parse import urlparse

        parsed = urlparse(redirect)
        local = parsed.hostname in ("localhost", "127.0.0.1")
        if parsed.scheme not in ("http", "https") or not parsed.hostname or (parsed.scheme == "http" and not local):
            raise ConfigurationError("FORQEN_GOOGLE_REDIRECT_URI must be an https address (http only for localhost).")
        if env is Environment.PRODUCTION and parsed.scheme != "https":
            raise ConfigurationError("FORQEN_GOOGLE_REDIRECT_URI must use https in production.")
    return GoogleSettings(client_id, secret, redirect)


@dataclass(frozen=True)
class Settings:
    env: Environment = Environment.DEVELOPMENT
    demo_mode: bool = False  # FORQEN_DEMO_MODE: the demo user switcher, no authentication; never in production
    database_path: Path = DEFAULT_DATABASE_PATH
    seed_demo_data: bool = True
    seed_demo_finance: bool = False  # 12 months of synthetic finance data for the demo businesses at startup
    log_level: str = "INFO"
    ai: AISettings = field(default_factory=AISettings)
    session_idle_minutes: float = 120.0  # a session ends after this long without activity...
    session_max_days: float = 7.0  # ...and in any case this long after sign-in
    sign_in_attempts_per_minute: int = 30  # across all accounts, on top of each account's own lockout
    sign_ups_per_hour: int = 20  # new accounts across the whole app
    backup_keep_daily: int = 7  # backup rotation: the newest copy of each of the last N days with a backup...
    backup_keep_weekly: int = 4  # ...and of each of the last N weeks
    inventory_slow_moving_days: int = 60  # sold and tracked products with stock but no sales for this long
    question_log_days: int = 180  # assistant question log entries are deleted after this many days
    google: GoogleSettings = field(default_factory=GoogleSettings)
    # Removing a product photo's background on this computer: the small U²-Net model (optional, outside the repository)
    background_model: Path = DEFAULT_BACKGROUND_MODEL

    @property
    def is_production(self) -> bool:
        return self.env is Environment.PRODUCTION

    @property
    def shows_error_details(self) -> bool:
        """Tracebacks and file paths are shown in the browser only in development; everywhere else only in the log."""
        return self.env is Environment.DEVELOPMENT

    @property
    def auth_mode(self) -> AuthMode:
        return AuthMode.DEMO if self.demo_mode else AuthMode.PASSWORD


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse a simple `.env` file: KEY=VALUE lines, `#` comments, optional quotes."""
    values: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ConfigurationError(f"{path.name}, line {lineno}: expected KEY=VALUE.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def _resolve_env_file(environ: Mapping[str, str]) -> Path | None:
    override = environ.get("FORQEN_ENV_FILE")
    if override is None:
        return DEFAULT_ENV_FILE
    return Path(override) if override.strip() else None


def _choice[E: StrEnum](values: Mapping[str, str], key: str, enum_cls: type[E], default: E) -> E:
    raw = values.get(key, "").strip().lower()
    if not raw:
        return default
    try:
        return enum_cls(raw)
    except ValueError:
        allowed = ", ".join(member.value for member in enum_cls)
        raise ConfigurationError(f"{key}={raw!r} is not valid. Use one of: {allowed}.") from None


def _bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = values.get(key, "").strip().lower()
    if not raw:
        return default
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigurationError(f"{key} must be true or false, not {raw!r}.")


def _positive_int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = values.get(key, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) <= 0:
        raise ConfigurationError(f"{key} must be a whole number of days above zero, not {raw!r}.")
    return int(raw)


def _positive_float(values: Mapping[str, str], key: str, default: float) -> float:
    raw = values.get(key, "").strip()
    if not raw:
        return default
    try:
        number = float(raw)
    except ValueError:
        raise ConfigurationError(f"{key} must be a number, not {raw!r}.") from None
    if number <= 0:
        raise ConfigurationError(f"{key} must be greater than zero.")
    return number


def _load_ai_settings(values: Mapping[str, str]) -> AISettings:
    gemini_key = values.get("GEMINI_API_KEY", "").strip() or None
    # Convenience: a GEMINI_API_KEY with no explicit provider selects Gemini.
    default_provider = AIProviderName.GEMINI if gemini_key else AIProviderName.NONE
    provider = _choice(values, "FORQEN_AI_PROVIDER", AIProviderName, default_provider)
    model = values.get("FORQEN_AI_MODEL", "").strip()
    base_url = values.get("FORQEN_AI_BASE_URL", "").strip() or _DEFAULT_AI_BASE_URLS.get(provider, "")
    base_url = base_url.rstrip("/")
    api_key = values.get("FORQEN_AI_API_KEY", "").strip() or None
    timeout = _positive_float(values, "FORQEN_AI_TIMEOUT_SECONDS", 30.0)
    share_names = _bool(values, "FORQEN_AI_SHARE_NAMES", default=False)
    resilience = {
        "fallback_model": values.get("FORQEN_AI_FALLBACK_MODEL", "").strip(),
        "time_budget_seconds": _positive_float(values, "FORQEN_AI_TIME_BUDGET_SECONDS", 20.0),
        "breaker_failures": int(_positive_float(values, "FORQEN_AI_BREAKER_FAILURES", 3)),
        "breaker_cooldown_seconds": _positive_float(values, "FORQEN_AI_BREAKER_COOLDOWN_SECONDS", 120.0),
        "image_budget_seconds": _positive_float(values, "FORQEN_AI_IMAGE_BUDGET_SECONDS", 60.0),
        "free_tier": _bool(values, "FORQEN_AI_FREE_TIER", default=True),
    }

    if provider is AIProviderName.NONE:
        return AISettings(timeout_seconds=timeout, free_tier=resilience["free_tier"])
    if provider is AIProviderName.GEMINI:
        # A missing key is not fatal: the app runs and explains how to configure AI.
        return AISettings(provider, model or DEFAULT_GEMINI_MODEL, "", gemini_key or api_key, timeout, share_names, **resilience)
    if not model:
        raise ConfigurationError("FORQEN_AI_MODEL is required when FORQEN_AI_PROVIDER is set.")
    if not base_url:
        raise ConfigurationError(f"FORQEN_AI_BASE_URL is required for provider {provider.value!r}.")
    if not base_url.startswith(("http://", "https://")):
        raise ConfigurationError("FORQEN_AI_BASE_URL must start with http:// or https://.")
    return AISettings(provider, model, base_url, api_key, timeout, share_names, **resilience)


def running_tests() -> bool:
    """Whether this process is the test suite (pytest), the only place the demo user switcher may exist."""
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def load_settings(
    environ: Mapping[str, str] | None = None,
    env_file: Path | None | bool = True,
) -> Settings:
    """Build validated settings.

    `environ` defaults to `os.environ`. `env_file=True` means "use FORQEN_ENV_FILE, or the
    project `.env`"; pass a path to use a specific file, or None to skip `.env` entirely.
    """
    environ = os.environ if environ is None else environ
    if env_file is True:
        env_file = _resolve_env_file(environ)

    values: dict[str, str] = {}
    if isinstance(env_file, Path) and env_file.is_file():
        values.update(parse_env_file(env_file))
    values.update(environ)

    env = _choice(values, "FORQEN_ENV", Environment, Environment.DEVELOPMENT)
    # The app always uses real sign-in. The demo user switcher and the seeded demo businesses exist only for the test
    # suite: outside pytest these switches are ignored, so they cannot be turned on in a running app.
    testing = running_tests()
    demo_mode = testing and _bool(values, "FORQEN_DEMO_MODE", default=False)
    if env is Environment.PRODUCTION and demo_mode:
        raise ConfigurationError("The demo user switcher cannot run with FORQEN_ENV=production.")
    if not testing and (values.get("FORQEN_DEMO_MODE", "").strip() or values.get("FORQEN_AUTH_MODE", "").strip()):
        logging.getLogger(__name__).warning("FORQEN_DEMO_MODE and FORQEN_AUTH_MODE are no longer used and are ignored: "
                                            "ForQen always asks users to sign in.")  # fmt: skip

    db_raw = values.get("FORQEN_DATABASE_PATH", "").strip()
    database_path = Path(db_raw) if db_raw else DEFAULT_DATABASE_PATH
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path

    log_level = (values.get("FORQEN_LOG_LEVEL", "").strip() or "INFO").upper()
    if log_level not in _LOG_LEVELS:
        raise ConfigurationError(f"FORQEN_LOG_LEVEL must be one of: {', '.join(sorted(_LOG_LEVELS))}.")

    return Settings(
        env=env,
        demo_mode=demo_mode,
        database_path=database_path,
        # Seeded demo businesses: tests only (the app offers "Explore a sample business" instead).
        seed_demo_data=testing and _bool(values, "FORQEN_SEED_DEMO_DATA", default=env is not Environment.PRODUCTION),
        seed_demo_finance=testing and _bool(values, "FORQEN_SEED_DEMO_FINANCE", default=env is Environment.DEVELOPMENT),
        log_level=log_level,
        ai=_load_ai_settings(values),
        session_idle_minutes=_positive_float(values, "FORQEN_SESSION_IDLE_MINUTES", 120.0),
        session_max_days=_positive_float(values, "FORQEN_SESSION_MAX_DAYS", 7.0),
        sign_in_attempts_per_minute=_positive_int(values, "FORQEN_SIGN_IN_ATTEMPTS_PER_MINUTE", 30),
        sign_ups_per_hour=_positive_int(values, "FORQEN_SIGN_UPS_PER_HOUR", 20),
        backup_keep_daily=_positive_int(values, "FORQEN_BACKUP_KEEP_DAILY", 7),
        backup_keep_weekly=_positive_int(values, "FORQEN_BACKUP_KEEP_WEEKLY", 4),
        inventory_slow_moving_days=_positive_int(values, "FORQEN_INVENTORY_SLOW_MOVING_DAYS", 60),
        question_log_days=_positive_int(values, "FORQEN_QUESTION_LOG_DAYS", 180),
        google=_load_google_settings(values, env),
        background_model=_path(values, "FORQEN_BACKGROUND_MODEL", DEFAULT_BACKGROUND_MODEL),
    )


def _path(values: dict[str, str], name: str, default: Path) -> Path:
    raw = values.get(name, "").strip()
    path = Path(raw) if raw else default
    return path if path.is_absolute() else PROJECT_ROOT / path
