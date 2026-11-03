"""Finance AI use cases. Every method takes a BusinessContext and checks permissions first."""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from forqen.data.parties import CustomerRepository, SupplierRepository
from forqen.models.parties import name_key
from forqen.errors import NotFoundError, PossibleDuplicate, ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.followup_tasks import FollowUpTasks, NoFollowUpTasks
from forqen.services.read_cache import cached

from .calculations import (
    CategoryRow,
    InvoiceView,
    MonthlyRow,
    ReceivablesSummary,
    Totals,
    TransactionFilter,
    compute_totals,
    expense_breakdown,
    filter_transactions,
    invoice_view,
    monthly_trend,
    receivables_summary,
)
from .bill_importer import BillReport, BillRowStatus
from .bills import (BillDraft, BillPayment, BillView, PayablesSummary, bill_view, payables_summary,
                    suggested_due_date)
from .followups import (CollectionRow, FollowUp, FollowUpDraft, PaymentBehaviour, collection_list,
                        payment_behaviour)
from .importer import (ExistingRecords, ImportPlan, ParseOptions, PlannedRow, RowStatus, ValidationReport, build_plan,
                       validate_rows)
from .insights import Insight, InsightEngine, InsightInput, RuleBasedInsightEngine
from .receipts import LinkSuggestion, suggest_links
from .models import (
    CATEGORY_MAX_LENGTH,
    DEFAULT_CATEGORY,
    FinanceDataState,
    TransactionType,
    clean_text,
    ImportBatch,
    ImportResult,
    InvoiceDraft,
    Payment,
    PaymentDraft,
    Transaction,
    TransactionSource,
    transaction_fingerprint,
)
from .money import format_inr
from .repository import FinanceRepository

DEMO_BLOCK_MESSAGE = (
    lt("finance.service.this_business_has_demo_data_loaded")
)


@dataclass(frozen=True)
class FinanceOverview:
    state: FinanceDataState
    flt: TransactionFilter
    totals: Totals
    monthly: list[MonthlyRow]
    categories: list[CategoryRow]
    receivables: ReceivablesSummary
    insights: list[Insight]
    all_categories: list[str]
    date_bounds: tuple[date, date] | None
    today: date


class FinanceService:
    def __init__(
        self,
        insight_engine: InsightEngine | None = None,
        clock: Callable[[], date] = date.today,
        followup_tasks: FollowUpTasks | None = None,
    ) -> None:
        self._insights = insight_engine or RuleBasedInsightEngine()
        self._clock = clock
        self.followup_tasks: FollowUpTasks = followup_tasks or NoFollowUpTasks()  # Admin's, plugged in by the app factory

    def today(self) -> date:
        return self._clock()

    @staticmethod
    def _repo(ctx: BusinessContext) -> FinanceRepository:
        return ctx.repository(FinanceRepository)

    def _audit(self, ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    def _require_edit_without_demo(self, ctx: BusinessContext) -> FinanceRepository:
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        if repo.data_state().has_demo:
            raise ValidationError(DEMO_BLOCK_MESSAGE)
        return repo

    # ------------------------------------------------------------------ reads

    def data_state(self, ctx: BusinessContext) -> FinanceDataState:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).data_state()

    def transactions(self, ctx: BusinessContext) -> list[Transaction]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._all_transactions(ctx)

    def _all_transactions(self, ctx: BusinessContext) -> list[Transaction]:
        # Reused inside one assistant tool run or answer (forqen.services.read_cache); a fresh read everywhere else.
        # Transactions are frozen; the list is copied so a caller cannot change what the next caller gets.
        return list(cached(("finance.transactions", ctx.business.id), lambda: self._repo(ctx).list_transactions()))

    def invoices(self, ctx: BusinessContext) -> list[InvoiceView]:
        ctx.require(Permission.FINANCE_VIEW)
        today = self.today()
        return [invoice_view(i, today) for i in self._repo(ctx).list_invoices()]

    # ------------------------------------------------------------------ supplier bills (payables)

    def bills(self, ctx: BusinessContext) -> list[BillView]:
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        payments = repo.list_bill_payments()
        today = self.today()
        return [bill_view(b, payments.get(b.id, []), today) for b in repo.list_bills()]

    def bill_payments(self, ctx: BusinessContext) -> dict[int, list[BillPayment]]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_bill_payments()

    def payables(self, ctx: BusinessContext) -> PayablesSummary:
        """What the business owes suppliers as of today (bills.py: payables_summary)."""
        return payables_summary(self.bills(ctx), self.today())

    def payables_at(self, ctx: BusinessContext, day: date) -> PayablesSummary:
        """What was owed to suppliers at the end of `day`: bills dated up to that day, payments dated up to that day."""
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        payments = repo.list_bill_payments()
        views = [bill_view(b, [p for p in payments.get(b.id, []) if p.payment_date <= day], day) for b in repo.list_bills()
                 if b.bill_date <= day]  # fmt: skip
        return payables_summary(views, day)

    def receivables_at(self, ctx: BusinessContext, day: date) -> ReceivablesSummary:
        """What customers owed at the end of `day`: invoices issued up to that day, payments dated up to that day."""
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        payments = repo.list_all_payments()
        return receivables_summary([invoice_view(replace(i, paid_paise=sum(p.amount_paise for p in payments.get(i.id, [])
                                                                          if p.payment_date <= day)), day)
                                    for i in repo.list_invoices() if i.issue_date <= day])  # fmt: skip

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        ctx.require(Permission.FINANCE_VIEW)
        supplier = ctx.repository(SupplierRepository).find(supplier_name) if supplier_name.strip() else None
        return suggested_due_date(bill_date, supplier.credit_days if supplier else None)

    def bill_import_context(self, ctx: BusinessContext) -> tuple[set[tuple[str, str]], dict[str, int | None]]:
        """Saved (supplier, bill number) keys and each supplier's credit days, for validating an import."""
        ctx.require(Permission.FINANCE_EDIT)
        return self._repo(ctx).bill_keys(), {name_key(s.name): s.credit_days for s in ctx.repository(SupplierRepository).list()}

    def add_bill(self, ctx: BusinessContext, draft: BillDraft, *, source: str = "manual", purchase_id: int | None = None) -> int:
        """One supplier bill. A bill is not an expense: profit is unchanged until a payment is linked or recorded."""
        ctx.require(Permission.FINANCE_EDIT)
        clean = draft.validated(self.today())
        [bill_id] = self._repo(ctx).insert_bills([clean], user_id=ctx.principal.user.id, source=source, purchase_id=purchase_id)
        self._audit(ctx, "finance.bill_added", f"Added bill {clean.bill_number} from {clean.supplier_name} for "
                    f"{format_inr(clean.amount_paise, decimals=2)}, due {clean.due_date:%d %b %Y}"
                    + (" (stock purchase on credit)." if source == "purchase" else "."))  # fmt: skip
        return bill_id

    def import_bills(self, ctx: BusinessContext, report: BillReport, *, source_name: str) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        drafts = report.ready
        if not drafts:
            raise ValidationError(tr("finance.service.there_are_no_new_bills_to"))
        self._repo(ctx).insert_bills(drafts, user_id=ctx.principal.user.id, source=f"import: {source_name}"[:120])
        skipped = report.count(BillRowStatus.DUPLICATE)
        self._audit(ctx, "finance.bills_imported", f"Imported {len(drafts)} bills from {source_name}"
                    + (f"; skipped {skipped} duplicate(s)." if skipped else "."))  # fmt: skip
        return len(drafts)

    def _bill(self, ctx: BusinessContext, bill_id: int) -> BillView:
        found = next((v for v in self.bills(ctx) if v.bill.id == bill_id), None)
        if found is None:
            raise NotFoundError(tr("finance.service.bill_not_found"))
        return found

    def record_bill_payment(self, ctx: BusinessContext, bill_id: int, *, amount_paise: int, payment_date: date, note: str = "") -> int:
        """Money paid on a bill that is not (or not yet) in the imported bank records, recorded by hand."""
        ctx.require(Permission.FINANCE_EDIT)
        view = self._bill(ctx, bill_id)
        if amount_paise <= 0:
            raise ValidationError(tr("finance.service.amount_must_be_more_than_zero"))
        if payment_date > self.today():
            raise ValidationError(tr("finance.service.a_payment_cannot_be_dated_in"))
        payment_id = self._repo(ctx).add_bill_payment(bill_id, amount_paise=amount_paise, payment_date=payment_date,
                                                      note=(note or "").strip()[:200], transaction_id=None,
                                                      user_id=ctx.principal.user.id)  # fmt: skip
        self._audit(ctx, "finance.bill_payment", f"Recorded a payment of {format_inr(amount_paise, decimals=2)} on bill "
                    f"{view.bill.bill_number} from {view.bill.supplier_name}.")  # fmt: skip
        return payment_id

    def linkable_transactions(self, ctx: BusinessContext, bill_id: int) -> list[tuple[Transaction, int]]:
        """Money-out transactions with some amount not yet linked to a bill, as (transaction, free paise), the closest in
        amount to what is still due first."""
        ctx.require(Permission.FINANCE_VIEW)
        view = self._bill(ctx, bill_id)
        linked = self._repo(ctx).linked_by_transaction()
        out = [(t, t.amount_paise - linked.get(t.id, 0)) for t in self._all_transactions(ctx)
               if t.txn_type.cash_direction == "out" and t.amount_paise - linked.get(t.id, 0) > 0
               and t.date >= view.bill.bill_date]  # fmt: skip
        return sorted(out, key=lambda pair: (abs(pair[1] - view.outstanding_paise), pair[0].date))

    def link_bill_transaction(self, ctx: BusinessContext, bill_id: int, transaction_id: int, amount_paise: int | None = None) -> int:
        """Mark a bill as paid (fully or partly) by an expense transaction. The amount is at most what is still due on
        the bill and at most the part of the transaction not yet linked to any bill, so money is never counted twice."""
        ctx.require(Permission.FINANCE_EDIT)
        view = self._bill(ctx, bill_id)
        txn = next((t for t in self._all_transactions(ctx) if t.id == transaction_id), None)
        if txn is None:
            raise NotFoundError(tr("finance.service.transaction_not_found"))
        if txn.txn_type.cash_direction != "out":
            raise ValidationError(tr("finance.service.only_money_paid_out_an_expense"))
        free = txn.amount_paise - self._repo(ctx).linked_by_transaction().get(txn.id, 0)
        amount = min(view.outstanding_paise, free) if amount_paise is None else amount_paise
        if amount <= 0:
            raise ValidationError(tr("finance.service.nothing_is_left_to_link_the"))
        payment_id = self._repo(ctx).add_bill_payment(bill_id, amount_paise=amount, payment_date=txn.date, note=txn.description[:200],
                                                      transaction_id=txn.id, user_id=ctx.principal.user.id)  # fmt: skip
        self._audit(ctx, "finance.bill_linked", f"Linked {format_inr(amount, decimals=2)} of the {txn.date:%d %b %Y} transaction "
                    f"to bill {view.bill.bill_number} from {view.bill.supplier_name}.")  # fmt: skip
        return payment_id

    def insert_demo_bills(self, ctx: BusinessContext, bills, credit_days: dict[str, int]) -> int:
        """DEMO DATA bills (forqen/demo/bills.py): each paid one linked in full to the demo expense transaction that paid
        it, so no figure changes. Returns how many bills were saved."""
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        drafts = [b.draft.validated(self.today()) for b in bills]
        ids = repo.insert_bills(drafts, user_id=ctx.principal.user.id, source="demo", is_demo=True)
        dates = {t.id: t.date for t in self._all_transactions(ctx)}
        repo.insert_demo_bill_payments([(bill_id, dates[bill.transaction_id], draft.amount_paise, bill.transaction_id)
                                        for bill_id, bill, draft in zip(ids, bills, drafts, strict=True)
                                        if bill.transaction_id is not None])  # fmt: skip
        suppliers = ctx.repository(SupplierRepository)
        for name, days in credit_days.items():
            if (supplier := suppliers.find(name)) is not None:
                suppliers.set_credit_days(supplier.id, days)
        return len(ids)

    # ------------------------------------------------------------------ suggested payment links

    def link_suggestions(self, ctx: BusinessContext) -> list[LinkSuggestion]:
        """Transactions whose description names an open invoice or bill of this business, for no more than is still due
        (receipts.py). Suggestions only: nothing is linked until the owner says so."""
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        return suggest_links(self._all_transactions(ctx), self.invoices(ctx), self.bills(ctx),
                             invoice_linked=repo.invoice_linked_transactions(), bill_linked=repo.linked_by_transaction(),
                             dismissed=repo.link_dismissals())  # fmt: skip

    def accept_link(self, ctx: BusinessContext, kind: str, transaction_id: int, target_id: int) -> None:
        """Link a suggested transaction to its invoice or bill, with the usual checks (never more than is due, the same
        money never counted twice)."""
        ctx.require(Permission.FINANCE_EDIT)
        suggestion = next((s for s in self.link_suggestions(ctx) if (s.kind, s.transaction.id, s.target_id) == (kind, transaction_id, target_id)), None)
        if suggestion is None:
            raise ValidationError(tr("finance.service.that_suggestion_no_longer_applies_the"))
        if kind == "invoice":
            self._repo(ctx).link_receipt(target_id, transaction_id)
            self._audit(ctx, "finance.receipt_linked", f"Linked {format_inr(suggestion.amount_paise, decimals=2)} received on "
                        f"{suggestion.transaction.date:%d %b %Y} to invoice {suggestion.number} ({suggestion.party}).")  # fmt: skip
        else:
            self.link_bill_transaction(ctx, target_id, transaction_id, suggestion.amount_paise)

    def dismiss_link(self, ctx: BusinessContext, kind: str, transaction_id: int, target_id: int) -> None:
        """"Not this one": the suggestion is not shown again."""
        ctx.require(Permission.FINANCE_EDIT)
        if kind not in ("invoice", "bill"):
            raise ValidationError(tr("finance.service.unknown_kind_of_link"))
        self._repo(ctx).dismiss_link(kind, transaction_id, target_id, ctx.principal.user.id)
        self._audit(ctx, "finance.link_dismissed", f"Rejected a suggested link of a transaction to {kind} #{target_id}.")

    def delete_bill_payment(self, ctx: BusinessContext, payment_id: int) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        if not self._repo(ctx).delete_bill_payment(payment_id):
            raise NotFoundError(tr("finance.service.that_payment_no_longer_exists"))
        self._audit(ctx, "finance.bill_payment_removed", "Removed a payment or transaction link from a bill.")

    # ------------------------------------------------------------------ collections

    def followups(self, ctx: BusinessContext) -> list[FollowUp]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_followups()

    def collections(self, ctx: BusinessContext) -> list[CollectionRow]:
        """Customers with overdue invoices, ranked (forqen/modules/finance/followups.py: RANKING_RULE)."""
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        today = self.today()
        return collection_list([invoice_view(i, today) for i in repo.list_invoices()], repo.list_all_payments(),
                               repo.list_followups(), today)  # fmt: skip

    def payment_behaviour(self, ctx: BusinessContext) -> list[PaymentBehaviour]:
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        today = self.today()
        return payment_behaviour([invoice_view(i, today) for i in repo.list_invoices()], repo.list_all_payments())

    def record_followup(self, ctx: BusinessContext, draft: FollowUpDraft) -> int:
        """A call, visit, other contact or a reminder opened in WhatsApp. The note is free text: it is kept for the
        business only, never sent to an AI provider and not written into the activity log."""
        ctx.require(Permission.FINANCE_EDIT)
        clean = draft.validated(self.today())
        followup_id = self._repo(ctx).add_followup(clean, user_id=ctx.principal.user.id)
        promise = tr("finance.service.promised_to_pay_by", promised_date=clean.promised_date) if clean.promised_date else ""
        self._audit(ctx, "finance.followup", f"Recorded a follow-up with {clean.customer_name}: {clean.kind.label}{promise}.")
        return followup_id

    def update_followup(self, ctx: BusinessContext, followup_id: int, *, sent: bool, promised_date: date | None,
                        note: str | None = None) -> None:  # fmt: skip
        """Mark a reminder as sent and/or record a promised payment date."""
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        current = next((f for f in repo.list_followups() if f.id == followup_id), None)
        if current is None:
            raise NotFoundError(tr("finance.service.that_follow_up_no_longer_exists"))
        updated = FollowUpDraft(current.customer_name, current.kind, current.followup_date,
                                current.note if note is None else note, promised_date, current.customer_id,
                                current.invoice_id, sent).validated(self.today())  # fmt: skip
        repo.update_followup(followup_id, sent=updated.sent, promised_date=updated.promised_date, note=updated.note)
        changes = [tr("finance.service.marked_the_whatsapp_reminder_as_sent")] if sent and not current.sent else []
        if promised_date and promised_date != current.promised_date:
            changes.append(tr("finance.service.promised_to_pay_by_2", promised_date=promised_date))
        if changes:
            self._audit(ctx, "finance.followup_updated", f"Follow-up with {current.customer_name}: {'; '.join(changes)}.")

    def create_followup_task(self, ctx: BusinessContext, row: CollectionRow) -> int:
        """An Admin task to chase this customer, through the follow-up task port (Admin checks its own permissions)."""
        ctx.require(Permission.FINANCE_EDIT)
        numbers = ", ".join(i.invoice_number for i in row.invoices)
        notes = (tr("finance.service.overdue_on_invoice_s_the_oldest", overdue_paise=format_inr(row.overdue_paise, decimals=2 if row.overdue_paise % 100 else 0), numbers=numbers, days_overdue=row.oldest.days_overdue))  # fmt: skip
        task_id = self.followup_tasks.create_followup_task(ctx, title=tr("finance.service.follow_up_payment_from", customer_name=row.customer_name), notes=notes,
                                                          due_date=self.today(), customer_id=row.customer_id)  # fmt: skip
        self._audit(ctx, "finance.followup_task", f"Created a follow-up task for {row.customer_name}.")
        return task_id

    def payments(self, ctx: BusinessContext, invoice_id: int) -> list[Payment]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_payments(invoice_id)

    def payments_by_invoice(self, ctx: BusinessContext) -> dict[int, list[Payment]]:
        """Every payment, by invoice id (one query for all invoices)."""
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_all_payments()

    def import_batches(self, ctx: BusinessContext) -> list[ImportBatch]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list_batches()

    def filter_options(self, ctx: BusinessContext) -> tuple[tuple[date, date] | None, list[str]]:
        """Date bounds and categories of all saved transactions, for building filter controls."""
        txns = self.transactions(ctx)
        if not txns:
            return None, []
        return (min(t.date for t in txns), max(t.date for t in txns)), sorted({t.category for t in txns})

    def overview(self, ctx: BusinessContext, flt: TransactionFilter | None = None) -> FinanceOverview:
        ctx.require(Permission.FINANCE_VIEW)
        flt = flt or TransactionFilter()
        repo = self._repo(ctx)
        today = self.today()
        all_txns = self._all_transactions(ctx)
        selected = filter_transactions(all_txns, flt)

        totals = compute_totals(selected)
        monthly = monthly_trend(selected)
        categories = expense_breakdown(selected)
        receivables = receivables_summary([invoice_view(i, today) for i in repo.list_invoices()])
        insights = self._insights.generate(InsightInput(totals, monthly, categories, receivables, today))
        bounds = (min(t.date for t in all_txns), max(t.date for t in all_txns)) if all_txns else None
        return FinanceOverview(
            state=repo.data_state(),
            flt=flt,
            totals=totals,
            monthly=monthly,
            categories=categories,
            receivables=receivables,
            insights=insights,
            all_categories=sorted({t.category for t in all_txns}),
            date_bounds=bounds,
            today=today,
        )

    # ------------------------------------------------------------------ import

    def existing_records(self, ctx: BusinessContext) -> ExistingRecords:
        ctx.require(Permission.FINANCE_EDIT)
        return self._repo(ctx).existing_records()

    def import_transactions(self, ctx: BusinessContext, plan: ImportPlan) -> ImportResult:
        repo = self._require_edit_without_demo(ctx)
        result = repo.insert_import(plan, user_id=ctx.principal.user.id)
        self._audit(
            ctx,
            "finance.import",
            f"Imported {result.imported} transactions from {plan.source_name}"
            + (f"; skipped {result.skipped_already_imported} already imported." if result.skipped_already_imported else "."),
        )
        return result

    def add_transaction(self, ctx: BusinessContext, row: dict, *, save_anyway: bool = False) -> ImportResult:
        """Save one transaction typed in by hand. It goes through the import's own checks, duplicate check, permission
        check and audit entry, so the rules are identical. `row` uses the import's field keys (date, type, amount,
        category, description, counterparty). A possible duplicate is saved only with `save_anyway`."""
        ctx.require(Permission.FINANCE_EDIT)
        existing = self.existing_records(ctx)
        check = validate_rows([{**row, "row": 1}], ParseOptions(today=self.today()), existing).checks[0]
        if check.draft is None:
            raise ValidationError(" ".join(check.errors))
        if check.status is not RowStatus.READY and not save_anyway:
            note = tr("finance.service.an_identical_transaction_is_already_saved") if check.status is RowStatus.ALREADY_IMPORTED else check.note
            raise PossibleDuplicate(tr("finance.service.tick_save_it_anyway_if_this", note=note))
        fingerprint, n = check.fingerprint, 1
        while fingerprint in existing.fingerprints:  # a second identical transaction gets its own fingerprint, as in a file
            n += 1
            fingerprint = transaction_fingerprint(check.draft, n)
        plan = build_plan(report=ValidationReport((replace(check, status=RowStatus.READY, fingerprint=fingerprint),)),
                          included_rows=[1], source_name="Added by hand")  # fmt: skip
        return self.import_transactions(ctx, plan)

    def reclassify_transaction(self, ctx: BusinessContext, transaction_id: int, txn_type: TransactionType, category: str) -> None:
        """Classify a saved transaction (typically an uncategorised bank movement). User action only."""
        ctx.require(Permission.FINANCE_EDIT)
        category = (clean_text(category) or DEFAULT_CATEGORY)[:CATEGORY_MAX_LENGTH]
        self._repo(ctx).reclassify(transaction_id, txn_type, category)
        self._audit(ctx, "finance.transaction_classified", f"Classified a transaction as {txn_type.label} ({category}).")

    def delete_import(self, ctx: BusinessContext, batch_id: int) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        removed = self._repo(ctx).delete_batch(batch_id)
        self._audit(ctx, "finance.import_deleted", f"Deleted an import and its {removed} transactions.")
        return removed

    # ------------------------------------------------------------------ demo data

    def load_demo_data(self, ctx: BusinessContext, *, include_sentinels: bool = False, dataset=None,
                       order_ids: dict[str, int] | None = None, months: int = 12) -> int:  # fmt: skip
        """Loads 12 months of synthetic DEMO DATA suited to the business type, ending today: the Finance part.

        Normally called by `forqen.demo.loader.load_demo`, which also loads the Sales orders and passes the
        dataset plus each invoice's order id. `include_sentinels` adds an isolation-test marker record.
        """
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        if not repo.data_state().is_empty:
            raise ValidationError(tr("finance.service.demo_data_can_only_be_loaded"))
        if dataset is None:
            from forqen.demo.profiles import generate, profile_for  # shared demo generator (finance and sales)

            dataset = generate(profile_for(ctx.business.business_type), self.today(), include_sentinels=include_sentinels,
                               months=months)  # fmt: skip
        order_ids = order_ids or {}
        counts: dict[str, int] = {}
        rows = []
        for draft in dataset.transactions:
            base = draft.fingerprint_base()
            counts[base] = counts.get(base, 0) + 1
            rows.append(PlannedRow(draft, transaction_fingerprint(draft, counts[base])))
        plan = ImportPlan(tr("finance.service.demo_data_synthetic"), "", len(rows), tuple(rows))
        result = repo.insert_import(plan, user_id=ctx.principal.user.id, is_demo=True, source=TransactionSource.DEMO)
        # Each paid demo invoice is linked to the receipt that names it (same day and amount), as an owner would link it.
        receipts = {(t.date, t.amount_paise, t.description.rsplit("– ", 1)[-1]): t.id for t in repo.list_transactions()
                    if t.txn_type.cash_direction == "in" and "– " in t.description}  # fmt: skip
        for invoice in dataset.invoices:
            paid = receipts.pop((invoice.paid_on, invoice.paid_paise, invoice.draft.invoice_number), None) if invoice.paid_paise else None
            repo.insert_demo_invoice(invoice.draft, invoice.paid_paise, invoice.paid_on, order_ids.get(invoice.draft.invoice_number), paid)
        self._audit(ctx, "finance.demo_loaded", f"Loaded DEMO DATA ({dataset.profile.value} profile): "
                    f"{result.imported} transactions and {len(dataset.invoices)} invoices.")  # fmt: skip
        return result.imported

    def remove_demo_data(self, ctx: BusinessContext) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        removed = self._repo(ctx).delete_demo_data()
        self._audit(ctx, "finance.demo_removed", "Removed all DEMO DATA finance records.")
        return removed

    # ------------------------------------------------------------------ invoices

    def create_invoice(self, ctx: BusinessContext, draft: InvoiceDraft, *, amount_paid_paise: int = 0) -> int:
        repo = self._require_edit_without_demo(ctx)
        clean = draft.validated()
        if amount_paid_paise < 0 or amount_paid_paise > clean.amount_paise:
            raise ValidationError(tr("finance.service.amount_already_paid_must_be_between"))
        if clean.issue_date > self.today():
            raise ValidationError(tr("finance.service.issue_date_cannot_be_in_the"))
        new_customer = ctx.repository(CustomerRepository).find(clean.customer_name) is None
        invoice_id = repo.create_invoice(clean)
        if new_customer:
            self._audit(ctx, "customer.created", f"Added customer {clean.customer_name} from invoice {clean.invoice_number}.")
        if amount_paid_paise:
            repo.add_payment(
                invoice_id,
                PaymentDraft(amount_paid_paise, min(clean.issue_date, self.today()), "Paid when the invoice was added"),
            )
        self._audit(ctx, "finance.invoice_created", f"Added invoice {clean.invoice_number} for {format_inr(clean.amount_paise)}.")
        return invoice_id

    def _refuse_made_in_forqen(self, ctx: BusinessContext, invoice_id: int) -> None:
        from .billing_repository import BillingRepository

        if ctx.repository(BillingRepository).made_in_forqen(invoice_id):
            raise ValidationError(tr("finance.service.this_invoice_was_made_in_forqen"))  # fmt: skip

    def update_invoice(self, ctx: BusinessContext, invoice_id: int, draft: InvoiceDraft) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        self._refuse_made_in_forqen(ctx, invoice_id)
        clean = draft.validated()
        new_customer = ctx.repository(CustomerRepository).find(clean.customer_name) is None
        self._repo(ctx).update_invoice(invoice_id, clean)
        if new_customer:
            self._audit(ctx, "customer.created", f"Added customer {clean.customer_name} from invoice {clean.invoice_number}.")
        self._audit(ctx, "finance.invoice_updated", f"Updated invoice {clean.invoice_number}.")

    def delete_invoice(self, ctx: BusinessContext, invoice_id: int) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        self._refuse_made_in_forqen(ctx, invoice_id)
        repo = self._repo(ctx)
        number = repo.get_invoice(invoice_id).invoice_number
        repo.delete_invoice(invoice_id)
        self._audit(ctx, "finance.invoice_deleted", f"Deleted invoice {number} and its payments.")

    def record_payment(self, ctx: BusinessContext, invoice_id: int, payment: PaymentDraft) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        invoice = repo.get_invoice(invoice_id)
        clean = payment.validated(outstanding_paise=invoice.amount_paise - invoice.paid_paise, today=self.today())
        payment_id = repo.add_payment(invoice_id, clean)
        self._audit(
            ctx,
            "finance.payment_recorded",
            f"Recorded {format_inr(clean.amount_paise)} received for invoice {invoice.invoice_number}"
            + (" and added it to revenue." if clean.add_as_income else "."),
        )
        return payment_id

    def delete_payment(self, ctx: BusinessContext, payment_id: int) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        self._repo(ctx).delete_payment(payment_id)
        self._audit(ctx, "finance.payment_deleted", "Deleted an invoice payment.")
