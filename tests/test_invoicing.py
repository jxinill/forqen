"""Invoices and quotations: totals and rounding, GST same state and other state, no GST without a GSTIN, numbering per
financial year with no gaps, drafts without numbers, cancellation keeping the number, quotation conversion, PDFs with
and without GST and UPI, amounts in words, the UPI QR content, GSTIN checks, permissions, tenant isolation, no GSTIN or
bank details in samples, and existing figures unchanged."""

from __future__ import annotations

import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType, InvoiceProfile
from forqen.models.gst import gstin_check_char, normalise_gstin, state_name
from forqen.models.words import number_in_words, rupees_in_words
from forqen.modules.finance.billing import (
    DocDraft,
    DocKind,
    DocStatus,
    GstMode,
    LineDraft,
    compute_totals,
    financial_year_label,
    gst_mode,
)
from forqen.modules.finance.models import PaymentDraft
from forqen.modules.finance.pdf import render_pdf, upi_qr_payload
from forqen.modules.finance.reminders import Language, invoice_message

GSTIN_MH = "27AAPFU0939F1ZV"  # the sample GSTIN published in GST documentation (Maharashtra)


def line(desc="Item", qty="1", rate=100_00, discount=0, gst="18", hsn=""):
    return LineDraft(desc, Decimal(qty), rate, discount, Decimal(gst), hsn)


# ---------------------------------------------------------------------------------------------------- calculations


def test_totals_and_rounding_half_up():
    t = compute_totals([line(qty="2.5", rate=1_234_56, discount=100_00, gst="18"), line(qty="1", rate=999_99, gst="5")], GstMode.INTRA)
    first, second = t.lines
    assert (first.amount_paise, first.taxable_paise, first.cgst_paise, first.sgst_paise) == (3_086_40, 2_986_40, 268_78, 268_78)
    assert (second.cgst_paise, second.sgst_paise) == (25_00, 25_00)  # 24.99975 rounds half up to 25.00
    assert (t.subtotal_paise, t.discount_paise, t.taxable_paise, t.total_paise) == (4_086_39, 100_00, 3_986_39, 4_573_95)
    half = compute_totals([line(qty="0.5", rate=1, gst="0")], GstMode.NONE)  # 0.5 paisa rounds up, never to even
    assert half.lines[0].amount_paise == 1


def test_igst_for_another_state_and_no_gst_without_a_gstin():
    assert gst_mode(GSTIN_MH, "Maharashtra", "Maharashtra") is GstMode.INTRA
    assert gst_mode(GSTIN_MH, "Maharashtra", "") is GstMode.INTRA  # no customer state: treated as the same state
    assert gst_mode(GSTIN_MH, "Maharashtra", "Gujarat") is GstMode.INTER
    assert gst_mode("", "Maharashtra", "Gujarat") is GstMode.NONE
    inter = compute_totals([line(qty="1", rate=1_000_01, gst="18")], GstMode.INTER).lines[0]
    assert (inter.cgst_paise, inter.sgst_paise, inter.igst_paise) == (0, 0, 180_00)  # 180.0018 rounds to 180.00
    none = compute_totals([line(qty="1", rate=1_000_00, gst="18")], GstMode.NONE)
    assert none.total_paise == 1_000_00 and none.cgst_paise == none.igst_paise == 0


def test_line_validation():
    for bad, match in ((line(qty="0"), "more than zero"), (line(qty="1.2345"), "3 decimals"), (line(discount=200_00), "discount"),
                       (line(gst="7"), "GST rate"), (line(hsn="12"), "HSN"), (LineDraft("", Decimal(1), 1), "description")):  # fmt: skip
        with pytest.raises(ValidationError, match=match):
            compute_totals([bad], GstMode.NONE)
    with pytest.raises(ValidationError, match="at least one line"):
        compute_totals([], GstMode.NONE)


def test_financial_year_labels():
    assert financial_year_label(date(2026, 10, 30)) == "2026-27"
    assert financial_year_label(date(2027, 3, 31)) == "2026-27" and financial_year_label(date(2027, 4, 1)) == "2027-28"
    assert financial_year_label(date(2026, 10, 30), 1) == "2026"


@pytest.mark.parametrize(("paise", "words"), [
    (0, "Rupees Zero Only"),
    (1_00, "Rupees One Only"),
    (12_345_50, "Rupees Twelve Thousand Three Hundred Forty Five and Fifty Paise Only"),
    (1_00_000_00, "Rupees One Lakh Only"),
    (12_34_567_05, "Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven and Five Paise Only"),
    (1_23_45_678_00, "Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight Only"),
    (150_00_00_000_00, "Rupees One Hundred Fifty Crore Only"),
])  # fmt: skip
def test_amounts_in_words_use_lakh_and_crore(paise, words):
    assert rupees_in_words(paise) == words
    assert number_in_words(99) == "Ninety Nine"


def test_gstin_checks():
    assert normalise_gstin(" 27aapfu0939f1zv ", "Maharashtra") == GSTIN_MH
    assert gstin_check_char(GSTIN_MH[:14]) == "V"
    for bad, match in (("27AAPFU0939F1ZX", "check character"), ("27AAPFU0939F1Z", "15 characters"), ("99AAPFU0939F1Z" + gstin_check_char("99AAPFU0939F1Z"), "state code")):  # fmt: skip
        with pytest.raises(ValidationError, match=match):
            normalise_gstin(bad)
    with pytest.raises(ValidationError, match="not Gujarat"):
        normalise_gstin(GSTIN_MH, "Gujarat")
    assert state_name(" gujarat ") == "Gujarat" and normalise_gstin("") == ""


def test_invoice_messages_in_all_languages():
    for language in Language:
        text = invoice_message(language, customer="Kiran Stores", business="Jain Electricals", number="JE/2026-27/0001",
                               amount_paise=12_500_00, due=date(2026, 11, 14), upi_id="jain@okicici")  # fmt: skip
        assert all(x in text for x in ("Kiran Stores", "JE/2026-27/0001", "₹12,500", "14/11/2026", "jain@okicici")), language
    assert "UPI" not in invoice_message(Language.ENGLISH, customer="A", business="B", number="1", amount_paise=100, due=date(2026, 1, 1))


# ---------------------------------------------------------------------------------------------------- with an app


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("invoicing") / "invoicing.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: date(2026, 10, 30)
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


TODAY = date(2026, 10, 30)
_counter = iter(range(1000))


def business(app, *, gstin: str = GSTIN_MH, upi: str = "", prefix: str = "JE"):
    """A fresh real business (each test gets its own, as tests run spread over several processes)."""
    n = next(_counter)
    signed = app.accounts.sign_up(f"inv{n}.{prefix.lower()}@example.com", "Owner", "harbour-lantern-50",
                                  business=BusinessProfileInput(f"Jain Electricals {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    bid = app.access.accessible_businesses(signed.principal)[0][0].id
    ctx = app.access.open_business(signed.principal, bid)
    app.businesses.set_invoice_profile(ctx, InvoiceProfile("Jain Electricals Pvt Ltd", "Shop 4, Sample Market\nPune", "Maharashtra", gstin,
                                                           "Jain Electricals", "123456789012", "SBIN0001234", "Example Bank", 15,
                                                           "Thank you.", prefix, prefix + "Q"))  # fmt: skip
    if upi:
        app.businesses.set_payment_details(ctx, upi_id=upi, payee_name="")
    return app.access.open_business(signed.principal, bid)


def draft(kind=DocKind.INVOICE, customer="Kiran Stores", day=TODAY, lines=None):
    return DocDraft(kind, customer, day, day + timedelta(days=15), tuple(lines or [line(rate=1_000_00)]))


def test_drafts_have_no_number_and_issuing_numbers_in_order_without_gaps(app):
    ctx = business(app)
    ids = [app.billing.save_draft(ctx, draft()) for _ in range(3)]
    assert all(app.billing.doc(ctx, i).number is None for i in ids)
    assert [app.billing.issue_invoice(ctx, i) for i in ids] == ["JE/2026-27/0001", "JE/2026-27/0002", "JE/2026-27/0003"]
    last_year = app.billing.save_draft(ctx, draft(day=date(2026, 3, 31)))
    assert app.billing.issue_invoice(ctx, last_year) == "JE/2025-26/0001"  # each financial year has its own series
    with pytest.raises(ValidationError, match="Only drafts"):
        app.billing.save_draft(ctx, draft(), ids[0])
    with pytest.raises(ValidationError, match="Only a draft"):
        app.billing.issue_invoice(ctx, ids[0])


def test_a_failed_issue_leaves_no_gap(app):
    ctx = business(app)
    from forqen.modules.finance.models import InvoiceDraft

    app.finance.create_invoice(ctx, InvoiceDraft("JE/2026-27/0001", "Someone", TODAY, TODAY, 100_00))  # the number is taken already
    blocked = app.billing.save_draft(ctx, draft())
    with pytest.raises(ValidationError):
        app.billing.issue_invoice(ctx, blocked)
    assert app.billing.doc(ctx, blocked).number is None and app.billing.doc(ctx, blocked).status is DocStatus.DRAFT
    with pytest.raises(ValidationError):  # still 0001: the failed attempt did not use a number
        app.billing.issue_invoice(ctx, app.billing.save_draft(ctx, draft()))


def test_a_line_without_a_rate_is_refused_before_numbering(app):
    ctx = business(app)
    unpriced = app.billing.save_draft(ctx, draft(lines=[line("Fan", rate=500_00), line("LED panel light 18W940510pcs45018", rate=0)]))
    with pytest.raises(ValidationError, match=r"quantity and a rate above zero.*line 2 \(LED panel"):
        app.billing.issue_invoice(ctx, unpriced)
    quote = app.billing.save_draft(ctx, draft(DocKind.QUOTATION, lines=[line(rate=0)]))
    with pytest.raises(ValidationError, match="rate above zero"):
        app.billing.send_quotation(ctx, quote)
    assert app.billing.doc(ctx, unpriced).number is None and app.billing.doc(ctx, quote).number is None
    assert app.billing.issue_invoice(ctx, app.billing.save_draft(ctx, draft())) == "JE/2026-27/0001"  # no number was used


def test_issued_invoices_feed_receivables_like_any_invoice_and_change_no_existing_figure(app):
    ctx = business(app)
    before = app.finance.overview(ctx)
    doc_id = app.billing.save_draft(ctx, draft(lines=[line(qty="2", rate=500_00, gst="18")]))
    app.billing.issue_invoice(ctx, doc_id)
    doc = app.billing.doc(ctx, doc_id)
    [view] = [v for v in app.finance.invoices(ctx) if v.invoice.id == doc.finance_invoice_id]
    assert (view.invoice.invoice_number, view.invoice.amount_paise, view.invoice.customer_name) == (doc.number, 1_180_00, "Kiran Stores")
    after = app.finance.overview(ctx)
    assert (after.totals, after.monthly, after.categories) == (before.totals, before.monthly, before.categories)  # not revenue
    assert after.receivables.outstanding_paise == before.receivables.outstanding_paise + 1_180_00
    with pytest.raises(ValidationError, match="made in ForQen"):
        app.finance.delete_invoice(ctx, doc.finance_invoice_id)


def test_cancelling_keeps_the_number_needs_a_reason_and_is_refused_once_paid(app):
    ctx = business(app)
    doc_id = app.billing.save_draft(ctx, draft())
    number = app.billing.issue_invoice(ctx, doc_id)
    with pytest.raises(ValidationError, match="reason"):
        app.billing.cancel_invoice(ctx, doc_id, " ")
    app.billing.cancel_invoice(ctx, doc_id, "Wrong customer")
    doc = app.billing.doc(ctx, doc_id)
    assert (doc.status, doc.number, doc.cancel_reason, doc.finance_invoice_id) == (DocStatus.CANCELLED, number, "Wrong customer", None)
    assert not app.finance.invoices(ctx)  # out of receivables
    paid = app.billing.save_draft(ctx, draft())
    app.billing.issue_invoice(ctx, paid)
    app.finance.record_payment(ctx, app.billing.doc(ctx, paid).finance_invoice_id, PaymentDraft(100_00, TODAY))
    with pytest.raises(ValidationError, match="payments recorded"):
        app.billing.cancel_invoice(ctx, paid, "Changed my mind")
    assert app.billing.docs(ctx, DocKind.INVOICE)  # never deleted


def test_quotations_convert_into_an_invoice_or_a_sales_order(app):
    ctx = business(app)
    quote = app.billing.save_draft(ctx, draft(DocKind.QUOTATION, lines=[line(qty="3", rate=200_00, discount=60_00)]))
    with pytest.raises(ValidationError, match="Only an accepted"):
        app.billing.convert_to_invoice(ctx, quote)
    assert app.billing.send_quotation(ctx, quote) == "JEQ/2026-27/0001"
    app.billing.set_quotation_status(ctx, quote, DocStatus.ACCEPTED)
    invoice_id = app.billing.convert_to_invoice(ctx, quote)
    invoice = app.billing.doc(ctx, invoice_id)
    assert (invoice.status, invoice.number, invoice.quotation_id, invoice.total_paise) == (DocStatus.ISSUED, "JE/2026-27/0001", quote, 637_20)
    assert (app.billing.doc(ctx, quote).converted_kind, app.billing.doc(ctx, quote).converted_id) == ("invoice", invoice_id)
    with pytest.raises(ValidationError, match="already converted"):
        app.billing.convert_to_order(ctx, quote)
    second = app.billing.save_draft(ctx, draft(DocKind.QUOTATION, customer="Om Builders", lines=[line(qty="3", rate=200_00, discount=60_00)]))
    app.billing.send_quotation(ctx, second)
    app.billing.set_quotation_status(ctx, second, DocStatus.ACCEPTED)
    order_id = app.billing.convert_to_order(ctx, second)
    [order] = [o for o in app.sales.orders(ctx, None, None) if o.id == order_id]
    assert (order.customer_name, order.reference, order.total_paise) == ("Om Builders", "JEQ/2026-27/0002", 540_00)  # taxable, no GST


def test_an_expired_quotation_cannot_be_accepted(app):
    ctx = business(app)
    quote = app.billing.save_draft(ctx, DocDraft(DocKind.QUOTATION, "Kiran Stores", date(2026, 10, 1), date(2026, 10, 15), (line(),)))
    app.billing.send_quotation(ctx, quote)
    assert app.billing.doc(ctx, quote).display_status(TODAY) == "Expired"
    with pytest.raises(ValidationError, match="expired"):
        app.billing.set_quotation_status(ctx, quote, DocStatus.ACCEPTED)


def _pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def test_pdfs_with_and_without_gst_and_upi(app):
    gst_ctx = business(app, upi="jain@okicici")
    app.parties.create_customer(gst_ctx, __import__("forqen.models.parties", fromlist=["x"]).CustomerDraft("Vapi Traders"))
    vapi = next(c for c in app.parties.customers(gst_ctx) if c.name == "Vapi Traders")
    app.parties.set_billing(gst_ctx, vapi.id, address="2 Sample Road\nVapi", state="Gujarat", gstin="")
    doc_id = app.billing.save_draft(gst_ctx, draft(customer="Vapi Traders", lines=[line("Cable", "2", 1_000_00, gst="18", hsn="8544")]))
    app.billing.issue_invoice(gst_ctx, doc_id)
    doc = app.billing.doc(gst_ctx, doc_id)
    text = _pdf_text(render_pdf(doc, gst_ctx.business))
    assert "TAX INVOICE" in text and doc.number in text and "IGST" in text and "CGST" not in text and "Gujarat" in text
    assert "₹2,360.00" in text and "Two Thousand Three Hundred Sixty" in text and "HSN/SAC 8544" in text
    assert "UPI ID: jain@okicici" in text and "Scan to pay" in text and "SBIN0001234" in text

    plain_ctx = business(app, gstin="", prefix="PL")
    plain_id = app.billing.save_draft(plain_ctx, draft(lines=[line("Repair", "1", 750_00, gst="18")]))
    app.billing.issue_invoice(plain_ctx, plain_id)
    plain = _pdf_text(render_pdf(app.billing.doc(plain_ctx, plain_id), plain_ctx.business))
    assert "INVOICE" in plain and "TAX INVOICE" not in plain and "GST" not in plain.replace("GSTIN", "")
    assert "₹750.00" in plain and "Scan to pay" not in plain  # no UPI ID: no QR code
    quote = app.billing.save_draft(gst_ctx, draft(DocKind.QUOTATION))
    assert "Scan to pay" not in _pdf_text(render_pdf(app.billing.doc(gst_ctx, quote), gst_ctx.business))  # quotations: no QR


def test_the_upi_qr_holds_the_exact_amount_due_and_the_invoice_number(app):
    ctx = business(app, upi="jain@okicici")
    doc_id = app.billing.save_draft(ctx, draft(lines=[line(qty="1", rate=1_234_50, gst="0")]))
    app.billing.issue_invoice(ctx, doc_id)
    doc = app.billing.doc(ctx, doc_id)
    assert upi_qr_payload(ctx.business, doc, 1_234_50) == (
        "upi://pay?pa=jain%40okicici&pn=Jain%20Electricals%20" + ctx.business.name.split()[-1] + "&am=1234.50&cu=INR&tn=Invoice%20JE%2F2026-27%2F0001")
    app.finance.record_payment(ctx, doc.finance_invoice_id, PaymentDraft(234_50, TODAY))
    view = next(v for v in app.finance.invoices(ctx) if v.invoice.id == doc.finance_invoice_id)
    assert "Scan to pay ₹1,000.00" in _pdf_text(render_pdf(doc, ctx.business, amount_due_paise=view.outstanding_paise))


def test_permissions(app):
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    assert app.billing.docs(viewer) == []  # a Viewer may look
    with pytest.raises(PermissionDeniedError):
        app.billing.save_draft(viewer, draft())
    accountant = app.access.open_business(app.auth.sign_in("usr_demo_ravi"), "biz_demo_traders")
    with pytest.raises(PermissionDeniedError):
        app.businesses.set_invoice_profile(accountant, InvoiceProfile(state="Maharashtra"))  # Owner only
    with pytest.raises(PermissionDeniedError):
        app.businesses.set_logo(accountant, b"x")
    app.billing.save_draft(accountant, draft())  # finance edit rights may create
    with pytest.raises(ValidationError, match="DEMO DATA"):
        app.billing.issue_invoice(accountant, app.billing.docs(accountant)[0].id)  # not over demo data


def test_businesses_never_see_each_others_invoices(app):
    one, two = business(app), business(app)
    doc_id = app.billing.save_draft(one, draft())
    assert app.billing.docs(two) == []
    for action in (lambda: app.billing.doc(two, doc_id), lambda: app.billing.issue_invoice(two, doc_id),
                   lambda: app.billing.cancel_invoice(two, doc_id, "nope")):  # fmt: skip
        with pytest.raises(NotFoundError):
            action()


def test_logos_are_checked_and_re_saved(app):
    from PIL import Image

    ctx = business(app)
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 600), "navy").save(buffer, format="JPEG")
    app.businesses.set_logo(ctx, buffer.getvalue())
    with Image.open(io.BytesIO(app.businesses.logo(ctx))) as saved:
        assert saved.format == "PNG" and saved.size == (600, 300)
    with pytest.raises(ValidationError):
        app.businesses.set_logo(ctx, b"%PDF-1.4 not an image")
    assert b"%PDF" in render_pdf(app.billing.doc(ctx, app.billing.save_draft(ctx, draft())), ctx.business, logo=app.businesses.logo(ctx))[:8]


def test_no_gstin_bank_details_or_phone_numbers_in_samples(app):
    from forqen.samples import SAMPLES, create_sample

    signed = app.accounts.sign_up("inv.samples@example.com", "Owner", "harbour-lantern-51",
                                  business=BusinessProfileInput("Own Shop", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    contexts = [app.access.open_business(signed.principal, create_sample(app, signed.principal, kind)) for kind in SAMPLES]
    owner = app.auth.sign_in("usr_demo_asha")
    contexts += [app.access.open_business(owner, b) for b in ("biz_demo_traders", "biz_demo_kitchen")]
    for ctx in contexts:
        b = ctx.business
        assert b.address and not b.gstin and not b.bank_account_number and not b.bank_ifsc, b.name
        customers = app.parties.customers(ctx)
        assert customers and all(not c.gstin and c.billing_address and not c.phone for c in customers), b.name
