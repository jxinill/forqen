"""Payslips and invoices in Hindi and Gujarati: the words, joined letters and figures, English unchanged, the CA pack English."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from forqen.i18n import in_language
from forqen.models.pdf_fonts import pdf_language, pdf_text
from forqen.models.words import rupees_in_words
from forqen.modules.admin.payroll import ItemKind, PayItem, PayLine, PayType, Payment, Proration
from forqen.modules.admin.payslip import payslip_message, payslip_pdf
from forqen.modules.finance.billing import BillingDoc, BillingLine, DocDraft, DocKind, DocStatus, GstMode, LineDraft
from forqen.modules.finance.pdf import render_pdf

DAY = date(2026, 10, 5)


def sample_business(demo_services):
    ctx = demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    return replace(ctx.business, name="Shree Ganesh Traders", legal_name="Shree Ganesh Traders", address="12 Station Road, Pune", state="Maharashtra", gstin="27AAPFU0939F1ZV",
                   upi_id="shop@okbank", payee_name="Shree Ganesh Traders", bank_account_name="Shree Ganesh Traders", bank_account_number="123456789012", bank_ifsc="SBIN0001234",
                   bank_name="State Bank", payment_terms_days=15)  # fmt: skip


def sample_invoice(language: str = "en", *, status: DocStatus = DocStatus.ISSUED) -> BillingDoc:
    line = BillingLine(1, "LED panel 12W", "9405", Decimal(10), "piece", 450_00, 0, Decimal(18), 4500_00, 4500_00, 405_00, 405_00, 0, 5310_00)
    return BillingDoc(1, DocKind.INVOICE, status, "DT/2026-27/0001", "2026-27", None, "Moraya Electric Works", "45 Market Yard, Pune", "Maharashtra", "", DAY, date(2026, 10, 20),
                      GstMode.INTRA, 4500_00, 0, 4500_00, 405_00, 405_00, 0, 5310_00, "Thank you", "", "", None, None, None, "", None, (line,), language)  # fmt: skip


def sample_line() -> PayLine:
    items = (PayItem(ItemKind.ADDITION, "Diwali bonus", 1000_00), PayItem(ItemKind.DEDUCTION, "Uniform", 200_00))
    payment = Payment(1, 1, 15_800_00, date(2026, 10, 31), "UPI", True)
    return PayLine(7, "Ganesh Pawar", "Warehouse helper", PayType.MONTHLY, 15_000_00, Decimal(26), 15_000_00, items, 0, 3500_00, (), (payment,))


@pytest.fixture(scope="module")
def business(demo_services):
    return sample_business(demo_services)


@pytest.mark.parametrize("language, words", [
    ("hi", ["टैक्स", "इनवॉइस", "कुल", "विवरण", "मात्रा", "तारीख", "अक्टूबर", "रुपये", "पांच", "हज़ार", "तीन", "सौ", "दस", "मात्र", "स्कैन"]),
    ("gu", ["ટેક્સ", "ઇન્વોઇસ", "કુલ", "વિગત", "જથ્થો", "તારીખ", "ઓક્ટોબર", "રૂપિયા", "પાંચ", "હજાર", "ત્રણ", "સો", "દસ", "પૂરા", "સ્કેન"]),
])  # fmt: skip
def test_an_invoice_in_the_language_has_its_words_with_joined_letters(business, language, words):
    text = pdf_text(render_pdf(sample_invoice(language), business))
    assert [w for w in words if w not in text] == []


@pytest.mark.parametrize("language", ["en", "hi", "gu"])
def test_an_invoice_keeps_every_figure_name_and_number_in_any_language(business, language):
    text = pdf_text(render_pdf(sample_invoice(language), business))
    for kept in ("₹5,310.00", "₹4,500.00", "₹405.00", "₹450.00", "DT/2026-27/0001", "Moraya Electric Works", "LED panel 12W", "27AAPFU0939F1ZV", "shop@okbank", "SBIN0001234"):
        assert kept in text, kept
    assert not re.search(r"[०-९૦-૯]", text)  # Latin digits


def test_the_english_invoice_says_what_it_always_said(business):
    text = pdf_text(render_pdf(sample_invoice(), business))
    for words in ("TAX INVOICE", "Bill to", "Place of supply", "Description", "Amount in words: Rupees Five Thousand Three Hundred Ten Only", "Tax breakdown", "Date: 05 Oct 2026", "10 pieces"):
        assert words in text, words
    assert not re.search("[ऀ-ॿ઀-૿]", text)


def test_the_app_language_does_not_change_a_document(business):
    with in_language("gu"):
        text = pdf_text(render_pdf(sample_invoice("en"), business))
    assert "TAX INVOICE" in text and not re.search("[ऀ-ॿ઀-૿]", text)
    with in_language("en"):
        assert "ટેક્સ" in pdf_text(render_pdf(sample_invoice("gu"), business))


@pytest.mark.parametrize("language, words", [
    ("gu", ["પગાર", "સ્લિપ", "ઓક્ટોબર", "નામ", "હોદ્દો", "કુલ", "હાથમાં", "એડવાન્સ", "પેમેન્ટની", "તારીખ", "ઉમેરો", "કપાત", "Forqen"]),
    ("hi", ["सैलरी", "स्लिप", "अक्टूबर", "नाम", "कुल", "पगार", "एडवांस", "पेमेंट", "तारीख", "जोड़", "कटौती", "Forqen"]),
])  # fmt: skip
def test_a_payslip_in_the_language(business, language, words):
    text = pdf_text(payslip_pdf(sample_line(), "2026-10", business, Proration.CALENDAR, language=language))
    assert [w for w in words if w not in text] == []
    for kept in ("Ganesh Pawar", "Diwali bonus", "₹15,000", "₹1,000", "₹3,500", "26"):
        assert kept in text, kept


def test_a_payslip_without_a_language_follows_the_business(business):
    hindi = replace(business, default_language="hi")
    assert "सैलरी" in pdf_text(payslip_pdf(sample_line(), "2026-10", hindi, Proration.CALENDAR))
    assert "Payslip for October 2026" in pdf_text(payslip_pdf(sample_line(), "2026-10", business, Proration.CALENDAR))
    assert "પગાર" in pdf_text(payslip_pdf(sample_line(), "2026-10", hindi, Proration.CALENDAR, language="gu"))  # the person's own choice comes first


def test_the_whatsapp_message_for_a_payslip_keeps_its_own_language(business):
    assert "here is your payslip" in payslip_message("en", sample_line(), "2026-10", "Traders")


@pytest.mark.parametrize("language, amount, expected", [
    ("hi", 1_23_456_78, "रुपये एक लाख तेईस हज़ार चार सौ छप्पन और अठहत्तर पैसे मात्र"),
    ("gu", 1_23_456_78, "રૂપિયા એક લાખ તેવીસ હજાર ચાર સો છપ્પન અને ઇઠ્યોતેર પૈસા પૂરા"),
    ("en", 1_23_456_78, "Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six and Seventy Eight Paise Only"),
    ("hi", 2_00_00_000_00, "रुपये दो करोड़ मात्र"),
])  # fmt: skip
def test_amounts_in_words(language, amount, expected):
    with in_language(language):
        assert rupees_in_words(amount) == expected


def test_the_number_tables_have_a_word_for_every_number_below_a_hundred():
    from forqen.models.words import _NUMBERS

    assert {k: len(v) for k, v in _NUMBERS.items()} == {"hi": 100, "gu": 100}
    assert all(len(set(v)) == 100 for v in _NUMBERS.values())


def test_without_the_shaping_library_documents_stay_in_english(monkeypatch):
    import forqen.models.pdf_fonts as fonts

    monkeypatch.setattr(fonts, "uharfbuzz", None)
    assert pdf_language("gu") == "en"
    assert pdf_language("hi") == "en"
    monkeypatch.undo()
    assert pdf_language("gu") == "gu"
    assert pdf_language("xx") == "en"


def test_the_ca_pack_stays_in_english_whatever_the_language(demo_services):
    from forqen.modules.finance.ca_pack import PeriodKind, period_containing
    from forqen.modules.finance.ca_pack_files import cover_pdf

    ctx = demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    with in_language("gu"):
        text = pdf_text(cover_pdf(demo_services.ca_pack.build(ctx, period_containing(PeriodKind.MONTH, date(2026, 9, 15)))))
    assert "CA pack" in text and not re.search("[\u0900-\u097f\u0a80-\u0aff]", text)


def test_a_draft_remembers_its_language_and_a_bad_one_is_english():
    draft = DocDraft(DocKind.INVOICE, "A", DAY, DAY, (LineDraft("x", Decimal(1), 100),), language="hi")
    assert draft.validated(DAY).language == "hi"
    assert replace(draft, language="xx").validated(DAY).language == "en"


def test_saving_and_converting_keep_the_document_language(tmp_path):
    from forqen.app_factory import build_services
    from forqen.config import Environment, Settings

    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "docs.db", demo_mode=False))
    from forqen.models.business import BusinessProfileInput, BusinessType

    profile = BusinessProfileInput("Doc Language Shop", "IN", "INR", BusinessType.RETAIL, "Gujarat", "Surat")
    signed = app.accounts.sign_up("doc.language@example.test", "Doc Owner", "a-long-unusual-phrase-77", business=profile)
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    today = app.billing.today()
    draft = DocDraft(DocKind.QUOTATION, "Moraya", today, today, (LineDraft("x", Decimal(1), 100_00),), language="gu")
    quote = app.billing.save_draft(ctx, draft)
    assert app.billing.doc(ctx, quote).language == "gu"
    app.billing.send_quotation(ctx, quote)
    app.billing.set_quotation_status(ctx, quote, DocStatus.ACCEPTED)
    assert app.billing.doc(ctx, app.billing.convert_to_invoice(ctx, quote)).language == "gu"


def test_the_staff_language_is_kept(tmp_path):
    from forqen.app_factory import build_services
    from forqen.config import Environment, Settings
    from forqen.models.business import BusinessProfileInput, BusinessType
    from forqen.modules.admin.models import StaffDraft

    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "staff.db", demo_mode=False))
    profile = BusinessProfileInput("Staff Language Shop", "IN", "INR", BusinessType.RETAIL, "Gujarat", "Surat")
    signed = app.accounts.sign_up("staff.language@example.test", "Staff Owner", "a-long-unusual-phrase-77", business=profile)
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    app.admin.add_staff(ctx, StaffDraft("Ramesh", language="gu"))
    app.admin.add_staff(ctx, StaffDraft("Suresh", language="xx"))
    assert {s.name: s.language for s in app.admin.staff(ctx)} == {"Ramesh": "gu", "Suresh": ""}
    person = next(s for s in app.admin.staff(ctx) if s.name == "Ramesh")
    app.admin.update_staff(ctx, person.id, StaffDraft("Ramesh", language="hi"))
    assert {s.name: s.language for s in app.admin.staff(ctx)}["Ramesh"] == "hi"
