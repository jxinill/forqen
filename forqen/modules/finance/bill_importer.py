"""Importing supplier bills from a CSV or Excel file: column guessing, validation, duplicate checks and the review.

Uses the shared file reading, date and amount parsing (forqen/services/importing). One row is one bill. A bill whose
supplier and bill number are already saved, or repeated in the file, is a duplicate and is skipped. A missing due date
is suggested from the supplier's credit days (forqen/modules/finance/bills.py: suggested_due_date) and marked so in
the review.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from forqen.errors import ValidationError
from forqen.models.parties import name_key
from forqen.services.importing.amounts import parse_amount
from forqen.services.importing.dates import DateFormat, parse_date
from forqen.services.importing.tables import SourceTable, cell_text

from .bills import BillCategory, BillDraft, signed_paise, suggested_due_date

MAX_BILLS = 5_000


@dataclass(frozen=True)
class BillField:
    key: str
    label: str
    synonyms: tuple[str, ...]
    required: bool = False


FIELDS = (
    BillField("supplier", lt("finance.bill_importer.supplier"), ("supplier", "supplier name", "vendor", "vendor name", "party", "party name", "payee"), True),
    BillField("bill_number", lt("finance.bill_importer.bill_number"), ("bill number", "bill no", "invoice number", "invoice no", "bill", "reference", "ref"), True),
    BillField("bill_date", lt("finance.bill_importer.bill_date"), ("bill date", "invoice date", "date"), True),
    BillField("due_date", lt("finance.bill_importer.due_date"), ("due date", "due", "payment due", "pay by")),
    BillField("amount", lt("finance.bill_importer.amount"), ("amount", "bill amount", "total", "amount inr", "value"), True),
    BillField("category", lt("finance.bill_importer.category"), ("category", "type", "head", "expense head")),
    BillField("notes", lt("finance.bill_importer.notes"), ("notes", "note", "remarks", "description")),
    # Optional GST (all empty = tax not recorded; when given, taxable + CGST + SGST + IGST must equal the amount).
    BillField("supplier_gstin", lt("finance.bill_importer.supplier_gstin"), ("supplier gstin", "gstin", "gst number", "gst no", "gstin uin")),
    BillField("taxable", lt("finance.bill_importer.taxable_value"), ("taxable value", "taxable", "taxable amount", "assessable value")),
    BillField("cgst", lt("finance.bill_importer.cgst"), ("cgst", "cgst amount", "central tax")),
    BillField("sgst", lt("finance.bill_importer.sgst"), ("sgst", "sgst amount", "utgst", "state tax")),
    BillField("igst", lt("finance.bill_importer.igst"), ("igst", "igst amount", "integrated tax")),
    BillField("round_off", lt("finance.bill_importer.round_off"), ("round off", "rounding", "rounded off", "round off amount")),
)  # fmt: skip
FIELD_BY_KEY = {f.key: f for f in FIELDS}


def guess_mapping(columns: Sequence[str]) -> dict[str, str | None]:
    by_key = {name_key(c): c for c in columns}
    used: set[str] = set()
    out: dict[str, str | None] = {}
    for f in FIELDS:
        found = next((by_key[s] for s in f.synonyms if s in by_key and by_key[s] not in used), None)
        if found:
            used.add(found)
        out[f.key] = found
    return out


def build_rows(table: SourceTable, mapping: Mapping[str, str | None]) -> list[dict[str, Any]]:
    missing = [FIELD_BY_KEY[k].label for k, f in FIELD_BY_KEY.items() if f.required and not mapping.get(k)]
    if missing:
        raise ValidationError(tr("finance.bill_importer.choose_a_column_for", missing=', '.join(missing)))
    chosen = [c for c in mapping.values() if c]
    if len(chosen) != len(set(chosen)):
        raise ValidationError(tr("finance.bill_importer.each_column_can_only_be_used"))
    rows = []
    for index, record in enumerate(table.frame.to_dict("records")):
        rows.append({"row": index + 2, **{k: (record.get(c) if c else None) for k, c in mapping.items()}})
    return rows


class BillRowStatus(StrEnum):
    READY = "ready"
    DUPLICATE = "duplicate"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {"ready": tr("finance.bill_importer.ready"), "duplicate": tr("finance.bill_importer.duplicate_skipped"), "error": tr("finance.bill_importer.error_skipped")}[self.value]


@dataclass(frozen=True)
class BillCheck:
    row: int
    status: BillRowStatus
    draft: BillDraft | None
    messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class BillReport:
    checks: tuple[BillCheck, ...]

    @property
    def ready(self) -> list[BillDraft]:
        return [c.draft for c in self.checks if c.status is BillRowStatus.READY and c.draft is not None]

    def count(self, status: BillRowStatus) -> int:
        return sum(c.status is status for c in self.checks)


def _optional_amount(value: object, label: str) -> int | None:
    """An empty cell is None (not recorded), never zero."""
    if not cell_text(value):
        return None
    try:
        return parse_amount(value)
    except ValueError as exc:
        raise ValidationError(f"{label}: {exc}") from exc


def _round_off(value: Any) -> int:
    try:
        return signed_paise(cell_text(value)) or 0
    except ValueError:
        raise ValidationError(tr("finance.bill_importer.round_off_is_not_an_amount", value=cell_text(value))) from None


def validate_bill_rows(rows: Sequence[Mapping[str, Any]], today: date, *, existing: set[tuple[str, str]] = frozenset(),
                       credit_days: Mapping[str, int | None] | None = None,
                       date_format: DateFormat = DateFormat.DAY_FIRST) -> BillReport:  # fmt: skip
    """`existing`: (supplier key, bill number key) already saved; `credit_days`: supplier key -> credit days."""
    if len(rows) > MAX_BILLS:
        raise ValidationError(tr("finance.bill_importer.the_file_has_more_than_bills", MAX_BILLS=MAX_BILLS))
    credit_days = credit_days or {}
    seen: set[tuple[str, str]] = set()
    checks = []
    for raw in rows:
        notes: list[str] = []
        try:
            supplier, number = cell_text(raw.get("supplier")), cell_text(raw.get("bill_number"))
            try:
                bill_date = parse_date(raw.get("bill_date"), date_format)
            except ValueError as exc:
                raise ValidationError(tr("finance.bill_importer.bill_date_2", exc=exc)) from exc
            due_text = cell_text(raw.get("due_date"))
            if due_text:
                try:
                    due = parse_date(raw.get("due_date"), date_format)
                except ValueError as exc:
                    raise ValidationError(tr("finance.bill_importer.due_date_2", exc=exc)) from exc
            else:
                days = credit_days.get(name_key(supplier))
                due = suggested_due_date(bill_date, days)
                notes.append(tr("finance.bill_importer.no_due_date_suggested_from_the", due=due)
                             + (tr("finance.bill_importer.credit_days", days=days) if days is not None else tr("finance.bill_importer.usual_30_days_no_credit_days")))  # fmt: skip
            try:
                amount = parse_amount(raw.get("amount"))
            except ValueError as exc:
                raise ValidationError(tr("finance.bill_importer.amount_2", exc=exc)) from exc
            category = BillCategory.parse(raw.get("category"))
            if category is None:
                category = BillCategory.OTHER
                notes.append(tr("finance.bill_importer.category_is_not_one_of_forqen", value=cell_text(raw.get('category'))))
            taxable, cgst, sgst, igst = (_optional_amount(raw.get(k), label) for k, label in
                                         (("taxable", tr("finance.bill_importer.taxable_value")), ("cgst", tr("finance.bill_importer.cgst")), ("sgst", tr("finance.bill_importer.sgst")), ("igst", tr("finance.bill_importer.igst"))))  # fmt: skip
            draft = BillDraft(supplier, number, bill_date, due, amount, category, cell_text(raw.get("notes")),
                              cell_text(raw.get("supplier_gstin")), taxable, cgst, sgst, igst, _round_off(raw.get("round_off"))).validated(today)  # fmt: skip
        except ValidationError as exc:
            checks.append(BillCheck(int(raw.get("row") or 0), BillRowStatus.ERROR, None, (exc.user_message,)))
            continue
        key = (name_key(draft.supplier_name), name_key(draft.bill_number))
        if key in existing:
            checks.append(BillCheck(int(raw["row"]), BillRowStatus.DUPLICATE, draft, (tr("finance.bill_importer.already_saved_same_supplier_and_bill"),)))
        elif key in seen:
            checks.append(BillCheck(int(raw["row"]), BillRowStatus.DUPLICATE, draft, (tr("finance.bill_importer.repeated_in_this_file"),)))
        else:
            seen.add(key)
            checks.append(BillCheck(int(raw["row"]), BillRowStatus.READY, draft, tuple(notes)))
    return BillReport(tuple(checks))


def template_csv() -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([f.label for f in FIELDS])
    writer.writerow(["EXAMPLE Om Wholesale", "OW-1043", "01/10/2026", "31/10/2026", "47200", "Stock purchases", "Replace these rows", "",
                     "40000", "3600", "3600", "", ""])
    writer.writerow(["EXAMPLE Shree Properties", "RENT-OCT", "01/10/2026", "05/10/2026", "25000", "Rent", "", "", "", "", "", "", ""])
    return out.getvalue()


__all__ = ["FIELDS", "BillCheck", "BillReport", "BillRowStatus", "build_rows", "guess_mapping", "template_csv",
           "validate_bill_rows"]  # fmt: skip
