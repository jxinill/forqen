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
    names = {business_id: profile.name for business_id, profile in DEMO_BUSINESSES}
    ashas = sorted(names[b] for user, b, _ in DEMO_MEMBERSHIPS if user == "usr_demo_asha")
    assert switcher_names(at) == ashas and "Demo New Shop" in ashas


def switcher_names(at: AppTest) -> list[str]:
    """The businesses in the sidebar's switcher menu (Phase 8.4: a button with a menu, not a text box)."""
    return [b.label for b in at.sidebar.button if str(b.key or "").startswith("fq_biz_pick_")]


def current_business(at: AppTest) -> str:
    return next(b.label for b in at.sidebar.button if str(b.key or "").startswith("fq_biz_pick_") and b.help)


def test_the_business_switcher_is_a_button_with_a_menu():
    at = _run(AppTest.from_file(APP, default_timeout=30))
    assert not [s for s in at.sidebar.selectbox if s.key == SESSION_BUSINESS_ID]  # no editable text box
    first = current_business(at)
    other = next(n for n in switcher_names(at) if n != first)
    next(b for b in at.sidebar.button if b.label == other).click()
    _run(at)
    assert current_business(at) == other and at.session_state[SESSION_BUSINESS_ID] != ""
    assert "Join a business with a code" in [b.label for b in at.sidebar.button]


def test_switching_demo_user_changes_visible_businesses():
    at = _run(AppTest.from_file(APP, default_timeout=30))
    at.selectbox(key=SESSION_USER_ID).set_value("usr_demo_neha")
    _run(at)
    assert switcher_names(at) == ["Demo Textiles LLP"]
    assert not at.error


def test_invalid_configuration_shows_friendly_error(monkeypatch):
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "not-a-provider")
    at = _run(AppTest.from_file(APP, default_timeout=30))
    assert at.error and "could not start" in at.error[0].value


def _profile_page(user_id: str, business_id: str) -> None:
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import settings_screen
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    settings_screen.business(services, ctx)  # Settings → Business profile (Phase 8.3)


def test_viewer_sees_the_business_details_read_only():
    at = _run(AppTest.from_function(_profile_page, args=("usr_demo_meera", "biz_demo_kitchen"), default_timeout=30))
    assert not [t for t in at.text_input if t.label == "Business name"]
    assert any("Only an Owner or Admin can change these." in c.value for c in at.caption)


def test_owner_can_save_business_details_and_validation_errors_are_shown():
    at = _run(AppTest.from_function(_profile_page, args=("usr_demo_asha", "biz_demo_traders"), default_timeout=30))
    name = next(t for t in at.text_input if t.label == "Business name")
    name.set_value("X")
    next(b for b in at.button if b.label == "Save" and b.proto.form_id == "fq_set_biz_name").click()
    _run(at)
    assert "Business name" in at.error[0].value

    next(t for t in at.text_input if t.label == "Business name").set_value("Demo Traders India")
    next(b for b in at.button if b.label == "Save" and b.proto.form_id == "fq_set_biz_name").click()
    _run(at)
    assert not at.error
    assert next(t for t in at.text_input if t.label == "Business name").value == "Demo Traders India"
