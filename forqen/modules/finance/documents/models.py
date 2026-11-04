"""Document ingestion data model. Missing values stay None (never silently zero)."""

from __future__ import annotations

from forqen.i18n import tr

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..models import TransactionType


class DocumentType(StrEnum):
    BANK_STATEMENT = "bank_statement"
    TRANSACTION_EXPORT = "transaction_export"
    PROFIT_AND_LOSS = "profit_and_loss"
    EXPENSE_REPORT = "expense_report"
    SALES_REPORT = "sales_report"
    OTHER = "other"
    TALLY_EXPORT = "tally_export"  # a file imported from Tally; never offered for choosing
    SUPPLIER_BILL = "supplier_bill"  # a bill photo kept with a purchase; never offered as a type to import

    @property
    def label(self) -> str:
        return {
            "bank_statement": tr("finance.documents.models.bank_statement"), "transaction_export": tr("finance.documents.models.transaction_export"),
            "profit_and_loss": tr("finance.documents.models.profit_and_loss_statement"), "expense_report": tr("finance.documents.models.expense_report"),
            "sales_report": tr("finance.documents.models.sales_report"), "other": tr("finance.documents.models.other_financial_document"), "tally_export": tr("finance.documents.models.tally_export"), "supplier_bill": tr("finance.documents.models.supplier_bill_photo"),
        }[self.value]  # fmt: skip

    @property
    def has_transactions(self) -> bool:
        """Whether rows are individual business events that can be imported as transactions."""
        return self not in (DocumentType.TALLY_EXPORT, DocumentType.PROFIT_AND_LOSS, DocumentType.OTHER, DocumentType.SUPPLIER_BILL)


class Direction(StrEnum):
    IN = "in"
    OUT = "out"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return {"in": tr("finance.documents.models.money_in"), "out": tr("finance.documents.models.money_out"), "unknown": tr("finance.documents.models.unclear")}[self.value]

    @classmethod
    def from_label(cls, text: str) -> Direction:
        for d in cls:
            if text in (d.value, d.label):
                return d
        return cls.UNKNOWN


class Reconciliation(StrEnum):
    MATCHED = "matched"
    MISMATCH = "mismatch"
    NOT_POSSIBLE = "not_possible"

    @property
    def label(self) -> str:
        return {"matched": tr("finance.documents.models.balances_reconcile"), "mismatch": tr("finance.documents.models.balances_do_not_reconcile"),
                "not_possible": tr("finance.documents.models.cannot_check_balances")}[self.value]  # fmt: skip


@dataclass
class ExtractedRecord:
    ref: str  # where it came from: "Row 5", "Page 1, line 12"
    date_text: str
    description: str  # exactly as in the document
    amount: Decimal | None  # always positive; direction says which way
    direction: Direction
    balance: Decimal | None = None
    currency: str | None = None
    category: str = ""
    counterparty: str = ""
    reference: str = ""
    stated_type: TransactionType | None = None  # explicit type column in the document (e.g. a Forqen export)
    flags: list[str] = field(default_factory=list)
    is_balance_row: bool = False
    ai_extracted: bool = False


@dataclass(frozen=True)
class ReportedFigure:
    """A total reported in a summary document (e.g. a P&L). Not a transaction; not reconciled."""

    label: str
    amount: Decimal
    line: str


@dataclass
class ExtractedDocument:
    file_name: str
    sha256: str
    size_bytes: int
    extension: str
    doc_type: DocumentType
    type_confidence: str  # high | medium | low
    type_reasons: list[str]
    method: str  # "table" | "pdf_text" | "ai"
    records: list[ExtractedRecord] = field(default_factory=list)
    reported: list[ReportedFigure] = field(default_factory=list)
    currency: str | None = None
    currency_source: str = ""
    period_start: date | None = None
    period_end: date | None = None
    period_source: str = ""
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    warnings: list[str] = field(default_factory=list)
    page_count: int | None = None
    text_excerpt: str = ""  # first part of the document text, kept in memory for optional AI interpretation
    column_mapping: dict[str, str | None] = field(default_factory=dict)
    columns: list[str] = field(default_factory=list)

    @property
    def transaction_records(self) -> list[ExtractedRecord]:
        return [r for r in self.records if not r.is_balance_row]

    @property
    def total_in(self) -> Decimal:
        return sum((r.amount for r in self.transaction_records if r.amount and r.direction is Direction.IN), Decimal(0))

    @property
    def total_out(self) -> Decimal:
        return sum((r.amount for r in self.transaction_records if r.amount and r.direction is Direction.OUT), Decimal(0))
