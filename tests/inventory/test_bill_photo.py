"""Add from photo, with the fake provider only: structured extraction, empty fields left empty, every code check, duplicates, no save
without review, purchases and credit bills through the existing rules, AI off and free tier notices, no image sent when AI is off, upload
limits, permissions, tenant isolation, deletion with the business, and the activity that records counts only."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import count

import pytest
from PIL import Image
from pypdf import PdfWriter

from forqen import data_control
from forqen.ai.fake import FakeProvider
from forqen.ai.providers import AIReply, ChatMessage, DisabledProvider, GeminiProvider, ImageInput, OllamaProvider, OpenAICompatibleProvider
from forqen.ai.resilience import CircuitBreaker, ResilientProvider, RetryPolicy
from forqen.app_factory import build_services
from forqen.config import AIProviderName, AISettings, Environment, Settings
from forqen.data.repositories import MembershipRepository
from forqen.errors import AIProviderError, NotFoundError, PermissionDeniedError, PossibleDuplicate, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType, InvoiceProfile
from forqen.models.identity import Role
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.inventory.bill_photo import READ_PROMPT, BillFields, BillLine, check_bill, count_edits, count_fields, parse_extraction, stock_line_totals
from forqen.modules.inventory.bill_photo_service import AI_OFF, FREE_TIER_NOTICE, SEND_NOTICE
from forqen.modules.inventory.importer import InventoryParseOptions, validate_purchase_rows
from forqen.services.importing.uploads import MAX_BYTES, MAX_PDF_PAGES, clean_bill_image, validate_bill_upload

TODAY = date(2026, 10, 15)
D = Decimal
_n = count(1)
GSTIN = "27AAPFU0939F1ZV"  # a valid example


def jpeg(size=(40, 40), exif: bytes | None = None) -> bytes:
    out = io.BytesIO()
    kwargs = {"exif": exif} if exif else {}
    Image.new("RGB", size, "white").save(out, "JPEG", **kwargs)
    return out.getvalue()


def bill_json(**changes) -> str:
    data = {"supplier_name": "Om Traders", "supplier_gstin": GSTIN, "bill_number": "OM-101", "bill_date": "05/10/2026", "due_date": "04/11/2026",
            "lines": [{"description": "Copper wire", "hsn": "8544", "quantity": "2", "unit": "roll", "rate": "1000.00", "taxable_value": "2000.00", "gst_rate": "18", "cgst": "180.00", "sgst": "180.00", "igst": None},
                      {"description": "LED panel", "hsn": "9405", "quantity": "5", "unit": "piece", "rate": "300", "taxable_value": "1500", "gst_rate": "18", "cgst": "135", "sgst": "135", "igst": None}],
            "taxable_total": "3500.00", "cgst_total": "315.00", "sgst_total": "315.00", "igst_total": None, "bill_total": "4130.00"}  # fmt: skip
    return json.dumps({**data, **changes})


# ------------------------------------------------------------------ the provider's image input


def test_the_abstraction_sends_the_image_in_json_mode():
    provider = FakeProvider(["{}"])
    reply = provider.read_image("Read", b"img", "image/jpeg", system="S")
    assert reply.text == "{}" and provider.images == [(b"img", "image/jpeg")]
    assert provider.requests[0]["json_mode"] and provider.requests[0]["system"] == "S" and provider.requests[0]["messages"][0].content == "Read"


def test_the_disabled_provider_refuses():
    with pytest.raises(AIProviderError):
        DisabledProvider().read_image("Read", b"img", "image/jpeg")


def test_images_go_through_the_retries_and_the_time_budget():
    flaky = FakeProvider([AIProviderError("busy", status=503), "{}"])
    resilient = ResilientProvider(flaky, policy=RetryPolicy(attempts=3), sleep=lambda s: None, budget_seconds=30, rnd=lambda: 0)
    assert resilient.read_image("Read", b"img", "image/jpeg").text == "{}"
    assert len(flaky.requests) == 2 and flaky.images[0] == (b"img", "image/jpeg")


def test_images_respect_the_circuit_breaker():
    failing = FakeProvider([AIProviderError("bad", status=400) for _ in range(5)])
    resilient = ResilientProvider(failing, breaker=CircuitBreaker(1, 60), sleep=lambda s: None, budget_seconds=30)
    with pytest.raises(AIProviderError):
        resilient.read_image("Read", b"img", "image/jpeg")
    sent = len(failing.requests)
    with pytest.raises(AIProviderError, match="paused"):
        resilient.read_image("Read", b"img", "image/jpeg")
    assert len(failing.requests) == sent  # nothing was sent while it was paused


def _settings(provider):
    return AISettings(provider=provider, model="m", base_url="http://localhost:1", api_key="k")


def test_http_providers_carry_the_image():
    seen = {}

    def transport(url, payload, headers, timeout):
        seen.update(payload)
        return {"message": {"content": "{}"}, "choices": [{"message": {"content": "{}"}}]}

    OllamaProvider(_settings(AIProviderName.OLLAMA), transport).read_image("Read", b"img", "image/png")
    assert seen["messages"][-1]["images"] == ["aW1n"] and seen["format"] == "json"
    OpenAICompatibleProvider(_settings(AIProviderName.OPENAI_COMPATIBLE), transport).read_image("Read", b"img", "image/png")
    assert seen["messages"][-1]["content"][1]["image_url"]["url"] == "data:image/png;base64,aW1n"


def test_http_providers_say_they_cannot_read_a_pdf():
    with pytest.raises(AIProviderError, match="not PDF"):
        OllamaProvider(_settings(AIProviderName.OLLAMA), lambda *a: {}).read_image("Read", b"%PDF", "application/pdf")


def test_gemini_carries_the_image():
    captured = {}

    class Models:
        def generate_content(self, model, contents, config):
            captured["parts"] = contents[0].parts
            captured["mime"] = config.response_mime_type
            return type("R", (), {"text": "{}", "function_calls": None, "usage_metadata": None})()

    client = type("C", (), {"models": Models()})()
    GeminiProvider(_settings(AIProviderName.GEMINI), client=client).chat([ChatMessage("user", "Read", (ImageInput(b"img", "image/jpeg"),))], json_mode=True)
    assert captured["parts"][1].inline_data.data == b"img" and captured["parts"][1].inline_data.mime_type == "image/jpeg" and captured["mime"] == "application/json"


def test_the_prompt_forbids_guessing():
    assert "Never guess" in READ_PROMPT and "use null" in READ_PROMPT


# ------------------------------------------------------------------ extraction


def test_a_structured_reply_becomes_fields():
    f = parse_extraction(bill_json())
    assert (f.supplier_name, f.supplier_gstin, f.bill_number, f.bill_date, f.due_date) == ("Om Traders", GSTIN, "OM-101", date(2026, 10, 5), date(2026, 11, 4))
    assert f.lines[0].quantity == 2 and f.lines[0].rate_paise == 1000_00 and f.lines[0].cgst_paise == 180_00 and f.lines[0].igst_paise is None and f.lines[0].hsn == "8544"
    assert f.bill_total_paise == 4130_00 and f.unreadable == ()


def test_empty_fields_stay_empty_and_nothing_is_filled_in():
    f = parse_extraction(json.dumps({"supplier_name": None, "lines": [{"description": "Wire", "quantity": None, "rate": ""}]}))
    assert f.supplier_name == "" and f.bill_date is None and f.bill_total_paise is None and f.lines[0].quantity is None and f.lines[0].rate_paise is None
    assert f.lines[0].taxable_paise is None  # never worked out from anything
    assert parse_extraction("{}") == BillFields()


@pytest.mark.parametrize("reply", ["not json", "[1, 2]", ""])
def test_a_reply_that_is_not_the_json_asked_for_is_refused(reply):
    with pytest.raises(ValidationError):
        parse_extraction(reply)


def test_a_fenced_reply_is_understood():
    assert parse_extraction("```json\n{\"bill_number\": \"A1\"}\n```").bill_number == "A1"


@pytest.mark.parametrize("written, paise", [("6,742/-", 6742_00), ("Rs. 1,180.50", 1180_50), ("₹ 500", 500_00), ("1180", 1180_00)])
def test_amounts_as_they_are_written_on_bills(written, paise):
    assert parse_extraction(json.dumps({"bill_total": written})).bill_total_paise == paise


def test_reading_a_photo_has_its_own_time_budget_in_the_same_mechanism():
    slow = FakeProvider(["{}"])
    resilient = ResilientProvider(slow, budget_seconds=20)
    from forqen.ai.budget import remaining

    with resilient.question(60):
        assert remaining() > 20
    with resilient.question():
        assert remaining() <= 20


def test_values_that_cannot_be_read_stay_empty_and_are_reported():
    f = parse_extraction(json.dumps({"bill_date": "soon", "bill_total": "about 500", "lines": [{"rate": "12.345", "quantity": "two"}]}))
    assert f.bill_date is None and f.bill_total_paise is None and f.lines[0].rate_paise is None and f.lines[0].quantity is None
    assert len(f.unreadable) == 4
    assert [i.field for i in check_bill(f, TODAY)].count("read") == 4


# ------------------------------------------------------------------ the code's checks


def fields(**changes) -> BillFields:
    return replace(parse_extraction(bill_json()), **changes)


def issues(f, today=TODAY):
    return {i.field: i.reason for i in check_bill(f, today)}


def line(**kw) -> BillLine:
    return BillLine(**{"description": "X", "quantity": D(2), "rate_paise": 100_00, "taxable_paise": 200_00, **kw})


def test_a_clean_bill_has_no_issues():
    assert check_bill(fields(), TODAY) == ()


@pytest.mark.parametrize("taxable, flagged", [(200_00, False), (200_50, False), (199_50, False), (200_51, True), (199_49, True)])
def test_line_total_equals_quantity_times_rate_within_rounding(taxable, flagged):
    f = BillFields(lines=(line(taxable_paise=taxable),), bill_total_paise=taxable)
    assert ("line 1" in issues(f)) is flagged


def test_fractional_quantity_rounds_half_up():
    f = BillFields(lines=(line(quantity=D("0.5"), rate_paise=101, taxable_paise=51),), bill_total_paise=51)
    assert "line 1" not in issues(f)


def test_a_difference_of_up_to_a_rupee_asks_for_the_round_off_so_the_tax_is_kept():
    for total in (4131_00, 4129_00):
        assert "If this is round off, enter it" in issues(fields(bill_total_paise=total))["bill_total"]
    for total in (4131_01, 4128_99):
        assert "round off" not in issues(fields(bill_total_paise=total))["bill_total"]
    assert "bill_total" not in issues(fields(bill_total_paise=4130_00))


@pytest.mark.parametrize("total, printed, flagged", [(4130_00, -34, True), (4129_66, -34, False), (4130_40, 40, False), (4130_41, 40, True), (4130_00, 0, False)])
def test_taxable_plus_tax_plus_the_printed_round_off_must_equal_the_total_exactly(total, printed, flagged):
    assert ("bill_total" in issues(fields(bill_total_paise=total, round_off_paise=printed))) is flagged


def test_a_round_off_above_a_rupee_is_flagged():
    assert "more than ₹1" in issues(fields(bill_total_paise=4131_50, round_off_paise=150))["round_off"]


@pytest.mark.parametrize("printed, paise", [("-0.34", -34), ("0.40", 40), ("+0.40", 40), ("−0.34", -34), (None, None), ("", None)])
def test_the_extraction_reads_a_signed_round_off(printed, paise):
    assert parse_extraction(bill_json(round_off=printed)).round_off_paise == paise


def test_an_unreadable_round_off_stays_empty_and_is_reported():
    f = parse_extraction(bill_json(round_off="about 1"))
    assert f.round_off_paise is None and any("Round off" in x for x in f.unreadable)


def test_the_prompt_asks_for_a_printed_round_off_only():
    assert '"round_off"' in READ_PROMPT and "round_off only if a round off line is printed" in READ_PROMPT


def test_the_total_is_checked_from_line_tax_when_the_foot_has_none():
    f = fields(taxable_total_paise=None, cgst_total_paise=None, sgst_total_paise=None)
    assert "bill_total" not in issues(f)
    assert "bill_total" in issues(replace(f, bill_total_paise=9999_00))


def test_a_missing_total_is_flagged_not_filled():
    f = fields(bill_total_paise=None)
    assert "empty" in issues(f)["bill_total"] and f.bill_total_paise is None


def test_a_total_that_cannot_be_checked_says_why():
    f = BillFields(lines=(line(taxable_paise=None),), bill_total_paise=200_00)
    assert "could not be checked" in issues(f)["bill_total"]


@pytest.mark.parametrize("cgst, sgst, flagged", [(18_00, 18_00, False), (18_00, 18_01, False), (18_00, 18_02, True), (18_00, None, True)])
def test_cgst_equals_sgst_on_a_line(cgst, sgst, flagged):
    f = BillFields(lines=(line(cgst_paise=cgst, sgst_paise=sgst),), bill_total_paise=236_00)
    assert ("line 1" in issues(f)) is flagged


def test_cgst_equals_sgst_on_the_totals_and_never_with_igst():
    assert "bill" in issues(fields(sgst_total_paise=300_00))
    assert "not both" in issues(fields(igst_total_paise=10_00))["bill"]
    assert "not both" in issues(BillFields(lines=(line(cgst_paise=9_00, sgst_paise=9_00, igst_paise=18_00),)))["line 1"]


def test_gst_at_the_printed_rate():
    f = BillFields(lines=(line(gst_rate=D(18), cgst_paise=18_00, sgst_paise=18_00),), bill_total_paise=236_00)
    assert "line 1" not in issues(f)
    assert "GST at 12%" in issues(replace(f, lines=(line(gst_rate=D(12), cgst_paise=18_00, sgst_paise=18_00),)))["line 1"]


@pytest.mark.parametrize("gstin, flagged", [(GSTIN, False), ("", False), ("27AAPFU0939F1ZX", True), ("NOT-A-GSTIN", True)])
def test_gstin_format(gstin, flagged):
    assert ("supplier_gstin" in issues(fields(supplier_gstin=gstin))) is flagged


def test_dates_valid_and_not_in_the_future():
    assert "supplier_gstin" not in issues(fields())
    assert "future" in issues(fields(bill_date=TODAY + timedelta(days=1), due_date=None))["bill_date"]
    assert "bill_date" not in issues(fields(bill_date=TODAY))
    assert "before the bill date" in issues(fields(due_date=date(2026, 10, 1)))["due_date"]
    assert any(i.field == "read" for i in check_bill(parse_extraction(json.dumps({"bill_date": "31/02/2026"})), TODAY))


def test_a_unit_forqen_does_not_use_is_flagged_and_can_be_changed():
    f = BillFields(lines=(line(unit="tin"),), bill_total_paise=200_00)
    assert "“tin”" in issues(f)["line 1"] and "piece" in issues(f)["line 1"] and f.lines[0].unit == "tin"
    assert "line 1" not in issues(BillFields(lines=(line(unit="pcs"),), bill_total_paise=200_00))
    assert "line 1" not in issues(BillFields(lines=(line(unit=""),), bill_total_paise=200_00))


def test_a_check_changes_nothing():
    f = fields(bill_total_paise=1_00, supplier_gstin="BAD")
    check_bill(f, TODAY)
    assert f.bill_total_paise == 1_00 and f.supplier_gstin == "BAD"


def test_counts_of_fields_and_edits():
    f = fields()
    read, empty = count_fields(f)
    assert read + empty == 11 + 2 * 10 and empty == 4  # IGST total, round off and each line's IGST
    assert count_edits(f, f) == 0
    assert count_edits(f, replace(f, bill_number="X")) == 1
    changed = replace(f, lines=(replace(f.lines[0], quantity=D(3), rate_paise=1), f.lines[1]))
    assert count_edits(f, changed) == 2
    assert count_edits(f, replace(f, lines=f.lines[:1])) == count_fields(BillFields(lines=f.lines[1:]))[0]


# ------------------------------------------------------------------ upload limits


@pytest.mark.parametrize("name, data, message", [
    ("bill.gif", b"GIF89a", "photo"), ("bill.exe", b"MZ", "photo"), ("bill.jpg", b"", "empty"), ("bill.jpg", b"not a jpeg", "not a JPG"), ("bill.png", b"not a png", "not a PNG"),
    ("bill.pdf", b"not a pdf", "not a PDF"), ("bill.heic", b"....ftypheic", "HEIC"),
])  # fmt: skip
def test_bad_uploads_are_refused(name, data, message):
    with pytest.raises(ValidationError, match=message):
        validate_bill_upload(name, data)


def test_the_size_limit_applies():
    with pytest.raises(ValidationError, match="larger than"):
        validate_bill_upload("bill.jpg", b"\xff\xd8\xff" + b"0" * MAX_BYTES)


def _pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(100, 100)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_the_page_limit_applies():
    assert validate_bill_upload("bill.pdf", _pdf(1)) == ".pdf"
    with pytest.raises(ValidationError, match="pages"):
        validate_bill_upload("bill.pdf", _pdf(MAX_PDF_PAGES + 1))


def test_a_photo_loses_its_metadata_before_it_is_sent_or_kept():
    exif = Image.Exif()
    exif[0x010E] = "Taken at home"
    data, extension, mime = clean_bill_image(jpeg(exif=exif.tobytes()), ".jpg")
    assert b"Taken at home" not in data and extension == ".jpg" and mime == "image/jpeg"
    assert b"Taken at home" in jpeg(exif=exif.tobytes())


def test_a_large_photo_is_scaled_down_and_a_damaged_one_refused():
    data, _, _ = clean_bill_image(jpeg((3000, 1000)), ".jpg")
    assert max(Image.open(io.BytesIO(data)).size) == 2400
    with pytest.raises(ValidationError, match="could not be opened"):
        clean_bill_image(b"\xff\xd8\xff" + b"junk", ".jpg")


def test_a_pdf_is_kept_as_it_is():
    data = _pdf(1)
    assert clean_bill_image(data, ".pdf") == (data, ".pdf", "application/pdf")


# ------------------------------------------------------------------ through the service


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("bp") / "b.db", demo_mode=False, sign_ups_per_hour=100000))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


@pytest.fixture
def fake(app, monkeypatch):
    provider = FakeProvider([bill_json()])
    monkeypatch.setattr(app.bill_photos, "_provider", provider)
    return provider


def business(app, *, ai=True):
    n = next(_n)
    signed = app.accounts.sign_up(f"photo{n}@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput(f"Photo {n}", "IN", "INR", BusinessType.RETAIL))
    business_id = app.access.accessible_businesses(signed.principal)[0][0].id
    ctx = app.access.open_business(signed.principal, business_id)
    if ai:
        app.businesses.set_choices(ctx, ai_enabled=True, share_names=False, fy_start_month=4)
    return app.access.open_business(signed.principal, business_id)


def member(app, ctx, role):
    n = next(_n)
    signed = app.accounts.sign_up(f"photo{role.value}{n}@example.com", role.label, "harbour-lantern-91", business=BusinessProfileInput(f"Other {n}", "IN", "INR", BusinessType.RETAIL))
    MembershipRepository(app.db).add(signed.principal.user.id, ctx.business.id, role)
    return app.access.open_business(signed.principal, ctx.business.id)


def read(app, ctx):
    return app.bill_photos.read(ctx, "bill.jpg", jpeg())


def test_reading_sends_the_image_and_saves_nothing(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    assert photo.fields.bill_number == "OM-101" and len(fake.images) == 1 and fake.images[0][1] == "image/jpeg"
    assert app.inventory.purchases(ctx) == [] and app.parties.suppliers(ctx) == [] and app.parties.products(ctx) == []
    assert app.finance.bills(ctx) == [] and app.documents.documents(ctx) == []  # no document either, until it is saved


def test_nothing_is_saved_without_the_review(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    with pytest.raises(ValidationError, match="confirm"):
        app.bill_photos.save(ctx, photo, photo.fields, reviewed=False)
    assert app.inventory.purchases(ctx) == []


def test_a_reviewed_bill_becomes_a_purchase_through_the_rules(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    purchase_id = app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    [p] = app.inventory.purchases(ctx)
    assert p.id == purchase_id and p.supplier_name == "Om Traders" and p.reference == "OM-101" and p.purchase_date == date(2026, 10, 5)
    assert p.total_paise == 4130_00 and p.bill_total_paise == 4130_00  # no GSTIN in this business: the tax is part of the stock's cost
    assert {x.product_name for x in p.lines} == {"Copper wire", "LED panel"} and p.lines[0].unit is Unit.ROLL
    assert not p.on_credit and app.finance.bills(ctx) == []
    assert {x.name for x in app.parties.suppliers(ctx)} == {"Om Traders"}
    logged = {e.action: e.details for e in app.businesses.recent_activity(ctx, limit=20)}
    assert "added from photo" in logged["inventory.purchase_from_photo"]


def test_on_credit_also_creates_the_finance_bill_with_its_tax(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True)
    [view] = app.finance.bills(ctx)
    b = view.bill
    assert (b.amount_paise, b.taxable_paise, b.cgst_paise, b.sgst_paise, b.supplier_gstin, b.bill_number) == (4130_00, 3500_00, 315_00, 315_00, GSTIN, "OM-101")
    assert b.due_date == date(2026, 11, 4)
    assert app.inventory.purchases(ctx)[0].on_credit


def test_a_difference_with_no_round_off_keeps_its_total_and_leaves_the_tax_unrecorded(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(bill_total="4130.40")]))
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True, checks_confirmed=True)
    bill = app.finance.bills(ctx)[0].bill
    assert bill.amount_paise == 4130_40 and bill.taxable_paise is None


def test_a_rounded_bill_keeps_its_tax(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(bill_total="4130.40", round_off="0.40")]))
    photo = read(app, ctx)
    assert app.bill_photos.review(ctx, photo.fields).issues == ()
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True)
    bill = app.finance.bills(ctx)[0].bill
    assert (bill.amount_paise, bill.taxable_paise, bill.cgst_paise, bill.sgst_paise, bill.round_off_paise) == (4130_40, 3500_00, 315_00, 315_00, 40)


def test_a_credit_purchase_needs_a_supplier(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(supplier_name=None)]))
    photo = read(app, ctx)
    with pytest.raises(ValidationError, match="supplier"):
        app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True)
    assert app.inventory.purchases(ctx) == []


def test_the_rules_refuse_what_the_owner_left_empty(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(bill_date=None)]))
    photo = read(app, ctx)
    with pytest.raises(ValidationError, match="bill date"):
        app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)


def test_matches_existing_products_and_suppliers_by_exact_name_and_offers_the_rest_as_new(app, fake):
    ctx = business(app)
    app.parties.create_product(ctx, ProductDraft("COPPER WIRE", Unit.ROLL, kind=ProductKind.STOCK, tracks_stock=True))
    app.parties.create_product(ctx, ProductDraft("LED panel 18W", Unit.PIECE, kind=ProductKind.STOCK, tracks_stock=True))
    photo = read(app, ctx)
    assert photo.fields.lines[0].product == "COPPER WIRE"  # the existing product
    assert photo.fields.lines[1].product == "LED panel"  # not exact: offered as new, never fuzzily matched
    review = app.bill_photos.review(ctx, photo.fields)
    assert review.new_products == ("LED panel",) and review.supplier_is_new
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    assert not app.bill_photos.review(ctx, photo.fields).supplier_is_new


def test_a_duplicate_by_supplier_number_and_amount_needs_confirming(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(), bill_json(), bill_json(), bill_json()]))
    photo = read(app, ctx)
    assert app.bill_photos.review(ctx, photo.fields).duplicate == ""
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    again = read(app, ctx)
    assert "already saved" in app.bill_photos.review(ctx, again.fields).duplicate
    with pytest.raises(ValidationError, match="separate bill"):
        app.bill_photos.save(ctx, again, again.fields, reviewed=True)
    different = replace(again.fields, bill_total_paise=4130_01)
    assert app.bill_photos.review(ctx, different).duplicate == ""
    assert app.bill_photos.review(ctx, replace(again.fields, bill_number="OM-102")).duplicate == ""
    assert app.bill_photos.review(ctx, replace(again.fields, supplier_name="Another")).duplicate == ""
    with pytest.raises(PossibleDuplicate):  # the purchase's own rule still applies: the same date, supplier, reference and lines
        app.bill_photos.save(ctx, again, again.fields, reviewed=True, duplicate_confirmed=True)


def test_a_duplicate_of_a_bill_in_finance_is_found(app, monkeypatch):
    from forqen.modules.finance.bills import BillDraft

    ctx = business(app)
    app.finance.add_bill(ctx, BillDraft("Om Traders", "OM-101", date(2026, 10, 5), date(2026, 11, 4), 4130_00))
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json()]))
    photo = read(app, ctx)
    assert "Finance already has" in app.bill_photos.review(ctx, photo.fields).duplicate


def test_the_owners_edits_are_what_is_saved(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    edited = replace(photo.fields, supplier_name="Om Traders Pvt", lines=(replace(photo.fields.lines[0], product="Cable 2.5", quantity=D(3), taxable_paise=3000_00), photo.fields.lines[1]))
    app.bill_photos.save(ctx, photo, edited, reviewed=True, checks_confirmed=True)
    [p] = app.inventory.purchases(ctx)
    assert p.supplier_name == "Om Traders Pvt" and p.lines[0].product_name == "Cable 2.5" and p.lines[0].quantity == 3


def test_a_failed_check_is_shown_and_not_corrected_on_saving(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(bill_total="9999.00")]))
    photo = read(app, ctx)
    assert "bill_total" in {i.field for i in app.bill_photos.review(ctx, photo.fields).issues}
    with pytest.raises(ValidationError, match="highlighted"):  # a failed check needs the tick, like a duplicate
        app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True)
    assert app.inventory.purchases(ctx) == []
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True, checks_confirmed=True)
    assert app.finance.bills(ctx)[0].bill.amount_paise == 9999_00


# ------------------------------------------------------------------ AI off, and notices


def test_ai_off_says_so_and_never_sends_the_image(app, fake):
    ctx = business(app, ai=False)
    status = app.bill_photos.status(ctx)
    assert not status.available and status.reason == AI_OFF and "by hand" in status.reason
    with pytest.raises(ValidationError, match="turned off"):
        read(app, ctx)
    assert fake.images == [] and fake.requests == []


def test_an_unavailable_provider_says_so_and_offers_manual_entry(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", DisabledProvider("No provider is configured."))
    status = app.bill_photos.status(ctx)
    assert not status.available and "No provider is configured." in status.reason and "by hand" in status.reason
    with pytest.raises(ValidationError, match="by hand"):
        read(app, ctx)


def test_a_provider_failure_says_so_and_offers_manual_entry(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([AIProviderError("Gemini is busy.", status=503)]))
    with pytest.raises(ValidationError, match="enter the bill by hand"):
        read(app, ctx)
    assert app.inventory.purchases(ctx) == []
    assert app.bill_photos.activity(ctx)[-1]["path"] == "read_failed"


def test_notices_before_each_upload_and_the_free_tier(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider())
    monkeypatch.setattr(app.bill_photos, "free_tier", True)
    assert app.bill_photos.status(ctx).notices == (SEND_NOTICE, FREE_TIER_NOTICE)
    assert SEND_NOTICE == "This photo will be sent to our AI provider to read the bill. Customer and supplier names on the bill will be visible to it."
    assert FREE_TIER_NOTICE == "Don't use real bills yet; this version is for trying with sample bills."
    monkeypatch.setattr(app.bill_photos, "free_tier", False)
    assert app.bill_photos.status(ctx).notices == (SEND_NOTICE,)


def test_the_free_tier_flag_comes_from_configuration():
    from forqen.config import load_settings

    base = {"FORQEN_ENV": "test", "FORQEN_AI_PROVIDER": "none"}
    assert load_settings(base, env_file=None).ai.free_tier is True
    assert load_settings({**base, "FORQEN_AI_FREE_TIER": "false"}, env_file=None).ai.free_tier is False


def test_a_sample_business_refuses_before_anything_is_sent(app, fake):
    from forqen.samples import create_sample

    signed = app.accounts.sign_up(f"photo-sample{next(_n)}@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("Own", "IN", "INR", BusinessType.RETAIL))
    sample = create_sample(app, signed.principal, "restaurant")
    app.businesses.set_choices(app.access.open_business(signed.principal, sample), ai_enabled=True, share_names=False, fy_start_month=4)
    ctx = app.access.open_business(signed.principal, sample)
    with pytest.raises(ValidationError):
        read(app, ctx)
    assert fake.images == []


def test_a_damaged_upload_is_refused_before_anything_is_sent(app, fake):
    ctx = business(app)
    with pytest.raises(ValidationError):
        app.bill_photos.read(ctx, "bill.jpg", b"\xff\xd8\xff" + b"junk")
    assert fake.images == []


# ------------------------------------------------------------------ the photo, the log, permissions, tenants, deletion


def test_the_photo_is_kept_with_the_businesss_documents_only_when_saved(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    assert app.documents.documents(ctx) == []
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    [doc] = app.documents.documents(ctx)
    assert doc.doc_type.value == "supplier_bill" and doc.file_name == "bill.jpg"
    folder = app.settings.database_path.parent / "documents" / ctx.business.id
    assert (folder / f"{photo.sha256}.jpg").read_bytes() == photo.data


def test_discarding_keeps_nothing(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    app.bill_photos.discard(ctx, photo, replace(photo.fields, bill_number="X"))
    assert app.inventory.purchases(ctx) == [] and app.documents.documents(ctx) == []
    assert not (app.settings.database_path.parent / "documents" / ctx.business.id).exists()
    assert app.bill_photos.activity(ctx)[-1]["path"] == "discarded" and app.bill_photos.activity(ctx)[-1]["fields_edited"] == 1


def test_the_activity_holds_counts_only(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json()]))
    photo = read(app, ctx)
    edited = replace(photo.fields, bill_number="OM-999", supplier_name="Secret Supplier")
    app.bill_photos.save(ctx, photo, edited, reviewed=True, checks_confirmed=True)
    read_row, saved_row = app.bill_photos.activity(ctx)
    assert read_row["path"] == "read" and read_row["fields_read"] == 27 and read_row["fields_empty"] == 4 and read_row["lines"] == 2 and read_row["model"] == "fake-model"
    assert saved_row["path"] == "saved" and saved_row["fields_edited"] == 2
    text = json.dumps([read_row, saved_row])
    for secret in ("Om Traders", "OM-101", "OM-999", "Secret", "4130", "Copper", GSTIN):
        assert secret not in text


@pytest.mark.parametrize("role", [Role.ADMIN, Role.VIEWER])
def test_reading_and_saving_need_inventory_edit(app, fake, role):
    ctx = business(app)
    photo = read(app, ctx)
    other = member(app, ctx, role)
    fake.replies.append(bill_json())
    before = len(fake.images)
    with pytest.raises(PermissionDeniedError):
        read(app, other)
    assert len(fake.images) == before  # refused before anything is sent
    with pytest.raises(PermissionDeniedError):
        app.bill_photos.save(other, photo, photo.fields, reviewed=True)
    with pytest.raises(PermissionDeniedError):
        app.bill_photos.review(other, photo.fields)
    assert not app.inventory.purchases(ctx)


def test_the_accountant_can_add_from_a_photo(app, fake):
    ctx = business(app)
    accountant = member(app, ctx, Role.ACCOUNTANT)
    photo = read(app, accountant)
    app.bill_photos.save(accountant, photo, photo.fields, reviewed=True, on_credit=True)
    assert len(app.finance.bills(ctx)) == 1


def test_the_activity_is_for_the_owner(app, fake):
    ctx = business(app)
    with pytest.raises(PermissionDeniedError):
        app.bill_photos.activity(member(app, ctx, Role.ACCOUNTANT))


def test_one_business_never_sees_anothers_bill(app, monkeypatch):
    one, other = business(app), business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([bill_json(), bill_json()]))
    photo = read(app, one)
    app.bill_photos.save(one, photo, photo.fields, reviewed=True)
    assert app.inventory.purchases(other) == [] and app.documents.documents(other) == [] and app.bill_photos.activity(other) == []
    assert app.bill_photos.review(other, photo.fields).duplicate == ""  # the same bill in another business is no duplicate
    assert app.bill_photos.review(other, photo.fields).supplier_is_new


def test_deleted_with_the_business(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, on_credit=True)
    folder = app.settings.database_path.parent / "documents" / ctx.business.id
    assert any(folder.iterdir())
    business_id = ctx.business.id
    data_control.delete_business(app, ctx, ctx.business.name)
    assert not folder.exists()
    with app.db.transaction() as conn:
        for table in ("inventory_photo_log", "inventory_purchases", "finance_documents", "finance_bills"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ?", (business_id,)).fetchone()[0] == 0  # noqa: S608


def test_the_export_includes_the_photo_and_counts(app, fake):
    import zipfile

    ctx = business(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    names = zipfile.ZipFile(io.BytesIO(data_control.export_business(app, ctx))).namelist()
    assert f"documents/{photo.sha256}.jpg" in names and "inventory_photo_log.csv" in names


def test_reply_model_is_recorded(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(app.bill_photos, "_provider", FakeProvider([AIReply(bill_json(), model="other-model")]))
    assert read(app, ctx).model == "other-model"


# ------------------------------------------------------------------ what stock is worth: with a GSTIN, before GST; without, including it


def registered(app):
    ctx = business(app)
    app.businesses.set_invoice_profile(ctx, InvoiceProfile("Photo Legal", "1 Market Road", "Maharashtra", GSTIN))
    return app.access.open_business(ctx.principal, ctx.business.id)


def test_with_a_gstin_stock_is_valued_before_gst(app, fake):
    ctx = registered(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    [p] = app.inventory.purchases(ctx)
    assert p.total_paise == 3500_00 and p.bill_total_paise == 4130_00 and {x.unit_cost_paise for x in p.lines} == {1000_00, 300_00}
    assert "before GST" in app.inventory.stock_cost_rule(ctx)


def test_without_a_gstin_stock_is_valued_including_gst(app, fake):
    ctx = business(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    [p] = app.inventory.purchases(ctx)
    lines = {x.product_name: x for x in p.lines}
    assert lines["Copper wire"].line_total_paise == 2360_00 and lines["Copper wire"].unit_cost_paise == 1180_00
    assert lines["LED panel"].line_total_paise == 1770_00 and lines["LED panel"].unit_cost_paise == 354_00
    assert app.inventory.overview(ctx, TODAY).summary.stock_value_paise == 4130_00
    assert "including GST" in app.inventory.stock_cost_rule(ctx)


def test_tax_printed_only_at_the_foot_is_shared_across_the_lines_to_the_paisa():
    f = BillFields(lines=(line(taxable_paise=100_00), line(taxable_paise=200_00)), cgst_total_paise=5_00, sgst_total_paise=5_01)
    with_tax = stock_line_totals(f, tax_claimable=False)
    assert sum(with_tax) == 300_00 + 10_01 and with_tax[0] == 103_33


def test_a_claimable_tax_leaves_the_line_cost_alone():
    assert stock_line_totals(fields(), tax_claimable=True) == (None, None)


def test_purchases_already_saved_keep_their_cost(app, fake):
    ctx = registered(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True)
    app.businesses.set_invoice_profile(ctx, InvoiceProfile("Photo Legal", "1 Market Road", "Maharashtra", ""))
    assert app.inventory.purchases(ctx)[0].total_paise == 3500_00


# ------------------------------------------------------------------ paid in cash or by bank: never counted twice


def expenses(app, ctx):
    return list(app.finance.transactions(ctx))


def hand_row(**kw):
    return {"date": "05/10/2026", "supplier": "Om Traders", "reference": "CB-1", "product": "Copper wire", "quantity": "2", "unit_cost": "100", **kw}


def bank_line(app, ctx, amount="200", day="06/10/2026"):
    app.finance.add_transaction(ctx, {"date": day, "type": "Expense", "amount": amount, "category": "Purchases", "description": "NEFT"}, save_anyway=True)


def test_paid_in_cash_can_record_the_expense_once(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash", record_expense=True)
    [p] = app.inventory.purchases(ctx)
    [t] = expenses(app, ctx)
    assert p.payment_method == "cash" and p.txn_id == t.id and p.created_txn
    assert t.amount_paise == 200_00 and t.counterparty == "Om Traders" and t.category == "Stock purchases"
    assert app.inventory.cash_without_expense(ctx) == []
    with pytest.raises(ValidationError, match="already has"):
        app.inventory.record_cash_expense(ctx, p.id)
    assert len(expenses(app, ctx)) == 1 and app.finance.bills(ctx) == []


def test_cash_without_the_expense_waits_and_can_be_recorded_later(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash")
    assert expenses(app, ctx) == []
    [p] = app.inventory.cash_without_expense(ctx)
    app.inventory.record_cash_expense(ctx, p.id)
    assert len(expenses(app, ctx)) == 1 and app.inventory.cash_without_expense(ctx) == []


def test_cash_from_a_photo_records_what_the_bill_says(app, fake):
    ctx = registered(app)
    photo = read(app, ctx)
    app.bill_photos.save(ctx, photo, photo.fields, reviewed=True, payment_method="cash", record_expense=True)
    [t] = expenses(app, ctx)
    p = app.inventory.purchases(ctx)[0]
    assert t.amount_paise == 4130_00 and p.total_paise == 3500_00 and p.bill_total_paise == 4130_00


def test_paid_by_bank_creates_nothing_and_becomes_a_suggestion(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="bank")
    [p] = app.inventory.purchases(ctx)
    assert expenses(app, ctx) == [] and app.inventory.payment_suggestions(ctx) == []
    bank_line(app, ctx)
    [(found, line_)] = app.inventory.payment_suggestions(ctx)
    assert found.id == p.id and line_.amount_paise == 200_00
    assert app.inventory.purchases(ctx)[0].txn_id is None  # nothing links by itself
    app.inventory.link_payment(ctx, p.id, line_.id)
    assert app.inventory.payment_suggestions(ctx) == [] and app.inventory.purchases(ctx)[0].txn_id == line_.id
    assert len(expenses(app, ctx)) == 1 and not app.inventory.purchases(ctx)[0].created_txn


def test_a_bank_suggestion_needs_the_same_amount_in_the_window(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="bank")
    bank_line(app, ctx, amount="201")
    bank_line(app, ctx, day="01/10/2026")  # four days before
    assert app.inventory.payment_suggestions(ctx) == []


def test_one_bank_line_cannot_pay_two_purchases(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row(reference="A")], payment_method="bank")
    app.inventory.add_purchase(ctx, [hand_row(reference="B", supplier="Other Co")], payment_method="bank")
    bank_line(app, ctx)
    first, second = app.inventory.purchases(ctx)
    txn = expenses(app, ctx)[0].id
    assert len(app.inventory.payment_suggestions(ctx)) == 2
    app.inventory.link_payment(ctx, first.id, txn)
    assert app.inventory.payment_suggestions(ctx) == []
    with pytest.raises(ValidationError, match="another purchase"):
        app.inventory.link_payment(ctx, second.id, txn)


def test_a_rejected_suggestion_stays_rejected(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="bank")
    bank_line(app, ctx)
    [(p, t)] = app.inventory.payment_suggestions(ctx)
    app.inventory.reject_payment(ctx, p.id, t.id)
    assert app.inventory.payment_suggestions(ctx) == []


def test_a_bank_line_paying_a_bill_is_not_offered(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="bank")
    app.inventory.add_purchase(ctx, [hand_row(reference="CR-1", date="01/10/2026")], on_credit=True, due_date=date(2026, 10, 30))
    bank_line(app, ctx)
    bill = app.finance.bills(ctx)[0].bill
    app.finance.link_bill_transaction(ctx, bill.id, expenses(app, ctx)[0].id)
    assert app.inventory.payment_suggestions(ctx) == []


def test_a_purchase_on_credit_has_no_payment_method_and_no_expense(app):
    ctx = business(app)
    with pytest.raises(ValidationError, match="on credit"):
        app.inventory.add_purchase(ctx, [hand_row()], on_credit=True, due_date=date(2026, 10, 30), payment_method="cash")
    app.inventory.add_purchase(ctx, [hand_row()], on_credit=True, due_date=date(2026, 10, 30))
    [p] = app.inventory.purchases(ctx)
    with pytest.raises(ValidationError, match="on credit"):
        app.inventory.record_cash_expense(ctx, p.id)
    with pytest.raises(ValidationError):
        app.inventory.link_payment(ctx, p.id, 1)
    assert expenses(app, ctx) == [] and app.inventory.payment_suggestions(ctx) == []


def test_only_cash_records_an_expense(app):
    ctx = business(app)
    with pytest.raises(ValidationError, match="paid in cash"):
        app.inventory.add_purchase(ctx, [hand_row()], payment_method="bank", record_expense=True)
    assert app.inventory.purchases(ctx) == []


def test_deleting_the_purchase_removes_the_expense_it_created_and_not_a_linked_bank_line(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash", record_expense=True)
    app.inventory.add_purchase(ctx, [hand_row(reference="B2", supplier="Other Co")], payment_method="bank")
    bank_line(app, ctx, day="07/10/2026")
    by_ref = {p.reference: p for p in app.inventory.purchases(ctx)}
    line_ = next(t for t in expenses(app, ctx) if t.description == "NEFT")
    app.inventory.link_payment(ctx, by_ref["B2"].id, line_.id)
    app.inventory.delete_import(ctx, by_ref["CB-1"].batch_id)
    app.inventory.delete_import(ctx, by_ref["B2"].batch_id)
    assert [t.id for t in expenses(app, ctx)] == [line_.id]


def test_deleting_the_expense_in_finance_offers_it_again(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash", record_expense=True)
    app.finance.delete_import(ctx, expenses(app, ctx)[0].batch_id)
    assert len(app.inventory.cash_without_expense(ctx)) == 1


def test_a_file_can_say_how_it_was_paid(app):
    rows = [hand_row(row=1, payment="Cash"), hand_row(row=2, reference="BB", payment="NEFT"), hand_row(row=3, reference="CC", payment="barter")]
    drafts = [c.draft for c in validate_purchase_rows(rows, InventoryParseOptions(today=TODAY)).purchases]
    assert drafts[0].payment_method == "cash" and drafts[1].payment_method == "bank" and drafts[2] is None


def test_the_viewer_cannot_record_or_link(app):
    ctx = business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash")
    viewer = member(app, ctx, Role.VIEWER)
    [p] = app.inventory.purchases(ctx)
    with pytest.raises(PermissionDeniedError):
        app.inventory.record_cash_expense(viewer, p.id)
    with pytest.raises(PermissionDeniedError):
        app.inventory.link_payment(viewer, p.id, 1)


def test_another_business_cannot_see_or_settle_a_purchase(app):
    ctx, other = business(app), business(app)
    app.inventory.add_purchase(ctx, [hand_row()], payment_method="cash")
    [p] = app.inventory.purchases(ctx)
    assert app.inventory.cash_without_expense(other) == []
    with pytest.raises(NotFoundError):
        app.inventory.record_cash_expense(other, p.id)

