"""The Add from photo box: the notices before each upload, and AI off or unavailable saying so with manual entry still there."""

from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "photo-ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _render(page: str, ai: bool, working: bool, role: str) -> None:
    import streamlit as st

    from forqen.ai.fake import FakeProvider
    from forqen.data.repositories import MembershipRepository
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import guarded
    from forqen.frontend.pages.finance import bills
    from forqen.frontend.pages.inventory import purchases
    from forqen.frontend.state import get_services
    from forqen.models.business import BusinessProfileInput, BusinessType
    from forqen.models.identity import Role

    apply_theme()
    services = get_services()
    if working:
        services.bill_photos._provider = FakeProvider()
    if "fq_test_business" not in st.session_state:
        signed = services.accounts.sign_up("photo.ui@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("UI Photo", "IN", "INR", BusinessType.RETAIL))
        business_id = services.access.accessible_businesses(signed.principal)[0][0].id
        ctx = services.access.open_business(signed.principal, business_id)
        services.businesses.complete_setup(ctx, BusinessProfileInput("UI Photo", "IN", "INR", BusinessType.RETAIL), ai_enabled=ai, fy_start_month=4)
        who = signed
        if role != "owner":
            who = services.accounts.sign_up("photo.other@example.com", "Other", "harbour-lantern-91", business=BusinessProfileInput("UI Other", "IN", "INR", BusinessType.RETAIL))
            MembershipRepository(services.db).add(who.principal.user.id, business_id, Role(role))
        st.session_state["fq_test_business"] = (who.principal, business_id)
    principal, business_id = st.session_state["fq_test_business"]
    ctx = services.access.open_business(principal, business_id)
    render = {"purchases": purchases.render, "bills": bills.render}[page]
    guarded(services, lambda: render(services, ctx))


def run(page="purchases", *, ai=True, working=True, role="owner") -> AppTest:
    at = AppTest.from_function(_render, kwargs={"page": page, "ai": ai, "working": working, "role": role}, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def boxes(at) -> str:
    return " ".join(e.value for kind in (at.warning, at.info) for e in kind).replace("\\", "")  # shown with markdown escapes


@pytest.mark.parametrize("page", ["purchases", "bills"])
def test_the_notices_show_before_any_upload(page):
    text = boxes(run(page))
    assert "This photo will be sent to our AI provider to read the bill. Customer and supplier names on the bill will be visible to it." in text
    assert "Don't use real bills yet; this version is for trying with sample bills." in text


def test_ai_off_says_so_and_offers_manual_entry():
    at = run(ai=False)
    assert "AI is turned off for this business" in boxes(at) and "by hand" in boxes(at) and "sent to our AI provider" not in boxes(at)


def test_no_provider_says_so_and_offers_manual_entry():
    at = run(working=False)
    assert "by hand" in boxes(at) and "sent to our AI provider" not in boxes(at)


def test_a_viewer_has_no_add_from_photo():
    assert "sent to our AI provider" not in boxes(run(role="viewer"))


def _render_settling() -> None:
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import guarded
    from forqen.frontend.pages.inventory import purchases
    from forqen.frontend.state import get_services
    from forqen.models.business import BusinessProfileInput, BusinessType
    import streamlit as st

    apply_theme()
    services = get_services()
    if "fq_test_business" not in st.session_state:
        profile = BusinessProfileInput("UI Settle", "IN", "INR", BusinessType.RETAIL)
        signed = services.accounts.sign_up("settle.ui@example.com", "Owner", "harbour-lantern-91", business=profile)
        business_id = services.access.accessible_businesses(signed.principal)[0][0].id
        ctx = services.access.open_business(signed.principal, business_id)
        services.businesses.complete_setup(ctx, profile, ai_enabled=False, fy_start_month=4)
        ctx = services.access.open_business(signed.principal, business_id)
        row = {"date": "05/10/2026", "supplier": "Om Traders", "reference": "C-1", "product": "Copper wire", "quantity": "2", "unit_cost": "100"}
        services.inventory.add_purchase(ctx, [row], payment_method="cash")
        st.session_state["fq_test_business"] = (signed.principal, business_id)
    principal, business_id = st.session_state["fq_test_business"]
    ctx = services.access.open_business(principal, business_id)
    st.session_state["fq_txn_count"] = len(services.finance.transactions(ctx))
    guarded(services, lambda: purchases.render(services, ctx))


def test_the_purchases_page_offers_the_cash_expense_once_and_states_the_rule():
    at = AppTest.from_function(_render_settling, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["fq_txn_count"] == 0
    assert any("stock is valued including GST" in c.value for c in at.caption)
    [button] = [b for b in at.button if b.label == "Record the expense in Finance"]
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["fq_txn_count"] == 1 and not [b for b in at.button if b.label == "Record the expense in Finance"]
