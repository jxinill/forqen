"""Invoices and quotations made in Forqen: models and pure calculations (integer paise, Decimal quantities and rates,
ROUND_HALF_UP).

* Each line: amount = quantity x rate (rounded to the paisa), taxable = amount - discount, then GST on the taxable
  amount at the line's rate. With CGST and SGST each half is rounded separately; IGST is rounded once.
* GST applies only when the business has a GSTIN: CGST and SGST when the customer is in the business's state (or has
  no state), IGST otherwise. Forqen calculates tax for convenience and never claims compliance (TAX_NOTE).
* Numbers: PREFIX/2026-27/0001, sequential per financial year with no gaps, given only when a document is issued
  (drafts have none). Invoices are never deleted; a cancelled invoice keeps its number.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.models.money import round_half_up

TAX_NOTE = ("Forqen calculates tax for your convenience. Please confirm with your CA. Businesses above the government's "
            "e-invoicing turnover limit must issue invoices through the official e-invoice portal.")  # fmt: skip
GST_RATES = (Decimal(0), Decimal("0.25"), Decimal(3), Decimal(5), Decimal(12), Decimal(18), Decimal(28))
MAX_LINES = 100
DESCRIPTION_MAX = 200


class DocKind(StrEnum):
    INVOICE = "invoice"
    QUOTATION = "quotation"

    @property
    def label(self) -> str:
        return {"invoice": "Invoice", "quotation": "Quotation"}[self.value]


class DocStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"  # invoices
    CANCELLED = "cancelled"  # invoices
    SENT = "sent"  # quotations
    ACCEPTED = "accepted"
    DECLINED = "declined"

    @property
    def label(self) -> str:
        return {"draft": "Draft", "issued": "Issued", "cancelled": "Cancelled", "sent": "Sent", "accepted": "Accepted",
                "declined": "Declined"}[self.value]  # fmt: skip


class GstMode(StrEnum):
    NONE = "none"
    INTRA = "intra"  # CGST + SGST
    INTER = "inter"  # IGST

    @property
    def label(self) -> str:
        return {"none": "No GST", "intra": "CGST + SGST (same state)", "inter": "IGST (other state)"}[self.value]


def gst_mode(business_gstin: str, business_state: str, customer_state: str) -> GstMode:
    if not business_gstin:
        return GstMode.NONE
    return GstMode.INTER if customer_state and business_state and customer_state != business_state else GstMode.INTRA


def financial_year_label(day: date, fy_start_month: int = 4) -> str:
    """'2026-27' for 30 Oct 2026 with an April start."""
    start = day.year if day.month >= fy_start_month else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}" if fy_start_month != 1 else str(start)


def document_number(prefix: str, fy: str, seq: int) -> str:
    return f"{prefix}/{fy}/{seq:04d}"


def parse_decimal(value: object, label: str) -> Decimal:
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(f"{label} must be a number.") from exc
    if not number.is_finite():
        raise ValidationError(f"{label} must be a number.")
    return number


@dataclass(frozen=True)
class LineDraft:
    description: str
    quantity: Decimal
    rate_paise: int
    discount_paise: int = 0
    gst_rate: Decimal = Decimal(0)
    hsn_sac: str = ""
    unit: str = ""
    product_id: int | None = None

    def validated(self, n: int) -> LineDraft:
        text = " ".join((self.description or "").split())
        if not text:
            raise ValidationError(f"Line {n}: add a product or description.")
        if len(text) > DESCRIPTION_MAX:
            raise ValidationError(f"Line {n}: the description can be at most {DESCRIPTION_MAX} characters.")
        qty = parse_decimal(self.quantity, f"Line {n}: quantity")
        if qty <= 0 or qty.as_tuple().exponent < -3:
            raise ValidationError(f"Line {n}: quantity must be more than zero, with at most 3 decimals.")
        if not isinstance(self.rate_paise, int) or self.rate_paise < 0:
            raise ValidationError(f"Line {n}: the rate cannot be negative.")
        rate = parse_decimal(self.gst_rate, f"Line {n}: GST rate")
        if rate not in GST_RATES:
            raise ValidationError(f"Line {n}: GST rate must be one of " + ", ".join(f"{r.normalize():f}%" for r in GST_RATES) + ".")
        amount = int(round_half_up(qty * self.rate_paise))
        if not 0 <= self.discount_paise <= amount:
            raise ValidationError(f"Line {n}: the discount must be between zero and the line amount.")
        code = "".join((self.hsn_sac or "").split())
        if code and not (code.isdigit() and 4 <= len(code) <= 8):
            raise ValidationError(f"Line {n}: an HSN or SAC code has 4 to 8 digits.")
        return LineDraft(text, qty, self.rate_paise, self.discount_paise, rate, code, " ".join((self.unit or "").split())[:20], self.product_id)


@dataclass(frozen=True)
class LineTotals:
    line: LineDraft
    amount_paise: int
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int

    @property
    def total_paise(self) -> int:
        return self.taxable_paise + self.cgst_paise + self.sgst_paise + self.igst_paise


@dataclass(frozen=True)
class DocTotals:
    lines: tuple[LineTotals, ...]
    mode: GstMode

    @property
    def subtotal_paise(self) -> int:
        return sum(t.amount_paise for t in self.lines)

    @property
    def discount_paise(self) -> int:
        return sum(t.line.discount_paise for t in self.lines)

    @property
    def taxable_paise(self) -> int:
        return sum(t.taxable_paise for t in self.lines)

    @property
    def cgst_paise(self) -> int:
        return sum(t.cgst_paise for t in self.lines)

    @property
    def sgst_paise(self) -> int:
        return sum(t.sgst_paise for t in self.lines)

    @property
    def igst_paise(self) -> int:
        return sum(t.igst_paise for t in self.lines)

    @property
    def total_paise(self) -> int:
        return sum(t.total_paise for t in self.lines)

    def tax_by_rate(self) -> list[tuple[Decimal, int, int, int, int]]:
        """(GST rate, taxable, CGST, SGST, IGST) for each rate used, for the tax breakdown."""
        out: dict[Decimal, list[int]] = {}
        for t in self.lines:
            row = out.setdefault(t.line.gst_rate, [0, 0, 0, 0])
            for i, v in enumerate((t.taxable_paise, t.cgst_paise, t.sgst_paise, t.igst_paise)):
                row[i] += v
        return [(rate, *values) for rate, values in sorted(out.items())]


def compute_totals(lines: Sequence[LineDraft], mode: GstMode) -> DocTotals:
    if not lines:
        raise ValidationError("Add at least one line.")
    if len(lines) > MAX_LINES:
        raise ValidationError(f"A document can have at most {MAX_LINES} lines.")
    out = []
    for n, raw in enumerate(lines, start=1):
        line = raw.validated(n)
        amount = int(round_half_up(line.quantity * line.rate_paise))
        taxable = amount - line.discount_paise
        cgst = sgst = igst = 0
        if mode is GstMode.INTRA:
            cgst = sgst = int(round_half_up(Decimal(taxable) * line.gst_rate / 200))
        elif mode is GstMode.INTER:
            igst = int(round_half_up(Decimal(taxable) * line.gst_rate / 100))
        out.append(LineTotals(line, amount, taxable, cgst, sgst, igst))
    return DocTotals(tuple(out), mode)


@dataclass(frozen=True)
class DocDraft:
    kind: DocKind
    customer_name: str
    doc_date: date
    due_date: date  # an invoice's due date, a quotation's valid-until date
    lines: tuple[LineDraft, ...]
    customer_id: int | None = None
    notes: str = ""
    terms: str = ""
    order_id: int | None = None
    quotation_id: int | None = None

    def validated(self, today: date) -> DocDraft:
        name = " ".join((self.customer_name or "").split())
        if not name:
            raise ValidationError("Choose the customer.")
        if self.doc_date > today:
            raise ValidationError(f"The {self.kind.label.lower()} date cannot be in the future.")
        if self.due_date < self.doc_date:
            raise ValidationError("The due date cannot be before the invoice date." if self.kind is DocKind.INVOICE
                                  else "The quotation cannot be valid until a date before it was made.")  # fmt: skip
        return DocDraft(self.kind, name, self.doc_date, self.due_date, tuple(self.lines), self.customer_id, (self.notes or "").strip()[:500],
                        (self.terms or "").strip()[:500], self.order_id, self.quotation_id)  # fmt: skip


@dataclass(frozen=True)
class BillingLine:
    line_no: int
    description: str
    hsn_sac: str
    quantity: Decimal
    unit: str
    rate_paise: int
    discount_paise: int
    gst_rate: Decimal
    amount_paise: int
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    total_paise: int
    product_id: int | None = None


@dataclass(frozen=True)
class BillingDoc:
    id: int
    kind: DocKind
    status: DocStatus
    number: str | None
    financial_year: str | None
    customer_id: int | None
    customer_name: str
    customer_address: str
    customer_state: str
    customer_gstin: str
    doc_date: date
    due_date: date
    gst_mode: GstMode
    subtotal_paise: int
    discount_paise: int
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    total_paise: int
    notes: str
    terms: str
    cancel_reason: str
    finance_invoice_id: int | None
    order_id: int | None
    quotation_id: int | None
    converted_kind: str
    converted_id: int | None
    lines: tuple[BillingLine, ...] = field(default=())

    def display_status(self, today: date) -> str:
        if self.kind is DocKind.QUOTATION and self.status in (DocStatus.DRAFT, DocStatus.SENT) and self.due_date < today:
            return "Expired"
        return self.status.label

    @property
    def title(self) -> str:
        return f"{self.kind.label} {self.number}" if self.number else f"Draft {self.kind.label.lower()}"


__all__ = ["DESCRIPTION_MAX", "GST_RATES", "MAX_LINES", "TAX_NOTE", "BillingDoc", "BillingLine", "DocDraft", "DocKind", "DocStatus",
           "DocTotals", "GstMode", "LineDraft", "LineTotals", "compute_totals", "document_number", "financial_year_label", "gst_mode",
           "parse_decimal"]  # fmt: skip
