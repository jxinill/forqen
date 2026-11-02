"""Supplier bill GST (optional): validation (taxable value plus tax equals the total, CGST and SGST or IGST, GSTIN
check), the import's optional columns (an empty cell is "not recorded", never zero), bills without GST kept empty,
sample stock bills with GST but no GSTIN, and no figure changed by recording tax."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.errors import ValidationError
from forqen.modules.finance.bill_importer import BillRowStatus, guess_mapping, template_csv, validate_bill_rows
from forqen.modules.finance.bills import BillCategory, BillDraft

TODAY = date(2026, 10, 9)
GSTIN = "27AAPFU0939F1ZV"  # the sample GSTIN published in GST documentation


def draft(amount=11_800_00, **tax):
    return BillDraft("Om Wholesale", "OW-1", date(2026, 10, 1), date(2026, 10, 31), amount, BillCategory.STOCK_PURCHASES, **tax)


def test_tax_is_optional_and_checked_against_the_total():
    plain = draft().validated(TODAY)
    assert (plain.taxable_paise, plain.cgst_paise, plain.igst_paise, plain.supplier_gstin) == (None, None, None, "")
    intra = draft(supplier_gstin=" 27aapfu0939f1zv ", taxable_paise=10_000_00, cgst_paise=900_00, sgst_paise=900_00).validated(TODAY)
    assert (intra.supplier_gstin, intra.taxable_paise, intra.cgst_paise, intra.sgst_paise, intra.igst_paise) == (
        GSTIN, 10_000_00, 900_00, 900_00, 0)
    inter = draft(taxable_paise=10_000_00, igst_paise=1_800_00).validated(TODAY)
    assert (inter.cgst_paise, inter.sgst_paise, inter.igst_paise) == (0, 0, 1_800_00)
    exempt = draft(amount=5_000_00, taxable_paise=5_000_00).validated(TODAY)  # recorded as no tax: zero, not "not recorded"
    assert (exempt.taxable_paise, exempt.cgst_paise, exempt.sgst_paise, exempt.igst_paise) == (5_000_00, 0, 0, 0)


@pytest.mark.parametrize(("tax", "message"), [
    ({"taxable_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 899_00}, r"must equal the bill amount \(₹11,800.00\); they are ₹1.00 short"),
    ({"taxable_paise": 10_000_00, "igst_paise": 1_900_00}, "₹100.00 over"),
    ({"taxable_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 400_00, "igst_paise": 500_00}, "not both"),
    ({"cgst_paise": 900_00, "sgst_paise": 900_00}, "taxable value as well"),
    ({"taxable_paise": -1, "igst_paise": 11_800_01}, "cannot be negative"),
    ({"supplier_gstin": "27AAPFU0939F1ZX"}, "Supplier GSTIN: .*check character"),
])  # fmt: skip
def test_wrong_tax_is_refused(tax, message):
    with pytest.raises(ValidationError, match=message):
        draft(**tax).validated(TODAY)


def test_a_round_off_keeps_the_tax():
    rounded = draft(amount=11_800_00, taxable_paise=10_000_34, cgst_paise=900_00, sgst_paise=900_00, round_off_paise=-34).validated(TODAY)
    assert (rounded.taxable_paise, rounded.round_off_paise) == (10_000_34, -34)
    assert draft(amount=11_801_00, taxable_paise=10_000_00, cgst_paise=900_00, sgst_paise=900_00, round_off_paise=100).validated(TODAY).round_off_paise == 100


@pytest.mark.parametrize(("tax", "message"), [
    ({"taxable_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "round_off_paise": 101}, "between −₹1 and \\+₹1"),
    ({"taxable_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "round_off_paise": -101}, "between −₹1 and \\+₹1"),
    ({"taxable_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "round_off_paise": 34}, "plus round off must equal"),
    ({"round_off_paise": 34}, "taxable value as well"),
])  # fmt: skip
def test_a_wrong_round_off_is_refused(tax, message):
    with pytest.raises(ValidationError, match=message):
        draft(**tax).validated(TODAY)


def test_the_import_reads_a_round_off():
    mapping = guess_mapping(["Supplier", "Bill No", "Bill Date", "Amount", "Taxable Value", "CGST", "SGST", "Round Off"])
    assert mapping["round_off"] == "Round Off"
    row = {"supplier": "Om", "bill_number": "R1", "bill_date": "01/10/2026", "due_date": "31/10/2026", "amount": "11800", "taxable": "10000.34", "cgst": "900", "sgst": "900", "round_off": "-0.34", "row": 1}
    report = validate_bill_rows([row], TODAY)
    assert report.checks[0].draft.round_off_paise == -34
    wrong = validate_bill_rows([{**row, "round_off": "abc"}], TODAY)
    assert wrong.checks[0].draft is None and "Round off" in wrong.checks[0].messages[0]


def test_the_import_reads_optional_gst_columns():
    mapping = guess_mapping(["Supplier", "Bill No", "Bill Date", "Amount", "GSTIN", "Taxable Value", "CGST", "SGST", "IGST"])
    assert (mapping["supplier_gstin"], mapping["taxable"], mapping["cgst"], mapping["sgst"], mapping["igst"]) == (
        "GSTIN", "Taxable Value", "CGST", "SGST", "IGST")
    rows = [{"row": 2, "supplier": "Om", "bill_number": "1", "bill_date": "01/10/2026", "amount": "11,800", "supplier_gstin": GSTIN,
             "taxable": "10,000", "cgst": "900", "sgst": "900", "igst": ""},
            {"row": 3, "supplier": "Om", "bill_number": "2", "bill_date": "01/10/2026", "amount": "500", "supplier_gstin": "",
             "taxable": "", "cgst": "", "sgst": "", "igst": ""},
            {"row": 4, "supplier": "Om", "bill_number": "3", "bill_date": "01/10/2026", "amount": "1,180", "taxable": "1,000",
             "igst": "100"},
            {"row": 5, "supplier": "Om", "bill_number": "4", "bill_date": "01/10/2026", "amount": "100", "taxable": "100",
             "cgst": "0", "sgst": "0", "igst": "0"}]  # fmt: skip
    report = validate_bill_rows(rows, TODAY)
    statuses = [c.status for c in report.checks]
    assert statuses == [BillRowStatus.READY, BillRowStatus.READY, BillRowStatus.ERROR, BillRowStatus.READY]
    with_tax, without, _, zero = (c.draft for c in report.checks)
    assert (with_tax.supplier_gstin, with_tax.taxable_paise, with_tax.cgst_paise, with_tax.sgst_paise) == (GSTIN, 10_000_00, 900_00, 900_00)
    assert (without.taxable_paise, without.cgst_paise, without.sgst_paise, without.igst_paise) == (None, None, None, None)
    assert "₹80.00 short" in report.checks[2].messages[0]
    assert (zero.taxable_paise, zero.igst_paise) == (100_00, 0)


def test_the_template_shows_the_gst_columns_without_a_gstin():
    header, first, second = template_csv().splitlines()
    assert header.endswith("Supplier GSTIN,Taxable value,CGST,SGST,IGST,Round off")
    assert first.endswith(",,40000,3600,3600,,") and second.endswith(",,,,,,")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("billgst") / "billgst.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        services.inventory._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def test_saved_tax_is_read_back_and_bills_without_it_stay_empty(app):
    from forqen.models.business import BusinessProfileInput, BusinessType

    signed = app.accounts.sign_up("gst.bills@example.com", "Owner", "harbour-lantern-61",
                                  business=BusinessProfileInput("GST Bills Stores", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    before = (app.finance.overview(ctx).totals, app.finance.payables(ctx).owed_paise)
    app.finance.add_bill(ctx, draft(supplier_gstin=GSTIN, taxable_paise=10_000_00, cgst_paise=900_00, sgst_paise=900_00))
    app.finance.add_bill(ctx, BillDraft("Shree Properties", "RENT", date(2026, 10, 1), date(2026, 10, 5), 25_000_00, BillCategory.RENT))
    bills = {v.bill.bill_number: v.bill for v in app.finance.bills(ctx)}
    assert bills["OW-1"].tax_recorded and (bills["OW-1"].supplier_gstin, bills["OW-1"].cgst_paise) == (GSTIN, 900_00)
    assert not bills["RENT"].tax_recorded and bills["RENT"].cgst_paise is None and bills["RENT"].supplier_gstin == ""
    assert app.finance.overview(ctx).totals == before[0]  # bills (and their tax) never change revenue, expenses or profit
    assert app.finance.payables(ctx).owed_paise == before[1] + 11_800_00 + 25_000_00  # owed by the bill total, tax included


def test_sample_stock_bills_carry_gst_and_no_gstin(app):
    for business in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)
        bills = [v.bill for v in app.finance.bills(ctx)]
        stock = [b for b in bills if b.category is BillCategory.STOCK_PURCHASES]
        assert stock and all(b.tax_recorded and b.taxable_paise + b.cgst_paise + b.sgst_paise + b.igst_paise == b.amount_paise
                             and b.igst_paise == 0 for b in stock)  # fmt: skip
        assert any(not b.tax_recorded for b in bills if b.category is not BillCategory.STOCK_PURCHASES)
        assert all(b.supplier_gstin == "" for b in bills)
