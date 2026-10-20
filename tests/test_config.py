from pathlib import Path

import pytest

from forqen.config import (
    PROJECT_ROOT,
    AIProviderName,
    AuthMode,
    Environment,
    load_settings,
    parse_env_file,
)
from forqen.errors import ConfigurationError


def test_defaults_run_without_any_configuration():
    settings = load_settings(environ={}, env_file=None)
    assert settings.env is Environment.DEVELOPMENT
    assert settings.auth_mode is AuthMode.PASSWORD and settings.demo_mode is False  # real sign-in unless demo mode is on
    assert (settings.session_idle_minutes, settings.session_max_days) == (120.0, 7.0)
    assert settings.seed_demo_data is True
    assert settings.ai.provider is AIProviderName.NONE
    assert settings.ai.enabled is False
    assert settings.database_path == PROJECT_ROOT / "data" / "forqen.db"


def test_production_refuses_demo_mode():
    assert load_settings(environ={"FORQEN_ENV": "production"}, env_file=None).demo_mode is False  # off by default
    with pytest.raises(ConfigurationError, match="cannot run with FORQEN_ENV=production"):
        load_settings(environ={"FORQEN_ENV": "production", "FORQEN_DEMO_MODE": "true"}, env_file=None)


def test_the_demo_switcher_exists_only_for_the_test_suite(monkeypatch, caplog):
    assert load_settings(environ={"FORQEN_DEMO_MODE": "true"}, env_file=None).auth_mode is AuthMode.DEMO  # under pytest
    monkeypatch.setattr("forqen.config.running_tests", lambda: False)  # the running app
    with caplog.at_level("WARNING"):
        app = load_settings(environ={"FORQEN_DEMO_MODE": "true", "FORQEN_SEED_DEMO_DATA": "true",
                                     "FORQEN_SEED_DEMO_FINANCE": "true", "FORQEN_AUTH_MODE": "demo"}, env_file=None)  # fmt: skip
    assert (app.demo_mode, app.auth_mode, app.seed_demo_data, app.seed_demo_finance) == (False, AuthMode.PASSWORD, False, False)
    assert "no longer used" in caplog.text
    from forqen.services.auth import DemoAuthProvider

    monkeypatch.setattr("forqen.services.auth.running_tests", lambda: False)
    with pytest.raises(ConfigurationError, match="only for the test suite"):
        DemoAuthProvider(load_settings(environ={}, env_file=None), None)


def test_session_timeouts_can_be_configured():
    settings = load_settings(environ={"FORQEN_SESSION_IDLE_MINUTES": "30", "FORQEN_SESSION_MAX_DAYS": "1"}, env_file=None)
    assert (settings.session_idle_minutes, settings.session_max_days) == (30.0, 1.0)


def test_production_does_not_seed_demo_data_by_default():
    settings = load_settings(
        environ={"FORQEN_ENV": "production", "FORQEN_AUTH_MODE": "oidc"}, env_file=None
    )
    assert settings.seed_demo_data is False


def test_invalid_choice_lists_allowed_values():
    with pytest.raises(ConfigurationError, match="ollama"):
        load_settings(environ={"FORQEN_AI_PROVIDER": "magic"}, env_file=None)


def test_relative_database_path_resolves_against_project_root():
    settings = load_settings(environ={"FORQEN_DATABASE_PATH": "data/other.db"}, env_file=None)
    assert settings.database_path == PROJECT_ROOT / "data" / "other.db"


def test_ollama_gets_default_base_url_but_needs_model():
    with pytest.raises(ConfigurationError, match="FORQEN_AI_MODEL"):
        load_settings(environ={"FORQEN_AI_PROVIDER": "ollama"}, env_file=None)
    settings = load_settings(
        environ={"FORQEN_AI_PROVIDER": "ollama", "FORQEN_AI_MODEL": "llama3.2"}, env_file=None
    )
    assert settings.ai.base_url == "http://localhost:11434"


def test_openai_compatible_requires_base_url():
    with pytest.raises(ConfigurationError, match="BASE_URL"):
        load_settings(
            environ={"FORQEN_AI_PROVIDER": "openai_compatible", "FORQEN_AI_MODEL": "m"},
            env_file=None,
        )


def test_api_key_never_appears_in_repr_or_summary():
    secret = "sk-test-not-a-real-key-123"
    settings = load_settings(
        environ={
            "FORQEN_AI_PROVIDER": "openai_compatible",
            "FORQEN_AI_MODEL": "m",
            "FORQEN_AI_BASE_URL": "https://example.invalid/v1",
            "FORQEN_AI_API_KEY": secret,
        },
        env_file=None,
    )
    assert settings.ai.api_key == secret
    assert secret not in repr(settings)
    assert secret not in str(settings.ai.safe_summary())
    assert settings.ai.safe_summary()["API key"] == "set"


def test_env_file_is_parsed_and_overridden_by_environment(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nFORQEN_LOG_LEVEL=debug\nexport FORQEN_SEED_DEMO_DATA='false'\n"
        'FORQEN_AI_MODEL="from-file"\n',
        encoding="utf-8",
    )
    settings = load_settings(environ={"FORQEN_LOG_LEVEL": "WARNING"}, env_file=env_file)
    assert settings.log_level == "WARNING"
    assert settings.seed_demo_data is False


def test_malformed_env_file_line_is_reported(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("NOT_A_PAIR\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="line 1"):
        parse_env_file(env_file)


def test_env_file_can_be_disabled_via_environment(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("FORQEN_LOG_LEVEL=nonsense\n", encoding="utf-8")
    settings = load_settings(environ={"FORQEN_ENV_FILE": ""})
    assert settings.log_level == "INFO"
    with pytest.raises(ConfigurationError):
        load_settings(environ={"FORQEN_ENV_FILE": str(env_file)})


def test_ai_resilience_settings_have_defaults_and_can_be_set():
    defaults = load_settings(environ={"GEMINI_API_KEY": "k"}, env_file=None).ai
    assert (defaults.fallback_model, defaults.time_budget_seconds, defaults.breaker_failures,
            defaults.breaker_cooldown_seconds) == ("", 20.0, 3, 120.0)  # fmt: skip
    ai = load_settings(environ={"GEMINI_API_KEY": "k", "FORQEN_AI_FALLBACK_MODEL": " spare-model ",
                                "FORQEN_AI_TIME_BUDGET_SECONDS": "12", "FORQEN_AI_BREAKER_FAILURES": "5",
                                "FORQEN_AI_BREAKER_COOLDOWN_SECONDS": "30"}, env_file=None).ai  # fmt: skip
    assert (ai.fallback_model, ai.time_budget_seconds, ai.breaker_failures, ai.breaker_cooldown_seconds) == ("spare-model", 12.0, 5, 30.0)
    assert ai.safe_summary()["Fallback model"] == "spare-model" and "k" not in str(ai.safe_summary().values())
    with pytest.raises(ConfigurationError, match="FORQEN_AI_TIME_BUDGET_SECONDS"):
        load_settings(environ={"GEMINI_API_KEY": "k", "FORQEN_AI_TIME_BUDGET_SECONDS": "0"}, env_file=None)


def test_env_example_documents_an_empty_fallback_model():
    from forqen.config import PROJECT_ROOT

    lines = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "FORQEN_AI_FALLBACK_MODEL=" in lines


def test_the_test_session_never_resolves_to_the_real_database():
    """tests/conftest.py points default settings at a throwaway database: a test that forgets to set its own path can
    never open (or migrate) data/forqen.db."""
    from forqen.config import PROJECT_ROOT, load_settings

    resolved = load_settings().database_path.resolve()
    assert resolved != (PROJECT_ROOT / "data" / "forqen.db").resolve()
    assert "forqen-tests-" in str(resolved) or "pytest" in str(resolved)
