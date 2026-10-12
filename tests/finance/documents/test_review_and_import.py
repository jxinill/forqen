"""Review, validation, duplicate protection, import confirmation and integration with the dashboard."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from forqen.ai.providers import AIReply
from forqen.app_factory import build_services
from forqen.errors import AIProviderError, PermissionDeniedError, ValidationError
from forqen.modules.finance.documents import samples
from forqen.modules.finance.documents.models import Direction, Reconciliation
from forqen.modules.finance.documents.review import RowState, initial_rows
from forqen.modules.finance.models import TransactionSource, TransactionType as T
from forqen.modules.finance.documents.storage import DocumentStore

TODAY = date(2026, 10, 9)


@pytest.fixture
def app(settings):
    services = build_services(settings)
    services.finance._clock = lambda: TODAY
    return services


@pytest.fixture
def ctx(app):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")


def analyse(app, ctx, name="stmt.csv", data=None):
    data = data if data is not None else samples.bank_statement_csv()
    doc = app.documents.analyse(ctx, name, data)
    return doc, data, initial_rows(doc)


def by_description(rows, text):
    return next(r for r in rows if text in r["description"])


# ------------------------------------------------------------------ proposals and validation


def test_classification_proposals_never_turn_loans_transfers_or_tax_into_profit(app, ctx):
    doc, _, rows = analyse(app, ctx)
    proposed = {r["description"]: r["type"] for r in rows if r["type"]}
    assert proposed["LOAN DISBURSAL SAMPLE BANK"] == T.LOAN_RECEIVED.label
    assert proposed["SELF TRANSFER TO SAVINGS A/C"] == T.TRANSFER.label
    assert proposed["GST PAYMENT CHALLAN"] == T.TAX_PAYMENT.label
    assert proposed["REFUND REVERSAL ALPHA RETAIL"] == T.UNCATEGORISED_OUT.label
    assert proposed["UPI/ALPHA RETAIL/sale payment"] == T.UNCATEGORISED_IN.label  # a credit is not assumed to be revenue
    assert proposed["SALARY SEP STAFF"] == T.EXPENSE.label

    review = app.documents.review(ctx, doc, rows)
    states = {doc.records[r.index].description: r.state for r in review.rows}
    assert states["SALARY SEP STAFF"] is RowState.REVIEW  # keyword guess: flagged for checking
    assert states["UPI/ALPHA RETAIL/sale payment"] is RowState.READY  # safely unclassified
    assert states["Opening Balance"] is RowState.BALANCE
    assert review.reconciliation is Reconciliation.MATCHED
    assert review.blockers == []


def test_reconciliation_detects_missing_or_wrong_rows(app, ctx):
    doc, _, rows = analyse(app, ctx)
    by_description(rows, "BANK CHARGES")["amount"] = "2360.00"
    review = app.documents.review(ctx, doc, rows)
    assert review.reconciliation is Reconciliation.MISMATCH and "Difference: ₹2,124.00" in review.reconciliation_detail


def test_swapped_debit_and_credit_columns_are_detected():
    swapped = [[r[0], r[1], r[2], r[4], r[3], r[5]] for r in samples.BANK_ROWS]
    from forqen.modules.finance.documents.extract import extract_document
    from forqen.modules.finance.documents.review import ExistingMovements, validate_review

    doc = extract_document("s.csv", samples.bank_statement_csv(swapped))
    review = validate_review(doc, initial_rows(doc), ExistingMovements(), today=TODAY)
    assert any("may be swapped" in w for w in review.warnings)
    assert review.reconciliation is Reconciliation.MISMATCH
    fixed = validate_review(doc, initial_rows(doc, swap=True), ExistingMovements(), today=TODAY)
    assert fixed.reconciliation is Reconciliation.MATCHED and not any("swapped" in w for w in fixed.warnings)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"date": "31/02/2026"}, "not a valid date"),
        ({"date": "01/12/2026"}, "in the future"),
        ({"amount": "abc"}, "not a valid amount"),
        ({"direction": Direction.UNKNOWN.label}, "Choose Money in or Money out"),
        ({"type": T.INCOME.label}, "money in, but this row is money out"),
        ({"type": ""}, "Choose a transaction type"),
    ],
)
def test_invalid_rows_need_fixing_and_are_never_dropped(app, ctx, change, message):
    doc, _, rows = analyse(app, ctx)
    by_description(rows, "BANK CHARGES").update(change)
    review = app.documents.review(ctx, doc, rows)
    row = next(r for r in review.rows if doc.records[r.index].description == "BANK CHARGES")
    assert row.state is RowState.FIX and any(message in n for n in row.notes)
    assert len(review.rows) == len(doc.records)  # every row is still listed


def test_currency_checks(app, ctx):
    doc, _, rows = analyse(app, ctx, "export.csv", samples.signed_amount_csv())
    review = app.documents.review(ctx, doc, rows)
    assert any("several currencies" in b for b in review.blockers)
    usd = next(r for r in review.rows if doc.records[r.index].currency == "USD")
    assert usd.state is RowState.FIX and "does not convert" in usd.notes[0]

    plain = b"Date,Description,Debit,Credit\n01/09/2026,Customer,,500.00\n"
    doc, _, rows = analyse(app, ctx, "plain.csv", plain)
    assert doc.currency is None
    review = app.documents.review(ctx, doc, rows)
    assert review.needs_currency_confirmation and "Confirm the amounts are in Indian rupees" in review.blockers[0]
    assert app.documents.review(ctx, doc, rows, currency_confirmed=True).blockers == []


def test_period_mismatch_is_reported(app, ctx):
    rows = [*samples.BANK_ROWS[:3], ["15/08/2026", "OLD ITEM", "", "100.00", "", "56,900.00"]]
    doc, _, editable = analyse(app, ctx, "s.csv", samples.bank_statement_csv(rows))
    review = app.documents.review(ctx, doc, editable)
    assert any("outside the stated period" in w for w in review.warnings)


def test_duplicates_within_a_document(app, ctx):
    rows = [*samples.BANK_ROWS[:3], samples.BANK_ROWS[2]]
    doc, _, editable = analyse(app, ctx, "s.csv", samples.bank_statement_csv(rows))
    review = app.documents.review(ctx, doc, editable)
    dupes = [r for r in review.rows if r.state is RowState.DUPLICATE]
    assert len(dupes) == 1 and "Identical to Row 10" in dupes[0].notes[0]
    assert dupes[0].fingerprint and dupes[0].include  # included only because the user left it ticked in this test


# ------------------------------------------------------------------ import


def test_import_requires_confirmation_and_permission(app, ctx):
    doc, data, rows = analyse(app, ctx)
    with pytest.raises(ValidationError, match="Confirm"):
        app.documents.import_approved(ctx, doc, data, rows, confirmed=False)
    viewer = app.access.open_business(app.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        app.documents.analyse(viewer, "stmt.csv", data)
    with pytest.raises(ValidationError, match="changed"):
        app.documents.import_approved(ctx, doc, data + b"x", rows, confirmed=True)
    assert app.finance.transactions(ctx) == []  # nothing saved without confirmation


def test_import_saves_records_links_the_file_and_updates_the_dashboard(app, ctx, settings):
    doc, data, rows = analyse(app, ctx)
    result = app.documents.import_approved(ctx, doc, data, rows, confirmed=True)
    assert result.imported == 9

    txns = app.finance.transactions(ctx)
    assert {t.source for t in txns} == {TransactionSource.DOCUMENT}
    salary = next(t for t in txns if t.description == "SALARY SEP STAFF")
    assert (salary.document_name, salary.source_ref, salary.original_description) == ("stmt.csv", "Row 11", "SALARY SEP STAFF")

    totals = app.finance.overview(ctx).totals
    # Only classified expenses count: salary 40,000 + rent 18,000 + bank charges 236. Credits stay unclassified.
    assert totals.revenue_paise == 0 and totals.expenses_paise == 58_236_00
    assert totals.excluded_paise[T.UNCATEGORISED_IN] == 57_500_50
    assert totals.excluded_paise[T.LOAN_RECEIVED] == 1_00_000_00

    [stored] = app.documents.documents(ctx)
    assert stored.records_imported == 9 and stored.reconciliation == "matched"
    path = settings.database_path.parent / "documents" / "biz_demo_traders" / f"{doc.sha256}.csv"
    assert path.read_bytes() == data  # private copy, named by content hash


def test_reimporting_the_same_statement_adds_nothing_even_after_reclassifying(app, ctx):
    doc, data, rows = analyse(app, ctx)
    app.documents.import_approved(ctx, doc, data, rows, confirmed=True)
    upi = next(t for t in app.finance.transactions(ctx) if t.description.startswith("UPI/ALPHA"))
    app.finance.reclassify_transaction(ctx, upi.id, T.INCOME, "Product sales")
    assert app.finance.overview(ctx).totals.revenue_paise == 25_000_00

    doc2, data2, rows2 = analyse(app, ctx)
    review = app.documents.review(ctx, doc2, rows2)
    assert review.count(RowState.IMPORTED) == 9 and review.approved == []
    with pytest.raises(ValidationError, match="No approved records"):
        app.documents.import_approved(ctx, doc2, data2, rows2, confirmed=True)
    assert len(app.finance.transactions(ctx)) == 9


def test_same_money_from_another_source_is_flagged(app, ctx):
    pdf_doc, pdf_data, pdf_rows = analyse(app, ctx, "stmt.pdf", samples.bank_statement_pdf())
    app.documents.import_approved(ctx, pdf_doc, pdf_data, pdf_rows, confirmed=True)
    doc, _, rows = analyse(app, ctx)  # the CSV export of the same account
    review = app.documents.review(ctx, doc, rows)
    flagged = [r for r in review.rows if r.state is RowState.DUPLICATE]
    assert len(flagged) == 4  # rent, salary, charges and the Alpha receipt also appear in the PDF
    assert all("another source" in r.notes[0] for r in flagged)


def test_reclassification_rules(app, ctx):
    doc, data, rows = analyse(app, ctx)
    app.documents.import_approved(ctx, doc, data, rows, confirmed=True)
    upi = next(t for t in app.finance.transactions(ctx) if t.description.startswith("UPI/ALPHA"))
    with pytest.raises(ValidationError, match="same direction"):
        app.finance.reclassify_transaction(ctx, upi.id, T.EXPENSE, "Rent")


def test_profit_and_loss_is_saved_for_reference_only(app, ctx):
    doc, data, _ = analyse(app, ctx, "pnl.pdf", samples.text_pdf(samples.PNL_PDF_LINES))
    app.documents.save_reference(ctx, doc, data)
    assert app.finance.transactions(ctx) == []
    [stored] = app.documents.documents(ctx)
    assert {item["label"] for item in stored.summary["reported"]} >= {"Revenue", "Net profit"}
    from forqen.ai.providers import ToolCall

    result = app.assistant.tools.run(ctx, ToolCall("get_reported_statements", {}))
    assert result.rows[0]["document"] == "pnl.pdf" and "NOT verified" in result.source


def test_demo_data_blocks_document_imports(app, ctx):
    app.finance.load_demo_data(ctx)
    doc, data, rows = analyse(app, ctx)
    with pytest.raises(ValidationError, match="DEMO DATA"):
        app.documents.import_approved(ctx, doc, data, rows, confirmed=True)


def test_existing_data_is_preserved_when_upgrading_the_database(settings):
    app = build_services(settings)
    app.finance._clock = lambda: TODAY
    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    app.finance.load_demo_data(ctx)
    before = app.finance.overview(ctx).totals
    with app.db.transaction() as conn:  # roll back to schema 4, as an existing install
        conn.execute("ALTER TABLE finance_transactions DROP COLUMN document_id")
        conn.execute("ALTER TABLE finance_transactions DROP COLUMN source_ref")
        conn.execute("ALTER TABLE finance_transactions DROP COLUMN original_description")
        conn.execute("DROP TABLE finance_documents")
        conn.execute("DELETE FROM schema_version WHERE version = 5")
    app = build_services(settings)
    app.finance._clock = lambda: TODAY
    ctx = app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    assert app.finance.overview(ctx).totals == before


# ------------------------------------------------------------------ optional AI helpers


class Scripted:
    available, external, label = True, True, "Test AI"

    def __init__(self, reply):
        self.reply, self.requests = reply, []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.requests.append(messages[0].content)
        if isinstance(self.reply, Exception):
            raise self.reply
        return AIReply(self.reply)


def test_ai_extraction_values_are_verified_against_the_document(app, ctx):
    lines = ["Sample Bank Statement of Account", "On 02/09/2026 we received 25,000.00 from Alpha.",
             "Rent of 18,000.00 was paid on 03/09/2026."]  # fmt: skip
    doc, _, _ = analyse(app, ctx, "odd.pdf", samples.text_pdf(lines))
    reply = json.dumps({"records": [
        {"date": "02/09/2026", "description": "Alpha", "amount": "25,000.00", "direction": "in"},
        {"date": "03/09/2026", "description": "Rent", "amount": "18,000.00", "direction": "out"},
        {"date": "04/09/2026", "description": "Invented", "amount": "99,999.00", "direction": "out"},
    ]})  # fmt: skip
    app.documents._provider = Scripted(reply)
    interpreted = app.documents.ai_extract(ctx, doc)
    assert interpreted.method == "ai" and len(interpreted.records) == 3
    invented = interpreted.records[2]
    assert any("could not be verified" in f for f in invented.flags)
    rows = initial_rows(interpreted)
    assert [r["include"] for r in rows] == [True, True, False]  # unverifiable rows start unticked

    app.documents._provider = Scripted("not json")
    with pytest.raises(AIProviderError, match="could not read"):
        app.documents.ai_extract(ctx, doc)


def test_ai_categorisation_only_applies_allowed_types_and_sends_no_amounts(app, ctx):
    doc, _, rows = analyse(app, ctx)
    upi_in = by_description(rows, "UPI/ALPHA")
    suggestions = {"items": [{"i": upi_in["index"], "type": "Income", "category": "Product sales", "confidence": "high"},
                             {"i": by_description(rows, "REFUND")["index"], "type": "Income", "category": "x"}]}  # fmt: skip
    provider = Scripted(json.dumps(suggestions))
    app.documents._provider = provider
    updated = app.documents.ai_categorise(ctx, doc, rows)
    assert by_description(updated, "UPI/ALPHA")["type"] == "Income"
    assert by_description(updated, "UPI/ALPHA")["proposal"].startswith("AI suggestion")
    assert by_description(updated, "REFUND")["type"] == T.UNCATEGORISED_OUT.label  # "Income" is not allowed for money out
    sent = provider.requests[0]
    assert "25000" not in sent and "25,000" not in sent  # descriptions and direction only
    review = app.documents.review(ctx, doc, updated)
    alpha = next(r for r in review.rows if doc.records[r.index].description.startswith("UPI/ALPHA"))
    assert alpha.state is RowState.REVIEW  # AI suggestions must be checked


def test_storage_rejects_unsafe_keys(tmp_path):
    store = DocumentStore(tmp_path)
    for business, sha, ext in (("../etc", "a" * 64, ".csv"), ("biz", "../../x", ".csv"), ("biz", "a" * 64, ".exe")):
        with pytest.raises(ValueError):
            store.path_for(business, sha, ext)
    assert Path(store.save("biz", "b" * 64, ".pdf", b"%PDF-1.4")).name == "b" * 64 + ".pdf"


def test_totals_and_amounts_are_exact():
    from forqen.modules.finance.documents.extract import extract_document

    doc = extract_document("s.csv", samples.bank_statement_csv())
    assert doc.total_in - doc.total_out == Decimal("68264.50")
