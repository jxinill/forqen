"""The CA pack: every finance record of a month, quarter or financial year, gathered for the business's accountant.

Read only. Finance owns it; stock comes through the stock valuation port (forqen/services/stock_valuation.py). The
files themselves (workbook, PDF cover, ZIP) are written in ca_pack_files.py.

Rules:
* Figures for the period use the app's own Finance rules (calculations.py): revenue, expenses and profit come from
  transactions dated in the period; invoices and bills are not revenue or expenses.
* "At period end" means at the end of the period's last day, or today for the current period: invoices and bills
  dated up to that day, payments dated up to that day.
* Tax is shown only where it was recorded: invoices made in Forqen (their billing document) and supplier bills with
  GST entered. Anything else shows "tax not recorded", never zero, and the GST summary counts what it leaves out.
  The pack never works out GST payable: that is the CA's job.
* Every headline figure is set against the same figure worked out by the app's Finance calculations
  (Reconciliation sheet); every difference must be zero.
"""

from __future__ import annotations

from forqen.i18n import in_english, lt, tr

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

from forqen.services.payroll_reader import AdvanceLine, NoPayroll, PayrollReader, RegisterLine
from forqen.services.salary_payments import is_salary_category
from forqen.data.parties import CustomerRepository
from forqen.errors import ValidationError
from forqen.models.business import BusinessProfile
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.stock_valuation import NoStockReader, StockReader, StockValuation

from .tally.repository import TallyRepository
from .billing import DocKind, DocStatus, GstMode, financial_year_label
from .billing_service import BillingService
from .calculations import TransactionFilter, compute_totals, filter_transactions
from .models import DEFAULT_CATEGORY, ProfitEffect, TransactionType
from .money import format_inr
from .receipts import is_everyday_sales

NOT_RECORDED = "tax not recorded"
DISCLAIMER = lt("finance.ca_pack.prepared_by_forqen_from_your_records")
AGE_BUCKETS = (lt("finance.ca_pack.not_yet_due"), lt("finance.ca_pack.1_30_days_overdue"), lt("finance.ca_pack.31_60_days_overdue"), lt("finance.ca_pack.61_90_days_overdue"), lt("finance.ca_pack.over_90_days_overdue"))
RECONCILED_STATEMENT = "matched"  # a bank statement whose movements matched the imported transactions


# ---------------------------------------------------------------------------------------------------- periods


class PeriodKind(StrEnum):
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"

    @property
    def label(self) -> str:
        return {"month": tr("finance.ca_pack.month"), "quarter": tr("finance.ca_pack.quarter"), "year": tr("finance.ca_pack.financial_year")}[self.value]


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


@dataclass(frozen=True)
class PackPeriod:
    kind: PeriodKind
    start: date
    end: date
    fy_start_month: int = 4

    @property
    def financial_year(self) -> str:
        return financial_year_label(self.start, self.fy_start_month)

    @property
    def quarter(self) -> int:
        return (self.start.month - self.fy_start_month) % 12 // 3 + 1

    @property
    def label(self) -> str:
        if self.kind is PeriodKind.MONTH:
            return f"{self.start:%B %Y}"
        if self.kind is PeriodKind.QUARTER:
            return f"Q{self.quarter} {self.financial_year} ({self.start:%b}–{self.end:%b %Y})"
        return tr("finance.ca_pack.financial_year_2", financial_year=self.financial_year, start=self.start, end=self.end)

    @property
    def file_label(self) -> str:
        if self.kind is PeriodKind.MONTH:
            return f"{self.start:%Y-%m}"
        if self.kind is PeriodKind.QUARTER:
            return tr("finance.ca_pack.fy_q", financial_year=self.financial_year, quarter=self.quarter)
        return tr("finance.ca_pack.fy", financial_year=self.financial_year)


def period_containing(kind: PeriodKind, day: date, fy_start_month: int = 4) -> PackPeriod:
    if kind is PeriodKind.MONTH:
        start, months = day.replace(day=1), 1
    else:
        fy_start = date(day.year if day.month >= fy_start_month else day.year - 1, fy_start_month, 1)
        if kind is PeriodKind.YEAR:
            start, months = fy_start, 12
        else:
            start, months = _add_months(fy_start, (day.month - fy_start_month) % 12 // 3 * 3), 3
    return PackPeriod(kind, start, _add_months(start, months) - timedelta(days=1), fy_start_month)


def recent_periods(kind: PeriodKind, today: date, fy_start_month: int = 4, count: int = 0) -> list[PackPeriod]:
    """The period containing today and the ones before it, newest first (24 months, 12 quarters or 5 years)."""
    count = count or {PeriodKind.MONTH: 24, PeriodKind.QUARTER: 12, PeriodKind.YEAR: 5}[kind]
    out = [period_containing(kind, today, fy_start_month)]
    while len(out) < count:
        out.append(period_containing(kind, out[-1].start - timedelta(days=1), fy_start_month))
    return out


def period_from(kind: object, start: object, fy_start_month: int = 4) -> PackPeriod | None:
    """A period from a link's query parameters (kind and start date), or None when they do not name one exactly."""
    try:
        period = period_containing(PeriodKind(str(kind)), date.fromisoformat(str(start)), fy_start_month)
    except ValueError:
        return None
    return period if period.start.isoformat() == str(start) else None


def period_matching(start: date | None, end: date | None, fy_start_month: int = 4) -> PackPeriod | None:
    """The month, quarter or financial year that runs exactly from `start` to `end`, if there is one."""
    if start is None or end is None:
        return None
    for kind in PeriodKind:
        period = period_containing(kind, start, fy_start_month)
        if (period.start, period.end) == (start, end):
            return period
    return None


# ---------------------------------------------------------------------------------------------------- the pack


@dataclass(frozen=True)
class Tax:
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int

    @property
    def total_tax_paise(self) -> int:
        return self.cgst_paise + self.sgst_paise + self.igst_paise


@dataclass(frozen=True)
class RegisterRow:
    number: str
    day: date
    party: str
    gstin: str
    tax: Tax | None  # None: tax not recorded
    total_paise: int
    paid_paise: int  # at period end
    outstanding_paise: int  # at period end
    note: str = ""
    round_off_paise: int = 0


@dataclass(frozen=True)
class AgeingRow:
    party: str
    number: str
    day: date
    due: date
    total_paise: int
    outstanding_paise: int
    days_overdue: int

    @property
    def bucket(self) -> str:
        if self.days_overdue <= 0:
            return AGE_BUCKETS[0]
        return AGE_BUCKETS[min((self.days_overdue - 1) // 30 + 1, 4)]


@dataclass(frozen=True)
class TransactionRow:
    day: date
    type_label: str
    description: str
    category: str
    amount_paise: int
    direction: str  # "In", "Out" or "" (a transfer between own accounts)
    counterparty: str
    invoice: str
    bills: str
    profit_effect: str


@dataclass(frozen=True)
class TaxSummary:
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    included: int  # invoices or bills with tax recorded
    excluded: int  # left out: tax not recorded

    @property
    def total_tax_paise(self) -> int:
        return self.cgst_paise + self.sgst_paise + self.igst_paise


def tax_summary(rows: list[RegisterRow]) -> TaxSummary:
    taxed = [r.tax for r in rows if r.tax is not None]
    return TaxSummary(sum(t.taxable_paise for t in taxed), sum(t.cgst_paise for t in taxed), sum(t.sgst_paise for t in taxed),
                      sum(t.igst_paise for t in taxed), len(taxed), len(rows) - len(taxed))  # fmt: skip


@dataclass(frozen=True)
class CheckItem:
    day: date | None
    reference: str
    detail: str
    amount_paise: int | None = None


@dataclass(frozen=True)
class ReconRow:
    figure: str
    sheet: str
    pack_value: int
    app_value: int
    is_count: bool = False

    @property
    def difference(self) -> int:
        return self.pack_value - self.app_value


@dataclass(frozen=True)
class BankBalance:
    paise: int | None
    source: str  # the statement it comes from, or why there is none


# Changes that move figures in the pack, as the audit log names them. Not reminders, plans, settings or anything about staff pay.
FIGURE_ACTIONS = {
    "finance.bill_added": "Bill added", "finance.bill_linked": "Payment linked to a bill", "finance.bill_payment": "Bill payment recorded",
    "finance.bill_payment_removed": "Bill payment removed", "finance.bills_imported": "Bills imported", "finance.import_deleted": "Import deleted",
    "finance.invoice_cancelled": "Invoice cancelled", "finance.invoice_created": "Invoice added", "finance.invoice_deleted": "Invoice deleted",
    "finance.invoice_issued": "Invoice issued", "finance.invoice_updated": "Invoice changed", "finance.payment_deleted": "Payment removed",
    "finance.receipt_linked": "Money received linked to an invoice", "finance.document_saved": "Document imported", "finance.transaction_classified": "Transaction classified",
    "finance.tally_import": "Tally import", "finance.tally_import_undone": "Tally import undone", "inventory.adjusted": "Stock adjusted", "inventory.counted": "Stock counted",
    "inventory.counts_imported": "Stock counts imported", "inventory.import_deleted": "Stock import deleted", "inventory.purchases_imported": "Purchases imported",
    "inventory.purchase_on_credit": "Purchase on credit", "inventory.purchase_from_photo": "Purchase from a bill photo", "inventory.cash_expense": "Cash expense for a purchase",
    "inventory.payment_linked": "Payment linked to a purchase",
}  # fmt: skip


@dataclass(frozen=True)
class ActivityRow:
    """A change to the records since the period began, from the audit log."""

    when: str  # YYYY-MM-DD
    who: str
    change: str
    details: str
    after_period: bool  # made after the period ended, so a pack already sent would not show it


CHECK_SECTIONS = (lt("finance.ca_pack.uncategorised_transactions"), lt("finance.ca_pack.money_in_not_linked_to_an"), lt("finance.ca_pack.everyday_sales_not_invoiced"),
                  lt("finance.ca_pack.money_out_not_linked_to_a"), lt("finance.ca_pack.payment_link_suggestions_to_review"), lt("finance.ca_pack.invoices_without_tax_data"),
                  lt("finance.ca_pack.bills_without_tax_data"), lt("finance.ca_pack.gaps_in_bank_statement_coverage"), lt("finance.ca_pack.cancelled_invoices"))  # fmt: skip
EVERYDAY_NOTE = "normal for cash businesses"


@dataclass(frozen=True)
class CAPack:
    business: BusinessProfile
    period: PackPeriod
    as_of: date  # "at period end": the period's last day, or today for the current period
    prepared_on: date
    revenue_paise: int
    expenses_paise: int
    net_profit_paise: int
    expenses_by_category: tuple[tuple[str, int], ...]  # net of refunds from suppliers, largest first
    excluded_from_profit: tuple[tuple[str, int], ...]  # owner money, loans, assets, tax, transfers: (type, amount)
    opening_balance: BankBalance
    closing_balance: BankBalance
    sales: tuple[RegisterRow, ...]
    purchases: tuple[RegisterRow, ...]
    output_tax: TaxSummary
    input_tax: TaxSummary
    transactions: tuple[TransactionRow, ...]
    receivables: tuple[AgeingRow, ...]
    payables: tuple[AgeingRow, ...]
    stock: StockValuation | None  # None: the business does not track stock
    checks: dict[str, tuple[CheckItem, ...]] = field(default_factory=dict)
    reconciliation: tuple[ReconRow, ...] = ()
    everyday_by_day: tuple[tuple[date, int, int], ...] = ()  # everyday sales not invoiced: (day, transactions, total)
    salary_register: tuple[RegisterLine, ...] | None = None  # None: no payroll, or the user may not see pay: no sheet
    advances_given: tuple[AdvanceLine, ...] = ()  # advances given in the period
    activity: tuple[ActivityRow, ...] = ()  # changes since the period began

    @property
    def receivables_paise(self) -> int:
        return sum(r.outstanding_paise for r in self.receivables)

    @property
    def payables_paise(self) -> int:
        return sum(r.outstanding_paise for r in self.payables)

    @property
    def is_partial(self) -> bool:
        return self.as_of < self.period.end


def _ageing(rows: list[tuple[str, str, date, date, int, int]], as_of: date) -> tuple[AgeingRow, ...]:
    """(party, number, date, due, total, outstanding) with something outstanding, oldest due date first."""
    return tuple(AgeingRow(party, number, day, due, total, left, max((as_of - due).days, 0))
                 for party, number, day, due, total, left in sorted(rows, key=lambda r: (r[3], r[1])) if left > 0)  # fmt: skip


def _gaps(start: date, end: date, covered: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Runs of days from start to end that no (from, to) range covers."""
    gaps, day = [], start
    for a, b in sorted(covered):
        if b < day:
            continue
        if a > end:
            break
        if a > day:
            gaps.append((day, min(a - timedelta(days=1), end)))
        day = max(day, b + timedelta(days=1))
    if day <= end:
        gaps.append((day, end))
    return gaps


class CAPackService:
    """Builds the pack for a period. Owner and Accountant only (Permission.FINANCE_PACK)."""

    def __init__(self, finance, documents=None, stock: StockReader | None = None) -> None:
        self._finance = finance
        self._documents = documents
        self._billing = BillingService(finance)
        self.stock: StockReader = stock or NoStockReader()  # Inventory's, plugged in by the app factory
        self.payroll: PayrollReader = NoPayroll()  # Admin's, plugged in by the app factory

    def today(self) -> date:
        return self._finance.today()

    def periods(self, ctx: BusinessContext, kind: PeriodKind) -> list[PackPeriod]:
        return recent_periods(kind, self.today(), ctx.business.fy_start_month)

    @in_english
    def build(self, ctx: BusinessContext, period: PackPeriod) -> CAPack:
        ctx.require(Permission.FINANCE_PACK)
        today = self.today()
        if period.start > today:
            raise ValidationError(tr("finance.ca_pack.that_period_has_not_started_yet"))
        start, as_of = period.start, min(period.end, today)
        fin = self._finance
        in_period: Callable[[date], bool] = lambda day: start <= day <= period.end  # noqa: E731

        # Profit and loss (transactions dated in the period)
        all_txns = fin.transactions(ctx)
        txns = sorted(filter_transactions(all_txns, TransactionFilter(start, period.end)), key=lambda t: (t.date, t.id))
        totals = compute_totals(txns)
        by_category: dict[str, int] = defaultdict(int)
        for t in txns:
            if t.txn_type.effect is ProfitEffect.EXPENSE:
                by_category[t.category or DEFAULT_CATEGORY] += t.amount_paise
            elif t.txn_type.effect is ProfitEffect.EXPENSE_REDUCTION:
                by_category[t.category or DEFAULT_CATEGORY] -= t.amount_paise
        categories = tuple(sorted(((c, v) for c, v in by_category.items() if v), key=lambda cv: (-cv[1], cv[0])))
        excluded = tuple((kind.label, v) for kind, v in sorted(totals.excluded_paise.items(), key=lambda kv: kv[0].label) if v)

        # Invoices: register (issued in the period) and receivables (at period end)
        payments = fin.payments_by_invoice(ctx)
        billing = {d.finance_invoice_id: d for d in self._billing.docs(ctx, DocKind.INVOICE) if d.finance_invoice_id is not None}
        customer_gstin = {c.id: c.gstin for c in ctx.repository(CustomerRepository).list()}
        sales, owed_by_customers, invoice_numbers = [], [], {}
        tally_tax = ctx.repository(TallyRepository).invoice_tax()
        for view in fin.invoices(ctx):
            inv = view.invoice
            invoice_numbers[inv.id] = inv.invoice_number
            if inv.issue_date > as_of:
                continue
            paid = sum(p.amount_paise for p in payments.get(inv.id, []) if p.payment_date <= as_of)
            left = max(inv.amount_paise - paid, 0)
            owed_by_customers.append((inv.customer_name, inv.invoice_number, inv.issue_date, inv.due_date, inv.amount_paise, left))
            if in_period(inv.issue_date) and not inv.opening:  # brought forward: owed, but not this period's sale
                doc = billing.get(inv.id)
                from_tally = tally_tax.get(inv.id)
                tax = Tax(doc.taxable_paise, doc.cgst_paise, doc.sgst_paise, doc.igst_paise) if doc else Tax(*from_tally) if from_tally else None
                gstin = (doc.customer_gstin if doc else customer_gstin.get(inv.customer_id, "")) or ""
                note = (tr("finance.ca_pack.made_in_forqen") + (tr("finance.ca_pack.no_gst_the_business_has_no") if doc.gst_mode is GstMode.NONE else "")) if doc else tr("finance.ca_pack.from_tally") if from_tally else tr("finance.ca_pack.added_or_imported")
                sales.append(RegisterRow(inv.invoice_number, inv.issue_date, inv.customer_name, gstin, tax, inv.amount_paise,
                                         min(paid, inv.amount_paise), left, note))  # fmt: skip
        sales.sort(key=lambda r: (r.day, r.number))
        cancelled = [d for d in self._billing.docs(ctx, DocKind.INVOICE) if d.status is DocStatus.CANCELLED and in_period(d.doc_date)]

        # Supplier bills: register (dated in the period) and payables (at period end)
        bill_payments = fin.bill_payments(ctx)
        purchases, owed_to_suppliers, bills_by_txn = [], [], defaultdict(list)
        for view in fin.bills(ctx):
            bill = view.bill
            for p in bill_payments.get(bill.id, []):
                if p.transaction_id is not None:
                    bills_by_txn[p.transaction_id].append(bill.bill_number)
            if bill.bill_date > as_of:
                continue
            paid = sum(p.amount_paise for p in bill_payments.get(bill.id, []) if p.payment_date <= as_of)
            left = max(bill.amount_paise - paid, 0)
            owed_to_suppliers.append((bill.supplier_name, bill.bill_number, bill.bill_date, bill.due_date, bill.amount_paise, left))
            if in_period(bill.bill_date):
                tax = (Tax(bill.taxable_paise, bill.cgst_paise or 0, bill.sgst_paise or 0, bill.igst_paise or 0)
                       if bill.tax_recorded else None)  # fmt: skip
                purchases.append(RegisterRow(bill.bill_number, bill.bill_date, bill.supplier_name, bill.supplier_gstin, tax,
                                             bill.amount_paise, min(paid, bill.amount_paise), left, bill.category.label, bill.round_off_paise))  # fmt: skip
        purchases.sort(key=lambda r: (r.day, r.party.lower(), r.number))

        # Transactions, with what each is linked to
        paid_invoices = {p.transaction_id: invoice_numbers.get(p.invoice_id, "") for ps in payments.values() for p in ps
                         if p.transaction_id is not None}  # fmt: skip
        rows = []
        for t in txns:
            invoice = t.invoice_number or invoice_numbers.get(t.invoice_id or -1, "") or paid_invoices.get(t.id, "")
            direction = {"in": tr("finance.ca_pack.in"), "out": tr("finance.ca_pack.out")}.get(t.txn_type.cash_direction or "", "")
            rows.append(TransactionRow(t.date, t.txn_type.label, t.description, t.category or DEFAULT_CATEGORY, t.amount_paise,
                                       direction, t.counterparty, invoice, ", ".join(sorted(set(bills_by_txn.get(t.id, [])))),
                                       t.txn_type.effect.label))  # fmt: skip

        # Bank statements: balances on the period's first and last day, and days not covered
        statements = [d for d in (self._documents.documents(ctx) if self._documents is not None else [])
                      if d.doc_type.value == "bank_statement" and d.period_start and d.period_end and d.records_imported > 0]  # fmt: skip
        reconciled = [d for d in statements if d.reconciliation == RECONCILED_STATEMENT]
        opening = next((d for d in sorted(reconciled, key=lambda d: -d.id) if d.period_start == start and d.opening_balance_paise is not None), None)
        closing = next((d for d in sorted(reconciled, key=lambda d: -d.id) if d.period_end == as_of and d.closing_balance_paise is not None), None)
        opening_balance = (BankBalance(opening.opening_balance_paise, tr("finance.ca_pack.opening_balance_of", file_name=opening.file_name)) if opening
                           else BankBalance(None, tr("finance.ca_pack.no_reconciled_bank_statement_starts_on", start=start)))  # fmt: skip
        closing_balance = (BankBalance(closing.closing_balance_paise, tr("finance.ca_pack.closing_balance_of", file_name=closing.file_name)) if closing
                           else BankBalance(None, tr("finance.ca_pack.no_reconciled_bank_statement_ends_on", as_of=as_of)))  # fmt: skip
        gaps = _gaps(start, as_of, [(d.period_start, d.period_end) for d in statements])

        stock = self.stock.stock_at(ctx, as_of)

        invoice_txns = {p.transaction_id for ps in payments.values() for p in ps if p.transaction_id is not None}
        unlinked_in = [t for t in txns if t.txn_type.effect is ProfitEffect.REVENUE and t.invoice_id is None and not t.invoice_number
                       and t.id not in invoice_txns]  # fmt: skip
        everyday = [t for t in unlinked_in if is_everyday_sales(t)]
        by_day: dict[date, list[int]] = defaultdict(list)
        for t in everyday:
            by_day[t.date].append(t.amount_paise)
        everyday_by_day = tuple((day, len(v), sum(v)) for day, v in sorted(by_day.items()))
        suggestions = [s for s in fin.link_suggestions(ctx) if in_period(s.transaction.date)]
        checks = self._checks(txns, sales, purchases, gaps, cancelled, bill_payments,
                              [t for t in unlinked_in if not is_everyday_sales(t)], everyday_by_day, suggestions)  # fmt: skip
        output_tax, input_tax = tax_summary(sales), tax_summary(purchases)
        receivables, payables = _ageing(owed_by_customers, as_of), _ageing(owed_to_suppliers, as_of)
        pack = CAPack(ctx.business, period, as_of, today, totals.revenue_paise, totals.expenses_paise, totals.net_profit_paise,
                      categories, excluded, opening_balance, closing_balance, tuple(sales), tuple(purchases), output_tax, input_tax,
                      tuple(rows), receivables, payables, stock, checks, everyday_by_day=everyday_by_day)  # fmt: skip
        pack = CAPack(**{**pack.__dict__, "salary_register": self.payroll.register(ctx, period.start, period.end),
                                "advances_given": self.payroll.advances_given(ctx, period.start, period.end)})
        pack = CAPack(**{**pack.__dict__, "activity": self._activity(ctx, period)})
        return CAPack(**{**pack.__dict__, "reconciliation": self._reconcile(ctx, pack)})

    def _activity(self, ctx: BusinessContext, period: PackPeriod) -> tuple[ActivityRow, ...]:
        entries = ctx.audit_log().since(period.start.isoformat(), tuple(FIGURE_ACTIONS))
        end = period.end.isoformat()
        return tuple(ActivityRow(e.created_at[:10], e.actor_name or "Forqen", FIGURE_ACTIONS[e.action], e.details, e.created_at[:10] > end) for e in entries)

    def download(self, ctx: BusinessContext, period: PackPeriod) -> tuple[str, bytes]:
        """The pack as a ZIP (workbook and PDF cover): (file name, bytes). Every download is in the activity log."""
        from .ca_pack_files import pack_zip  # the files need the pack's types, so they are imported here

        pack = self.build(ctx, period)
        name, data = pack_zip(pack)
        ctx.audit_log().record("finance.ca_pack_downloaded", user_id=ctx.principal.user.id,
                               details=f"Downloaded the CA pack for {period.label} ({name}).")  # fmt: skip
        return name, data

    @staticmethod
    def _checks(txns, sales, purchases, gaps, cancelled, bill_payments, unexplained_in, everyday_by_day,
                suggestions) -> dict[str, tuple[CheckItem, ...]]:  # fmt: skip
        bill_txns = {p.transaction_id for ps in bill_payments.values() for p in ps if p.transaction_id is not None}
        uncategorised = (TransactionType.UNCATEGORISED_IN, TransactionType.UNCATEGORISED_OUT)
        months: dict[date, list[tuple[date, int, int]]] = defaultdict(list)
        for row in everyday_by_day:
            months[row[0].replace(day=1)].append(row)
        checks = {
            "Uncategorised transactions": [CheckItem(t.date, t.txn_type.label, t.description, t.amount_paise) for t in txns
                                           if t.txn_type in uncategorised or (t.category or DEFAULT_CATEGORY) == DEFAULT_CATEGORY],
            "Money in not linked to an invoice": [CheckItem(t.date, t.counterparty or t.category, t.description, t.amount_paise)
                                                  for t in unexplained_in],
            "Everyday sales not invoiced": [
                CheckItem(month, f"{month:%b %Y}", tr("finance.ca_pack.everyday_sales_not_invoiced_across_day", value=format_inr(sum(r[2] for r in rows), decimals=2), rows=len(rows), value2='s' if len(rows) != 1 else '', EVERYDAY_NOTE=EVERYDAY_NOTE),
                          sum(r[2] for r in rows)) for month, rows in sorted(months.items())],
            "Money out not linked to a bill": [CheckItem(t.date, t.counterparty or t.category, t.description, t.amount_paise) for t in txns
                                               if t.txn_type.effect is ProfitEffect.EXPENSE and t.id not in bill_txns],
            "Payment link suggestions to review": [
                CheckItem(s.transaction.date, s.number, tr("finance.ca_pack.may_pay_review_it_on_the", description=s.transaction.description, kind=s.kind, number=s.number, party=s.party) + (tr("finance.ca_pack.invoices") if s.kind == "invoice" else tr("finance.ca_pack.bills_to_pay")) + " page", s.amount_paise)
                for s in sorted(suggestions, key=lambda s: (s.transaction.date, s.number))],
            "Invoices without tax data": [CheckItem(r.day, r.number, f"{r.party}: {NOT_RECORDED}", r.total_paise) for r in sales if r.tax is None],
            "Bills without tax data": [CheckItem(r.day, r.number, f"{r.party}: {NOT_RECORDED}", r.total_paise) for r in purchases if r.tax is None],
            "Gaps in bank statement coverage": [CheckItem(a, f"{a:%d %b %Y} to {b:%d %b %Y}", tr("finance.ca_pack.day_with_no_bank_statement_imported", value=(b - a).days + 1, value2='s' if b != a else '')) for a, b in gaps],
            "Cancelled invoices": [CheckItem(d.doc_date, d.number or "", tr("finance.ca_pack.cancelled_reason", customer_name=d.customer_name, cancel_reason=d.cancel_reason),
                                             d.total_paise) for d in sorted(cancelled, key=lambda d: (d.doc_date, d.number or ""))],
        }  # fmt: skip
        assert tuple(checks) == CHECK_SECTIONS
        return {name: tuple(items) for name, items in checks.items()}

    def _reconcile(self, ctx: BusinessContext, pack: CAPack) -> tuple[ReconRow, ...]:
        """Each headline figure in the pack against the same figure worked out by the app's Finance calculations."""
        fin, period = self._finance, pack.period
        totals = fin.overview(ctx, TransactionFilter(period.start, period.end)).totals
        in_period = lambda day: period.start <= day <= period.end  # noqa: E731
        invoiced = sum(v.invoice.amount_paise for v in fin.invoices(ctx) if in_period(v.invoice.issue_date) and v.invoice.issue_date <= pack.as_of)
        billed = [v.bill for v in fin.bills(ctx) if in_period(v.bill.bill_date) and v.bill.bill_date <= pack.as_of]
        forqen_invoices = [d for d in self._billing.docs(ctx, DocKind.INVOICE) if d.status is DocStatus.ISSUED and in_period(d.doc_date)
                           and d.finance_invoice_id is not None]  # fmt: skip
        rows = [
            ReconRow(tr("finance.ca_pack.revenue_received"), tr("finance.ca_pack.summary"), pack.revenue_paise, totals.revenue_paise),
            ReconRow(tr("finance.ca_pack.expenses_sum_of_categories"), tr("finance.ca_pack.summary"), sum(v for _, v in pack.expenses_by_category), totals.expenses_paise),
            ReconRow(tr("finance.ca_pack.net_profit"), tr("finance.ca_pack.summary"), pack.net_profit_paise, totals.net_profit_paise),
            ReconRow(tr("finance.ca_pack.transactions_in_the_period"), tr("finance.ca_pack.transactions"), len(pack.transactions), totals.transaction_count, is_count=True),
            ReconRow(tr("finance.ca_pack.invoiced_in_the_period"), tr("finance.ca_pack.sales_register"), sum(r.total_paise for r in pack.sales), invoiced),
            ReconRow(tr("finance.ca_pack.supplier_bills_in_the_period"), tr("finance.ca_pack.purchase_register"), sum(r.total_paise for r in pack.purchases),
                     sum(b.amount_paise for b in billed)),
            ReconRow(tr("finance.ca_pack.receivables_at_period_end"), tr("finance.ca_pack.receivables_ageing"), pack.receivables_paise, fin.receivables_at(ctx, pack.as_of).outstanding_paise),
            ReconRow(tr("finance.ca_pack.payables_at_period_end"), tr("finance.ca_pack.payables_ageing"), pack.payables_paise, fin.payables_at(ctx, pack.as_of).owed_paise),
            ReconRow(tr("finance.ca_pack.output_tax_recorded"), tr("finance.ca_pack.gst_summary"), pack.output_tax.total_tax_paise,
                     sum(d.cgst_paise + d.sgst_paise + d.igst_paise for d in forqen_invoices)),
            ReconRow(tr("finance.ca_pack.input_tax_recorded"), tr("finance.ca_pack.gst_summary"), pack.input_tax.total_tax_paise,
                     sum((b.cgst_paise or 0) + (b.sgst_paise or 0) + (b.igst_paise or 0) for b in billed if b.tax_recorded)),
        ]  # fmt: skip
        if pack.stock is not None:
            rows.append(ReconRow(tr("finance.ca_pack.stock_value_at_period_end"), tr("finance.ca_pack.stock_summary"), sum(line.value_paise or 0 for line in pack.stock.lines),
                                 pack.stock.total_value_paise))  # fmt: skip
        if pack.salary_register is not None:
            salaries = sum(amount for category, amount in pack.expenses_by_category if is_salary_category(category))
            paid = sum(x.net_paise for x in pack.salary_register) + sum(a.amount_paise for a in pack.advances_given if a.in_finance)
            rows.append(ReconRow(tr("finance.ca_pack.net_salaries_and_advances_given_against"), tr("finance.ca_pack.salary_register"), paid, salaries))
        return tuple(rows)


__all__ = ["ActivityRow", "AGE_BUCKETS", "CHECK_SECTIONS", "DISCLAIMER", "NOT_RECORDED", "AgeingRow", "BankBalance", "CAPack", "CAPackService",
           "CheckItem", "PackPeriod", "PeriodKind", "ReconRow", "RegisterRow", "Tax", "TaxSummary", "TransactionRow",
           "period_containing", "period_from", "period_matching", "recent_periods", "tax_summary"]  # fmt: skip
