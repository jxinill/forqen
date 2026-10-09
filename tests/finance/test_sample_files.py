"""The files in samples/ behave as the README describes."""

from datetime import date

from forqen.config import PROJECT_ROOT
from forqen.modules.finance.calculations import compute_totals, monthly_trend
from forqen.modules.finance.importer import (
    ParseOptions,
    RowStatus,
    build_staging,
    distinct_values,
    guess_mapping,
    guess_type_values,
    read_table,
    validate_rows,
)

SAMPLES = PROJECT_ROOT / "samples"
OPTS = ParseOptions(today=date(2026, 10, 9))


def _load(name: str):
    path = SAMPLES / name
    return read_table(path.read_bytes(), path.name)


def test_clean_sample_has_four_months_and_imports_fully():
    table = _load("forqen_sample_transactions_SYNTHETIC.csv")
    report = validate_rows(build_staging(table, guess_mapping(table.columns)), OPTS)
    assert report.count(RowStatus.READY) == len(report.checks) == 91
    drafts = [c.draft for c in report.checks]
    assert [m.label for m in monthly_trend(drafts)] == ["Jun 2026", "Jul 2026", "Aug 2026", "Sep 2026"]
    assert compute_totals(drafts).revenue_paise > 0


def test_error_sample_exercises_mapping_and_every_validation():
    table = _load("sample_with_errors_SYNTHETIC.csv")
    mapping = guess_mapping(table.columns)
    assert mapping["type"] is None  # "Dr/Cr" must be matched by the user
    mapping["type"] = "Dr/Cr"
    assert mapping["amount"] == "Value (Rs)" and mapping["date"] == "Txn Date"

    type_values = guess_type_values(distinct_values(table, "Dr/Cr"))
    assert type_values["Debit"] is None  # ambiguous: left for the user

    report = validate_rows(build_staging(table, mapping, type_values), OPTS)
    by_row = report.by_row()
    assert report.count(RowStatus.READY) == 5
    assert report.count(RowStatus.POSSIBLE_DUPLICATE) == 1 and "row 5" in by_row[6].note
    assert report.count(RowStatus.NEEDS_FIXING) == 7
    expected = {
        4: "only says which way money moved",
        7: "not a valid date",
        8: "not a valid amount",
        10: "Amount is negative",
        11: "Unknown payment status",
        13: "in the future",
        14: "Transaction type is missing",
    }
    for row, message in expected.items():
        assert any(message in e for e in by_row[row].errors), (row, by_row[row].errors)
