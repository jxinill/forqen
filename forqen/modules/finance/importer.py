"""Transaction import: read file → map columns → stage → validate → plan.

Uploaded files are parsed in memory and never written to disk. Only the validated
transactions the user chooses to import are saved (to the local SQLite database).
"""

from __future__ import annotations

import csv
import io
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from forqen.errors import ValidationError

from .models import (
    AMBIGUOUS_TYPE_WORDS,
    COUNTERPARTY_MAX_LENGTH,
    CATEGORY_MAX_LENGTH,
    DEFAULT_CATEGORY,
    DESCRIPTION_MAX_LENGTH,
    PaymentStatus,
    TransactionDraft,
    TransactionType,
    clean_text,
    normalise_key,
    transaction_fingerprint,
)
from .money import format_inr, parse_amount
# Generic file reading lives in forqen/services/importing; re-exported here for Finance code and tests.
from forqen.services.importing.dates import DateFormat, parse_date
from forqen.services.importing.tables import (  # noqa: F401 - re-exported for the Finance import page and tests
    MAX_FILE_BYTES, MAX_ROWS, SUPPORTED_EXTENSIONS, SourceTable, cell_text, read_table,
)

logger = logging.getLogger(__name__)

MAX_TYPE_VALUES = 40
EARLIEST_DATE = date(1990, 1, 1)

TEMPLATE_HEADERS = (
    "Date", "Description", "Category", "Transaction type", "Amount",
    "Customer or supplier", "Payment status", "Invoice number",
)  # fmt: skip


# --------------------------------------------------------------------------------------
# Fields the user maps their columns to
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ImportField:
    key: str
    label: str
    required: bool
    synonyms: tuple[str, ...]
    help: str


FIELDS: tuple[ImportField, ...] = (
    ImportField("date", "Date", True,
                ("date", "transaction date", "txn date", "value date", "posting date", "entry date", "bill date"),
                "When the transaction happened."),
    ImportField("description", "Description", False,
                ("description", "narration", "particulars", "details", "memo", "remarks", "notes", "note"),
                "What the transaction was for."),
    ImportField("category", "Category", False,
                ("category", "head", "account head", "expense head", "ledger", "account", "group"),
                "For example Rent, Salaries, Product sales. Blank becomes “Uncategorised”."),
    ImportField("type", "Transaction type", True,
                ("transaction type", "type", "txn type", "entry type", "nature"),
                "Income, Expense, Refund to customer, Owner investment… You can match your own words in the next step."),
    ImportField("amount", "Amount", True,
                ("amount", "amount inr", "amount rs", "value", "total", "amt"),
                "A positive amount in rupees. ₹ symbols and commas are fine."),
    ImportField("counterparty", "Customer or supplier", False,
                ("customer or supplier", "customer", "supplier", "vendor", "party", "party name", "counterparty",
                 "payee", "payer", "name"),
                "Who you received money from or paid."),
    ImportField("status", "Payment status", False,
                ("payment status", "status"),
                "Paid or Pending. Blank means not specified."),
    ImportField("invoice_number", "Invoice number", False,
                ("invoice number", "invoice no", "invoice", "inv no", "bill no", "bill number"),
                "Optional. Links an Income row to one of your Forqen invoices as a payment."),
)  # fmt: skip

FIELD_BY_KEY = {f.key: f for f in FIELDS}
REQUIRED_FIELDS = tuple(f.key for f in FIELDS if f.required)


# --------------------------------------------------------------------------------------
# Reading files
# --------------------------------------------------------------------------------------




# --------------------------------------------------------------------------------------
# Column and value mapping
# --------------------------------------------------------------------------------------


def guess_mapping(columns: Sequence[str]) -> dict[str, str | None]:
    """Suggest which file column feeds each field. Exact synonym matches win, then partial."""
    normalised = {c: normalise_key(str(c)) for c in columns}
    used: set[str] = set()
    mapping: dict[str, str | None] = {}

    for exact in (True, False):
        for f in FIELDS:
            if f.key in mapping:
                continue
            for synonym in f.synonyms:
                key = normalise_key(synonym)
                if not exact and len(key) < 4:
                    continue
                match = next(
                    (c for c in columns if c not in used and (normalised[c] == key if exact else key in normalised[c])),
                    None,
                )
                if match is not None:
                    mapping[f.key] = match
                    used.add(match)
                    break
    return {f.key: mapping.get(f.key) for f in FIELDS}




def distinct_values(table: SourceTable, column: str) -> list[str]:
    counts = table.frame[column].map(cell_text).value_counts()
    values = [v for v in counts.index if v]
    if len(values) > MAX_TYPE_VALUES:
        raise ValidationError(
            f"The column “{column}” has {len(values)} different values. "
            "Check that it really holds the transaction type (such as Income / Expense)."
        )
    return values


def guess_type_values(values: Iterable[str]) -> dict[str, TransactionType | None]:
    """Auto-match known words. Words like Credit/Debit are left for the user to decide."""
    result: dict[str, TransactionType | None] = {}
    for value in values:
        key = normalise_key(value)
        result[value] = None if key in AMBIGUOUS_TYPE_WORDS else TransactionType.parse(value)
    return result


def build_staging(
    table: SourceTable,
    mapping: Mapping[str, str | None],
    type_values: Mapping[str, TransactionType | None] | None = None,
) -> list[dict[str, Any]]:
    """Rows as plain text, keyed by field, with the file's row number (header = row 1)."""
    missing = [FIELD_BY_KEY[k].label for k in REQUIRED_FIELDS if not mapping.get(k)]
    if missing:
        raise ValidationError(f"Choose a column for: {', '.join(missing)}.")
    chosen = [c for c in mapping.values() if c]
    if len(chosen) != len(set(chosen)):
        raise ValidationError("Each column can only be used for one field.")

    type_values = type_values or {}
    rows: list[dict[str, Any]] = []
    for index, record in table.frame.iterrows():
        row: dict[str, Any] = {"row": int(index) + 2}
        for f in FIELDS:
            column = mapping.get(f.key)
            row[f.key] = cell_text(record[column]) if column else ""
        mapped = type_values.get(row["type"])
        if mapped is not None:
            row["type"] = mapped.label
        rows.append(row)
    return rows


# --------------------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------------------




@dataclass(frozen=True)
class ParseOptions:
    date_format: DateFormat = DateFormat.DAY_FIRST
    negative_as_positive: bool = False
    today: date = field(default_factory=date.today)


@dataclass(frozen=True)
class OpenInvoice:
    invoice_id: int
    invoice_number: str
    outstanding_paise: int


@dataclass(frozen=True)
class ExistingRecords:
    """What is already saved for this business, used for duplicate and invoice checks."""

    fingerprints: frozenset[str] = frozenset()
    invoice_payments: Mapping[tuple[date, int], str] = field(default_factory=dict)  # (date, paise) -> invoice no.
    open_invoices: Mapping[str, OpenInvoice] = field(default_factory=dict)  # normalised number -> invoice


class RowStatus(StrEnum):
    READY = "ready"
    NEEDS_FIXING = "needs_fixing"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    ALREADY_IMPORTED = "already_imported"

    @property
    def label(self) -> str:
        return {
            "ready": "Ready",
            "needs_fixing": "Needs fixing",
            "possible_duplicate": "Possible duplicate",
            "already_imported": "Already imported",
        }[self.value]


@dataclass(frozen=True)
class RowCheck:
    row: int
    status: RowStatus
    draft: TransactionDraft | None = None
    fingerprint: str | None = None
    invoice_id: int | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    note: str = ""

    @property
    def importable(self) -> bool:
        """Can be imported if the user includes it. Already-imported rows never can."""
        return self.draft is not None and self.status in (RowStatus.READY, RowStatus.POSSIBLE_DUPLICATE)

    @property
    def include_by_default(self) -> bool:
        return self.status is RowStatus.READY

    @property
    def messages(self) -> list[str]:
        return [*self.errors, *([self.note] if self.note else []), *self.warnings]


@dataclass(frozen=True)
class ValidationReport:
    checks: tuple[RowCheck, ...]

    def count(self, status: RowStatus) -> int:
        return sum(1 for c in self.checks if c.status is status)

    def by_row(self) -> dict[int, RowCheck]:
        return {c.row: c for c in self.checks}


def _limited(text: str, limit: int, label: str, warnings: list[str]) -> str:
    if len(text) > limit:
        warnings.append(f"{label} shortened to {limit} characters.")
        return text[:limit]
    return text


def validate_rows(
    rows: Iterable[Mapping[str, Any]],
    options: ParseOptions,
    existing: ExistingRecords | None = None,
) -> ValidationReport:
    existing = existing or ExistingRecords()
    remaining = {key: inv.outstanding_paise for key, inv in existing.open_invoices.items()}
    parsed: list[tuple[int, TransactionDraft | None, list[str], list[str], int | None]] = []

    for raw in rows:
        errors: list[str] = []
        warnings: list[str] = []
        row_number = int(raw.get("row") or 0)

        txn_date: date | None = None
        try:
            txn_date = parse_date(raw.get("date"), options.date_format)
            if txn_date > options.today:
                errors.append(f"Date {txn_date:%d %b %Y} is in the future.")
            elif txn_date < EARLIEST_DATE:
                errors.append(f"Date {txn_date:%d %b %Y} is before 1990. Check the date format.")
        except ValueError as exc:
            errors.append(str(exc))

        amount: int | None = None
        try:
            amount = parse_amount(raw.get("amount"))
            if amount == 0:
                errors.append("Amount is zero.")
                amount = None
            elif amount < 0:
                if options.negative_as_positive:
                    amount = -amount
                    warnings.append("Negative amount treated as positive.")
                else:
                    errors.append(
                        "Amount is negative. Use the transaction type to show direction, "
                        "or tick “Treat negative amounts as positive”."
                    )
                    amount = None
        except ValueError as exc:
            errors.append(str(exc))

        type_text = clean_text(raw.get("type"))
        txn_type = TransactionType.parse(type_text)
        if txn_type is None:
            if not type_text:
                errors.append("Transaction type is missing.")
            elif normalise_key(type_text) in AMBIGUOUS_TYPE_WORDS:
                errors.append(
                    f"“{type_text}” only says which way money moved. Choose a type such as Income or Expense."
                )
            else:
                errors.append(f"Unknown transaction type “{type_text}”.")

        description = _limited(clean_text(raw.get("description")), DESCRIPTION_MAX_LENGTH, "Description", warnings)
        category = clean_text(raw.get("category"))
        if not category:
            category = DEFAULT_CATEGORY
            warnings.append(f"No category: saved as “{DEFAULT_CATEGORY}”.")
        category = _limited(category, CATEGORY_MAX_LENGTH, "Category", warnings)
        counterparty = _limited(clean_text(raw.get("counterparty")), COUNTERPARTY_MAX_LENGTH, "Customer or supplier", warnings)

        status = PaymentStatus.parse(raw.get("status"))
        if status is None:
            errors.append(f"Unknown payment status “{clean_text(raw.get('status'))}”. Use Paid or Pending, or leave it blank.")

        invoice_number = clean_text(raw.get("invoice_number"))
        invoice_id: int | None = None
        if invoice_number:
            key = normalise_key(invoice_number)
            match = existing.open_invoices.get(key)
            if txn_type is not None and txn_type is not TransactionType.INCOME:
                errors.append("Only Income transactions can be linked to an invoice.")
            elif match is None:
                warnings.append(f"No unpaid invoice “{invoice_number}” found. The row will be imported without a link.")
                invoice_number = ""
            elif amount is not None:
                if amount > remaining[key]:
                    errors.append(
                        f"Amount is more than the {format_inr(remaining[key], decimals=2)} still due on "
                        f"invoice {match.invoice_number}."
                    )
                else:
                    remaining[key] -= amount
                    invoice_id, invoice_number = match.invoice_id, match.invoice_number

        draft = None
        if not errors and txn_date and amount and txn_type and status:
            draft = TransactionDraft(txn_date, description, category, txn_type, amount, counterparty, status, invoice_number)
        parsed.append((row_number, draft, errors, warnings, invoice_id))

    first_seen: dict[str, list[int]] = {}
    checks: list[RowCheck] = []
    for row_number, draft, errors, warnings, invoice_id in parsed:
        if draft is None:
            checks.append(RowCheck(row_number, RowStatus.NEEDS_FIXING, errors=tuple(errors), warnings=tuple(warnings)))
            continue
        earlier = first_seen.setdefault(draft.fingerprint_base(), [])
        fingerprint = transaction_fingerprint(draft, len(earlier) + 1)
        status, note = RowStatus.READY, ""
        payment_match = existing.invoice_payments.get((draft.date, draft.amount_paise))
        if fingerprint in existing.fingerprints:
            status, note = RowStatus.ALREADY_IMPORTED, "Already imported earlier. It will be skipped."
        elif earlier:
            status, note = RowStatus.POSSIBLE_DUPLICATE, f"Identical to row {earlier[0]} in this file."
        elif draft.txn_type is TransactionType.INCOME and payment_match and not invoice_id:
            status = RowStatus.POSSIBLE_DUPLICATE
            note = f"Same date and amount as the payment already recorded for invoice {payment_match}."
        earlier.append(row_number)
        checks.append(RowCheck(row_number, status, draft, fingerprint, invoice_id, tuple(errors), tuple(warnings), note))
    return ValidationReport(tuple(checks))


# --------------------------------------------------------------------------------------
# Import plan
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlannedRow:
    draft: TransactionDraft
    fingerprint: str
    invoice_id: int | None = None
    source_ref: str = ""  # e.g. "Row 12" or "Page 2, line 14" in the original document
    original_description: str = ""  # exactly as it appeared in the document


@dataclass(frozen=True)
class ImportPlan:
    source_name: str
    file_sha256: str
    rows_in_file: int
    rows: tuple[PlannedRow, ...]
    document_id: int | None = None


def build_plan(
    report: ValidationReport,
    included_rows: Iterable[int],
    *,
    source_name: str,
    file_sha256: str = "",
    rows_in_file: int | None = None,
) -> ImportPlan:
    included = set(included_rows)
    rows = tuple(
        PlannedRow(c.draft, c.fingerprint, c.invoice_id)
        for c in report.checks
        if c.row in included and c.importable and c.draft is not None and c.fingerprint
    )
    if not rows:
        raise ValidationError("No valid rows are selected for import.")
    return ImportPlan(source_name, file_sha256, rows_in_file if rows_in_file is not None else len(report.checks), rows)


def template_csv() -> str:
    """The example file: the columns Forqen recognises, with three clearly marked EXAMPLE rows to replace."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerow(["01/09/2026", "EXAMPLE – sale of 20 units", "Product sales", "Income", "25000",
                     "Example Customer", "Paid", ""])
    writer.writerow(["05/09/2026", "EXAMPLE – shop rent", "Rent", "Expense", "18000",
                     "Example Landlord", "Paid", ""])
    writer.writerow(["08/09/2026", "EXAMPLE – electricity bill", "Utilities", "Expense", "3240.50",
                     "Example Power Company", "Paid", ""])  # fmt: skip
    return buffer.getvalue()
