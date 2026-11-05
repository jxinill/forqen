"""Use cases for invoices and quotations made in Forqen. Viewing needs FINANCE_VIEW; creating, issuing, cancelling and
converting need FINANCE_EDIT; everything is written to the activity log. Calculations: billing.py; tables:
billing_repository.py. An issued invoice is also an ordinary Finance invoice, so receivables, Collections and the cash
forecast include it; like any invoice it is not revenue until a payment is linked."""

from __future__ import annotations

from forqen.i18n import tr


from datetime import date, timedelta
from decimal import Decimal

from forqen.data.parties import CustomerRepository
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.models.money import format_inr, round_half_up
from forqen.services.auth import BusinessContext
from forqen.services.order_entry import NoOrderEntry, OrderEntry

from .billing import (
    BillingDoc,
    DocDraft,
    DocKind,
    DocStatus,
    DocTotals,
    LineDraft,
    compute_totals,
    financial_year_label,
    gst_mode,
)
from .billing_repository import BillingRepository
from .service import DEMO_BLOCK_MESSAGE, FinanceService


class BillingService:
    def __init__(self, finance: FinanceService, order_entry: OrderEntry | None = None) -> None:
        self._finance = finance
        self.order_entry: OrderEntry = order_entry or NoOrderEntry()  # Sales', plugged in by the app factory

    def today(self) -> date:
        return self._finance.today()

    @staticmethod
    def _repo(ctx: BusinessContext) -> BillingRepository:
        return ctx.repository(BillingRepository)

    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    # ------------------------------------------------------------------ reading

    def docs(self, ctx: BusinessContext, kind: DocKind | None = None) -> list[BillingDoc]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).docs(kind)

    def doc(self, ctx: BusinessContext, doc_id: int) -> BillingDoc:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).doc(doc_id)

    def _customer(self, ctx: BusinessContext, draft: DocDraft) -> tuple[int | None, tuple[str, str, str]]:
        repo = ctx.repository(CustomerRepository)
        c = repo.get(draft.customer_id) if draft.customer_id is not None else repo.find(draft.customer_name)
        return (c.id, (c.billing_address, c.state, c.gstin)) if c is not None else (None, ("", "", ""))

    def preview(self, ctx: BusinessContext, draft: DocDraft) -> DocTotals:
        """The totals a draft would have (GST from the business's GSTIN and the customer's state)."""
        ctx.require(Permission.FINANCE_VIEW)
        _, (_, state, _) = self._customer(ctx, draft)
        business = ctx.business
        return compute_totals(draft.lines, gst_mode(business.gstin, business.state, state))

    def due_date(self, ctx: BusinessContext, doc_date: date) -> date:
        return doc_date + timedelta(days=ctx.business.payment_terms_days)

    # ------------------------------------------------------------------ drafts and issuing

    def save_draft(self, ctx: BusinessContext, draft: DocDraft, doc_id: int | None = None) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        clean = draft.validated(self.today())
        customer_id, snapshot = self._customer(ctx, clean)
        clean = DocDraft(clean.kind, clean.customer_name, clean.doc_date, clean.due_date, clean.lines, customer_id, clean.notes, clean.terms,
                         clean.order_id, clean.quotation_id, clean.language)  # fmt: skip
        business = ctx.business
        totals = compute_totals(clean.lines, gst_mode(business.gstin, business.state, snapshot[1]))
        saved = self._repo(ctx).save_draft(doc_id, clean, totals, customer=snapshot, user_id=ctx.principal.user.id)
        self._audit(ctx, "finance.billing_draft", f"Saved a draft {clean.kind.label.lower()} for {clean.customer_name}, "
                    f"{format_inr(totals.total_paise, decimals=2)}.")  # fmt: skip
        return saved

    def _issue(self, ctx: BusinessContext, doc_id: int, status: DocStatus) -> str:
        doc = self._repo(ctx).doc(doc_id)
        if doc.status is DocStatus.DRAFT:
            unpriced = [tr("finance.billing_service.line", line_no=line.line_no, description=line.description[:40]) for line in doc.lines if line.quantity <= 0 or line.rate_paise <= 0]
            if unpriced:
                raise ValidationError(tr("finance.billing_service.every_line_needs_a_quantity_and")
                                      + ", ".join(unpriced) + ".")  # fmt: skip
        business = ctx.business
        fy = financial_year_label(doc.doc_date, business.fy_start_month)
        prefix = business.invoice_prefix if doc.kind is DocKind.INVOICE else business.quotation_prefix
        return self._repo(ctx).issue(doc_id, fy=fy, prefix=prefix, status=status)

    def issue_invoice(self, ctx: BusinessContext, doc_id: int) -> str:
        """Give a draft invoice the next number of its financial year and add it to receivables (one transaction)."""
        ctx.require(Permission.FINANCE_EDIT)
        if self._repo(ctx).data_state().has_demo:
            raise ValidationError(DEMO_BLOCK_MESSAGE)
        if self._repo(ctx).doc(doc_id).kind is not DocKind.INVOICE:
            raise ValidationError(tr("finance.billing_service.that_is_a_quotation_send_it"))
        number = self._issue(ctx, doc_id, DocStatus.ISSUED)
        doc = self._repo(ctx).doc(doc_id)
        self._audit(ctx, "finance.invoice_issued", f"Issued invoice {number} to {doc.customer_name} for {format_inr(doc.total_paise, decimals=2)}.")
        return number

    def send_quotation(self, ctx: BusinessContext, doc_id: int) -> str:
        ctx.require(Permission.FINANCE_EDIT)
        if self._repo(ctx).doc(doc_id).kind is not DocKind.QUOTATION:
            raise ValidationError(tr("finance.billing_service.that_is_an_invoice_issue_it"))
        number = self._issue(ctx, doc_id, DocStatus.SENT)
        self._audit(ctx, "finance.quotation_sent", f"Quotation {number} marked as sent.")
        return number

    def set_quotation_status(self, ctx: BusinessContext, doc_id: int, status: DocStatus) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        doc = self._repo(ctx).doc(doc_id)
        if doc.kind is not DocKind.QUOTATION or doc.status is not DocStatus.SENT or status not in (DocStatus.ACCEPTED, DocStatus.DECLINED):
            raise ValidationError(tr("finance.billing_service.a_sent_quotation_can_be_marked"))
        if doc.due_date < self.today() and status is DocStatus.ACCEPTED:
            raise ValidationError(tr("finance.billing_service.this_quotation_has_expired_make_a"))
        self._repo(ctx).set_status(doc_id, status)
        self._audit(ctx, "finance.quotation_status", f"Quotation {doc.number} marked as {status.label.lower()}.")

    def cancel_invoice(self, ctx: BusinessContext, doc_id: int, reason: str) -> None:
        """Cancel an issued invoice: it keeps its number and shows Cancelled; it leaves receivables. A reason is required."""
        ctx.require(Permission.FINANCE_EDIT)
        reason = " ".join((reason or "").split())
        if len(reason) < 3:
            raise ValidationError(tr("finance.billing_service.give_the_reason_for_cancelling"))
        doc = self._repo(ctx).doc(doc_id)
        self._repo(ctx).cancel_invoice(doc_id, reason[:300])
        self._audit(ctx, "finance.invoice_cancelled", f"Cancelled invoice {doc.number}: {reason[:300]}")

    # ------------------------------------------------------------------ converting a quotation

    def convert_to_invoice(self, ctx: BusinessContext, quotation_id: int) -> int:
        """An accepted quotation becomes an issued invoice dated today (due by the payment terms), linked both ways."""
        ctx.require(Permission.FINANCE_EDIT)
        quote = self._accepted(ctx, quotation_id)
        today = self.today()
        lines = tuple(LineDraft(line.description, line.quantity, line.rate_paise, line.discount_paise, line.gst_rate, line.hsn_sac, line.unit,
                                line.product_id) for line in quote.lines)  # fmt: skip
        draft = DocDraft(DocKind.INVOICE, quote.customer_name, today, self.due_date(ctx, today), lines, quote.customer_id, quote.notes,
                         quote.terms, quotation_id=quote.id, language=quote.language)  # fmt: skip
        invoice_id = self.save_draft(ctx, draft)
        number = self.issue_invoice(ctx, invoice_id)
        self._repo(ctx).set_converted(quote.id, "invoice", invoice_id)
        self._audit(ctx, "finance.quotation_converted", f"Quotation {quote.number} became invoice {number}.")
        return invoice_id

    def convert_to_order(self, ctx: BusinessContext, quotation_id: int) -> int:
        """An accepted quotation becomes a sales order (through Sales, with its own checks), linked to the quotation. Each
        line's unit price is its taxable amount per unit (after any discount; GST is not part of a sales order)."""
        ctx.require(Permission.FINANCE_EDIT)
        quote = self._accepted(ctx, quotation_id)
        lines = [(line.description, line.quantity, int(round_half_up(Decimal(line.taxable_paise) / line.quantity))) for line in quote.lines]
        order_id = self.order_entry.create_order(ctx, customer=quote.customer_name, order_date=self.today(), reference=quote.number or "",
                                                 lines=lines)  # fmt: skip
        self._repo(ctx).set_converted(quote.id, "order", order_id)
        self._audit(ctx, "finance.quotation_converted", f"Quotation {quote.number} became a sales order.")
        return order_id

    def _accepted(self, ctx: BusinessContext, quotation_id: int) -> BillingDoc:
        quote = self._repo(ctx).doc(quotation_id)
        if quote.kind is not DocKind.QUOTATION:
            raise NotFoundError(tr("finance.billing_service.that_quotation_was_not_found"))
        if quote.status is not DocStatus.ACCEPTED:
            raise ValidationError(tr("finance.billing_service.only_an_accepted_quotation_can_be"))
        if quote.converted_id is not None:
            raise ValidationError(tr("finance.billing_service.this_quotation_was_already_converted_into", value=tr("finance.billing_service.an_invoice") if quote.converted_kind == 'invoice' else tr("finance.billing_service.a_sales_order")))
        return quote


__all__ = ["BillingService"]
