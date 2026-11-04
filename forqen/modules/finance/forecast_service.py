"""Use cases for the cash forecast: gathers the inputs Finance already has, keeps the owner's balance, planned payments
and settings, and builds the forecast (forqen/modules/finance/forecast.py). Viewing needs FINANCE_VIEW; every change
needs FINANCE_EDIT and is written to the activity log."""

from __future__ import annotations

from forqen.i18n import tr

from datetime import date, timedelta

from forqen.services.payroll_reader import NoPayroll, PayrollReader
from forqen.services.salary_payments import is_salary_category
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.services.auth import BusinessContext

from .tally.repository import TallyRepository
from .documents.service import DocumentService
from .followups import FollowUp, customer_key
from .forecast import (
    HORIZONS,
    Forecast,
    Frequency,
    PlannedPayment,
    PlannedPaymentDraft,
    StartingBalance,
    Suggestion,
    build_forecast,
    everyday_estimate,
    suggest_planned,
)
from .forecast_repository import ForecastRepository, ForecastSettings
from .service import FinanceService

RECONCILED = "matched"


class ForecastService:
    def __init__(self, finance: FinanceService, documents: DocumentService | None = None) -> None:
        self._finance = finance
        self.payroll: PayrollReader = NoPayroll()  # Admin's, plugged in by the app factory
        self._documents = documents

    def today(self) -> date:
        return self._finance.today()

    @staticmethod
    def _repo(ctx: BusinessContext) -> ForecastRepository:
        return ctx.repository(ForecastRepository)

    def _audit(self, ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    # ------------------------------------------------------------------ starting balance

    def starting_balance(self, ctx: BusinessContext) -> StartingBalance | None:
        """The newer of: the latest reconciled bank statement's closing balance (as of its last day), and the bank and
        cash balance the owner entered. None when there is neither: the balance is never assumed to be zero."""
        ctx.require(Permission.FINANCE_VIEW)
        options = []
        if self._documents is not None:
            statements = [d for d in self._documents.documents(ctx) if d.doc_type.value == "bank_statement" and d.closing_balance_paise
                          is not None and d.period_end is not None and d.reconciliation == RECONCILED and d.records_imported > 0]  # fmt: skip
            if statements:
                s = max(statements, key=lambda d: (d.period_end, d.id))
                options.append(StartingBalance(s.closing_balance_paise, s.period_end, "statement",
                                               tr("finance.forecast_service.closing_balance_of_the_reconciled_bank", file_name=s.file_name)))  # fmt: skip
        if (entry := self._repo(ctx).latest_balance()) is not None:
            options.append(StartingBalance(entry.total_paise, entry.as_of, "entered",
                                           tr("finance.forecast_service.bank_cash_entered_by_you", bank_paise=format_inr(entry.bank_paise, decimals=2), cash_paise=format_inr(entry.cash_paise, decimals=2))))  # fmt: skip
        if not options and not any(d.doc_type.value == "bank_statement" and d.closing_balance_paise is not None for d in (self._documents.documents(ctx) if self._documents else ())):
            opening = ctx.repository(TallyRepository).opening_money()  # only when there is nothing better: never over a statement or what the owner entered
            if opening is not None:
                options.append(StartingBalance(opening[0], opening[1], "tally", tr("finance.forecast_service.opening_balance_from_tally_as_of", opening=opening[2], opening2=opening[1])))
        return max(options, key=lambda b: (b.as_of, b.source == "entered"), default=None)

    def enter_balance(self, ctx: BusinessContext, *, bank_paise: int, cash_paise: int, as_of: date | None = None) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        as_of = as_of or self.today()
        if as_of > self.today():
            raise ValidationError(tr("finance.forecast_service.the_balance_date_cannot_be_in"))
        if cash_paise < 0:
            raise ValidationError(tr("finance.forecast_service.cash_in_hand_cannot_be_negative"))
        entry_id = self._repo(ctx).add_balance(as_of, bank_paise, cash_paise, user_id=ctx.principal.user.id)
        self._audit(ctx, "finance.balance_entered", f"Entered the balance on {as_of:%d %b %Y}: bank {format_inr(bank_paise, decimals=2)}, "
                    f"cash {format_inr(cash_paise, decimals=2)}.")  # fmt: skip
        return entry_id

    # ------------------------------------------------------------------ planned payments and suggestions

    def planned(self, ctx: BusinessContext) -> list[PlannedPayment]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).planned()

    def add_planned(self, ctx: BusinessContext, draft: PlannedPaymentDraft, *, source: str = "manual") -> int:
        ctx.require(Permission.FINANCE_EDIT)
        clean = draft.validated()
        planned_id = self._repo(ctx).add_planned(clean, source=source, user_id=ctx.principal.user.id)
        self._audit(ctx, "finance.planned_added", f"Added the planned payment {clean.name}: {format_inr(clean.amount_paise, decimals=2)} "
                    f"{clean.frequency.label.lower()}, next on {clean.next_date:%d %b %Y}.")  # fmt: skip
        return planned_id

    def update_planned(self, ctx: BusinessContext, planned_id: int, draft: PlannedPaymentDraft, *, active: bool = True) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        clean = draft.validated()
        if not self._repo(ctx).update_planned(planned_id, clean, active):
            raise NotFoundError(tr("finance.forecast_service.that_planned_payment_no_longer_exists"))
        self._audit(ctx, "finance.planned_updated", f"Updated the planned payment {clean.name}" + ("" if active else " (paused)") + ".")

    def delete_planned(self, ctx: BusinessContext, planned_id: int) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        found = next((p for p in self._repo(ctx).planned() if p.id == planned_id), None)
        if found is None or not self._repo(ctx).delete_planned(planned_id):
            raise NotFoundError(tr("finance.forecast_service.that_planned_payment_no_longer_exists"))
        self._audit(ctx, "finance.planned_deleted", f"Removed the planned payment {found.name}.")

    def _linked_ids(self, ctx: BusinessContext) -> tuple[set[int], set[tuple[date, int]], set[tuple[date, int]]]:
        """Transactions already standing for an invoice or bill payment: linked ones, and the (date, amount) of every
        recorded payment (an unlinked transaction with the same date and amount is that payment)."""
        invoice_payments = [p for ps in self._finance.payments_by_invoice(ctx).values() for p in ps]
        bill_payments = [p for ps in self._finance.bill_payments(ctx).values() for p in ps]
        linked = {p.transaction_id for p in [*invoice_payments, *bill_payments] if p.transaction_id is not None}
        return (linked, {(p.payment_date, p.amount_paise) for p in invoice_payments},
                {(p.payment_date, p.amount_paise) for p in bill_payments})  # fmt: skip

    def suggestions(self, ctx: BusinessContext) -> list[Suggestion]:
        ctx.require(Permission.FINANCE_VIEW)
        linked, _, _ = self._linked_ids(ctx)
        return suggest_planned(self._finance.transactions(ctx), self.today(), linked_ids=linked, existing=self._repo(ctx).planned(),
                               dismissed=self._repo(ctx).dismissed())  # fmt: skip

    def confirm_suggestion(self, ctx: BusinessContext, key: str, *, amount_paise: int | None = None, next_date: date | None = None) -> int:
        """Turn a suggestion into a planned payment (only now does it count in the forecast)."""
        ctx.require(Permission.FINANCE_EDIT)
        found = next((s for s in self.suggestions(ctx) if s.key == key), None)
        if found is None:
            raise NotFoundError(tr("finance.forecast_service.that_suggestion_is_no_longer_available"))
        return self.add_planned(ctx, PlannedPaymentDraft(found.name, amount_paise or found.amount_paise, Frequency.MONTHLY,
                                                         next_date or found.next_date, found.category), source="suggestion")  # fmt: skip

    def dismiss_suggestion(self, ctx: BusinessContext, key: str) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        self._repo(ctx).dismiss(key)
        self._audit(ctx, "finance.planned_suggestion_dismissed", "Dismissed a suggested planned payment.")

    # ------------------------------------------------------------------ settings and the forecast

    def settings(self, ctx: BusinessContext) -> ForecastSettings:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).settings()

    def save_settings(self, ctx: BusinessContext, settings: ForecastSettings) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        if settings.safety_buffer_paise is not None and settings.safety_buffer_paise < 0:
            raise ValidationError(tr("finance.forecast_service.the_safety_buffer_cannot_be_negative"))
        self._repo(ctx).save_settings(settings)
        buffer = "none" if settings.safety_buffer_paise is None else format_inr(settings.safety_buffer_paise)
        self._audit(ctx, "finance.forecast_settings", f"Cash forecast settings: safety buffer {buffer}; late payers' dates "
                    f"{'moved' if settings.shift_by_history else 'not moved'}; everyday estimate {'on' if settings.include_everyday else 'off'}.")  # fmt: skip

    def _promises(self, followups: list[FollowUp]) -> dict[str, FollowUp]:
        latest: dict[str, FollowUp] = {}
        for f in followups:
            if f.promised_date is None:
                continue
            key = customer_key(f.customer_id, f.customer_name)
            if key not in latest or (f.followup_date, f.id) > (latest[key].followup_date, latest[key].id):
                latest[key] = f
        return latest

    def forecast(self, ctx: BusinessContext, horizon: int = 30, *, include_everyday: bool | None = None) -> Forecast | None:
        """The forecast from today, or None when there is no starting balance."""
        ctx.require(Permission.FINANCE_VIEW)
        if horizon not in HORIZONS:
            raise ValidationError(tr("finance.forecast_service.choose_a_forecast_of_30_60"))
        start = self.starting_balance(ctx)
        if start is None:
            return None
        today = self.today()
        settings = self._repo(ctx).settings()
        planned = self._repo(ctx).planned()
        linked, invoice_paid, bill_paid = self._linked_ids(ctx)
        payroll = self.payroll.outlook(ctx, today, today + timedelta(days=horizon - 1))
        transactions = self._finance.transactions(ctx)
        if payroll.set_up:  # salaries come from payroll: past salaries are not everyday spending either
            transactions = [t for t in transactions if t.id not in payroll.linked_transactions and not is_salary_category(t.category)]
        everyday = everyday_estimate(transactions, today, linked_ids=linked, invoice_payments=invoice_paid,
                                     bill_payments=bill_paid, planned=planned)  # fmt: skip
        behaviour = {customer_key(b.customer_id, b.customer_name): b for b in self._finance.payment_behaviour(ctx)}
        return build_forecast(start, today, horizon, invoices=self._finance.invoices(ctx), behaviour=behaviour,
                              promises=self._promises(self._finance.followups(ctx)), bills=self._finance.bills(ctx), planned=planned,
                              everyday=everyday, include_everyday=settings.include_everyday if include_everyday is None else include_everyday,
                              shift_by_history=settings.shift_by_history, safety_buffer_paise=settings.safety_buffer_paise, payroll=payroll)  # fmt: skip

    def insert_demo(self, ctx: BusinessContext, *, balance_paise: int, as_of: date, planned: list[PlannedPaymentDraft],
                    safety_buffer_paise: int | None) -> None:  # fmt: skip
        """DEMO DATA: an entered balance, confirmed planned payments and a safety buffer (forqen/demo/forecast.py)."""
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        repo.add_balance(as_of, balance_paise, 0, user_id=None, is_demo=True)
        for draft in planned:
            repo.add_planned(draft.validated(), source="demo", user_id=None, is_demo=True)
        repo.save_settings(ForecastSettings(safety_buffer_paise, True, True))


__all__ = ["ForecastService"]
