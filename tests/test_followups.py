"""Payment follow-ups: ranking, payment behaviour, reminder messages and links, honest WhatsApp recording, promised
dates, the follow-up task port, permissions, tenant isolation, free text kept from the AI, and no phone numbers in
sample or demo data."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from decimal import Decimal
from urllib.parse import unquote

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.payments import normalise_upi, normalise_whatsapp, upi_link, whatsapp_link
from forqen.modules.finance.calculations import invoice_view
from forqen.modules.finance.followups import (
    FollowUp,
    FollowUpDraft,
    FollowUpKind,
    OverdueInvoice,
    collection_list,
    payment_behaviour,
    promises_between,
    week_of,
)
from forqen.modules.finance.models import Invoice, InvoiceDraft, Payment, PaymentDraft
from forqen.modules.finance.reminders import Language, Tone, reminder_text
from forqen.services.followup_tasks import NoFollowUpTasks

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


def inv(n, customer, due, amount, paid=0, cid=None):
    return invoice_view(Invoice(n, f"INV-{n}", customer, date(2026, 1, 1), due, amount, paid, False, cid), TODAY)


# ---------------------------------------------------------------------------------------------------- calculations


def test_ranking_is_by_overdue_group_then_amount():
    views = [inv(1, "Small but old", date(2026, 7, 1), 1_000_00), inv(2, "Big and recent", date(2026, 10, 1), 9_00_000_00),
             inv(3, "Middle", date(2026, 8, 20), 50_000_00), inv(4, "Bigger and old", date(2026, 6, 1), 5_00_000_00),
             inv(5, "Not due yet", date(2026, 11, 1), 7_000_00), inv(6, "Paid", date(2026, 5, 1), 1_000_00, paid=1_000_00)]  # fmt: skip
    rows = collection_list(views, {}, [], TODAY)
    assert [r.customer_name for r in rows] == ["Bigger and old", "Small but old", "Middle", "Big and recent"]
    assert [r.bucket_label for r in rows] == ["Over 60 days", "Over 60 days", "31 to 60 days", "1 to 30 days"]
    assert rows[0].oldest.days_overdue == (TODAY - date(2026, 6, 1)).days


def test_a_customer_row_has_last_payment_last_followup_and_a_passed_promise():
    views = [inv(1, "Asha Stores", date(2026, 8, 1), 10_000_00, paid=4_000_00, cid=7), inv(2, "Asha Stores", date(2026, 12, 1), 3_000_00, cid=7)]
    payments = {1: [Payment(1, 1, date(2026, 9, 2), 4_000_00, "", None)]}
    followups = [FollowUp(1, "Asha Stores", 7, 1, date(2026, 9, 20), FollowUpKind.CALL, False, "", date(2026, 10, 1), ""),
                 FollowUp(2, "Asha Stores", 7, 1, date(2026, 10, 5), FollowUpKind.WHATSAPP_OPENED, True, "", None, "")]
    [row] = collection_list(views, payments, followups, TODAY)
    assert (row.overdue_paise, row.owed_paise, row.last_payment) == (6_000_00, 9_000_00, date(2026, 9, 2))
    assert row.last_followup.label == "Reminder sent on WhatsApp"
    assert row.promised_date == date(2026, 10, 1) and row.promise_passed


def test_payment_behaviour_needs_three_paid_invoices():
    def paid(n, customer, due, on):
        return inv(n, customer, due, 1_000_00, paid=1_000_00), {n: [Payment(n, n, on, 1_000_00, "", None)]}

    views, payments = [], {}
    for n, (customer, due, on) in enumerate([("Two only", date(2026, 1, 10), date(2026, 1, 20)), ("Two only", date(2026, 2, 10), date(2026, 2, 10)),
                                             ("Three", date(2026, 1, 10), date(2026, 1, 20)), ("Three", date(2026, 2, 10), date(2026, 2, 10)),
                                             ("Three", date(2026, 3, 10), date(2026, 3, 15))], start=1):  # fmt: skip
        view, pay = paid(n, customer, due, on)
        views.append(view)
        payments |= pay
    views.append(inv(9, "Three", date(2026, 4, 10), 1_000_00, paid=500_00))  # part paid: not counted
    by_name = {b.customer_name: b for b in payment_behaviour(views, payments)}
    assert not by_name["Two only"].enough_history and by_name["Two only"].avg_days_late is None
    three = by_name["Three"]
    assert three.enough_history and three.paid_invoices == 3
    assert three.avg_days_late == Decimal(15) / 3 and three.on_time_pct == Decimal(100) / 3


def test_promises_this_week_use_each_customers_latest_promise():
    start, end = week_of(TODAY)
    assert (start, end) == (date(2026, 10, 5), date(2026, 10, 11))
    followups = [FollowUp(1, "A", None, None, date(2026, 10, 1), FollowUpKind.CALL, False, "", date(2026, 10, 7), ""),
                 FollowUp(2, "A", None, None, date(2026, 10, 6), FollowUpKind.CALL, False, "", date(2026, 10, 20), ""),
                 FollowUp(3, "B", None, None, date(2026, 10, 2), FollowUpKind.VISIT, False, "", date(2026, 10, 10), "")]
    assert [f.customer_name for f in promises_between(followups, start, end)] == ["B"]  # A moved the date out of the week


def test_a_promise_cannot_be_before_the_followup_and_a_followup_not_in_the_future():
    with pytest.raises(ValidationError, match="before"):
        FollowUpDraft("A", FollowUpKind.CALL, date(2026, 10, 5), promised_date=date(2026, 10, 1)).validated(TODAY)
    with pytest.raises(ValidationError, match="future"):
        FollowUpDraft("A", FollowUpKind.CALL, date(2026, 10, 10)).validated(TODAY)


# ---------------------------------------------------------------------------------------------------- messages and links

INVOICES = (OverdueInvoice(1, "INV-7", date(2026, 9, 1), 12_500_00, 38), OverdueInvoice(2, "INV-9", date(2026, 9, 20), 2_000_50, 19))


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("tone", list(Tone))
def test_every_reminder_names_the_invoices_amounts_and_due_dates(language, tone):
    text = reminder_text(language, tone, customer="Sharma Traders", business="Jain Electricals", invoices=INVOICES)
    for expected in ("Sharma Traders", "Jain Electricals", "INV-7", "INV-9", "₹12,500.00", "₹2,000.50", "₹14,500.50", "01/09/2026", "20/09/2026"):
        assert expected in text, (language, tone, expected)
    assert "upi://" not in text


def test_tones_and_languages_differ():
    texts = {(lang, tone): reminder_text(lang, tone, customer="A", business="B", invoices=INVOICES[:1]) for lang in Language for tone in Tone}
    assert len(set(texts.values())) == 12
    assert "नमस्ते" in texts[(Language.HINDI, Tone.GENTLE)] and "નમસ્તે" in texts[(Language.GUJARATI, Tone.GENTLE)]
    assert "Namaste A ji, B ki taraf se yaad dilana tha" in texts[(Language.HINGLISH, Tone.GENTLE)]
    hindi = " ".join(t for (lang, _), t in texts.items() if lang is Language.HINDI)
    assert "पेमेंट" in hindi and "ड्यू डेट" in hindi and "जब सुविधा हो" in hindi
    assert "देय तिथि" not in hindi and "सुविधा अनुसार भुगतान" not in hindi  # everyday words, not formal ones
    assert "final reminder" in texts[(Language.ENGLISH, Tone.FINAL)]


@pytest.mark.parametrize(("language", "line"), [(Language.ENGLISH, "Pay by UPI to jain@okicici, amount ₹14,500.50"),
                                               (Language.HINDI, "UPI से पेमेंट: jain@okicici, अमाउंट ₹14,500.50"),
                                               (Language.HINGLISH, "UPI se payment: jain@okicici, amount ₹14,500.50"),
                                               (Language.GUJARATI, "UPI થી પેમેન્ટ: jain@okicici, રકમ ₹14,500.50")])  # fmt: skip
def test_a_business_with_a_upi_id_gets_one_plain_line_with_the_id_and_amount(language, line):
    text = reminder_text(language, Tone.GENTLE, customer="A", business="Jain Electricals", invoices=INVOICES, upi_id="jain@okicici")
    assert line in text and "upi://" not in text
    assert upi_link("shop@ybl", "A & B", 100_00, "Invoice X") == "upi://pay?pa=shop%40ybl&pn=A%20%26%20B&am=100.00&cu=INR&tn=Invoice%20X"


def test_whatsapp_links_with_and_without_a_number():
    assert whatsapp_link("+919876543210", "Hi & bye") == "https://wa.me/919876543210?text=Hi%20%26%20bye"
    no_number = whatsapp_link("", "नमस्ते")
    assert no_number.startswith("https://wa.me/?text=") and unquote(no_number.split("=", 1)[1]) == "नमस्ते"


@pytest.mark.parametrize("raw", ["98765 43210", "+91 98765-43210", "919876543210", "09876543210", "(98765) 43210"])
def test_indian_mobile_numbers_are_normalised(raw):
    assert normalise_whatsapp(raw) == "+919876543210"


@pytest.mark.parametrize("raw", ["12345 67890", "98765", "+1 415 555 0100", "98765abcde", "5876543210"])
def test_other_numbers_are_refused(raw):
    with pytest.raises(ValidationError):
        normalise_whatsapp(raw)


def test_upi_ids_are_validated():
    assert normalise_upi(" Shop.Name@OKAxis ") == "shop.name@okaxis" and normalise_upi("") == ""
    for bad in ("shop", "@okaxis", "shop@", "shop name@okaxis"):
        with pytest.raises(ValidationError):
            normalise_upi(bad)


# ---------------------------------------------------------------------------------------------------- with an app


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("followups") / "followups.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def ctx_for(app, business=TRADERS, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def test_opening_a_reminder_is_recorded_as_opened_never_as_sent(app):
    ctx = ctx_for(app)
    row = app.finance.collections(ctx)[0]
    followup_id = app.finance.record_followup(ctx, FollowUpDraft(row.customer_name, FollowUpKind.WHATSAPP_OPENED, TODAY,
                                                                 customer_id=row.customer_id))  # fmt: skip
    saved = next(f for f in app.finance.followups(ctx) if f.id == followup_id)
    assert not saved.sent and saved.label == "Reminder opened in WhatsApp"
    assert "Reminder opened in WhatsApp" in ctx.audit_log().recent(1)[0].details
    app.finance.update_followup(ctx, followup_id, sent=True, promised_date=date(2026, 10, 12))
    saved = next(f for f in app.finance.followups(ctx) if f.id == followup_id)
    assert saved.sent and saved.label == "Reminder sent on WhatsApp" and saved.promised_date == date(2026, 10, 12)
    assert next(r for r in app.finance.collections(ctx) if r.customer_name == row.customer_name).promised_date == date(2026, 10, 12)


def test_a_followup_task_is_created_in_admin_through_the_port(app):
    ctx = ctx_for(app)
    row = app.finance.collections(ctx)[0]
    task_id = app.finance.create_followup_task(ctx, row)
    task = next(t for t in app.admin.tasks(ctx) if t.id == task_id)
    assert task.title == f"Follow up payment from {row.customer_name}" and task.due_date == TODAY
    assert (task.link_kind.value if task.link_kind else None, task.link_id) == (("customer", row.customer_id) if row.customer_id else (None, None))
    original, app.finance.followup_tasks = app.finance.followup_tasks, NoFollowUpTasks()
    try:
        with pytest.raises(ValidationError, match="not available"):
            app.finance.create_followup_task(ctx, row)
    finally:
        app.finance.followup_tasks = original


def test_viewing_needs_finance_view_and_recording_needs_finance_edit(app):
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    app.finance.collections(viewer)  # a Viewer may look
    for action in (lambda: app.finance.record_followup(viewer, FollowUpDraft("X", FollowUpKind.CALL, TODAY)),
                   lambda: app.finance.create_followup_task(viewer, app.finance.collections(ctx_for(app, KITCHEN))[0]),
                   lambda: app.parties.set_whatsapp(viewer, app.parties.customers(viewer)[0].id, "9876543210"),
                   lambda: app.businesses.set_payment_details(viewer, upi_id="a@ok", payee_name="")):  # fmt: skip
        with pytest.raises(PermissionDeniedError):
            action()
    accountant = ctx_for(app, TRADERS, "usr_demo_ravi")
    app.finance.record_followup(accountant, FollowUpDraft("Someone", FollowUpKind.VISIT, TODAY))  # finance edit rights
    with pytest.raises(PermissionDeniedError):
        app.businesses.set_payment_details(accountant, upi_id="a@ok", payee_name="")  # the Owner's choice


def test_businesses_never_see_each_others_followups(app):
    traders, kitchen = ctx_for(app), ctx_for(app, KITCHEN)
    followup_id = app.finance.record_followup(traders, FollowUpDraft("Traders customer", FollowUpKind.CALL, TODAY, "private"))
    assert all(f.customer_name != "Traders customer" for f in app.finance.followups(kitchen))
    with pytest.raises(NotFoundError):
        app.finance.update_followup(kitchen, followup_id, sent=True, promised_date=None)


def test_follow_up_notes_never_reach_the_ai(app):
    ctx = ctx_for(app)
    row = app.finance.collections(ctx)[0]
    app.finance.record_followup(ctx, FollowUpDraft(row.customer_name, FollowUpKind.CALL, TODAY, "SECRET-NOTE wife unwell, pay next week",
                                                   date(2026, 10, 10), row.customer_id))  # fmt: skip
    registry = app.assistant.registry
    for tool in ("finance.get_followup_list", "finance.get_payment_behaviour"):
        result = registry.run(ctx, tool, {}, share_names=False)
        assert "SECRET-NOTE" not in result.as_text() and not result.error
        assert not registry.private_leaking_tools(ctx, [result])
    assert registry.private_leaks(ctx, ["the customer said SECRET-NOTE wife unwell, pay next week"])  # declared private
    assert "SECRET-NOTE" not in ctx.audit_log().recent(1)[0].details  # nor in the activity log


def test_whatsapp_numbers_and_payment_details_are_saved_normalised_and_audited(app):
    ctx = ctx_for(app)
    customer = app.parties.customers(ctx)[0]
    assert app.parties.set_whatsapp(ctx, customer.id, "098765 43210") == "+919876543210"
    assert next(c for c in app.parties.customers(ctx) if c.id == customer.id).whatsapp == "+919876543210"
    app.parties.set_whatsapp(ctx, customer.id, "")  # removed again: demo customers keep no number
    app.businesses.set_payment_details(ctx, upi_id="Jain@OKICICI", payee_name="Jain  Electricals")
    business = app.access.open_business(app.auth.sign_in("usr_demo_asha"), TRADERS).business
    assert (business.upi_id, business.payee_name, business.payment_name) == ("jain@okicici", "Jain Electricals", "Jain Electricals")
    app.businesses.set_payment_details(ctx, upi_id="", payee_name="")


def test_followups_are_exported_and_deleted_with_the_business(app):
    from forqen.data.repositories import BusinessExportReader
    from forqen.data_control import delete_business, export_business
    from forqen.models.business import BusinessProfileInput, BusinessType

    profile = BusinessProfileInput("Followup Test Stores", "IN", "INR", BusinessType.RETAIL)
    signed = app.accounts.sign_up("followup.owner@example.com", "Owner", "harbour-lantern-44", business=profile)
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    invoice_id = app.finance.create_invoice(ctx, InvoiceDraft("F-1", "Kiran Stores", date(2026, 8, 1), date(2026, 9, 1), 5_000_00))
    app.finance.record_payment(ctx, invoice_id, PaymentDraft(1_000_00, date(2026, 9, 5)))
    app.finance.record_followup(ctx, FollowUpDraft("Kiran Stores", FollowUpKind.CALL, TODAY, "will pay Friday"))
    with zipfile.ZipFile(io.BytesIO(export_business(app, ctx))) as zf:
        assert "will pay Friday" in zf.read("finance_followups.csv").decode("utf-8-sig")
    delete_business(app, ctx, "Followup Test Stores")
    assert ctx.repository(BusinessExportReader).remaining_rows().get("finance_followups", 0) == 0


def test_no_sample_or_demo_customer_has_a_phone_or_whatsapp_number(app):
    from forqen.samples import SAMPLES, create_sample

    signed = app.accounts.sign_up("samples.owner@example.com", "Owner", "harbour-lantern-45",
                                  business=__import__("forqen.models.business", fromlist=["x"]).BusinessProfileInput(
                                      "Own Shop", "IN", "INR", __import__("forqen.models.business", fromlist=["x"]).BusinessType.RETAIL))  # fmt: skip
    businesses = [create_sample(app, signed.principal, kind) for kind in SAMPLES]
    owner = app.auth.sign_in("usr_demo_asha")
    contexts = [app.access.open_business(signed.principal, b) for b in businesses]
    contexts += [app.access.open_business(owner, b) for b in (TRADERS, KITCHEN)]
    for ctx in contexts:
        customers = app.parties.customers(ctx)
        assert customers, ctx.business.name
        assert all(c.phone == "" and c.whatsapp == "" for c in customers), ctx.business.name


# ---------------------------------------------------------------------------------------------------- the page


def _page(module: str, user_id: str, business_id: str) -> None:
    import importlib

    from forqen.frontend.state import get_services

    services = get_services()
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    name, _, function = module.partition(":")  # "settings_screen:ai": one function of a module (Phase 8.3 Settings pages)
    getattr(importlib.import_module(f"forqen.frontend.pages.{name}"), function or "render")(services, ctx)


def run_page(app, monkeypatch, module, user="usr_demo_asha", business=TRADERS) -> AppTest:
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(app.settings.database_path))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    at = AppTest.from_function(_page, args=(module, user, business), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_the_collections_page_states_the_rule_and_offers_reminders_to_editors_only(app, monkeypatch):
    at = run_page(app, monkeypatch, "finance.collections")
    text = " ".join(str(getattr(h, "proto", "")) for h in at.get("html")) + " ".join(m.value for m in at.markdown)
    assert "oldest overdue invoice" in text and "How customers have paid" in text
    table = at.dataframe[0].value
    assert table["#"].tolist() == list(range(1, len(table) + 1)) and len(table) >= 1  # ranked as of the page's own today
    assert any("Open in WhatsApp" in str(e.proto) for e in at.get("link_button"))
    message = at.text_area[0].value
    assert "Namaste" in message and "INV-" in message
    at.radio(key=next(r.key for r in at.radio if str(r.key).startswith("fin_collect_lang_"))).set_value(Language.GUJARATI).run()
    assert "નમસ્તે" in at.text_area[0].value
    viewer = run_page(app, monkeypatch, "finance.collections", "usr_demo_meera", KITCHEN)
    assert not viewer.get("link_button") and not [b for b in viewer.button if b.label == "Create follow-up task"]
    st.cache_resource.clear()


def test_settings_payments_section_is_for_owners_only(app, monkeypatch):
    """Settings → Business profile (Phase 8.3): the UPI ID row, with its Edit form, is for owners only."""
    owner = run_page(app, monkeypatch, "settings_screen:business")
    assert "UPI ID" in str([h.proto for h in owner.get("html")]) and any(t.label == "UPI ID (optional)" for t in owner.text_input)
    accountant = run_page(app, monkeypatch, "settings_screen:business", "usr_demo_ravi", TRADERS)
    assert "UPI ID" not in str([h.proto for h in accountant.get("html")]) and not any(t.label == "UPI ID (optional)" for t in accountant.text_input)
    st.cache_resource.clear()
