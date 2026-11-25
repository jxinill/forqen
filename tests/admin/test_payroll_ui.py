"""The Attendance and Payroll pages render, Payroll stays out of the navigation without PAYROLL_VIEW and refuses those members,
and the statutory note is on the page."""

from __future__ import annotations

import inspect

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.frontend.pages.admin import payroll as payroll_page
from forqen.models.identity import Permission


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "payroll-ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _render(page: str, role: str) -> None:
    from datetime import date

    import streamlit as st

    from forqen.data.repositories import MembershipRepository
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import guarded
    from forqen.frontend.pages.admin import attendance, payroll
    from forqen.frontend.state import get_services
    from forqen.models.business import BusinessProfileInput, BusinessType
    from forqen.models.identity import Role
    from forqen.modules.admin.models import StaffDraft
    from forqen.modules.admin.payroll import PaySetupDraft, PayType

    apply_theme()
    services = get_services()
    if "fq_test_business" not in st.session_state:
        signed = services.accounts.sign_up("ui.owner@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("UI Pay", "IN", "INR", BusinessType.RETAIL))
        ctx = services.access.open_business(signed.principal, services.access.accessible_businesses(signed.principal)[0][0].id)
        staff_id = services.admin.add_staff(ctx, StaffDraft("Asha Patil", "Cook"))
        services.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, 18_000_00, date(2026, 1, 1)))
        other = signed
        if role != "owner":
            other = services.accounts.sign_up("ui.other@example.com", "Other", "harbour-lantern-91", business=BusinessProfileInput("UI Other", "IN", "INR", BusinessType.RETAIL))
            MembershipRepository(services.db).add(other.principal.user.id, ctx.business.id, Role(role))
        st.session_state["fq_test_business"] = (other.principal, ctx.business.id)
    principal, business_id = st.session_state["fq_test_business"]
    ctx = services.access.open_business(principal, business_id)
    render = {"attendance": attendance.render, "payroll": payroll.render}[page]
    guarded(services, lambda: render(services, ctx))


def run(page: str, role: str = "owner") -> AppTest:
    at = AppTest.from_function(_render, kwargs={"page": page, "role": role}, default_timeout=60)
    at.run()
    assert not at.exception, [e.stack_trace for e in at.exception]
    return at


def text(at: AppTest) -> str:
    return " ".join(e.value for kind in (at.markdown, at.caption, at.warning, at.info, at.error) for e in kind)


def test_the_payroll_page_shows_the_note_and_the_month_to_the_owner():
    at = run("payroll")
    assert "notice(STATUTORY_NOTE" in inspect.getsource(payroll_page)  # a notice is raw HTML, which AppTest does not expose
    tips = " ".join(getattr(h.proto, "body", "") for h in at.get("html"))  # explanations sit in the (i) beside a title (Phase 8.4)
    assert "days still to come" in tips and [m for m in at.metric if m.label == "Net payable"]


@pytest.mark.parametrize("role", ["admin", "viewer"])
def test_the_payroll_page_refuses_members_without_payroll_view(role):
    at = run("payroll", role)
    assert not at.metric and "18,000" not in text(at) and "view pay, advances and payslips" in text(at)


def test_attendance_shows_not_marked_and_one_tap_statuses_with_no_amounts():
    at = run("attendance")
    assert "Not marked" in text(at) and "₹" not in text(at) and "Asha Patil" in text(at)


@pytest.mark.parametrize("role", ["admin", "viewer"])
def test_attendance_is_open_to_admin_view(role):
    at = run("attendance", role)
    assert "Asha Patil" in text(at) and "₹" not in text(at)


def test_payroll_is_left_out_of_the_navigation_without_the_permission():
    from forqen.frontend.pages.sections import TEAM

    pages = {t.url_path: t.permission for t in TEAM.tabs}  # Team → Payroll (Phase 8.1)
    assert pages["team-payroll"] is Permission.PAYROLL_VIEW and pages["team-attendance"] is Permission.ADMIN_VIEW
