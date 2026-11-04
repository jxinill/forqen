"""Import from Tally, with synthetic files only: safe parsing, mapping, the dry run, re-import and incremental import, reconciliation, journals, contra, permissions,
tenant isolation and deletion. Nothing here calls an AI provider."""

from __future__ import annotations

import codecs
from datetime import date
from itertools import count
from pathlib import Path

import pytest

from forqen import data_control
from forqen.ai.fake import FakeProvider
from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.data.repositories import MembershipRepository
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType, InvoiceProfile
from forqen.models.identity import Role as MemberRole
from forqen.models.parties import ProductDraft, ProductKind, Unit
from forqen.modules.finance.models import InvoiceDraft, TransactionSource, TransactionType
from forqen.modules.finance.tally.parser import MAX_ELEMENTS, MAX_FILE_BYTES, parse_tally
from forqen.modules.finance.tally.plan import Base, JournalChoice, LedgerMap, Role, Status
from forqen.modules.finance.tally.service import UndoBlocked

from . import tally_xml as x

TODAY = date(2026, 11, 2)
GSTIN = "27AAPFU0939F1ZV"  # the example published in GST documentation
_n = count(1)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("tally") / "t.db", demo_mode=False, sign_ups_per_hour=100000))
    services.finance._clock = lambda: TODAY
    services.inventory._clock = lambda: TODAY
    return services


def business(app):
    n = next(_n)
    profile = BusinessProfileInput(f"Tally {n}", "IN", "INR", BusinessType.WHOLESALE_TRADING)
    signed = app.accounts.sign_up(f"tally{n}@example.com", "Owner", "harbour-lantern-91", business=profile)
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def member(app, ctx, role):
    n = next(_n)
    signed = app.accounts.sign_up(f"tallym{n}@example.com", role.label, "harbour-lantern-91", business=BusinessProfileInput(f"Other {n}", "IN", "INR", BusinessType.RETAIL))
    MembershipRepository(app.db).add(signed.principal.user.id, ctx.business.id, role)
    return app.access.open_business(signed.principal, ctx.business.id)


def run(app, ctx, data, *, choices=None, ledgers=None, name="export.xml"):
    upload = app.tally.read_file(ctx, name, data)
    maps = ledgers or app.tally.ledgers(ctx, upload)
    return upload, maps, app.tally.plan(ctx, upload, maps, choices)


def imported(app, ctx, data, *, choices=None, name="export.xml"):
    upload, maps, _ = run(app, ctx, data, name=name)
    return app.tally.confirm(ctx, upload, maps, choices)


def statuses(plan):
    return {p.voucher.number: p.status for p in plan.plans}


def plan_of(plan, number):
    return next(p for p in plan.plans if p.voucher.number == number)


def counts(app, ctx):
    return (len(app.finance.invoices(ctx)), len(app.finance.bills(ctx)), len(app.finance.transactions(ctx)), len(app.inventory.purchases(ctx)), len(app.sales.orders(ctx)),
            len(app.parties.products(ctx)), sum(len(v) for v in app.finance.bill_payments(ctx).values()))  # fmt: skip


# ------------------------------------------------------------------ safe parsing


BOMB = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><ENVELOPE><X>&b;</X></ENVELOPE>'


@pytest.mark.parametrize("data", [
    BOMB,
    b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><ENVELOPE><LEDGER NAME="&xxe;"/></ENVELOPE>',
    b'<?xml version="1.0"?><!DOCTYPE foo SYSTEM "http://localhost:1/evil.dtd"><ENVELOPE/>',
    b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY % p SYSTEM "http://localhost:1/x"> %p;]><ENVELOPE/>',
    BOMB.decode().encode("utf-16"),
])  # fmt: skip
def test_entities_and_dtds_are_refused(data):
    with pytest.raises(ValidationError, match="DTD"):
        parse_tally(data)


def test_an_entity_with_no_declaration_is_refused():
    with pytest.raises(ValidationError, match="not a readable XML"):
        parse_tally(b"<ENVELOPE><TALLYMESSAGE><LEDGER NAME='a'><PARENT>&undefined;</PARENT></LEDGER></TALLYMESSAGE></ENVELOPE>")


@pytest.mark.parametrize("data, message", [(b"", "empty"), (b"   ", "empty"), (b"not xml at all", "not a readable XML"), (b"<A><B></A>", "not a readable XML"), (b"<ENVELOPE></ENVELOPE>", "No Tally masters")])
def test_what_cannot_be_read_says_so(data, message):
    with pytest.raises(ValidationError, match=message):
        parse_tally(data)


def test_size_limit():
    with pytest.raises(ValidationError, match="larger than"):
        parse_tally(b" " * (MAX_FILE_BYTES + 1) + b"<A/>")


def test_element_and_depth_limits(monkeypatch):
    deep = b"<A>" * 100 + b"</A>" * 100
    with pytest.raises(ValidationError, match="deeper nesting"):
        parse_tally(deep)
    monkeypatch.setattr("forqen.modules.finance.tally.parser.MAX_ELEMENTS", 50)
    assert MAX_ELEMENTS > 50
    with pytest.raises(ValidationError, match="more elements"):
        parse_tally(b"<A>" + b"<B/>" * 60 + b"</A>")


@pytest.mark.parametrize("encode", [
    lambda t: t.encode("utf-8"),
    lambda t: codecs.BOM_UTF8 + t.encode("utf-8"),
    lambda t: t.replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16"),
    lambda t: t.replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16-le"),  # no mark
    lambda t: t.replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16-be"),
])  # fmt: skip
def test_utf8_and_utf16_read_the_same(encode):
    file = parse_tally(encode(x.envelope(x.sale(), x.purchase())))
    assert {v.number for v in file.vouchers} == {"S-101", "P-1"} and file.ledgers["Kiran Stores"].parent == "Wholesale Debtors"


def test_tally_control_characters_are_stripped_raw_and_as_references():
    text = x.envelope(x.voucher("g-z", "Sales", "S-\x04200", "20261005", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 10_00), narration="Good&#4; sale&#x1f; &#65;\x01"))
    file = parse_tally(text.encode("utf-16"))
    [v] = file.vouchers
    assert v.number == "S-200" and v.narration == "Good sale A" and file.characters_removed == 4


def test_a_reference_split_across_chunks_is_still_stripped(monkeypatch):
    monkeypatch.setattr("forqen.modules.finance.tally.parser.CHUNK", 7)
    file = parse_tally(x.envelope(x.voucher("g-z", "Sales", "S-1", "20261005", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 10_00), narration="Go&#4;od")).encode("utf-8"))
    assert file.vouchers[0].narration == "Good"


def test_names_with_escapes_read_correctly():
    file = parse_tally(b'<E><TALLYMESSAGE><LEDGER NAME="A &amp; B"><PARENT>Sundry Debtors</PARENT></LEDGER></TALLYMESSAGE></E>')
    assert "A & B" in file.ledgers


def test_stock_items_with_units_and_hsn():
    file = parse_tally(x.file_bytes())
    assert (file.stock_items["LED panel 18W"].unit, file.stock_items["LED panel 18W"].hsn) == ("Nos", "9405")


def test_an_invoice_voucher_keeps_its_ledger_inside_the_inventory_lines():
    [v] = parse_tally(x.file_bytes(x.sale())).vouchers
    assert sum(e.amount_paise for e in v.entries) == 0 and "Sales Account" in {e.ledger for e in v.entries}
    assert v.items[0].quantity == 10 and v.items[0].rate_paise == 100_00 and v.items[0].unit == "Nos"


# ------------------------------------------------------------------ mapping


def test_ledgers_take_their_role_from_their_group_chain(app):
    ctx = business(app)
    _, maps, _ = run(app, ctx, x.file_bytes())
    roles = {n: m.role for n, m in maps.items()}
    assert roles["Kiran Stores"] is Role.CUSTOMER  # through a custom group
    assert roles["Om Wholesale"] is Role.SUPPLIER and roles["HDFC Current"] is Role.BANK and roles["Cash"] is Role.CASH
    assert roles["Sales Account"] is Role.INCOME and roles["Purchase Account"] is Role.EXPENSE and roles["Shop Rent"] is Role.EXPENSE
    assert roles["CGST"] is Role.TAX and roles["Round Off"] is Role.ROUND_OFF and roles["Owner Capital"] is Role.OTHER
    assert maps["Shop Rent"].category == "Shop Rent"


def test_changed_mappings_are_remembered_for_next_time(app):
    ctx = business(app)
    upload, maps, _ = run(app, ctx, x.file_bytes(x.rent()))
    m = maps["Shop Rent"]
    maps["Shop Rent"] = LedgerMap(m.name, Role.EXPENSE, "Premises", m.group)
    app.tally.confirm(ctx, upload, maps)
    assert app.finance.transactions(ctx)[0].category == "Premises"
    again = app.tally.ledgers(ctx, app.tally.read_file(ctx, "later.xml", x.file_bytes()))
    assert again["Shop Rent"].category == "Premises" and again["Shop Rent"].remembered


def test_a_party_with_no_master_takes_its_role_from_the_voucher(app):
    ctx = business(app)
    data = x.file_bytes(x.voucher("g-q", "Sales", "S-1", "20261005", "New Party", x.entry("New Party", -10_00) + x.entry("Sales Account", 10_00)), with_masters=False)
    _, maps, plan = run(app, ctx, data)
    assert maps["New Party"].role is Role.CUSTOMER and not maps["New Party"].in_masters
    assert plan_of(plan, "S-1").status is Status.CREATE


# ------------------------------------------------------------------ the dry run


def test_the_dry_run_counts_totals_and_reasons_and_saves_nothing(app):
    ctx = business(app)
    before = counts(app, ctx)
    _, _, plan = run(app, ctx, x.file_bytes(*x.all_vouchers()))
    assert counts(app, ctx) == before and app.finance.bills(ctx) == [] and app.documents.documents(ctx) == []
    rows = {r.base: r for r in plan.rows()}
    assert (rows["Sales"].in_file, rows["Sales"].in_file_paise, rows["Sales"].create, rows["Sales"].create_paise) == (3, 1930_00, 3, 1930_00)  # the cancelled one is left out
    assert (rows["Purchase"].in_file, rows["Purchase"].create_paise) == (1, 2360_00)
    assert (rows["Receipt"].in_file, rows["Receipt"].in_file_paise) == (3, 51300_00)
    assert (rows["Payment"].in_file, rows["Payment"].in_file_paise) == (2, 16000_00)
    assert (rows["Contra"].create, rows["Contra"].create_paise, rows["Contra"].creates) == (1, 2000_00, "transfer")
    assert (rows["Journal"].in_file, rows["Journal"].create, rows["Journal"].not_created) == (1, 0, 1)
    assert plan.unknown_types == {"Memorandum": 1} and rows["Memorandum"].not_created == 1
    assert statuses(plan)["S-999"] is Status.CANCELLED and statuses(plan)["M-1"] is Status.UNKNOWN
    assert plan.new_products == ["Copper wire 2.5", "LED panel 18W"] and "Kiran Stores" in plan.new_customers and "Om Wholesale" in plan.new_suppliers


def test_custom_voucher_types_follow_their_parent_in_the_masters(app):
    ctx = business(app)
    _, _, plan = run(app, ctx, x.file_bytes(x.sale()))
    assert plan_of(plan, "S-101").base is Base.SALES


@pytest.mark.parametrize("voucher, reason", [
    (x.voucher("g", "Sales", "S-1", "20261005", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 9_00)), "do not balance"),
    (x.voucher("g", "Sales", "S-1", "20271005", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 10_00)), "after today"),
    (x.voucher("g", "Sales", "S-1", "2026", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 10_00)), "date"),
    (x.voucher("g", "Sales", "", "20261005", "Sharma Traders", x.entry("Sharma Traders", -10_00) + x.entry("Sales Account", 10_00)), "no voucher number"),
    (x.voucher("g", "Receipt", "R-1", "20261005", "", x.entry("Sharma Traders", 10_00) + x.entry("Sales Account", -10_00)), "no bank or cash"),
    (x.voucher("g", "Payment", "P-1", "20261005", "", x.entry("Shop Rent", -10_00) + x.entry("CGST", 2_00) + x.entry("HDFC Current", 8_00)), "both ways"),
    (x.voucher("g", "Contra", "C-1", "20261005", "", x.entry("HDFC Current", -10_00) + x.entry("Shop Rent", 10_00)), "another ledger"),
])  # fmt: skip
def test_what_is_not_created_says_why(app, voucher, reason):
    ctx = business(app)
    _, _, plan = run(app, ctx, x.file_bytes(voucher))
    [p] = plan.plans
    assert p.status in (Status.SKIPPED, Status.REVIEW) and reason in p.reason


def test_an_unreadable_amount_is_listed_not_guessed(app):
    ctx = business(app)
    data = x.file_bytes(x.voucher("g", "Sales", "S-1", "20261005", "Sharma Traders", "<ALLLEDGERENTRIES.LIST><LEDGERNAME>Sharma Traders</LEDGERNAME><AMOUNT>$10 @ 80</AMOUNT></ALLLEDGERENTRIES.LIST>"))
    _, _, plan = run(app, ctx, data)
    assert plan.plans[0].status is Status.SKIPPED and "could not be read" in plan.plans[0].reason


def test_an_invoice_number_already_in_forqen_is_skipped_with_the_reason(app):
    ctx = business(app)
    app.finance.create_invoice(ctx, InvoiceDraft("S-102", "Someone", date(2026, 10, 1), date(2026, 10, 30), 5_00))
    _, _, plan = run(app, ctx, x.file_bytes(x.plain_sale()))
    assert plan.plans[0].status is Status.SKIPPED and "already in Forqen" in plan.plans[0].reason


# ------------------------------------------------------------------ what the vouchers become


def test_a_sale_becomes_an_invoice_with_tax_lines_and_an_order(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale()))
    [view] = app.finance.invoices(ctx)
    assert (view.invoice.invoice_number, view.invoice.customer_name, view.invoice.amount_paise) == ("S-101", "Kiran Stores", 1180_00)
    assert view.invoice.order_id is not None and len(app.sales.orders(ctx)) == 1
    assert app.tally.invoice_tax(ctx) == {view.invoice.id: (1000_00, 90_00, 90_00, 0)}
    assert app.finance.overview(ctx).totals.revenue_paise == 0  # revenue comes from money received, as for every invoice


def test_stock_items_become_products_with_units_and_hsn_matched_by_exact_name(app):
    ctx = business(app)
    existing = app.parties.create_product(ctx, ProductDraft("LED panel 18W", Unit.BOX, kind=ProductKind.STOCK, tracks_stock=True))
    imported(app, ctx, x.file_bytes())
    products = {p.name: p for p in app.parties.products(ctx)}
    assert products["LED panel 18W"].id == existing and products["LED panel 18W"].unit is Unit.BOX and products["LED panel 18W"].hsn == "9405"  # matched: keeps its unit
    assert products["Copper wire 2.5"].unit is Unit.ROLL and products["Copper wire 2.5"].hsn == "8544" and products["Copper wire 2.5"].tracks_stock


def test_masters_become_shared_customers_and_suppliers(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes())
    assert {"Kiran Stores", "Sharma Traders"} <= {c.name for c in app.parties.customers(ctx)} and "Om Wholesale" in {s.name for s in app.parties.suppliers(ctx)}


def test_a_purchase_becomes_a_rounded_bill_that_keeps_its_tax_and_stock(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.purchase()))
    [view] = app.finance.bills(ctx)
    b = view.bill
    assert (b.bill_number, b.amount_paise, b.taxable_paise, b.cgst_paise, b.sgst_paise, b.round_off_paise) == ("OW-77", 2360_00, 2000_00, 180_17, 180_17, -34)
    [p] = app.inventory.purchases(ctx)
    assert p.on_credit and sum(x_.line_total_paise for x_ in p.lines) == 2000_00 + 360_34  # no GSTIN: the tax is part of the stock's cost


def test_with_a_gstin_a_tally_purchase_values_stock_before_gst(app):
    ctx = business(app)
    app.businesses.set_invoice_profile(ctx, InvoiceProfile("Legal", "1 Road", "Maharashtra", GSTIN))
    ctx = app.access.open_business(ctx.principal, ctx.business.id)
    imported(app, ctx, x.file_bytes(x.purchase()))
    assert app.inventory.purchases(ctx)[0].total_paise == 2000_00


def test_a_receipt_links_through_its_bill_wise_allocation(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale(), x.receipt()))
    [view] = app.finance.invoices(ctx)
    assert view.invoice.paid_paise == 700_00
    [t] = app.finance.transactions(ctx)
    assert t.txn_type is TransactionType.INCOME and t.amount_paise == 700_00 and t.source is TransactionSource.TALLY and t.invoice_id == view.invoice.id
    assert app.finance.overview(ctx).totals.revenue_paise == 700_00


def test_a_receipt_with_an_allocation_and_money_on_account_splits_and_keeps_its_total(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale(), x.receipt_two_bills()))
    assert app.finance.invoices(ctx)[0].invoice.paid_paise == 300_00
    assert sorted((t.amount_paise, t.invoice_id is not None) for t in app.finance.transactions(ctx)) == [(300_00, False), (300_00, True)]


def test_a_receipt_with_no_allocation_is_left_unlinked_for_suggestions(app):
    ctx = business(app)
    data = x.file_bytes(x.sale(), x.voucher("g-u", "Receipt", "R-9", "20261012", "Kiran Stores", x.entry("Kiran Stores", 1180_00) + x.entry("HDFC Current", -1180_00)))
    imported(app, ctx, data)
    assert app.finance.invoices(ctx)[0].invoice.paid_paise == 0 and app.finance.transactions(ctx)[0].invoice_id is None


def test_an_allocation_to_an_unknown_or_overpaid_bill_is_left_unlinked_with_a_warning(app):
    ctx = business(app)
    result = imported(app, ctx, x.file_bytes(x.sale(), x.receipt(against="NOPE"), x.receipt(guid="g-r9", number="R-9", amount=5000_00)))
    assert app.finance.invoices(ctx)[0].invoice.paid_paise == 0 and len(app.finance.transactions(ctx)) == 2
    assert sum("left unlinked" in w for w in result.warnings) == 2


def test_a_payment_links_to_its_bill_and_an_expense_ledger_gets_its_category(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.purchase(), x.payment(), x.rent()))
    assert app.finance.bills(ctx)[0].paid_paise == 1000_00
    by_amount = {t.amount_paise: t for t in app.finance.transactions(ctx)}
    assert by_amount[1000_00].txn_type is TransactionType.EXPENSE and by_amount[15000_00].category == "Shop Rent"


def test_a_cash_sale_is_an_invoice_paid_by_its_own_income_once(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.cash_sale()))
    view = app.finance.invoices(ctx)[0]
    assert view.invoice.paid_paise == 250_00 and view.invoice.customer_name == "Cash sales"
    assert app.finance.overview(ctx).totals.revenue_paise == 250_00 and len(app.finance.transactions(ctx)) == 1


def test_a_cash_purchase_is_a_paid_bill_with_one_expense_and_settles_its_stock(app):
    ctx = business(app)
    body = x.entry("Cash", 2000_00) + x.item("Copper wire 2.5", 4, 500_00, "Purchase Account", -1)
    imported(app, ctx, x.file_bytes(x.voucher("g-cp", "Purchase", "P-5", "20261005", "Cash", body)))
    assert app.finance.bills(ctx)[0].outstanding_paise == 0
    [t] = app.finance.transactions(ctx)
    [p] = app.inventory.purchases(ctx)
    assert t.amount_paise == 2000_00 and p.payment_method == "cash" and p.txn_id == t.id and not p.created_txn and not p.on_credit
    assert app.inventory.cash_without_expense(ctx) == [] and app.inventory.payment_suggestions(ctx) == []


def test_capital_is_not_income(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.capital()))
    assert app.finance.transactions(ctx)[0].txn_type is TransactionType.OWNER_INVESTMENT and app.finance.overview(ctx).totals.revenue_paise == 0


def test_contra_is_a_transfer_and_never_in_profit_and_loss(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.contra()))
    [t] = app.finance.transactions(ctx)
    assert t.txn_type is TransactionType.TRANSFER and t.amount_paise == 2000_00
    totals = app.finance.overview(ctx).totals
    assert (totals.revenue_paise, totals.expenses_paise) == (0, 0)


def test_credit_and_debit_notes_reduce_what_they_name(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.plain_sale(), x.purchase(), x.credit_note(), x.debit_note()))
    assert app.finance.invoices(ctx)[0].invoice.paid_paise == 100_00 and app.finance.bills(ctx)[0].paid_paise == 60_00
    assert app.finance.transactions(ctx) == []  # no money moved
    assert app.finance.overview(ctx).totals.revenue_paise == 0


@pytest.mark.parametrize("voucher, reason", [(x.credit_note(against=""), "names no invoice"), (x.credit_note(against="NOPE"), "was not found"), (x.debit_note(against=""), "names no bill"),
                                             (x.credit_note(amount=9000_00), "was not found with this much due")])  # fmt: skip
def test_a_note_with_nothing_to_reduce_is_listed_for_review(app, voucher, reason):
    ctx = business(app)
    _, _, plan = run(app, ctx, x.file_bytes(x.plain_sale(), voucher))
    p = next(q for q in plan.plans if q.base in (Base.CREDIT_NOTE, Base.DEBIT_NOTE))
    assert p.status is Status.REVIEW and reason in p.reason


# ------------------------------------------------------------------ journals


def test_journals_are_listed_with_their_entries_and_never_imported_without_a_mapping(app):
    ctx = business(app)
    _, _, plan = run(app, ctx, x.file_bytes(x.journal()))
    [p] = plan.journals()
    assert p.status is Status.JOURNAL and {e.ledger for e in p.voucher.entries} == {"Depreciation", "Furniture"}
    imported(app, ctx, x.file_bytes(x.journal()))
    assert app.finance.transactions(ctx) == [] and app.tally.reconciliation(ctx)[0].difference_paise == 800_00


def test_a_journal_imports_only_as_the_owner_mapped_it(app):
    ctx = business(app)
    choice = {"g-j1": JournalChoice(TransactionType.EXPENSE, "Depreciation")}
    imported(app, ctx, x.file_bytes(x.journal()), choices=choice)
    [t] = app.finance.transactions(ctx)
    assert (t.txn_type, t.category, t.amount_paise) == (TransactionType.EXPENSE, "Depreciation", 800_00)


def test_a_journal_left_out_can_be_mapped_on_a_later_import(app):
    ctx = business(app)
    data = x.file_bytes(x.journal())
    imported(app, ctx, data)
    imported(app, ctx, data, choices={"g-j1": JournalChoice(TransactionType.EXPENSE, "Depreciation")})
    assert len(app.finance.transactions(ctx)) == 1 and app.tally.reconciliation(ctx)[0].difference_paise == 0


# ------------------------------------------------------------------ importing again


def test_importing_the_same_file_again_creates_nothing(app):
    ctx = business(app)
    data = x.file_bytes(*x.all_vouchers())
    first = imported(app, ctx, data)
    before = counts(app, ctx)
    _, _, plan = run(app, ctx, data)
    assert {p.status for p in plan.plans} <= {Status.ALREADY, Status.JOURNAL, Status.UNKNOWN, Status.CANCELLED}
    again = imported(app, ctx, data)
    assert first.created == 12 and again.created == 0 and again.already == 12
    assert counts(app, ctx) == before


def test_a_later_export_adds_only_what_is_new_and_links_to_what_came_before(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale()), name="october.xml")
    result = imported(app, ctx, x.file_bytes(x.sale(), x.receipt()), name="november.xml")
    assert (result.created, result.already) == (1, 1)
    assert len(app.finance.invoices(ctx)) == 1 and app.finance.invoices(ctx)[0].invoice.paid_paise == 700_00
    assert len(app.sales.orders(ctx)) == 1


def test_a_voucher_changed_in_tally_is_listed_and_shows_as_a_difference(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.rent()))
    changed = x.voucher("g-pay2", "Payment", "PV-2", "20261001", "", x.entry("Shop Rent", -16000_00) + x.entry("HDFC Current", 16000_00))
    _, _, plan = run(app, ctx, x.file_bytes(changed))
    assert plan.plans[0].status is Status.CHANGED
    imported(app, ctx, x.file_bytes(changed))
    assert app.finance.transactions(ctx)[0].amount_paise == 15000_00
    [row] = app.tally.reconciliation(ctx)
    assert row.tally_paise == 16000_00 and row.forqen_paise == 15000_00 and row.difference_paise == 1000_00


# ------------------------------------------------------------------ reconciliation


def test_reconciliation_agrees_per_type_and_month_when_everything_is_imported(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale(), x.plain_sale(), x.purchase(), x.receipt(), x.payment(), x.contra(), x.credit_note(), x.sale(guid="g-nov", number="S-201", day="20260905")))
    rows = app.tally.reconciliation(ctx)
    assert all(r.difference_paise == 0 for r in rows)
    keyed = {(r.base, r.month): r for r in rows}
    assert keyed[("Sales", "2026-09")].tally_paise == 1180_00 and keyed[("Sales", "2026-10")].tally_paise == 1680_00 and keyed[("Receipt", "2026-10")].forqen_paise == 700_00


def test_reconciliation_shows_what_was_left_out_with_the_reason(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.journal(), x.memo(), x.credit_note(against="")))
    keyed = {r.base: r for r in app.tally.reconciliation(ctx)}
    assert keyed["Journal"].difference_paise == 800_00 and "journal" in keyed["Journal"].why
    assert keyed["Memorandum"].difference_paise == 10_00 and "unknown" in keyed["Memorandum"].why
    assert keyed["Credit Note"].difference_paise == 100_00 and "review" in keyed["Credit Note"].why


def test_reconciliation_shows_a_record_deleted_afterwards(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.rent(), x.contra()))
    app.finance.delete_import(ctx, app.finance.transactions(ctx)[0].batch_id)
    rows = app.tally.reconciliation(ctx)
    assert {r.base: r.forqen_paise for r in rows} == {"Payment": 0, "Contra": 0} and all("changed since" in r.why for r in rows)


def test_the_ca_pack_shows_tax_from_tally(app):
    from forqen.modules.finance.ca_pack import PeriodKind, period_containing

    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale()))
    app.finance._clock = lambda: TODAY
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.QUARTER, date(2026, 10, 5), ctx.business.fy_start_month))
    [row] = pack.sales
    assert row.tax.taxable_paise == 1000_00 and row.note == "From Tally"


# ------------------------------------------------------------------ the file, privacy, permissions, tenants, deletion


def test_the_file_is_kept_as_a_document_only_on_confirming(app):
    ctx = business(app)
    data = x.file_bytes(x.rent())
    upload, maps, _ = run(app, ctx, data)
    assert app.documents.documents(ctx) == []
    app.tally.confirm(ctx, upload, maps)
    [doc] = app.documents.documents(ctx)
    assert doc.file_name == "export.xml" and app.tally.imports(ctx)[0].file_name == "export.xml"
    assert list((app.settings.database_path.parent / "documents" / ctx.business.id).glob("*.xml"))


def test_nothing_reaches_an_ai_provider(app, monkeypatch):
    provider = FakeProvider([])
    monkeypatch.setattr(app.bill_photos, "_provider", provider)
    monkeypatch.setattr(app.documents, "_ai", provider, raising=False)
    ctx = business(app)
    imported(app, ctx, x.file_bytes(*x.all_vouchers()))
    assert provider.requests == []


def test_the_tally_code_never_imports_the_ai_layer():
    root = Path(__file__).parents[2] / "forqen" / "modules" / "finance" / "tally"
    for path in root.glob("*.py"):
        assert "forqen.ai" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("role", [MemberRole.VIEWER, MemberRole.ADMIN])
def test_only_owner_and_accountant_may_import(app, role):
    ctx = business(app)
    other = member(app, ctx, role)
    with pytest.raises(PermissionDeniedError):
        app.tally.read_file(other, "x.xml", x.file_bytes())
    upload = app.tally.read_file(ctx, "x.xml", x.file_bytes(x.rent()))
    with pytest.raises(PermissionDeniedError):
        app.tally.confirm(other, upload, app.tally.ledgers(ctx, upload))
    with pytest.raises(PermissionDeniedError):
        app.tally.reconciliation(other)


def test_the_accountant_may_import(app):
    ctx = business(app)
    accountant = member(app, ctx, MemberRole.ACCOUNTANT)
    assert imported(app, accountant, x.file_bytes(x.sale(), x.purchase())).created == 2


def test_the_page_is_for_owner_and_accountant():
    from forqen.frontend.pages.finance import FINANCE_PAGES
    from forqen.models.identity import Permission

    [page] = [p for p in FINANCE_PAGES if p.url_path == "finance-tally"]
    assert page.permission is Permission.FINANCE_EDIT and page.title == "Import from Tally"
    titles = [p.title for p in FINANCE_PAGES]
    assert titles.index("Import from Tally") == titles.index("Documents & Imports") + 1


def test_tenants_are_kept_apart(app):
    ctx, other = business(app), business(app)
    data = x.file_bytes(x.sale(), x.rent())
    imported(app, ctx, data)
    assert app.tally.reconciliation(other) == [] and app.tally.imports(other) == [] and app.finance.invoices(other) == []
    assert imported(app, other, data).created == 2  # the same file is new to another business
    assert len(app.finance.invoices(ctx)) == 1 and len(app.finance.invoices(other)) == 1


def test_mappings_are_kept_per_business(app):
    ctx, other = business(app), business(app)
    upload, maps, _ = run(app, ctx, x.file_bytes(x.rent()))
    maps["Shop Rent"] = LedgerMap("Shop Rent", Role.EXPENSE, "Premises", "Indirect Expenses")
    app.tally.confirm(ctx, upload, maps)
    assert app.tally.ledgers(other, app.tally.read_file(other, "x.xml", x.file_bytes(x.rent())))["Shop Rent"].category == "Shop Rent"


def test_deleting_the_business_deletes_everything_from_tally(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(*x.all_vouchers()))
    folder = app.settings.database_path.parent / "documents" / ctx.business.id
    assert list(folder.glob("*.xml"))
    bid = ctx.business.id
    data_control.delete_business(app, ctx, ctx.business.name)
    assert not folder.exists() or not list(folder.glob("*"))
    with app.db.transaction() as conn:
        for table in ("finance_tally_vouchers", "finance_tally_records", "finance_tally_lines", "finance_tally_mappings", "finance_tally_imports", "finance_transactions", "finance_invoices", "finance_bills", "inventory_purchases"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE business_id = ?", (bid,)).fetchone()[0] == 0, table  # noqa: S608


def test_the_export_includes_what_was_imported(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.rent()))
    data = data_control.export_business(app, ctx)
    import io
    import zipfile

    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert "finance_tally_vouchers.csv" in names and any(n.endswith(".xml") for n in names)


def test_a_sample_business_refuses(app):
    import dataclasses

    ctx = business(app)
    sample = dataclasses.replace(ctx, business=dataclasses.replace(ctx.business, is_sample=True))
    with pytest.raises(ValidationError, match="sample"):
        app.tally.read_file(sample, "x.xml", x.file_bytes())


def test_demo_data_refuses(app, monkeypatch):
    from forqen.modules.finance.repository import FinanceRepository

    ctx = business(app)
    monkeypatch.setattr(FinanceRepository, "data_state", lambda self: type("S", (), {"has_demo": True})())
    with pytest.raises(ValidationError, match="DEMO DATA"):
        app.tally.read_file(ctx, "x.xml", x.file_bytes())


def _render_page(role: str = "owner") -> None:
    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import guarded
    from forqen.frontend.pages.finance import tally_page
    from forqen.frontend.state import get_services
    from forqen.models.business import BusinessProfileInput, BusinessType

    from tests.finance import tally_xml as xml

    apply_theme()
    services = get_services()
    if "fq_test_business" not in st.session_state:
        profile = BusinessProfileInput("UI Tally", "IN", "INR", BusinessType.WHOLESALE_TRADING)
        signed = services.accounts.sign_up("tally.ui@example.com", "Owner", "harbour-lantern-91", business=profile)
        business_id = services.access.accessible_businesses(signed.principal)[0][0].id
        ctx = services.access.open_business(signed.principal, business_id)
        services.businesses.complete_setup(ctx, profile, ai_enabled=False, fy_start_month=4)
        st.session_state["fq_test_business"] = (signed.principal, business_id)
    principal, business_id = st.session_state["fq_test_business"]
    ctx = services.access.open_business(principal, business_id)
    if st.session_state.get("load_file"):  # the test cannot use the uploader, so the upload is held for the review step
        if "loaded" not in st.session_state:
            st.session_state["loaded"] = True
            st.session_state[tally_page.UPLOAD] = services.tally.read_file(ctx, "export.xml", xml.file_bytes(*xml.all_vouchers()))
        upload = st.session_state.get(tally_page.UPLOAD)
        guarded(services, lambda: (tally_page._review(services, ctx, upload) if upload is not None else None, tally_page._reconciliation(services, ctx)))
    else:
        guarded(services, lambda: tally_page.render(services, ctx))
    st.session_state["fq_invoices"] = len(services.finance.invoices(ctx))


def test_the_page_shows_the_help_and_the_dry_run_and_imports_only_on_the_button(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    from forqen.frontend import state

    if hasattr(state.get_services, "clear"):
        state.get_services.clear()
    at = AppTest.from_function(_render_page, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Steps to be checked against your Tally version" in i.value for i in at.info)
    assert not [b for b in at.button if b.label.startswith("Import ")]
    at.session_state["load_file"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["fq_invoices"] == 0
    assert any("Memorandum" in w.value for w in at.warning)
    [button] = [b for b in at.button if b.label == "Import 12 vouchers"]
    assert [s for s in at.selectbox if s.label == "Import as"][0].value == "Do not import"
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["fq_invoices"] == 3
    assert any("lines differ" in w.value for w in at.warning)  # the journal and the unknown type


# ------------------------------------------------------------------ opening balances


def opening_file(*extra):
    return x.file_bytes(x.period_header(), *x.openings(), *extra)


def test_opening_balances_show_in_the_dry_run_with_what_they_become(app):
    ctx = business(app)
    _, _, plan = run(app, ctx, opening_file())
    rows = {r.base: r for r in plan.rows()}
    assert (rows["Opening balance"].in_file, rows["Opening balance"].in_file_paise) == (3, 4500_00)  # two for Asha (a bill and the rest), one for Ravi
    assert (rows["Opening bank and cash"].in_file, rows["Opening bank and cash"].in_file_paise) == (2, 42500_00)
    assert "opening invoice" in rows["Opening balance"].creates and "opening bill" in rows["Opening balance"].creates
    assert app.finance.invoices(ctx) == [] and app.finance.bills(ctx) == []


def test_opening_invoices_and_bills_keep_their_numbers_and_dates_and_never_count_as_revenue_or_expense(app):
    ctx = business(app)
    imported(app, ctx, opening_file())
    invoices = {v.invoice.invoice_number: v.invoice for v in app.finance.invoices(ctx)}
    assert invoices["OLD-1"].opening and invoices["OLD-1"].amount_paise == 2000_00 and invoices["OLD-1"].issue_date == date(2026, 3, 15) and invoices["OLD-1"].due_date == date(2026, 4, 14)
    assert invoices["OB-Asha Stores"].amount_paise == 1000_00 and invoices["OB-Asha Stores"].issue_date == date(2026, 4, 1)
    [bill] = [v.bill for v in app.finance.bills(ctx)]
    assert (bill.bill_number, bill.amount_paise, bill.bill_date, bill.notes, bill.opening) == ("RW-9", 1500_00, date(2026, 3, 20), "Opening balance from Tally", True)
    totals = app.finance.overview(ctx).totals
    assert (totals.revenue_paise, totals.expenses_paise) == (0, 0) and app.finance.transactions(ctx) == []
    assert app.tally.opening_invoices(ctx) == {i.id for i in invoices.values()}


def test_the_ca_pack_registers_leave_out_opening_balances(app):
    from forqen.modules.finance.ca_pack import PeriodKind, period_containing

    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.opening_ledger("Asha Stores", "Sundry Debtors", -2000_00, (("OLD-2", "20261001", "", -2000_00),))))
    pack = app.ca_pack.build(ctx, period_containing(PeriodKind.QUARTER, date(2026, 10, 5), ctx.business.fy_start_month))
    assert not pack.sales and "OLD-2" in str(pack)  # not a sale of the period, still owed at its end


def test_a_receipt_settles_an_opening_bill_by_its_original_number(app):
    ctx = business(app)
    body = x.entry("Asha Stores", 500_00, (("OLD-1", "Agst Ref", 500_00),)) + x.entry("SBI Current", -500_00)
    imported(app, ctx, opening_file(x.voucher("g-o1", "Receipt", "R-50", "20260410", "Asha Stores", body)))
    invoice = next(v.invoice for v in app.finance.invoices(ctx) if v.invoice.invoice_number == "OLD-1")
    assert invoice.paid_paise == 500_00 and app.finance.overview(ctx).totals.revenue_paise == 500_00


def test_bank_and_cash_openings_start_the_forecast_only_with_nothing_better(app):
    ctx = business(app)
    imported(app, ctx, opening_file())
    start = app.forecast.starting_balance(ctx)
    assert (start.amount_paise, start.source, start.as_of) == (42500_00, "tally", date(2026, 4, 1)) and "Opening balance from Tally" in start.detail and "SBI Current" in start.detail
    assert app.forecast.forecast(ctx, 30) is not None
    app.forecast.enter_balance(ctx, bank_paise=100_00, cash_paise=0, as_of=date(2026, 1, 1))
    assert app.forecast.starting_balance(ctx).source == "entered"  # older, and still what the owner said


def test_with_no_opening_money_there_is_no_starting_balance(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale()))
    assert app.forecast.starting_balance(ctx) is None


def test_opening_balances_reconcile_and_do_not_come_twice(app):
    ctx = business(app)
    data = opening_file()
    imported(app, ctx, data)
    rows = app.tally.reconciliation(ctx)
    assert all(r.difference_paise == 0 for r in rows)
    assert sum(r.tally_paise for r in rows if r.base == "Opening balance") == 4500_00 and sum(r.tally_paise for r in rows if r.base == "Opening bank and cash") == 42500_00
    before = counts(app, ctx)
    assert imported(app, ctx, data).created == 0 and counts(app, ctx) == before


def test_an_advance_in_an_opening_balance_is_listed_not_created(app):
    ctx = business(app)
    data = x.file_bytes(x.opening_ledger("Asha Stores", "Sundry Debtors", 700_00), x.opening_ledger("Ravi Wholesale", "Sundry Creditors", -200_00))
    _, _, plan = run(app, ctx, data)
    opening = [p for p in plan.plans if p.base is Base.OPENING]
    assert {p.status for p in opening} == {Status.REVIEW} and "advance" in opening[0].reason


def test_other_ledgers_opening_balances_are_left_in_tally(app):
    ctx = business(app)
    _, _, plan = run(app, ctx, x.file_bytes(x.opening_ledger("Owner Money", "Capital Account", 90000_00), x.opening_ledger("Rent", "Indirect Expenses", -10_00)))
    assert [p for p in plan.plans if p.opening or p.base is Base.OPENING] == []


def test_an_unreadable_opening_balance_is_listed(app):
    ctx = business(app)
    data = x.file_bytes('<TALLYMESSAGE><LEDGER NAME="Bad Co"><PARENT>Sundry Debtors</PARENT><OPENINGBALANCE>$10 @ 80</OPENINGBALANCE></LEDGER></TALLYMESSAGE>')
    _, _, plan = run(app, ctx, data)
    assert plan.plans[0].status is Status.SKIPPED and "could not be read" in plan.plans[0].reason


# ------------------------------------------------------------------ undoing an import


def everything(app, ctx):
    with app.db.transaction() as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE business_id = ?", (ctx.business.id,)).fetchone()[0]  # noqa: S608
                for t in ("finance_invoices", "finance_bills", "finance_transactions", "finance_invoice_payments", "finance_bill_payments", "sales_orders", "inventory_purchases", "customers", "suppliers", "products",
                          "finance_documents", "finance_tally_vouchers", "finance_tally_records", "finance_tally_lines", "finance_tally_imports", "finance_import_batches")}  # fmt: skip


def test_undo_removes_everything_the_import_created_and_is_audit_logged(app):
    ctx = business(app)
    before = everything(app, ctx)
    data = opening_file(*x.all_vouchers())
    imported(app, ctx, data)
    assert everything(app, ctx)["finance_tally_records"] > 0
    [record] = app.tally.imports(ctx)
    assert app.tally.undo_blockers(ctx, record.id) == []
    assert app.tally.undo(ctx, record.id) > 0
    assert everything(app, ctx) == before
    assert not list((app.settings.database_path.parent / "documents" / ctx.business.id).glob("*.xml"))
    assert "finance.tally_import_undone" in {e.action for e in app.businesses.recent_activity(ctx, limit=30)}
    assert app.forecast.starting_balance(ctx) is None


def test_after_undo_the_same_file_can_be_imported_again(app):
    ctx = business(app)
    data = x.file_bytes(x.sale(), x.receipt())
    imported(app, ctx, data)
    app.tally.undo(ctx, app.tally.imports(ctx)[0].id)
    assert imported(app, ctx, data).created == 2 and app.finance.invoices(ctx)[0].invoice.paid_paise == 700_00


def test_undo_is_refused_when_a_later_import_paid_what_it_created(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.sale()), name="a.xml")
    imported(app, ctx, x.file_bytes(x.sale(), x.receipt()), name="b.xml")
    first = app.tally.imports(ctx)[-1]
    with pytest.raises(UndoBlocked) as blocked:
        app.tally.undo(ctx, first.id)
    assert any("S-101" in b and "payment" in b for b in blocked.value.blockers)
    assert len(app.finance.invoices(ctx)) == 1
    app.tally.undo(ctx, app.tally.imports(ctx)[0].id)  # the later one first, then it can go
    app.tally.undo(ctx, app.tally.imports(ctx)[0].id)
    assert app.finance.invoices(ctx) == []


def test_undo_is_refused_when_a_bill_was_paid_by_hand_and_lists_it(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.purchase()))
    app.finance.add_transaction(ctx, {"date": "05/10/2026", "type": "Expense", "amount": "100", "category": "Stock purchases", "description": "NEFT"})
    bill = app.finance.bills(ctx)[0].bill
    app.finance.link_bill_transaction(ctx, bill.id, app.finance.transactions(ctx)[0].id)
    blockers = app.tally.undo_blockers(ctx, app.tally.imports(ctx)[0].id)
    assert any("P-1" in b and "payment on the bill" in b for b in blockers)


def test_undo_is_refused_when_a_record_was_edited(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.rent()))
    t = app.finance.transactions(ctx)[0]
    app.finance._repo(ctx).reclassify(t.id, TransactionType.EXPENSE, "Something else")
    blockers = app.tally.undo_blockers(ctx, app.tally.imports(ctx)[0].id)
    assert blockers and "edited" in blockers[0]


def test_undo_is_refused_when_a_customer_it_created_is_used_elsewhere_and_nothing_is_lost(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.plain_sale()))
    app.finance.create_invoice(ctx, InvoiceDraft("MINE-1", "Sharma Traders", date(2026, 10, 1), date(2026, 10, 30), 5_00))
    with pytest.raises(UndoBlocked) as blocked:
        app.tally.undo(ctx, app.tally.imports(ctx)[0].id)
    assert any("Sharma Traders" in b for b in blocked.value.blockers)
    assert {v.invoice.invoice_number for v in app.finance.invoices(ctx)} == {"S-102", "MINE-1"}  # rolled back together
    assert app.tally.imports(ctx)


def test_only_owner_and_accountant_may_undo_and_only_in_their_business(app):
    ctx = business(app)
    imported(app, ctx, x.file_bytes(x.rent()))
    record = app.tally.imports(ctx)[0]
    with pytest.raises(PermissionDeniedError):
        app.tally.undo(member(app, ctx, MemberRole.VIEWER), record.id)
    with pytest.raises(NotFoundError):
        app.tally.undo(business(app), record.id)
    assert app.tally.imports(ctx)


# ------------------------------------------------------------------ nothing new, and progress


def test_nothing_new_writes_nothing_and_adds_no_history(app):
    ctx = business(app)
    data = x.file_bytes(x.rent())
    imported(app, ctx, data)
    _, _, plan = run(app, ctx, data)
    assert not plan.has_work
    assert imported(app, ctx, data).created == 0 and len(app.tally.imports(ctx)) == 1


def test_progress_counts_to_the_total(app):
    ctx = business(app)
    upload, maps, _ = run(app, ctx, x.file_bytes(x.rent(), x.contra(), x.sale()))
    seen = []
    app.tally.confirm(ctx, upload, maps, on_progress=lambda done, total: seen.append((done, total)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_atomic_rolls_back_across_repositories(app):
    ctx = business(app)
    with pytest.raises(RuntimeError):
        with app.db.atomic():
            app.finance.create_invoice(ctx, InvoiceDraft("ATOMIC-1", "Someone", date(2026, 10, 1), date(2026, 10, 30), 5_00))
            raise RuntimeError
    assert app.finance.invoices(ctx) == []

