"""Errors: users see a friendly message, never a traceback or a file path, outside development. Details go to the log."""

from __future__ import annotations

import logging
import tomllib

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")
SECRET = r"C:\Users\someone\ForQen\forqen\secret_module.py line 42"


def boom(*args, **kwargs):
    raise RuntimeError(f"internal failure in {SECRET}")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    def start(env: str) -> None:
        monkeypatch.setenv("FORQEN_ENV_FILE", "")
        monkeypatch.setenv("FORQEN_ENV", env)
        monkeypatch.setenv("FORQEN_DEMO_MODE", "true")
        monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
        monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / f"{env}.db"))
        st.cache_resource.clear()

    yield start
    st.cache_resource.clear()


def everything(at: AppTest) -> str:
    """All text the browser would show, including any exception element."""
    parts = [str(getattr(node, "proto", "")) for node in _walk(at._tree)]
    return "\n".join(parts + [str(e.value) for e in at.exception])


def _walk(node):
    yield node
    for child in (getattr(node, "children", None) or {}).values():
        yield from _walk(child)


def test_the_streamlit_config_hides_error_details_by_default():
    config = tomllib.loads((PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["client"]["showErrorDetails"] == "none"


def test_a_page_error_shows_a_friendly_message_and_logs_the_details(app_env, monkeypatch, caplog):
    app_env("test")  # any environment but development (production refuses demo mode, which this app run uses)
    monkeypatch.setattr("forqen.frontend.pages.home.render", boom)
    with caplog.at_level(logging.ERROR, logger="forqen.frontend"):
        at = AppTest.from_file(APP, default_timeout=60).run()
    shown = everything(at)
    assert not at.exception
    assert "That didn’t work." in shown and "Something went wrong on our side, not yours." in shown  # the error page
    assert "secret_module" not in shown and "Traceback" not in shown and "Developer details" not in shown
    assert st.get_option("client.showErrorDetails") == "none"
    assert "secret_module" in caplog.text  # the details are in the server log


def test_an_error_outside_a_page_shows_a_friendly_message(app_env, monkeypatch, caplog):
    app_env("test")
    monkeypatch.setattr("forqen.frontend.main.build_navigation", boom)
    with caplog.at_level(logging.ERROR, logger="forqen.frontend"):
        at = AppTest.from_file(APP, default_timeout=60).run()
    shown = everything(at)
    assert not at.exception and "That didn’t work." in shown and "Nothing in your records was changed." in shown
    assert "secret_module" not in shown and "Traceback" not in shown
    assert "secret_module" in caplog.text


def test_developers_see_the_details_in_development(app_env, monkeypatch):
    app_env("development")
    monkeypatch.setattr("forqen.frontend.pages.home.render", boom)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert [e.label for e in at.expander if e.label == "Developer details"] == ["Developer details"]
    assert st.get_option("client.showErrorDetails") == "full"


def test_a_database_failure_on_a_page_shows_the_error_page(app_env, monkeypatch, caplog):
    """A database failure is not something the person can fix: "Something went wrong", with the details only in the log."""
    from forqen.errors import DatabaseError

    def failing(*args, **kwargs):
        raise DatabaseError("The database could not complete the request.")

    app_env("test")
    monkeypatch.setattr("forqen.frontend.pages.home.render", failing)
    with caplog.at_level(logging.ERROR, logger="forqen.frontend"):
        at = AppTest.from_file(APP, default_timeout=60).run()
    shown = everything(at)
    assert not at.exception and "That didn’t work." in shown and "Nothing in your records was changed." in shown
    assert "The database failed while rendering a page" in caplog.text
