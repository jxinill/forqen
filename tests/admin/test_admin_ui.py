"""Admin pages and the Home "Due today" panel in demo mode: every page renders for an owner and a viewer, empty states
for a business with no Admin records, the panel and Admin prompts only with ADMIN_VIEW, and marking a task done."""

from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

PAGES = ("tasks", "reminders", "staff")


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    """The pages build their services from the environment: a temporary database, never the real one."""
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "admin-ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _render(page: str, business_id: str, user_id: str, drop: str) -> None:
    from datetime import date

    from forqen.demo.loader import load_demo
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import home
    from forqen.frontend.pages.admin import reminders, staff, tasks
    from forqen.frontend.state import get_services
    from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    owner = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    if services.admin.data_state(owner).is_empty:
        load_demo(services, owner, months=1)
    removed = {Permission(drop)} if drop else set()
    ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] - removed
    try:
        ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
        {"tasks": tasks.render, "reminders": reminders.render, "staff": staff.render, "home": home.render}[page](services, ctx)
        if page == "home":  # every question this person may ask (Home shows the first few, the Assistant page all of them)
            import streamlit as st

            st.session_state["prompts"] = home.ordered_prompts(services, ctx)
    finally:
        ROLE_PERMISSIONS[Role.VIEWER] = ROLE_PERMISSIONS[Role.VIEWER] | removed


def render(page, business="biz_demo_kitchen", user="usr_demo_asha", drop=""):
    at = AppTest.from_function(_render, args=(page, business, user, drop), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def text(at) -> str:
    return "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [str(getattr(h, "proto", "")) for h in at.get("html")]
                     + [c.label for c in at.checkbox])


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.slow
def test_every_admin_page_renders_for_the_owner_with_forms(page):
    at = render(page)
    assert "DEMO DATA" in text(at)
    assert any(e.label.startswith("Add a") for e in at.expander)  # owners can add


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.slow
def test_a_viewer_sees_admin_pages_read_only(page):
    at = render(page, user="usr_demo_meera")
    assert not any(e.label.startswith("Add a") for e in at.expander)
    assert any("view-only access" in i.value for i in at.info)


@pytest.mark.parametrize(("page", "empty"), [("tasks", "No tasks yet"), ("reminders", "No reminders yet"), ("staff", "No staff yet")])
@pytest.mark.slow
def test_a_business_without_admin_records_shows_empty_states(page, empty):
    assert empty in text(render(page, business="biz_demo_newshop"))


@pytest.mark.slow
def test_the_tasks_page_lists_overdue_tasks_and_marks_one_done():
    at = render("tasks")
    at.segmented_control(key="adm_task_filter").set_value("Overdue").run()
    page = text(at)
    assert "Deep clean the exhaust hood and chimney" in page and "Overdue · 3 days" in page
    done = next(b for b in at.button if b.label == "Mark done")
    done.click().run()
    assert not at.exception
    assert any("done" in s.value for s in at.toast) or "done" in text(at)


@pytest.mark.slow
def test_reminders_say_they_stay_in_forqen():
    page = text(render("reminders"))
    assert "ForQen does not send messages, emails or notifications" in page


@pytest.mark.parametrize(("user", "drop", "shown"), [
    ("usr_demo_asha", "", True),
    ("usr_demo_meera", "", True),  # a Viewer has ADMIN_VIEW
    ("usr_demo_meera", "admin:view", False),  # without ADMIN_VIEW: no panel, no Admin prompts
])  # fmt: skip
@pytest.mark.slow
def test_home_shows_due_today_and_admin_prompts_only_with_admin_view(user, drop, shown):
    from forqen.frontend.pages.home import ADMIN_PROMPTS

    at = render("home", user=user, drop=drop)
    page = text(at)
    assert ("Due today" in page) is shown
    labels = at.session_state["prompts"]
    assert all((str(p) in labels) is shown for p in ADMIN_PROMPTS)
    if shown:
        assert "Deep clean the exhaust hood and chimney" in page  # overdue, with its title (shown here only)


@pytest.mark.slow
def test_home_shows_the_panel_but_no_admin_prompts_for_a_business_without_admin_records():
    from forqen.frontend.pages.home import ADMIN_PROMPTS

    at = render("home", business="biz_demo_newshop")
    # The same Home as every business (Phase 8.4): each card says in one short line that it has nothing yet.
    assert "Nothing is due today or overdue." in text(at) and "All clear. Nothing needs you right now." in text(at)
    assert not any(str(p) in at.session_state.get("prompts", ()) for p in ADMIN_PROMPTS)
