"""Headless UI tests using Streamlit's AppTest (no browser needed)."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT
from forqen.data.seed import DEMO_BUSINESSES, DEMO_MEMBERSHIPS
from forqen.frontend.state import SESSION_BUSINESS_ID, SESSION_USER_ID

APP = str(PROJECT_ROOT / "app.py")


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")  # ignore any local .env
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _run(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_dashboard_without_finance_records_invents_no_figures():
    at = _run(AppTest.from_file(APP, default_timeout=30))
    assert not at.error
    assert len(at.metric) == 0  # no made-up numbers
    business = at.selectbox(key=SESSION_BUSINESS_ID)
    names = {business_id: profile.name for business_id, profile in DEMO_BUSINESSES}
    ashas = sorted(names[b] for user, b, _ in DEMO_MEMBERSHIPS if user == "usr_demo_asha")
    assert business.options == ashas and "Demo New Shop" in ashas


def test_switching_demo_user_changes_visible_businesses():
    at = _run(AppTest.from_file(APP, default_timeout=30))
    at.selectbox(key=SESSION_USER_ID).set_value("usr_demo_neha")
    _run(at)
    assert at.selectbox(key=SESSION_BUSINESS_ID).options == ["Demo Textiles LLP"]
    assert not at.error


def test_invalid_configuration_shows_friendly_error(monkeypatch):
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "not-a-provider")
    at = _run(AppTest.from_file(APP, default_timeout=30))
    assert at.error and "could not start" in at.error[0].value


def _profile_page(user_id: str, business_id: str) -> None:
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import business_profile
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    business_profile.render(services, ctx)


def test_viewer_sees_read_only_profile_form():
    at = _run(AppTest.from_function(_profile_page, args=("usr_demo_meera", "biz_demo_kitchen"), default_timeout=30))
    assert at.text_input[0].disabled
    assert "read-only" in at.info[0].value


def test_owner_can_save_profile_and_validation_errors_are_shown():
    at = _run(AppTest.from_function(_profile_page, args=("usr_demo_asha", "biz_demo_traders"), default_timeout=30))
    assert not at.text_input[0].disabled

    at.text_input[0].set_value("X")
    at.button[0].click()
    _run(at)
    assert "Business name" in at.error[0].value

    at.text_input[0].set_value("Demo Traders India")
    at.button[0].click()
    _run(at)
    assert not at.error
    assert at.text_input[0].value == "Demo Traders India"
