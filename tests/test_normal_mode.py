"""Normal mode: the real app with demo mode OFF, the way real users run it.

These tests use the development defaults (demo businesses seeded, demo finance seeding switched on) with
FORQEN_DEMO_MODE=false, because that combination crashed the app at its first start during the Phase 4.0 live check.
Accounts are created through the pages themselves where possible, with the real password parameters.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT, load_settings
from forqen.errors import PermissionDeniedError
from forqen.frontend.design.formatting import md
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role
from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.services.accounts import SIGN_IN_FAILED

APP = str(PROJECT_ROOT / "app.py")
PASSWORD = "harbour-lantern-42"
TOKEN = "fq_session_token"


@pytest.fixture(autouse=True)
def normal_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")  # ignore the local .env (it may turn demo mode on)
    monkeypatch.setenv("FORQEN_ENV", "development")  # development defaults: demo data and demo finance seeding on
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "forqen.db"))
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def services():
    """The same services the running app uses (built once per process, like the app)."""
    from forqen.frontend.state import get_services

    return get_services()


def run(at: AppTest | None = None, token: str | None = None) -> AppTest:
    at = at or AppTest.from_file(APP, default_timeout=60)
    if token:
        at.session_state[TOKEN] = token
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def open_page(at: AppTest, url_path: str) -> AppTest:
    """Open a page registered by st.navigation, as a click in the sidebar would (AppTest only switches to files)."""
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == url_path)
    return run(at)


def ask(at: AppTest, question: str) -> AppTest:
    """Ask on the Assistant page (its question box: the big box when empty, the follow up box after)."""
    open_page(at, "assistant")
    at.chat_input[0].set_value(question)
    return run(at)


def answered(at: AppTest) -> int:
    """How many questions the Assistant page shows (each is a bubble, then its answer card)."""
    return sum(getattr(h.proto, "body", "").count('class="fq-user-bubble"') for h in at.get("html"))


def topic_questions(at: AppTest, topic: str) -> list[str]:
    """The question cards under one topic tab on the Assistant page (only questions this person may ask)."""
    open_page(at, "assistant")
    try:
        at.segmented_control(key="fq_assistant_topic").set_value(topic)
    except (KeyError, ValueError):  # no such tab: this person may ask nothing on that topic
        return []
    run(at)
    return [b.label for b in at.button if str(b.key or "").startswith("fq_topic_card_")]


def text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [e.value for e in at.error]
    parts += [str(getattr(h, "proto", "")) for h in at.get("html")]
    return "\n".join(parts)


def field(at: AppTest, label: str):
    return next(t for t in at.text_input if t.label == label)


def sign_up_owner(email: str = "ravi@example.com", name: str = "Ravi Kumar") -> str:
    signed = services().accounts.sign_up(email, name, PASSWORD,
                                         business=BusinessProfileInput(f"{name} Traders", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    # The first-run "Set up your business" step, done (its own tests open the setup page instead).
    services().businesses.complete_setup(owner_ctx(signed.token), BusinessProfileInput(f"{name} Traders", "IN", "INR",
                                         BusinessType.RETAIL), ai_enabled=False, fy_start_month=4)  # fmt: skip
    return signed.token


def owner_ctx(token: str):
    s = services()
    principal = s.accounts.principal_for(token)
    return s.access.open_business(principal, s.access.accessible_businesses(principal)[0][0].id)


# ---------------------------------------------------------------- startup


def test_settings_are_normal_mode_with_development_seeding():
    settings = load_settings()
    assert not settings.demo_mode and settings.seed_demo_data and settings.seed_demo_finance  # the crash's combination


def test_the_app_starts_cleanly_with_an_empty_database():
    at = run()
    assert "Your business," in text(at) and not at.error  # Welcome
    assert services().auth is None  # no demo switcher outside demo mode


def test_the_app_starts_cleanly_with_an_existing_database():
    run()  # first start creates and seeds the database
    token = sign_up_owner()
    st.cache_resource.clear()  # restart: the services are rebuilt from the existing file
    assert "Your business," in text(run())
    st.cache_resource.clear()
    assert services().accounts.principal_for(token) is not None  # sessions survive a restart
    assert "Ravi Kumar" in text(run(token=token))


# ---------------------------------------------------------------- sign up and sign in through the pages


def test_sign_up_then_log_out_then_sign_in_through_the_pages():
    at = open_page(run(), "signup")
    field(at, "Your name").input("Asha Patel")
    field(at, "Email").input("Asha@Example.com")
    field(at, "Password").input(PASSWORD)
    field(at, "Confirm password").input(PASSWORD)
    field(at, "Business name").input("Asha Stores")
    field(at, "State").input("Gujarat")
    field(at, "City").input("Surat")
    next(b for b in at.button if b.label == "Create account").click()
    run(at)
    page = text(at)
    assert "Asha Patel" in page and md("asha@example.com") + " · Owner in this business" in page  # shown as plain text
    assert [s for s in at.selectbox if s.label == "Business"][0].options == ["Asha Stores"]

    next(b for b in at.button if b.label == "Log out").click()
    run(at)
    assert TOKEN not in at.session_state and not [b for b in at.button if b.label == "Log out"]
    assert "Your business," in text(at)  # back on Welcome
    open_page(at, "login")
    assert "Welcome back." in text(at)

    field(at, "Email address").input("asha@example.com")
    field(at, "Password").input("not-the-password")
    next(b for b in at.button if b.label == "Log in").click()
    run(at)
    assert SIGN_IN_FAILED in text(at) and TOKEN not in at.session_state

    field(at, "Password").input(PASSWORD)
    next(b for b in at.button if b.label == "Log in").click()
    run(at)
    assert "Asha Patel" in text(at) and at.session_state[TOKEN]
    user_id = services().accounts.principal_for(at.session_state[TOKEN]).user.id
    events = [e.event for e in services().accounts.events() if e.user_id == user_id]
    assert {"signup", "login_success", "login_failure", "logout"} <= set(events)


# ---------------------------------------------------------------- pages and permissions


def test_every_page_loads_for_a_signed_in_owner():
    token = sign_up_owner()
    at = run(token=token)
    pages = sorted(p for p in at.session_state["fq_pages"] if p != "home")  # "" is Home
    assert {"members", "settings", "data", "finance-import", "sales-import"} <= set(pages)
    for url_path in pages:
        open_page(at, url_path)
        assert not [e.value for e in at.error if not e.value.startswith("Not production-ready")], url_path
        assert "<h1" in text(at) and "Welcome back." not in text(at), url_path  # the page itself rendered


def test_viewer_permissions_hold():
    owner = sign_up_owner()
    ctx = owner_ctx(owner)
    accounts = services().accounts
    _, code = accounts.create_invite(ctx, Role.VIEWER)
    viewer = accounts.sign_up("meera@example.com", "Meera", PASSWORD, invite_code=code)

    at = run(token=viewer.token)
    assert "Viewer in this business" in text(at)
    open_page(at, "members")  # no Members page for a Viewer: the old address opens Settings
    assert at.session_state["fq_last_page"] == "settings"
    for url_path in ("finance-import", "sales-import"):  # a Viewer adds nothing: Add data is not theirs, the address opens Home
        open_page(at, url_path)
        assert at.session_state["fq_last_page"] == "home", url_path
    viewer_ctx = services().access.open_business(viewer.principal, ctx.business.id)
    with pytest.raises(PermissionDeniedError):
        services().finance.load_demo_data(viewer_ctx, months=1)
    with pytest.raises(PermissionDeniedError):
        accounts.create_invite(viewer_ctx, Role.OWNER)


def test_the_only_owner_has_no_remove_button():
    token = sign_up_owner()
    ctx = owner_ctx(token)
    me = ctx.principal.user.id
    at = open_page(run(token=token), "members")
    assert f"fq_remove_{me}" not in [b.key for b in at.button] and "The only Owner" in text(at)

    _, code = services().accounts.create_invite(ctx, Role.OWNER)
    second = services().accounts.sign_up("priya@example.com", "Priya", PASSWORD, invite_code=code)
    run(at)
    keys = [b.key for b in at.button]
    assert f"fq_remove_{me}" in keys and f"fq_remove_{second.principal.user.id}" in keys  # two Owners: either can go


# ---------------------------------------------------------------- the assistant on a signed-up business


def test_the_assistant_answers_on_a_signed_up_business_with_imported_data():
    token = sign_up_owner()
    ctx = owner_ctx(token)
    finance = services().finance
    today = finance.today()
    last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=5)
    rows = [{"row": 2, "date": last_month.strftime("%d/%m/%Y"), "type": "Income", "amount": "84000", "category": "Sales",
             "counterparty": "Alpha Retail", "description": "invoice 1"},
            {"row": 3, "date": last_month.strftime("%d/%m/%Y"), "type": "Expense", "amount": "21000", "category": "Rent",
             "counterparty": "Landlord Co", "description": "rent"}]  # fmt: skip
    report = validate_rows(rows, ParseOptions(today=today), finance.existing_records(ctx))
    finance.import_transactions(ctx, build_plan(report, [2, 3], source_name="statement.csv"))

    at = ask(run(token=token), "What was my revenue and profit last month?")
    assert answered(at) == 1
    answer = text(at)
    assert "84,000" in answer and ("Verified" in answer or "verified" in answer)


# ---------------------------------------------------------------- inventory in normal mode


def test_inventory_pages_show_empty_states_on_a_signed_up_business():
    at = run(token=sign_up_owner())
    expected = {"stock": "No products track stock yet", "stock-item": "No products yet", "stock-purchases": "No purchases yet",
                "stock-counts": "No counts yet", "inventory-adjustments": "No adjustments yet"}  # fmt: skip  (Phase 8.1 addresses)
    for url_path, empty in expected.items():
        open_page(at, url_path)
        assert empty in text(at) and not at.error, url_path


def test_inventory_flow_in_normal_mode_purchase_count_and_variance():
    from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows

    token = sign_up_owner()
    ctx = owner_ctx(token)
    inventory = services().inventory
    rows = [{"row": 2, "reference": "PB-1", "date": (inventory.today() - timedelta(days=3)).strftime("%d/%m/%Y"),
             "supplier": "Vidyut Cables", "product": "Copper wire 1.5 sq mm", "quantity": "20", "unit_cost": "1540",
             "line_total": None, "unit": "roll"}]  # fmt: skip
    report = validate_purchase_rows(rows, InventoryParseOptions(today=inventory.today()), known_products=inventory.known_products(ctx))
    inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)

    at = open_page(run(token=token), "stock-counts")
    wire = next(p for p in inventory.products(ctx) if p.name == "Copper wire 1.5 sq mm")
    at.multiselect(key="inv_counts_pick").set_value([wire.id]).run()
    field(at, md("Copper wire 1.5 sq mm") + " · counted (roll)").input("18")  # the product name is shown as plain text
    next(b for b in at.button if b.label == "Save counts").click()
    run(at)
    assert any("Saved 1 count(s)" in t.value for t in at.toast)
    [count] = inventory.counts(ctx)
    assert (count.expected_quantity, count.variance, count.counted_by_name) == (Decimal(20), Decimal(-2), "Ravi Kumar")

    page = text(open_page(at, "stock"))  # All items, with the stock overview below it
    assert {m.label: m.value for m in at.metric}["Stock value (weighted average cost)"] == "₹27,720"  # 18 rolls × ₹1,540
    # A product created by a purchase import is a stock item (not sold yet), so the count difference is usage.
    assert "Used between counts" in page and "does not know your recipes" in page


def test_the_assistant_answers_inventory_questions_on_a_signed_up_business():
    from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows

    token = sign_up_owner()
    ctx = owner_ctx(token)
    inventory = services().inventory
    rows = [{"row": 2, "reference": "PB-1", "date": (inventory.today() - timedelta(days=3)).strftime("%d/%m/%Y"),
             "supplier": "Vidyut Cables", "product": "Copper wire 1.5 sq mm", "quantity": "20", "unit_cost": "1540",
             "line_total": None, "unit": "roll"}]  # fmt: skip
    report = validate_purchase_rows(rows, InventoryParseOptions(today=inventory.today()), known_products=inventory.known_products(ctx))
    inventory.import_purchases(ctx, report, source_name="bills.csv", confirmed=True)

    at = run(token=token)
    assert any("What is my stock worth?" in q for q in topic_questions(at, "stock"))  # inventory records, INVENTORY_VIEW
    answer = text(ask(run(token=token), "What is my stock worth?"))
    assert "your stock is worth ₹30,800 at cost" in answer and "Verified answer" in answer  # 20 rolls × ₹1,540
    assert "DEMO DATA" not in answer


# ---------------------------------------------------------------- admin in normal mode


def test_admin_pages_empty_states_and_the_due_today_panel_on_a_signed_up_business():
    from forqen.frontend.pages.home import ADMIN_PROMPTS
    from forqen.modules.admin.models import Priority, StaffDraft, TaskDraft

    token = sign_up_owner()
    at = run(token=token)
    # A brand-new business: Home previews what it will show instead of empty panels (Phase 8.2), and offers no admin questions.
    assert "ll see here" in text(at) and "Nothing is due today or overdue." not in text(at)
    assert not any(b.label in ADMIN_PROMPTS for b in at.button)
    for url_path, empty in {"admin-tasks": "No tasks yet", "admin-reminders": "No reminders yet", "admin-staff": "No staff yet"}.items():
        open_page(at, url_path)
        assert empty in text(at) and not at.error, url_path

    ctx = owner_ctx(token)
    admin = services().admin
    cook = admin.add_staff(ctx, StaffDraft("Mahesh Gowda", "Head cook"))
    admin.add_task(ctx, TaskDraft("Book gas cylinders", assignee_staff_id=cook, due_date=admin.today(), priority=Priority.HIGH))
    home = run(token=token)
    assert "Book gas cylinders" in [c.label for c in home.checkbox]  # the Home panel, with its title (shown here only)
    assert all(any(str(p) in q for q in topic_questions(run(token=token), "team")) for p in ADMIN_PROMPTS)
    tasks = open_page(home, "admin-tasks")
    assert "Book gas cylinders" in text(tasks) and "DEMO DATA" not in text(tasks)
    answer = text(ask(run(token=token), "What is due today?"))
    assert "Book gas cylinders (Mahesh Gowda)" in answer and "Verified answer" in answer
