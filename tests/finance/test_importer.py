import io
from datetime import date, datetime

import pandas as pd
import pytest

from forqen.errors import ValidationError
from forqen.modules.finance.importer import (
    DateFormat,
    ExistingRecords,
    OpenInvoice,
    ParseOptions,
    RowStatus,
    build_plan,
    build_staging,
    distinct_values,
    guess_mapping,
    guess_type_values,
    parse_date,
    read_table,
    template_csv,
    validate_rows,
)
from forqen.modules.finance.models import TransactionType
from forqen.modules.finance.sample_data import sample_csv

TODAY = date(2026, 10, 9)
OPTS = ParseOptions(today=TODAY)


def row(n=2, **values):
    base = {"row": n, "date": "05/09/2026", "description": "Sale", "category": "Sales", "type": "Income",
            "amount": "1,000", "counterparty": "Alpha", "status": "Paid", "invoice_number": ""}  # fmt: skip
    base.update(values)
    return base


# ------------------------------------------------------------------ reading files


def test_reads_csv_with_bom_semicolons_and_blank_rows():
    data = "﻿Date;Amount;Type\n05/09/2026;500;Income\n;;\n06/09/2026;200;Expense\n".encode()
    table = read_table(data, "bank.csv")
    assert table.columns == ["Date", "Amount", "Type"]
    assert len(table.frame) == 2
    assert list(table.frame.index + 2) == [2, 4]  # original file row numbers are kept


def test_reads_xlsx_and_keeps_real_dates():
    buffer = io.BytesIO()
    frame = pd.DataFrame({"Txn Date": [datetime(2026, 9, 5)], "Value (₹)": [1500.0], "Nature": ["Sale"]})
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="September", index=False)
    table = read_table(buffer.getvalue(), "books.xlsx")
    assert table.sheet_names == ("September",)
    staged = build_staging(table, guess_mapping(table.columns))
    assert staged[0]["date"] == "2026-09-05"
    assert staged[0]["amount"] == "1500"


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"", "x.csv", "empty"),
        (b"a,b\n1,2", "x.pdf", ".csv or .xlsx"),
        (b"not really excel", "x.xlsx", "not an Excel workbook"),
        (b"Date,Amount\n", "x.csv", "No data rows"),
    ],
)
def test_bad_files_give_clear_errors(data, name, message):
    with pytest.raises(ValidationError, match=message):
        read_table(data, name)


# ------------------------------------------------------------------ mapping


def test_guess_mapping_handles_different_column_names():
    mapping = guess_mapping(["Txn Date", "Narration", "Head", "Entry Type", "Value (₹)", "Party Name", "Status", "Inv No"])
    assert mapping == {
        "date": "Txn Date", "description": "Narration", "category": "Head", "type": "Entry Type",
        "amount": "Value (₹)", "counterparty": "Party Name", "status": "Status", "invoice_number": "Inv No",
    }  # fmt: skip


def test_staging_requires_required_columns_and_unique_use():
    table = read_table(b"Date,Amount\n05/09/2026,10\n", "x.csv")
    with pytest.raises(ValidationError, match="Transaction type"):
        build_staging(table, {"date": "Date", "amount": "Amount"})
    with pytest.raises(ValidationError, match="only be used for one field"):
        build_staging(table, {"date": "Date", "amount": "Amount", "type": "Amount"})


def test_ambiguous_type_words_are_not_auto_mapped():
    guesses = guess_type_values(["Sale", "Purchase", "Credit", "Debit", "Capital introduced"])
    assert guesses == {
        "Sale": TransactionType.INCOME, "Purchase": TransactionType.EXPENSE,
        "Credit": None, "Debit": None, "Capital introduced": TransactionType.OWNER_INVESTMENT,
    }  # fmt: skip


def test_type_value_mapping_is_applied_in_staging():
    table = read_table(b"Date,Amount,Kind\n05/09/2026,10,Cr\n", "x.csv")
    assert distinct_values(table, "Kind") == ["Cr"]
    staged = build_staging(table, {"date": "Date", "amount": "Amount", "type": "Kind"}, {"Cr": TransactionType.INCOME})
    assert staged[0]["type"] == "Income"


# ------------------------------------------------------------------ dates


@pytest.mark.parametrize(
    ("text", "fmt", "expected"),
    [
        ("05/09/2026", DateFormat.DAY_FIRST, date(2026, 9, 5)),
        ("05/09/2026", DateFormat.MONTH_FIRST, date(2026, 5, 9)),
        ("2026-09-05", DateFormat.MONTH_FIRST, date(2026, 9, 5)),  # ISO always works
        ("5-Sep-2026", DateFormat.DAY_FIRST, date(2026, 9, 5)),
        ("05.09.26", DateFormat.DAY_FIRST, date(2026, 9, 5)),
    ],
)
def test_parse_date_formats(text, fmt, expected):
    assert parse_date(text, fmt) == expected


# ------------------------------------------------------------------ validation


def test_valid_row_becomes_a_draft():
    check = validate_rows([row()], OPTS).checks[0]
    assert check.status is RowStatus.READY
    assert check.draft.amount_paise == 1_000_00
    assert check.draft.txn_type is TransactionType.INCOME


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"date": ""}, "Date is missing"),
        ({"date": "31/02/2026"}, "not a valid date"),
        ({"date": "01/12/2026"}, "in the future"),
        ({"date": "01/01/1985"}, "before 1990"),
        ({"amount": "abc"}, "not a valid amount"),
        ({"amount": ""}, "Amount is missing"),
        ({"amount": "0"}, "Amount is zero"),
        ({"amount": "-500"}, "Amount is negative"),
        ({"type": ""}, "Transaction type is missing"),
        ({"type": "Credit"}, "only says which way money moved"),
        ({"type": "Magic"}, "Unknown transaction type"),
        ({"status": "Maybe"}, "Unknown payment status"),
    ],
)
def test_invalid_rows_explain_the_problem(values, message):
    check = validate_rows([row(**values)], OPTS).checks[0]
    assert check.status is RowStatus.NEEDS_FIXING
    assert check.draft is None
    assert any(message in e for e in check.errors), check.errors


def test_every_problem_in_a_row_is_reported():
    check = validate_rows([row(date="bad", amount="bad", type="")], OPTS).checks[0]
    assert len(check.errors) == 3


def test_negative_amounts_can_be_treated_as_positive():
    opts = ParseOptions(negative_as_positive=True, today=TODAY)
    check = validate_rows([row(amount="-500", type="Expense")], opts).checks[0]
    assert check.draft.amount_paise == 500_00
    assert "Negative amount treated as positive." in check.warnings


def test_missing_optional_values_get_safe_defaults():
    check = validate_rows([row(category="", description="", counterparty="", status="")], OPTS).checks[0]
    assert check.status is RowStatus.READY
    assert check.draft.category == "Uncategorised"
    assert check.draft.payment_status.value == "not_specified"
    assert any("Uncategorised" in w for w in check.warnings)


def test_corrected_row_validates_after_editing():
    bad = validate_rows([row(amount="1O00")], OPTS).checks[0]  # letter O typed instead of zero
    fixed = validate_rows([row(amount="1000")], OPTS).checks[0]
    assert bad.status is RowStatus.NEEDS_FIXING and fixed.status is RowStatus.READY


# ------------------------------------------------------------------ duplicates


def test_identical_rows_in_one_file_are_flagged_and_excluded_by_default():
    report = validate_rows([row(2), row(3), row(4, amount="999")], OPTS)
    first, second, other = report.checks
    assert first.status is RowStatus.READY
    assert second.status is RowStatus.POSSIBLE_DUPLICATE and "row 2" in second.note
    assert second.include_by_default is False and second.importable is True
    assert first.fingerprint != second.fingerprint  # user may still keep both deliberately
    assert other.status is RowStatus.READY


def test_rows_already_imported_are_never_importable():
    first = validate_rows([row()], OPTS).checks[0]
    existing = ExistingRecords(fingerprints=frozenset({first.fingerprint}))
    again = validate_rows([row()], OPTS, existing).checks[0]
    assert again.status is RowStatus.ALREADY_IMPORTED
    assert again.importable is False


def test_category_change_does_not_hide_a_duplicate():
    first = validate_rows([row(category="Sales")], OPTS).checks[0]
    existing = ExistingRecords(fingerprints=frozenset({first.fingerprint}))
    assert validate_rows([row(category="Other")], OPTS, existing).checks[0].status is RowStatus.ALREADY_IMPORTED


def test_income_matching_a_recorded_invoice_payment_is_flagged():
    existing = ExistingRecords(invoice_payments={(date(2026, 9, 5), 1_000_00): "INV-7"})
    check = validate_rows([row()], OPTS, existing).checks[0]
    assert check.status is RowStatus.POSSIBLE_DUPLICATE
    assert "INV-7" in check.note


# ------------------------------------------------------------------ invoice links


def test_invoice_links_respect_outstanding_balance():
    existing = ExistingRecords(open_invoices={"inv 7": OpenInvoice(7, "INV-7", 1_500_00)})
    report = validate_rows(
        [row(2, invoice_number="inv-7"), row(3, invoice_number="INV-7", description="second", amount="600")],
        OPTS,
        existing,
    )
    first, second = report.checks
    assert first.invoice_id == 7 and first.draft.invoice_number == "INV-7"
    assert second.status is RowStatus.NEEDS_FIXING and "still due" in second.errors[0]


def test_only_income_can_link_and_unknown_invoices_import_unlinked():
    existing = ExistingRecords(open_invoices={"inv 7": OpenInvoice(7, "INV-7", 1_500_00)})
    expense = validate_rows([row(type="Expense", invoice_number="INV-7")], OPTS, existing).checks[0]
    assert "Only Income" in expense.errors[0]
    unknown = validate_rows([row(invoice_number="INV-404")], OPTS, existing).checks[0]
    assert unknown.status is RowStatus.READY and unknown.invoice_id is None
    assert any("No unpaid invoice" in w for w in unknown.warnings)


# ------------------------------------------------------------------ plan + templates


def test_plan_contains_only_included_importable_rows():
    report = validate_rows([row(2), row(3), row(4, amount="x")], OPTS)
    plan = build_plan(report, {2, 3, 4}, source_name="f.csv")
    assert len(plan.rows) == 2  # row 4 is invalid
    with pytest.raises(ValidationError, match="No valid rows"):
        build_plan(report, {4}, source_name="f.csv")


def test_template_and_sample_files_import_cleanly():
    template = read_table(template_csv().encode(), "template.csv")
    mapping = guess_mapping(template.columns)
    assert all(mapping.values())
    assert validate_rows(build_staging(template, mapping), OPTS).count(RowStatus.READY) == 3

    sample = read_table(sample_csv(date(2026, 9, 1), months=4).encode(), "sample.csv")
    report = validate_rows(build_staging(sample, guess_mapping(sample.columns)), OPTS)
    assert report.count(RowStatus.READY) == len(report.checks) > 60
