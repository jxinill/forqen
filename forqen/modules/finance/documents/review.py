"""Validate extracted records and propose (never force) a classification for each.

Bank movements are not assumed to be revenue or expenses: money in/out with no reliable
classification becomes "Uncategorised money in/out", which is kept out of profit until the
user classifies it. Loans, transfers, owner money, tax and refunds are flagged and kept out
of revenue and expenses.
"""

from __future__ import annotations

from forqen.i18n import tr

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..importer import DateFormat, parse_date
from ..models import (
    CATEGORY_MAX_LENGTH,
    COUNTERPARTY_MAX_LENGTH,
    DEFAULT_CATEGORY,
    DESCRIPTION_MAX_LENGTH,
    PaymentStatus,
    TransactionDraft,
    TransactionType,
    clean_text,
    normalise_key,
)
from forqen.models.money import round_half_up

from ..money import format_inr, parse_amount
from .models import Direction, DocumentType, ExtractedDocument, Reconciliation

RECORDS_CURRENCY = "INR"

T = TransactionType
_RULES: tuple[tuple[str, str | None, TransactionType | None, str, str], ...] = (
    # (pattern, direction or None for both, proposed type, category, reason)
    (r"self transfer|own account|transfer to (sb|savings|current|fd)|sweep|fixed deposit|\bfd\b|to savings|from savings",
     None, T.TRANSFER, r"Transfers", r"Looks like a transfer between your own accounts"),
    (r"loan|disburs", "in", T.LOAN_RECEIVED, r"Loan", r"Looks like loan money received, which is not revenue"),
    (r"\bemi\b|loan repay", "out", T.LOAN_REPAYMENT, r"Loan",
     r"Looks like a loan repayment (an EMI can include interest, which is an expense)"),
    (r"capital|proprietor|director|partner|owner", "in", T.OWNER_INVESTMENT, r"Capital", r"Looks like owner money put into the business"),
    (r"drawings|personal|owner", "out", T.OWNER_WITHDRAWAL, r"Drawings", r"Looks like owner drawings"),
    (r"\bgst\b|\btds\b|income tax|advance tax|challan|\bcbdt\b", "out", T.TAX_PAYMENT, r"Taxes", r"Looks like a tax payment"),
    (r"refund|reversal|reversed|chargeback|\breturn", "in", T.UNCATEGORISED_IN, DEFAULT_CATEGORY,
     r"Possible refund or reversal: classify it before it counts"),
    (r"refund|reversal|reversed|chargeback|\breturn", "out", T.UNCATEGORISED_OUT, DEFAULT_CATEGORY,
     r"Possible refund or reversal: classify it before it counts"),
    (r"interest", "in", T.UNCATEGORISED_IN, DEFAULT_CATEGORY, r"Interest received: usually other income; classify it"),
    (r"salary|salaries|payroll|wages", "out", T.EXPENSE, r"Salaries", r"Looks like salaries"),
    (r"\brent\b", "out", T.EXPENSE, r"Rent", r"Looks like rent"),
    (r"bank charges|\bcharges\b|\bfee\b|commission", "out", T.EXPENSE, r"Bank charges", r"Looks like bank charges or fees"),
    (r"electricity|power|water bill|internet|broadband|telephone|mobile bill", "out", T.EXPENSE, r"Utilities", r"Looks like a utility bill"),
    (r"facebook|\bmeta\b|google ads|adwords|instagram", "out", T.EXPENSE, r"Marketing", r"Looks like advertising"),
)  # fmt: skip


class RowState(StrEnum):
    READY = "ready"
    REVIEW = "review"
    FIX = "fix"
    DUPLICATE = "duplicate"
    IMPORTED = "imported"
    BALANCE = "balance"

    @property
    def label(self) -> str:
        return {
            "ready": r"Ready", "review": r"Check classification", "fix": r"Needs fixing",
            "duplicate": r"Possible duplicate", "imported": r"Already imported", "balance": r"Balance line",
        }[self.value]  # fmt: skip

    @property
    def importable(self) -> bool:
        return self in (RowState.READY, RowState.REVIEW, RowState.DUPLICATE)


def propose(description: str, direction: Direction, doc_type: DocumentType, stated: TransactionType | None,
            stated_category: str) -> tuple[TransactionType | None, str, str, bool]:  # fmt: skip
    """(type, category, reason, certain). `certain` is True only when the document states the type."""
    if stated is not None:
        return stated, stated_category or DEFAULT_CATEGORY, r"Type stated in the document", True
    if direction is Direction.UNKNOWN:
        return None, stated_category or DEFAULT_CATEGORY, r"Direction unclear", False
    lower = description.lower()
    for pattern, rule_direction, txn_type, category, reason in _RULES:
        if (rule_direction is None or rule_direction == direction.value) and re.search(pattern, lower):
            return txn_type, stated_category or category, reason, False
    if doc_type is DocumentType.EXPENSE_REPORT and direction is Direction.OUT:
        return T.EXPENSE, stated_category or DEFAULT_CATEGORY, r"Expense report line", False
    if doc_type is DocumentType.SALES_REPORT and direction is Direction.IN:
        return T.INCOME, stated_category or "Sales", r"Sales report line", False
    fallback = T.UNCATEGORISED_IN if direction is Direction.IN else T.UNCATEGORISED_OUT
    return fallback, stated_category or DEFAULT_CATEGORY, r"Not classified: kept out of profit until you choose a type", True


def initial_rows(doc: ExtractedDocument, *, swap: bool = False) -> list[dict[str, Any]]:
    """Editable rows for the review table, with proposals filled in."""
    rows = []
    for index, record in enumerate(doc.records):
        direction = record.direction
        if swap and direction is not Direction.UNKNOWN and record.stated_type is None:
            direction = Direction.OUT if direction is Direction.IN else Direction.IN
        txn_type, category, reason, certain = propose(record.description, direction, doc.doc_type, record.stated_type, record.category)
        rows.append({
            "index": index, "ref": record.ref, "date": record.date_text,
            "include": not record.is_balance_row and not any(f.startswith("Not found") for f in record.flags),
            "description": record.description, "direction": direction.label,
            "amount": "" if record.amount is None else format(round_half_up(record.amount, 2), "f"),
            "type": txn_type.label if txn_type else "", "category": category, "counterparty": record.counterparty,
            "reference": record.reference, "proposal": reason,
            "proposed_type": txn_type.label if txn_type else "", "certain": certain,
        })  # fmt: skip
    return rows


@dataclass
class ReviewRow:
    index: int
    ref: str
    include: bool
    state: RowState
    notes: list[str]
    draft: TransactionDraft | None = None
    fingerprint: str | None = None
    direction: Direction = Direction.UNKNOWN
    original_description: str = ""


@dataclass(frozen=True)
class ExistingMovements:
    """What is already saved for the business, for duplicate detection across documents."""

    fingerprints: frozenset[str] = frozenset()
    movements: Mapping[tuple[date, int, str], str] = field(default_factory=dict)  # (date, paise, in/out) -> description


@dataclass
class ReviewResult:
    rows: list[ReviewRow]
    reconciliation: Reconciliation
    reconciliation_detail: str
    warnings: list[str]
    blockers: list[str]
    needs_currency_confirmation: bool

    def count(self, state: RowState) -> int:
        return sum(1 for r in self.rows if r.state is state)

    @property
    def approved(self) -> list[ReviewRow]:
        return [r for r in self.rows if r.include and r.state.importable and r.draft is not None]


def document_fingerprint(record_date: date, amount_paise: int, direction: Direction, description: str, reference: str,
                         occurrence: int) -> str:  # fmt: skip
    """Independent of the classification the user chooses, so re-importing a statement always matches."""
    payload = "|".join(("doc", record_date.isoformat(), str(amount_paise), direction.value, normalise_key(description),
                        normalise_key(reference), str(occurrence)))  # fmt: skip
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _type_from_label(label: str) -> TransactionType | None:
    return next((t for t in TransactionType if t.label == label), None) or TransactionType.parse(label)


def validate_review(
    doc: ExtractedDocument,
    rows: Sequence[Mapping[str, Any]],
    existing: ExistingMovements,
    *,
    today: date,
    date_format: DateFormat = DateFormat.DAY_FIRST,
    currency_confirmed: bool = False,
) -> ReviewResult:
    warnings: list[str] = list(doc.warnings)
    blockers: list[str] = []
    out: list[ReviewRow] = []
    seen: dict[str, list[str]] = {}

    for row in rows:
        index = int(row["index"])
        record = doc.records[index]
        notes = list(record.flags)
        include = bool(row.get("include"))
        if record.is_balance_row:
            out.append(ReviewRow(index, record.ref, False, RowState.BALANCE, [r"Opening/closing balance, not a transaction."]))
            continue

        problems: list[str] = []
        try:
            when = parse_date(row.get("date"), date_format)
            if when > today:
                problems.append(tr("finance.documents.review.date_is_in_the_future", when=when))
        except ValueError as exc:
            when = None
            problems.append(str(exc))
        try:
            paise = abs(parse_amount(row.get("amount")))
            if paise == 0:
                problems.append(r"Amount is zero.")
        except ValueError as exc:
            paise = 0
            problems.append(str(exc))
        direction = Direction.from_label(str(row.get("direction") or ""))
        if direction is Direction.UNKNOWN:
            problems.append(r"Choose Money in or Money out.")
        txn_type = _type_from_label(str(row.get("type") or ""))
        if txn_type is None:
            problems.append(r"Choose a transaction type.")
        elif txn_type.cash_direction and direction is not Direction.UNKNOWN and txn_type.cash_direction != direction.value:
            problems.append(tr("finance.documents.review.is_money_but_this_row_is", label=txn_type.label, cash_direction=txn_type.cash_direction, lower=direction.label.lower()))
        if record.currency and record.currency not in (RECORDS_CURRENCY, "RS", "₹"):
            problems.append(tr("finance.documents.review.this_row_is_in_forqen_records", currency=record.currency))

        reason = str(row.get("proposal") or "")
        certain = bool(row.get("certain"))
        changed_by_user = txn_type is not None and txn_type.label != str(row.get("proposed_type") or "")
        if problems:
            out.append(ReviewRow(index, record.ref, include, RowState.FIX, problems + notes, direction=direction))
            continue

        description = clean_text(row.get("description")) or record.description
        draft = TransactionDraft(
            date=when, description=description[:DESCRIPTION_MAX_LENGTH],
            category=(clean_text(row.get("category")) or DEFAULT_CATEGORY)[:CATEGORY_MAX_LENGTH],
            txn_type=txn_type, amount_paise=paise,
            counterparty=clean_text(row.get("counterparty"))[:COUNTERPARTY_MAX_LENGTH],
            payment_status=PaymentStatus.PAID if doc.doc_type is DocumentType.BANK_STATEMENT else PaymentStatus.NOT_SPECIFIED,
        )  # fmt: skip
        base = (when, paise, direction, normalise_key(record.description), normalise_key(str(row.get("reference") or "")))
        key = "|".join(map(str, base))
        earlier = seen.setdefault(key, [])
        fingerprint = document_fingerprint(when, paise, direction, record.description, str(row.get("reference") or ""), len(earlier) + 1)

        state = RowState.READY if (certain or changed_by_user) else RowState.REVIEW
        if state is RowState.REVIEW and reason:
            notes.insert(0, tr("finance.documents.review.check_the_type_before_importing", reason=reason))
        if txn_type in (T.UNCATEGORISED_IN, T.UNCATEGORISED_OUT):
            notes.append(r"Kept out of revenue and expenses until you classify it.")
        if fingerprint in existing.fingerprints:
            state = RowState.IMPORTED
            notes.insert(0, r"Already imported from a document earlier.")
        elif earlier:
            state = RowState.DUPLICATE
            notes.insert(0, tr("finance.documents.review.identical_to_in_this_document", earlier=earlier[0]))
        elif (match := existing.movements.get((when, paise, direction.value))) is not None:
            state = RowState.DUPLICATE
            notes.insert(0, tr("finance.documents.review.same_date_amount_and_direction_as", match=match[:60]))  # fmt: skip
        earlier.append(record.ref)
        out.append(ReviewRow(index, record.ref, include and state is not RowState.IMPORTED, state, notes, draft, fingerprint,
                             direction, record.description))  # fmt: skip

    # ---------------- document-level checks
    reconciliation, detail = _reconcile(doc, out)
    if doc.period_start and doc.period_end and doc.period_source == "stated in the document":
        outside = [r for r in out if r.draft and not doc.period_start <= r.draft.date <= doc.period_end]
        if outside:
            warnings.append(tr("finance.documents.review.record_s_are_dated_outside_the", outside=len(outside), period_start=doc.period_start, period_end=doc.period_end))  # fmt: skip
    swapped = _looks_swapped(doc, out)
    if swapped:
        warnings.append(r"The running balance moves the opposite way to money in/out on most rows: the debit and credit columns may be swapped. Tick “Swap money in and money out” if so.")  # fmt: skip

    needs_confirmation = False
    if doc.currency in (None,):
        needs_confirmation = not currency_confirmed
        if needs_confirmation:
            blockers.append(r"The document does not state its currency. Confirm the amounts are in Indian rupees (INR).")
    elif doc.currency != RECORDS_CURRENCY:
        what = "several currencies" if doc.currency == "MIXED" else doc.currency
        blockers.append(tr("finance.documents.review.this_document_is_in_forqen_records", what=what))  # fmt: skip
    if not doc.doc_type.has_transactions:
        blockers.append(tr("finance.documents.review.a_is_not_imported_as_transactions", lower=doc.doc_type.label.lower()))
    return ReviewResult(out, reconciliation, detail, warnings, blockers, needs_confirmation)


def _reconcile(doc: ExtractedDocument, rows: Sequence[ReviewRow]) -> tuple[Reconciliation, str]:
    if doc.opening_balance is None or doc.closing_balance is None:
        return Reconciliation.NOT_POSSIBLE, r"The document does not show both an opening and a closing balance."
    movements = [r for r in rows if r.state is not RowState.BALANCE]
    unclear = [r for r in movements if r.draft is None]
    if unclear:
        return Reconciliation.NOT_POSSIBLE, tr("finance.documents.review.row_s_need_fixing_before_the", unclear=len(unclear))
    money_in = sum((Decimal(r.draft.amount_paise) / 100 for r in movements if r.direction is Direction.IN), Decimal(0))
    money_out = sum((Decimal(r.draft.amount_paise) / 100 for r in movements if r.direction is Direction.OUT), Decimal(0))
    expected = doc.opening_balance + money_in - money_out
    difference = doc.closing_balance - expected
    fmt = lambda v: format_inr(int(v * 100), decimals=2)  # noqa: E731
    detail = (tr("finance.documents.review.opening_money_in_money_out_the", opening_balance=fmt(doc.opening_balance), money_in=fmt(money_in), money_out=fmt(money_out), expected=fmt(expected), closing_balance=fmt(doc.closing_balance)))  # fmt: skip
    if abs(difference) < Decimal("0.01"):
        return Reconciliation.MATCHED, detail
    return Reconciliation.MISMATCH, detail + tr("finance.documents.review.difference_some_rows_may_be_missing", difference=fmt(difference))


def _looks_swapped(doc: ExtractedDocument, rows: Sequence[ReviewRow]) -> bool:
    by_index = {r.index: r for r in rows}
    normal = swapped = 0
    previous = doc.opening_balance
    for index, record in enumerate(doc.records):
        if record.balance is None:
            continue
        row = by_index.get(index)
        if previous is not None and row and row.draft and not record.is_balance_row:
            amount = Decimal(row.draft.amount_paise) / 100
            signed = amount if row.direction is Direction.IN else -amount
            delta = record.balance - previous
            normal += delta == signed
            swapped += delta == -signed
        previous = record.balance
    return swapped >= 2 and swapped > normal
