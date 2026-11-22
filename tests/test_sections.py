"""The section pages (Phase 8.1), in the real app on a sample business: every tab opens without an error and shows its
own parts from the mockups; actions follow permissions (no "+ New", Send reminder or quick count for a Viewer, the
activity feed only with the activity log permission); the pages read in Hindi and Gujarati; the phone layout rules."""

from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role

APP = str(PROJECT_ROOT / "app.py")
PASSWORD = "harbour-lantern-64"
TOKEN = "fq_session_token"


@pytest.fixture(autouse=True)
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "false")
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "sections.db"))
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def services():
    from forqen.frontend.state import get_services

    return get_services()


def owner_with_sample(email="sections.test@example.com"):
    """An Owner with a filled sample business (the trader), selected; and that business's id."""
    from forqen.samples import create_sample

    s = services()
    profile = BusinessProfileInput("Own Shop", "IN", "INR", BusinessType.RETAIL)
    signed = s.accounts.sign_up(email, "Asha Rao", PASSWORD, business=profile)
    own = s.access.accessible_businesses(signed.principal)[0][0].id
    s.businesses.complete_setup(s.access.open_business(signed.principal, own), profile, ai_enabled=False, fy_start_month=4)
    sample = create_sample(s, signed.principal, "traders")
    return signed, sample


def run(at: AppTest | None = None, token: str | None = None, business: str | None = None) -> AppTest:
    at = at or AppTest.from_file(APP, default_timeout=90)
    if token:
        at.session_state[TOKEN] = token
    if business:
        at.session_state["fq_business_id"] = business
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def open_page(at: AppTest, url_path: str) -> AppTest:
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == url_path)
    return run(at)


def text(at: AppTest) -> str:
    return "\n".join(str(getattr(e, "proto", e)) for e in at.main)


EXPECTED = {
    "money": ("Lowest cash, next 30 days", "Revenue received", "Customers owe you", "You owe suppliers", "Cash, next 30 days"),
    "money-forecast": ("Overdue from customers, not counted",),
    "money-bank": (),
    "money-insights": (),
    "money-metrics": (),
    "money-ca": (),
    "payments": ("Who to call today", "Promised this week", "Over 60 days"),
    "payments-pay": ("Total you owe", "Due this week", "Next 30 days"),
    "payments-documents": ("Invoice records",),
    "sales": ("Sales booked", "Average order", "Stopped buying"),
    "sales-orders": ("fq-day-head",),
    "sales-customers": ("Pays",),
    "stock": ("Value at cost", "Days left", "Last counted", "Running low"),
    "stock-purchases": (),
    "stock-counts": ("Quick count", "Recent counts and adjustments"),
    "stock-prices": (),
    "stock-expiry": (),
    "todo": (),
    "todo-reminders": (),
    "team": ("Mark attendance", "This month"),
    "team-attendance": ("not marked", "never assumed present"),
    "team-payroll": (),
    "add-data": ("Bank statement", "Tally", "Photo of a supplier bill", "Recent imports", "From a spreadsheet"),
    "settings-alerts": ("Resolved in the last 30 days",),
}


def test_every_section_tab_opens_with_its_parts():
    signed, sample = owner_with_sample()
    at = run(token=signed.token, business=sample)
    for url_path, parts in EXPECTED.items():
        open_page(at, url_path)
        page = text(at)
        assert "fq-section-head" in page or "fq-headline" in page or "fq-set-head" in page, url_path  # the section's heading (Settings: its own, 8.3)
        for part in parts:
            assert part in page, (url_path, part)


def test_tabs_show_as_pills_with_the_open_one_marked():
    signed, sample = owner_with_sample()
    at = open_page(run(token=signed.token, business=sample), "money-forecast")
    tabs = [str(getattr(e.proto, "label", "")) for e in at.main.get("page_link")]
    first = tabs.index("Overview")  # after the phone's bottom bar (Home, To do, Assistant)
    assert tabs[first:first + 6] == ["Overview", "Cash forecast", "Bank and cash", "Insights", "Metrics", "For your CA"]
    def walk(node):
        yield node
        for child in (getattr(node, "children", None) or {}).values():
            yield from walk(child)

    protos = " ".join(str(getattr(n, "proto", "")) for n in walk(at._tree[0]))
    assert "fq-tab-on-money-forecast" in protos and "fq-tab-off-money-overview" in protos


def test_send_reminder_opens_the_four_language_message():
    signed, sample = owner_with_sample()
    at = open_page(run(token=signed.token, business=sample), "payments")
    remind = [b for b in at.button if b.label == "Send reminder"]
    assert remind, "the call list offers Send reminder"
    remind[0].click()
    run(at)
    page = text(at)
    assert "Open in WhatsApp" in page and "Gentle" in page and "Firm" in page and "Final" in page
    assert "हिन्दी" in page and "ગુજરાતી" in page  # the four languages


def test_the_quick_create_menu_lists_only_what_the_role_may_create():
    signed, sample = owner_with_sample()
    at = open_page(run(token=signed.token, business=sample), "money")
    labels = {b.label for b in at.button}
    assert {"Invoice", "Quotation", "Bill to pay", "Expense", "Customer", "Product", "Purchase", "Payment received"} <= labels
    next(b for b in at.button if b.label == "Bill to pay").click()
    run(at)
    assert at.session_state["fq_last_page"] == "payments-pay"


def _viewer(sample_owner_principal, business_id):
    s = services()
    ctx = s.access.open_business(sample_owner_principal, business_id)
    from forqen.data.repositories import MembershipRepository

    viewer = s.accounts.sign_up("sections.viewer@example.com", "Ravi Shah", PASSWORD,
                                business=BusinessProfileInput("Ravi Shop", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    MembershipRepository(s.db).add(viewer.principal.user.id, ctx.business.id, Role.VIEWER)
    return viewer


def test_a_viewer_sees_figures_but_no_actions_and_no_activity_feed():
    signed, sample = owner_with_sample()
    viewer = _viewer(signed.principal, sample)
    at = run(token=viewer.token, business=sample)
    open_page(at, "money")
    page = text(at)
    assert "Revenue received" in page and "fq-card-activity" not in page  # no activity log permission: no feed
    assert not {"Invoice", "Payment received"} & {b.label for b in at.button}  # no "+ New" items
    open_page(at, "payments")
    assert not [b for b in at.button if b.label in ("Send reminder", "Record payment")]
    open_page(at, "stock-counts")
    assert "You can see stock" in text(at)
    assert "team-payroll" in at.session_state["fq_pages"]  # registered only as a redirect for a Viewer
    open_page(at, "team-payroll")
    assert at.session_state["fq_last_page"] == "team"


def test_the_owner_sees_the_finance_activity_feed_only():
    signed, sample = owner_with_sample()
    s = services()
    ctx = s.access.open_business(signed.principal, sample)
    entries = s.businesses.activity(ctx, ("finance",))
    assert entries and all(e.action.startswith("finance.") for e in entries)
    at = open_page(run(token=signed.token, business=sample), "money")
    assert "fq-card-activity" in text(at)


@pytest.mark.parametrize("language, words", [("hi", ("पैसा", "सबसे कम कैश, अगले 30 दिन")), ("gu", ("પૈસા", "સૌથી ઓછી રોકડ, આગામી 30 દિવસ"))])
def test_the_sections_read_in_the_language(language, words):
    signed, sample = owner_with_sample(f"sections.{language}@example.com")
    from forqen.i18n import in_language

    services().accounts.set_language(signed.principal, language)
    with in_language(language):  # the test harness formats widget choices again between runs: in the page's language
        at = run(token=signed.token, business=sample)
        links = [str(getattr(e.proto, "label", "")) for e in at.sidebar.get("page_link")]
        assert words[0] in links  # the sidebar
        open_page(at, "money")
        assert words[1] in text(at)
        for url_path in ("payments", "sales", "stock", "team", "add-data"):
            open_page(at, url_path)
            assert not at.exception, url_path


def test_the_phone_layout_rules():
    """Phones: the bottom bar, the bell in the heading, Welcome's header on one line, Home's period and theme together."""
    from forqen.frontend.design.theme import stylesheet

    css = stylesheet("light")
    phone = css[css.index("@media (max-width: 767px)"):]
    assert ".st-key-fq-bottom-bar { display: flex; position: fixed;" in phone
    assert ".st-key-fq-bell-head" in phone
    small = css[css.index("Phase 8.0 leftovers"):]
    assert ".st-key-fq-night-header-welcome { flex-wrap: nowrap" in small and ".st-key-fq-home-tools { flex-wrap: nowrap" in small
