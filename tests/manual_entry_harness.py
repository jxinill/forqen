"""A small AppTest harness for the manual entry forms: renders one page module for a demo user in a temporary app."""

from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "manual.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _page(module: str, user_id: str, business_id: str) -> None:
    import importlib

    from forqen.frontend.state import get_services

    services = get_services()
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    name, _, function = module.partition(":")  # "settings_screen:ai": one function of a module (Phase 8.3 Settings pages)
    getattr(importlib.import_module(f"forqen.frontend.pages.{name}"), function or "render")(services, ctx)


def run_page(module: str, user: str = "usr_demo_asha", business: str = "biz_demo_traders") -> AppTest:
    at = AppTest.from_function(_page, args=(module, user, business), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def click(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def toasts(at: AppTest) -> str:
    return " ".join(t.value for t in at.toast)
