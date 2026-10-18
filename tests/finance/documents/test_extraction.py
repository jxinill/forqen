"""File validation, document classification and deterministic extraction."""

from datetime import date
from decimal import Decimal

import pytest

from forqen.errors import ValidationError
from forqen.modules.finance.documents import samples
from forqen.modules.finance.documents.classify import classify
from forqen.modules.finance.documents.extract import extract_document
from forqen.modules.finance.documents.models import Direction, DocumentType
from forqen.modules.finance.documents.readers import validate_upload


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("statement.exe", b"MZ...", "CSV, Excel"),
        ("statement.pdf", b"not a pdf at all", "not a PDF"),
        ("statement.xlsx", b"%PDF-1.4 sneaky", "not an Excel"),
        ("statement.csv", b"MZ\x90\x00\x03binary", "plain text"),
        ("statement.csv", b"", "empty"),
        ("statement.csv", b"a" * (10 * 1024 * 1024 + 1), "larger than"),
    ],
    ids=["executable", "fake-pdf", "fake-xlsx", "binary-csv", "empty", "too-large"],
)
def test_upload_validation_checks_extension_size_and_content(name, data, message):
    with pytest.raises(ValidationError, match=message):
        validate_upload(name, data)


def test_scanned_pdf_without_text_is_explained():
    with pytest.raises(ValidationError, match="no text layer"):
        extract_document("scan.pdf", samples.empty_pdf())


@pytest.mark.parametrize(
    ("headers", "text", "expected"),
    [
        (["Txn Date", "Narration", "Withdrawal Amt", "Deposit Amt", "Closing Balance"], "Statement of Account IFSC", DocumentType.BANK_STATEMENT),
        (["Date", "Description", "Category", "Transaction type", "Amount"], "", DocumentType.TRANSACTION_EXPORT),
        ([], "Statement of Profit and Loss\nGross profit 10\nNet profit 5", DocumentType.PROFIT_AND_LOSS),
        (["Date", "Invoice No", "Customer", "Qty", "Rate", "Amount"], "Sales Register September", DocumentType.SALES_REPORT),
        (["Date", "Employee", "Description", "Amount"], "Expense claim for travel reimbursement", DocumentType.EXPENSE_REPORT),
        (["Name", "Notes"], "Meeting minutes", DocumentType.OTHER),
    ],
)
def test_document_types_are_identified_with_reasons(headers, text, expected):
    doc_type, confidence, reasons = classify(headers, text)
    assert doc_type is expected
    assert reasons
    if expected is DocumentType.OTHER:
        assert confidence == "low"


@pytest.mark.parametrize("name,data", [("stmt.csv", samples.bank_statement_csv()), ("stmt.xlsx", samples.bank_statement_xlsx())],
                         ids=["csv", "xlsx"])  # stable ids: the xlsx bytes contain a timestamp
def test_bank_statement_tables(name, data):
    doc = extract_document(name, data)
    assert doc.doc_type is DocumentType.BANK_STATEMENT and doc.type_confidence == "high"
    assert (doc.period_start, doc.period_end, doc.period_source) == (date(2026, 9, 1), date(2026, 9, 30), "stated in the document")
    assert doc.currency == "INR"
    assert (doc.opening_balance, doc.closing_balance) == (Decimal(50000), Decimal("118264.5"))
    assert len(doc.transaction_records) == 9 and sum(r.is_balance_row for r in doc.records) == 2
    assert (doc.total_in, doc.total_out) == (Decimal("157500.5"), Decimal(89236))
    first = doc.transaction_records[0]
    assert (first.ref, first.direction, first.amount, first.reference) == ("Row 9", Direction.IN, Decimal(25000), "UPI001")
    assert doc.column_mapping["debit"] == "Withdrawal Amt" and doc.column_mapping["balance"] == "Closing Balance"


def test_bank_statement_pdf_uses_layout_and_running_balance():
    doc = extract_document("stmt.pdf", samples.bank_statement_pdf())
    assert doc.doc_type is DocumentType.BANK_STATEMENT and doc.method == "pdf_text" and doc.page_count == 1
    assert (doc.opening_balance, doc.closing_balance) == (Decimal(50000), Decimal("49264.5"))
    records = doc.transaction_records
    assert [r.direction for r in records] == [Direction.IN, Direction.OUT, Direction.OUT, Direction.IN, Direction.OUT]
    assert records[2].description == "SALARY SEP STAFF (monthly payroll batch 9)"  # continuation line joined
    assert records[3].amount == Decimal("32500.5") and records[3].ref == "Page 1, line 10"
    assert all(not r.flags for r in records)


def test_two_amount_pdf_lines_get_direction_from_the_balance():
    lines = ["Opening Balance: 1,000.00", "01/09/2026  Payment received   500.00   1,500.00",
             "02/09/2026  Paid supplier      200.00   1,300.00", "03/09/2026  Mystery            999.00   7,777.00"]  # fmt: skip
    records = extract_document("s.pdf", samples.text_pdf(lines)).records
    assert [r.direction for r in records[:2]] == [Direction.IN, Direction.OUT]
    assert records[2].direction is Direction.UNKNOWN and "does not match" in records[2].flags[0]


def test_ambiguous_pdf_layout_produces_a_warning_not_invented_rows():
    lines = ["Sample Bank Statement of Account", "Account No 1234 IFSC SMPL0001",
             "On the second we received twenty five thousand rupees from a customer.", "Balance is fine."]  # fmt: skip
    doc = extract_document("letter.pdf", samples.text_pdf(lines))
    assert doc.records == []
    assert any("No transaction lines could be read" in w for w in doc.warnings)
    assert doc.text_excerpt  # kept in memory so the user may choose AI interpretation


def test_profit_and_loss_figures_are_reported_not_transactions():
    doc = extract_document("pnl.pdf", samples.text_pdf(samples.PNL_PDF_LINES))
    assert doc.doc_type is DocumentType.PROFIT_AND_LOSS and doc.records == []
    figures = {f.label: f.amount for f in doc.reported}
    assert figures == {"Revenue": Decimal(1240000), "Cost of goods sold": Decimal(710000), "Gross profit": Decimal(530000),
                       "Total expenses": Decimal(395000), "Net profit": Decimal(135000)}  # fmt: skip
    assert any("not added to your transactions" in w for w in doc.warnings)


def test_signed_amounts_currency_column_and_unreadable_values():
    doc = extract_document("export.csv", samples.signed_amount_csv())
    records = doc.records
    assert [r.direction for r in records[:4]] == [Direction.OUT, Direction.IN, Direction.IN, Direction.OUT]
    assert records[3].currency == "USD" and doc.currency == "MIXED"
    assert records[4].amount is None and "not a number" in records[4].flags[0]


def test_debit_and_credit_on_one_row_is_flagged():
    rows = [["02/09/2026", "Odd row", "", "100.00", "200.00", "1,000.00"]]
    record = extract_document("s.csv", samples.bank_statement_csv(rows)).transaction_records[0]
    assert record.amount is None and "both a debit and a credit" in record.flags[0]


def test_dr_cr_indicator_column():
    data = b"Date,Particulars,Amount,Dr/Cr,Balance\n01/09/2026,Customer,500.00,Cr,1500.00\n02/09/2026,Rent,200.00,Dr,1300.00\n"
    records = extract_document("s.csv", data).records
    assert [r.direction for r in records] == [Direction.IN, Direction.OUT]


def test_manual_column_mapping_overrides_the_guess():
    data = b"When,What,Money\n01/09/2026,Customer,-500.00\n"
    doc = extract_document("s.csv", data)
    assert doc.doc_type is DocumentType.OTHER and doc.records == []  # unknown columns: the user decides
    assert any("Choose the document type" in w for w in doc.warnings)
    remapped = extract_document("s.csv", data, mapping={"date": "When", "description": "What", "amount": "Money"},
                                doc_type=DocumentType.TRANSACTION_EXPORT)  # fmt: skip
    record = remapped.records[0]
    assert (record.date_text, record.amount, record.direction) == ("01/09/2026", Decimal(500), Direction.OUT)
    assert remapped.type_confidence == "chosen by you"
