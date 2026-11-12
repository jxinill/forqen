"""The navigation (Phase 8.1): the sections in order with Settings last, tabs per permission, a section with no tab
hidden, every old page address opening its new place (with the link's choices kept), the "+ New" menu per permission,
and every link the app, its alerts and its assistant make pointing at a new address."""

from __future__ import annotations

import re
from dataclasses import fields
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Permission, Role, role_has_permission
from forqen.services.auth import BusinessContext

APP = str(PROJECT_ROOT / "app.py")
PASSWORD = "harbour-lantern-58"
TOKEN = "fq_session_token"


def reader(role: Role, without: set[Permission] | None = None):
    """A stand-in reader with a role (and optionally some permissions taken away)."""
    missing = without or set()
    return SimpleNamespace(role=role, can=lambda p: p not in missing and role_has_permission(role, p))


def tabs(section, ctx) -> list[str]:
    return [t.key for t in section.visible(ctx)]


# ---------------------------------------------------------------------------------------------- the registry, per role


def test_sections_in_order_with_settings_last():
    from forqen.frontend.pages.sections import ALL_SECTIONS, SETTINGS

    assert [str(s.title) for s in ALL_SECTIONS] == ["To do", "Money", "Payments", "Sales", "Products and stock", "Team", "Add data", "Settings"]
    assert ALL_SECTIONS[-1] is SETTINGS


def test_tabs_per_section_match_the_brief():
    from forqen.frontend.pages.sections import MONEY, PAYMENTS, SALES, STOCK, TEAM, TODO

    owner = reader(Role.OWNER)
    assert tabs(TODO, owner) == ["tasks", "reminders"]
    assert tabs(MONEY, owner) == ["overview", "forecast", "bank", "insights", "metrics", "ca"]
    assert tabs(PAYMENTS, owner) == ["collect", "pay", "documents"]
    assert tabs(SALES, owner) == ["overview", "orders", "customers"]
    assert tabs(STOCK, owner) == ["items", "purchases", "counts", "prices", "expiry"]
    assert tabs(TEAM, owner) == ["people", "attendance", "payroll"]


@pytest.mark.parametrize("role", list(Role))
def test_each_tab_shows_only_with_its_permission(role):
    from forqen.frontend.pages.sections import ALL_SECTIONS

    ctx = reader(role)
    for section in ALL_SECTIONS:
        for tab in section.tabs:
            shown = tab in section.visible(ctx)
            assert shown == (tab.permission is None or role_has_permission(role, tab.permission)), (role, section.key, tab.key)


def test_payroll_and_the_ca_pack_are_hidden_from_a_viewer_and_an_admin():
    from forqen.frontend.pages.sections import MONEY, SETTINGS, TEAM

    for role in (Role.VIEWER, Role.ADMIN):
        assert "payroll" not in tabs(TEAM, reader(role)) and "ca" not in tabs(MONEY, reader(role))
        assert "members" not in tabs(SETTINGS, reader(role))
    assert "payroll" in tabs(TEAM, reader(Role.ACCOUNTANT)) and "ca" in tabs(MONEY, reader(Role.ACCOUNTANT))


def test_a_section_with_no_visible_tab_is_hidden():
    from forqen.frontend.pages.sections import ADD_DATA, MONEY, PAYMENTS, TEAM, TODO, section_visible

    no_admin = reader(Role.OWNER, {Permission.ADMIN_VIEW, Permission.PAYROLL_VIEW})
    assert not section_visible(TODO, no_admin) and not section_visible(TEAM, no_admin)
    no_finance = reader(Role.OWNER, {Permission.FINANCE_VIEW, Permission.FINANCE_PACK})
    assert not section_visible(MONEY, no_finance) and not section_visible(PAYMENTS, no_finance)
    # Add data: shown to a role that may add records of at least one kind
    assert section_visible(ADD_DATA, reader(Role.ACCOUNTANT)) and section_visible(ADD_DATA, reader(Role.OWNER))
    assert not section_visible(ADD_DATA, reader(Role.VIEWER)) and not section_visible(ADD_DATA, reader(Role.ADMIN))


def test_only_payroll_left_keeps_team_with_one_tab():
    from forqen.frontend.pages.sections import TEAM, section_visible

    only_payroll = reader(Role.OWNER, {Permission.ADMIN_VIEW})
    assert section_visible(TEAM, only_payroll) and tabs(TEAM, only_payroll) == ["payroll"]


def test_quick_create_items_follow_permissions():
    from forqen.frontend.pages.shell import create_items

    keys = lambda role: [c.key for c in create_items(reader(role))]  # noqa: E731
    assert keys(Role.OWNER) == ["invoice", "quotation", "bill", "expense", "customer", "product", "purchase", "payment"]
    assert keys(Role.VIEWER) == [] and keys(Role.ADMIN) == []
    assert set(keys(Role.ACCOUNTANT)) == {"invoice", "quotation", "bill", "expense", "customer", "product", "purchase", "payment"}
    assert create_items(None) == []  # no business open: nothing to create


# ------------------------------------------------------------------------------------------------ old addresses


OLD = ("finance", "finance-transactions", "finance-invoices", "finance-create", "finance-collections", "finance-bills",
       "finance-forecast", "finance-ca-pack", "finance-metrics", "finance-insights", "finance-import", "finance-tally",
       "sales", "sales-orders", "sales-customers", "sales-products", "sales-import", "inventory", "inventory-stock",
       "inventory-product", "inventory-purchases", "inventory-prices", "inventory-expiry", "inventory-counts",
       "inventory-adjustments", "admin-tasks", "admin-reminders", "admin-staff", "admin-attendance", "admin-payroll",
       "alerts", "members", "data", "privacy", "settings")  # every page address of v2.0.0  # fmt: skip


def test_every_old_address_has_a_new_place():
    from forqen.frontend.pages.sections import all_tabs, old_addresses

    moved = old_addresses()
    new = {t.url_path for _, t in all_tabs()} | {"home", "assistant"}
    for old in OLD:
        assert old in moved or old in new, old
        assert moved.get(old, old) in new, old


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "forqen.db"))
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def services():
    from forqen.frontend.state import get_services

    return get_services()


def owner_ctx(token: str):
    s = services()
    principal = s.accounts.principal_for(token)
    return s.access.open_business(principal, s.access.accessible_businesses(principal)[0][0].id)


def sign_up(email="nav.owner@example.com", name="Nav Owner") -> str:
    profile = BusinessProfileInput("Nav Traders", "IN", "INR", BusinessType.RETAIL)
    signed = services().accounts.sign_up(email, name, PASSWORD, business=profile)
    services().businesses.complete_setup(owner_ctx(signed.token), profile, ai_enabled=False, fy_start_month=4)  # the first-run step, done
    return signed.token


def run(at: AppTest | None = None, token: str | None = None) -> AppTest:
    at = at or AppTest.from_file(APP, default_timeout=60)
    if token:
        at.session_state[TOKEN] = token
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def open_page(at: AppTest, url_path: str) -> AppTest:
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == url_path)
    return run(at)


def text(at: AppTest) -> str:
    return "\n".join(str(getattr(e, "proto", e)) for e in at.main)


def test_every_old_address_opens_its_new_place_in_the_app(app_env):
    """Saved links and the assistant's links keep working: each old address lands on the tab that took its place."""
    from forqen.frontend.pages.sections import old_addresses

    at = run(token=sign_up())
    moved = old_addresses()
    for old in OLD:
        open_page(at, old)
        landed = at.session_state["fq_last_page"]
        assert landed == moved.get(old, old), (old, landed)


def test_an_old_link_keeps_its_choices(app_env):
    """An assistant link to the CA pack with its period still opens it with that period (the query is kept)."""
    at = run(token=sign_up())
    at.query_params["kind"] = "month"
    open_page(at, "finance-ca-pack")
    assert at.session_state["fq_last_page"] == "money-ca" and at.query_params.get("kind") in ("month", ["month"])


def test_old_alerts_address_opens_home_with_the_panel(app_env):
    at = run(token=sign_up())
    open_page(at, "alerts")
    assert at.session_state["fq_last_page"] == "home"
    assert "fq-alerts-panel" in str([e.proto for e in at.get("html")]) or "fq_open_alerts" not in at.session_state


def test_a_tab_the_role_may_not_see_opens_the_sections_first_tab(app_env):
    ctx = owner_ctx(sign_up())
    _, code = services().accounts.create_invite(ctx, Role.VIEWER)
    viewer = services().accounts.sign_up("nav.viewer@example.com", "Nav Viewer", PASSWORD, invite_code=code)
    at = run(token=viewer.token)
    pages = at.session_state["fq_pages"]
    open_page(at, "team-payroll")
    assert at.session_state["fq_last_page"] == "team"  # Payroll needs PAYROLL_VIEW: Team's first tab instead
    open_page(at, "admin-payroll")
    assert at.session_state["fq_last_page"] == "team"
    open_page(at, "add-data")
    assert at.session_state["fq_last_page"] == "home"  # a Viewer adds nothing: Add data is not theirs
    assert "settings-members" in pages  # registered as a redirect, never as the Members page itself
    open_page(at, "settings-members")
    assert at.session_state["fq_last_page"] == "settings"


def test_sidebar_lists_sections_with_settings_last(app_env):
    at = run(token=sign_up())
    links = [str(getattr(e.proto, "label", "")) for e in at.sidebar.get("page_link")]
    assert links[:2] == ["Home", "Assistant"]
    assert links[2:] == ["To do", "Money", "Payments", "Sales", "Products and stock", "Team", "Add data", "Settings"]


# ------------------------------------------------------------------------------------- links point to new addresses


def test_links_in_the_code_point_to_new_addresses():
    """page_link, switch_to, alert links, onboarding steps and assistant links never name an address from before 8.1."""
    from forqen.frontend.pages.sections import old_addresses

    old = "|".join(map(re.escape, sorted(set(old_addresses()) - set(old_addresses().values()), key=len, reverse=True)))
    patterns = [re.compile(r'(?:page_link\(|switch_to\(|link=\()"(' + old + r')"'),  # links on pages and in assistant answers
                re.compile(r'\("(' + old + r')"(?: if [^)]*)?, tr\('),  # an alert's main action
                re.compile(r'Step\(.*, "(' + old + r')",')]  # Getting started  # fmt: skip
    found = []
    for path in (PROJECT_ROOT / "forqen").rglob("*.py"):
        if path.name == "sections.py" or "i18n" in path.parts:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(p.search(line) for p in patterns):
                found.append(f"{path.name}:{n}: {line.strip()[:100]}")
    assert not found, found


def test_companion_link_check_catches_an_old_address(tmp_path, monkeypatch):
    """The check above would find an old address (it reads the source the same way)."""
    from forqen.frontend.pages.sections import old_addresses

    old = "|".join(map(re.escape, sorted(set(old_addresses()) - set(old_addresses().values()), key=len, reverse=True)))
    line = 'page_link("finance-collections", tr("x"))'
    assert re.search(r'(?:page_link\(|switch_to\(|link=\()"(' + old + r')"', line)


def test_alert_links_open_registered_pages(app_env):
    """Every alert's main action names a page the signed-in app registers."""
    from forqen.frontend.pages.sections import all_tabs

    addresses = {t.url_path for _, t in all_tabs()} | {"home", "assistant"}
    for path in (PROJECT_ROOT / "forqen" / "modules").rglob("alert_rules.py"):
        for target in re.findall(r'\("([a-z]+(?:-[a-z]+)*)"(?: if [^)]*)?, tr\(', path.read_text(encoding="utf-8")):
            assert target in addresses, (path.name, target)


_ = (fields, BusinessContext)
