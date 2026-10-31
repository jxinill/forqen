"""Finance AI as an assistant plugin: its read-only tools, routing rules and prompt wording.

Each tool retrieves only what it needs and computes figures with the existing Finance AI
functions (FinanceService.overview, calculations, insights, anomalies, the Metrics Center
engine). Results carry the period, data source and calculation used. Customer and supplier
names go through the core's redactor, which replaces them with neutral labels unless the user
chooses to share them.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from forqen.assistant.core.contracts import Fact, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from forqen.assistant.core.periods import (
    COMPARE_PARAMETERS,
    Period,
    PeriodName,
    is_whole_months,
    resolve_comparison,
    resolve_period,
    short_label,
)
from forqen.models.identity import Permission
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.followups import MIN_PAID_INVOICES, RANKING_RULE, customer_key, promises_between, week_of
from forqen.modules.finance.calculations import (
    TransactionFilter,
    compute_totals,
    expense_breakdown,
    filter_transactions,
)
from forqen.modules.finance.documents.service import DocumentService, figures_from_documents
from forqen.modules.finance.metrics.catalog import METRICS_BY_KEY
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.metrics.sources import suggest_ad_categories
from forqen.modules.finance.models import ProfitEffect, TransactionType
from forqen.models.money import change_percent, format_money, format_number, format_percent, percent
from forqen.modules.finance.service import FinanceService
from forqen.modules.finance.forecast import HORIZONS
from forqen.modules.finance.forecast_service import ForecastService
from forqen.modules.finance.billing import DocKind, DocStatus
from forqen.modules.finance.billing_service import BillingService
from forqen.modules.finance.ca_pack import PeriodKind, period_containing, period_matching
from forqen.services.auth import BusinessContext
from forqen.modules.finance.assistant_templates import INTENTS, TOPICS

MODULE_ID = "finance"
MAX_ROWS = 12
FORECAST_SOURCE = "Your starting balance, invoices, promised payments, supplier bills, planned payments and recent transactions"
RECORDS_SOURCE = "Your Forqen transaction records (imported files, uploaded statements and invoice payments)"


def _dates(period: Period) -> dict[str, Any]:
    """The period's dates for ToolResult (used by the core to compare figures and by tests to check the period)."""
    return {"period_start": period.start, "period_end": period.end}


def _money(paise: int) -> str:
    return format_money(paise)  # at the output's shared precision (the registry builds each output as one view)


def _pct(value: Decimal | None) -> str:
    return "not available" if value is None else format_percent(value)


def _name(tool: str) -> str:
    return f"{MODULE_ID}.{tool}"


PERIOD_PARAM = {
    "type": "string",
    "enum": [p.value for p in PeriodName],
    "description": "Reporting period. last_month = previous complete calendar month. this_financial_year = from 1 April. "
    "Use custom with start_date and end_date (YYYY-MM-DD) for specific dates.",
}
DATE_PARAMS = {
    "start_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"},
    "end_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"},
}
NO_PARAMS: dict[str, Any] = {"type": "object", "properties": {}}


def _period_schema(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS, **(extra or {})}, "required": ["period"]}


class FinanceTools:
    """The handlers behind the Finance tools. Every handler only reads data."""

    def __init__(self, finance: FinanceService, metrics: MetricsService, documents: DocumentService | None = None) -> None:
        self._finance = finance
        self._metrics = metrics
        self._documents = documents
        self._forecast = ForecastService(finance, documents)
        self._billing = BillingService(finance)

    # ------------------------------------------------------------------ helpers

    def _period(self, args: dict[str, Any]) -> Period:
        return resolve_period(args.get("period"), self._finance.today(), args.get("start_date"), args.get("end_date"))

    def _txns(self, ctx: BusinessContext, period: Period):
        return filter_transactions(self._finance.transactions(ctx), TransactionFilter(period.start, period.end))

    @staticmethod
    def _no_data(tool: str, title: str, period: Period) -> ToolResult:
        return ToolResult(tool, title, period.describe(), RECORDS_SOURCE,
                          missing=(f"No transactions are recorded for {period.describe()}.",), **_dates(period))  # fmt: skip

    def party_names(self, ctx: BusinessContext) -> list[str]:
        """Raw customer and supplier names in this business's records, for the core's leak check.

        Names that are also a category or a transaction-type word (e.g. a counterparty called "Owner"
        next to the type "Owner investment") are business vocabulary rather than identities and are left out.
        """
        txns = self._finance.transactions(ctx)
        vocabulary = [t.category.lower() for t in txns] + [t.label.lower() for t in TransactionType]
        names = {t.counterparty for t in txns} | {v.invoice.customer_name for v in self._finance.invoices(ctx)}
        out = []
        for name in names:
            name = (name or "").strip()
            word = re.compile(rf"(?<!\w){re.escape(name.lower())}(?!\w)")
            if name and not any(word.search(v) for v in vocabulary):
                out.append(name)
        return out

    # ------------------------------------------------------------------ tools

    def summary(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        t = overview.totals
        if t.transaction_count == 0:
            return self._no_data(_name("get_financial_summary"), "Financial summary", period)
        facts = [
            Fact("Revenue", _money(t.revenue_paise), amount=t.revenue_paise, unit="paise", headline=True),
            Fact("Expenses", _money(t.expenses_paise), amount=t.expenses_paise, unit="paise"),
            Fact("Net profit" if t.net_profit_paise >= 0 else "Net loss", _money(t.net_profit_paise), amount=t.net_profit_paise,
                 unit="paise"),
            Fact("Profit margin", _pct(t.profit_margin_pct), amount=t.profit_margin_pct,
                 unit="percent" if t.profit_margin_pct is not None else ""),
            Fact("Transactions", str(t.transaction_count), amount=t.transaction_count, unit="count"),
        ]  # fmt: skip
        for txn_type, paise in sorted(t.excluded_paise.items(), key=lambda kv: -kv[1]):
            facts.append(Fact(f"Not counted in profit: {txn_type.label}", _money(paise), amount=paise, unit="paise"))
        state = overview.state
        missing = ("Records include DEMO DATA, not real figures.",) if state.has_demo else ()
        return ToolResult(
            _name("get_financial_summary"), "Financial summary", period.describe(), RECORDS_SOURCE,
            "Revenue = Income − Refunds to customers; Expenses = Expense − Refunds from suppliers; "
            "Net profit = Revenue − Expenses; Margin = Net profit ÷ Revenue. Owner money, loans, assets, tax, "
            "transfers and uncategorised bank movements are excluded.",
            tuple(facts), missing=missing, period_start=period.start, period_end=period.end,
        )  # fmt: skip

    def cash_position(self, ctx, args, names: Redactor) -> ToolResult:
        """The Home "Cash & receivables" figures: the bank balance on the latest uploaded statement, money in and out
        in the period (the Metrics Center's imported cash figures) and what customers owe as of today."""
        period = self._period(args)
        today = self._finance.today()
        tool = _name("get_cash_position")
        facts: list[Fact] = []
        missing: list[str] = []
        statement = self._documents.latest_bank_balance(ctx) if self._documents is not None else None
        if statement is not None:
            facts.append(Fact("Bank balance (latest statement)", _money(statement.closing_balance_paise),
                              amount=statement.closing_balance_paise, unit="paise", headline=True))  # fmt: skip
            if statement.period_end:
                facts.append(Fact("Statement ends on", f"{statement.period_end:%d %b %Y}"))
        else:
            missing.append("No bank statement with a closing balance has been uploaded, so Forqen does not know the bank balance.")
        txns = self._txns(ctx, period)
        if txns:
            figures = self._metrics.imported_figures(ctx, period.start or txns[0].date, period.end or today)
            cash_in, cash_out = figures.get("cash_inflows"), figures.get("cash_outflows")
            if cash_in is not None and cash_out is not None and cash_in.value is not None and cash_out.value is not None:
                money_in, money_out = int(cash_in.value * 100), int(cash_out.value * 100)  # exact rupees and paise
                facts += [Fact("Money in", _money(money_in), amount=money_in, unit="paise"),
                          Fact("Money out", _money(money_out), amount=money_out, unit="paise"),
                          Fact("Net cash flow", _money(money_in - money_out), amount=money_in - money_out, unit="paise")]  # fmt: skip
        else:
            missing.append(f"No transactions are recorded for {period.describe()}.")
        invoices = self._finance.invoices(ctx)
        if invoices:  # no figures at all for a business without invoices (never a made-up ₹0)
            open_views = [v for v in invoices if v.outstanding_paise > 0]
            owed = sum(v.outstanding_paise for v in open_views)
            facts.append(Fact("Owed by customers (today)", _money(owed), amount=owed, unit="paise"))
            facts.append(Fact("Open invoices", str(len(open_views)), amount=len(open_views), unit="count"))
        else:
            missing.append("No invoices have been added in Forqen.")
        if self._finance.data_state(ctx).has_demo:
            missing.append("Records include DEMO DATA, not real figures.")
        return ToolResult(
            tool, "Cash position", period.describe(), RECORDS_SOURCE + " and your uploaded bank statements",
            "Bank balance = the closing balance on the latest uploaded statement (not updated after it). Money in (cash inflows) and "
            "money out (cash outflows) = payments actually received and made in the period (not Pending). Net cash flow = "
            "Cash inflows − Cash outflows. "
            "Owed by customers = open invoices − payments recorded, as of today.",
            tuple(facts), missing=tuple(missing), period_start=period.start, period_end=period.end,
        )  # fmt: skip

    def compare(self, ctx, args, names: Redactor) -> ToolResult:
        latest, before = resolve_comparison(args, self._finance.today())
        months = latest.start.month == latest.end.month and is_whole_months(latest) and is_whole_months(before)
        title = "Month-on-month comparison" if months else "Period comparison"
        dates = {"period_start": latest.start, "period_end": latest.end}
        all_txns = self._finance.transactions(ctx)
        a = filter_transactions(all_txns, TransactionFilter(latest.start, latest.end))
        b = filter_transactions(all_txns, TransactionFilter(before.start, before.end))
        if not a or not b:
            missing = [f"No transactions recorded in {p.label}." for p, txns in ((latest, a), (before, b)) if not txns]
            return ToolResult(_name("compare_periods"), title, f"{before.label} vs {latest.label}",
                              RECORDS_SOURCE, missing=tuple(missing), **dates)  # fmt: skip
        ta, tb = compute_totals(a), compute_totals(b)

        def change(new: int, old: int) -> str:
            diff = new - old
            pct = f" ({format_percent(change_percent(new, old), signed=True)})" if old > 0 else ""
            return f"{_money(diff) if diff < 0 else '+' + _money(diff)}{pct}"

        facts = [
            Fact(f"Revenue {latest.label}", _money(ta.revenue_paise), amount=ta.revenue_paise),
            Fact(f"Revenue {before.label}", _money(tb.revenue_paise), amount=tb.revenue_paise),
            Fact("Revenue change", change(ta.revenue_paise, tb.revenue_paise), amount=ta.revenue_paise - tb.revenue_paise),
            Fact(f"Expenses {latest.label}", _money(ta.expenses_paise), amount=ta.expenses_paise),
            Fact(f"Expenses {before.label}", _money(tb.expenses_paise), amount=tb.expenses_paise),
            Fact("Expenses change", change(ta.expenses_paise, tb.expenses_paise), amount=ta.expenses_paise - tb.expenses_paise),
            Fact(f"Net profit {latest.label}", _money(ta.net_profit_paise), amount=ta.net_profit_paise),
            Fact(f"Net profit {before.label}", _money(tb.net_profit_paise), amount=tb.net_profit_paise),
            Fact("Net profit change", change(ta.net_profit_paise, tb.net_profit_paise),
                 amount=ta.net_profit_paise - tb.net_profit_paise),
        ]  # fmt: skip
        ca = {c.category: c.amount_paise for c in expense_breakdown(a)}
        cb = {c.category: c.amount_paise for c in expense_breakdown(b)}
        moves = sorted(({"category": k, latest.label: _money(ca.get(k, 0)), before.label: _money(cb.get(k, 0)),
                         "change": change(ca.get(k, 0), cb.get(k, 0)), "_d": ca.get(k, 0) - cb.get(k, 0)}
                        for k in set(ca) | set(cb)), key=lambda r: (-abs(r["_d"]), r["category"]))  # ties: by name, stable
        rows = tuple({k: v for k, v in r.items() if k != "_d"} for r in moves[:MAX_ROWS])
        if latest.label == short_label(latest.start, latest.end) and before.label == short_label(before.start, before.end):
            complete = "complete months" if is_whole_months(latest) and is_whole_months(before) else latest.note
            period_text = f"{before.label} vs {latest.label}" + (f" ({complete})" if complete else "")
        else:  # a named period was asked for: its relative wording, with the dates
            period_text = f"{before.describe()} vs {latest.describe()}"
        return ToolResult(
            _name("compare_periods"), title, period_text,
            RECORDS_SOURCE, "Same definitions as the Finance overview; category changes are net expenses per category.",
            tuple(facts), rows, **dates,
        )  # fmt: skip

    def expenses(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data(_name("get_expense_breakdown"), "Expenses by category", period)
        rows = tuple({"category": c.category, "amount": _money(c.amount_paise), "share": format_percent(c.share_pct)}
                     for c in expense_breakdown(txns)[:MAX_ROWS])  # fmt: skip
        total = compute_totals(txns).expenses_paise
        return ToolResult(_name("get_expense_breakdown"), "Expenses by category", period.describe(), RECORDS_SOURCE,
                          "Per category: Expense − Refunds from suppliers.",
                          (Fact("Total expenses", _money(total), amount=total, unit="paise"),), rows,
                          period_start=period.start, period_end=period.end)  # fmt: skip

    def revenue(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data(_name("get_revenue_breakdown"), "Revenue breakdown", period)
        by_cat: dict[str, int] = {}
        by_customer: dict[str, int] = {}
        for t in txns:
            sign = {ProfitEffect.REVENUE: 1, ProfitEffect.REVENUE_REDUCTION: -1}.get(t.txn_type.effect)
            if sign:
                by_cat[t.category] = by_cat.get(t.category, 0) + sign * t.amount_paise
                label = names(t.counterparty, "Customer")
                by_customer[label] = by_customer.get(label, 0) + sign * t.amount_paise
        total = compute_totals(txns).revenue_paise
        rows = [{"category": k, "revenue": _money(v)} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]
        rows += [{"customer": k, "revenue": _money(v)} for k, v in sorted(by_customer.items(), key=lambda kv: -kv[1])[:5]]
        source = RECORDS_SOURCE + names.when_redacted("; customer names replaced with labels for privacy")
        return ToolResult(_name("get_revenue_breakdown"), "Revenue breakdown", period.describe(), source,
                          "Income − Refunds to customers, grouped by category and by customer.",
                          (Fact("Total revenue", _money(total), amount=total, unit="paise"),), tuple(rows),
                          period_start=period.start, period_end=period.end)  # fmt: skip

    def trend(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        if not overview.monthly:
            return self._no_data(_name("get_monthly_trend"), "Monthly trend", period)
        rows = tuple({"month": m.label, "revenue": _money(m.revenue_paise), "expenses": _money(m.expenses_paise),
                      "net_profit": _money(m.net_profit_paise)} for m in overview.monthly[-MAX_ROWS:])  # fmt: skip
        shown = () if len(overview.monthly) <= MAX_ROWS else (f"Showing the latest {MAX_ROWS} months of {len(overview.monthly)}.",)
        return ToolResult(_name("get_monthly_trend"), "Monthly trend", period.describe(), RECORDS_SOURCE,
                          "Calendar months; same definitions as the Finance overview.", rows=rows, missing=shown,
                          period_start=period.start, period_end=period.end)  # fmt: skip

    def receivables(self, ctx, args, names: Redactor) -> ToolResult:
        views = self._finance.invoices(ctx)
        today = self._finance.today()
        open_views = [v for v in views if v.outstanding_paise > 0]
        source = "Your Forqen invoices and recorded payments" + names.when_redacted("; customer names replaced with labels")
        if not views:
            return ToolResult(_name("get_receivables"), "Money owed to you", f"As of {today:%d %b %Y}", source,
                              missing=("No invoices have been added in Forqen.",))  # fmt: skip
        overdue = [v for v in open_views if v.days_overdue > 0]
        outstanding_paise = sum(v.outstanding_paise for v in open_views)
        overdue_paise = sum(v.outstanding_paise for v in overdue)
        facts = (
            Fact("Outstanding", _money(outstanding_paise), amount=outstanding_paise),
            Fact("Overdue", _money(overdue_paise), amount=overdue_paise),
            Fact("Open invoices", str(len(open_views)), amount=len(open_views)),
            Fact("Overdue invoices", str(len(overdue)), amount=len(overdue)),
        )
        rows = tuple({"invoice": v.invoice.invoice_number, "customer": names(v.invoice.customer_name, "Customer"),
                      "outstanding": _money(v.outstanding_paise), "status": v.status_label, "days_overdue": v.days_overdue}
                     for v in sorted(open_views, key=lambda v: -v.days_overdue)[:MAX_ROWS])  # fmt: skip
        return ToolResult(_name("get_receivables"), "Money owed to you", f"As of {today:%d %b %Y}", source,
                          "Outstanding = invoice amount − payments recorded; overdue = past due date. Invoices are not revenue.",
                          facts, rows)  # fmt: skip

    def followup_list(self, ctx, args, names: Redactor) -> ToolResult:
        """Who to call: customers with overdue invoices in the Collections order, and promised payments in a period
        (this week unless one is given). Follow-up notes are free text and never part of the result."""
        today = self._finance.today()
        if "period" in args:  # a given period is resolved (and refused if it is not a period); none: this week
            period = self._period(args)
            start, end, label = period.start, period.end, period.describe()
        else:
            start, end = week_of(today)
            label = f"this week ({start:%d %b} to {end:%d %b %Y})"
        source = "Your Forqen invoices, payments and follow-ups" + names.when_redacted("; customer names replaced with labels")
        rows = self._finance.collections(ctx)
        followups = self._finance.followups(ctx)
        owed = {r.key: r.owed_paise for r in rows}
        promises = promises_between(followups, start, end)
        if not self._finance.invoices(ctx):
            return ToolResult(_name("get_followup_list"), "Who to follow up with", f"As of {today:%d %b %Y}", source,
                              missing=("No invoices have been added in Forqen.",), period_start=start, period_end=end)  # fmt: skip
        by_amount = {r.key: n for n, r in enumerate(sorted(rows, key=lambda r: (-r.owed_paise, r.customer_name.lower())), start=1)}
        overdue_rows = tuple({
            "list": "overdue", "rank": n, "customer": names(r.customer_name, "Customer"), "overdue_group": r.bucket_label,
            "overdue": _money(r.overdue_paise), "owed": _money(r.owed_paise), "owed_rank": by_amount[r.key],
            "oldest_invoice": r.oldest.invoice_number, "days_overdue": r.oldest.days_overdue,
            "last_payment": f"{r.last_payment:%d %b %Y}" if r.last_payment else "none recorded",
            "last_followup": f"{r.last_followup.label}, {r.last_followup.followup_date:%d %b %Y}" if r.last_followup else "none",
            "promised_date": f"{r.promised_date:%d %b %Y}" if r.promised_date else "none",
            "promise_passed": "yes" if r.promise_passed else "no",
        } for n, r in enumerate(rows[:MAX_ROWS], start=1))  # fmt: skip
        promise_rows = tuple({
            "list": "promise", "customer": names(f.customer_name, "Customer"), "promised_date": f"{f.promised_date:%d %b %Y}",
            "still_owed": _money(owed.get(customer_key(f.customer_id, f.customer_name), 0)),
        } for f in promises[:MAX_ROWS])  # fmt: skip
        overdue_paise = sum(r.overdue_paise for r in rows)
        facts = (
            Fact("Customers overdue", str(len(rows)), amount=len(rows)),
            Fact("Overdue", _money(overdue_paise), amount=overdue_paise),
            Fact("Promised dates passed", str(sum(r.promise_passed for r in rows)), amount=sum(r.promise_passed for r in rows)),
            Fact("Promises in the period", str(len(promises)), amount=len(promises)),
        )
        return ToolResult(_name("get_followup_list"), "Who to follow up with", f"As of {today:%d %b %Y}; promises {label}",
                          source, RANKING_RULE, facts, overdue_rows + promise_rows, period_start=start, period_end=end)  # fmt: skip

    def payment_behaviour(self, ctx, args, names: Redactor) -> ToolResult:
        today = self._finance.today()
        source = "Your Forqen invoices and recorded payments" + names.when_redacted("; customer names replaced with labels")
        behaviour = self._finance.payment_behaviour(ctx)
        if not behaviour:
            return ToolResult(_name("get_payment_behaviour"), "How customers have paid", f"As of {today:%d %b %Y}", source,
                              missing=("No invoices have been added in Forqen.",))  # fmt: skip
        enough = [b for b in behaviour if b.enough_history]
        rows = tuple({
            "customer": names(b.customer_name, "Customer"), "paid_invoices": b.paid_invoices,
            "average_days_late": format_number(b.avg_days_late) if b.enough_history else "not enough history",
            "paid_on_time": _pct(b.on_time_pct) if b.enough_history else "not enough history",
        } for b in behaviour[:MAX_ROWS])  # fmt: skip
        facts = (Fact("Customers with enough history", str(len(enough)), amount=len(enough)),)
        return ToolResult(_name("get_payment_behaviour"), "How customers have paid", f"As of {today:%d %b %Y}", source,
                          f"Based on their past invoices: only fully paid invoices count; days late = the date of the payment "
                          f"that completed the invoice minus its due date (0 if on time). Shown only with at least "
                          f"{MIN_PAID_INVOICES} paid invoices.", facts, rows)  # fmt: skip

    def payables(self, ctx, args, names: Redactor) -> ToolResult:
        """What the business owes suppliers as of today, by supplier (oldest due first), and the overdue bills. Bill
        notes are free text and never part of the result."""
        today = self._finance.today()
        source = "Your Forqen supplier bills and their payments" + names.when_redacted("; supplier names replaced with labels")
        if not self._finance.bills(ctx):
            return ToolResult(_name("get_payables"), "What you owe suppliers", f"As of {today:%d %b %Y}", source,
                              missing=("No supplier bills have been added in Forqen.",))  # fmt: skip
        p = self._finance.payables(ctx)
        facts = (
            Fact("You owe", _money(p.owed_paise), amount=p.owed_paise),
            Fact("Overdue", _money(p.overdue_paise), amount=p.overdue_paise),
            Fact("Due this week", _money(p.due_this_week_paise), amount=p.due_this_week_paise),
            Fact("Due in the next 30 days", _money(p.due_next_30_days_paise), amount=p.due_next_30_days_paise),
            Fact("Open bills", str(p.open_bills), amount=p.open_bills),
            Fact("Overdue bills", str(p.overdue_bills), amount=p.overdue_bills),
        )
        suppliers = tuple({"list": "supplier", "supplier": names(s.supplier_name, "Supplier"), "owed": _money(s.owed_paise),
                           "overdue": _money(s.overdue_paise), "oldest_due": f"{s.oldest_due:%d %b %Y}", "open_bills": len(s.bills)}
                          for s in p.by_supplier[:MAX_ROWS])  # fmt: skip
        overdue = sorted((v for s in p.by_supplier for v in s.bills if v.days_overdue), key=lambda v: -v.days_overdue)
        bills = tuple({"list": "overdue", "supplier": names(v.bill.supplier_name, "Supplier"), "bill": v.bill.bill_number,
                       "due": f"{v.bill.due_date:%d %b %Y}", "outstanding": _money(v.outstanding_paise), "days_overdue": v.days_overdue}
                      for v in overdue[:MAX_ROWS])  # fmt: skip
        return ToolResult(_name("get_payables"), "What you owe suppliers", f"As of {today:%d %b %Y}", source,
                          "Owed = bill amount − payments recorded or linked; overdue = past the due date. Bills are not "
                          "expenses: profit comes from transactions.", facts, suppliers + bills)  # fmt: skip

    def bills_due(self, ctx, args, names: Redactor) -> ToolResult:
        """Unpaid supplier bills whose due date falls in a period (this week unless one is given)."""
        today = self._finance.today()
        if "period" in args:  # a given period is resolved (and refused if it is not a period); none: this week
            period = self._period(args)
            start, end, label = period.start, period.end, period.describe()
        else:
            start, end = week_of(today)
            label = f"this week ({start:%d %b} to {end:%d %b %Y})"
        source = "Your Forqen supplier bills and their payments" + names.when_redacted("; supplier names replaced with labels")
        views = self._finance.bills(ctx)
        if not views:
            return ToolResult(_name("get_bills_due"), "Bills due", label, source, missing=("No supplier bills have been added in Forqen.",),
                              period_start=start, period_end=end)  # fmt: skip
        due = sorted((v for v in views if v.outstanding_paise > 0 and (start is None or v.bill.due_date >= start)
                      and (end is None or v.bill.due_date <= end)), key=lambda v: (v.bill.due_date, v.bill.bill_number))  # fmt: skip
        total = sum(v.outstanding_paise for v in due)
        facts = (Fact("Bills due", str(len(due)), amount=len(due)), Fact("Amount due", _money(total), amount=total))
        rows = tuple({"supplier": names(v.bill.supplier_name, "Supplier"), "bill": v.bill.bill_number, "due": f"{v.bill.due_date:%d %b %Y}",
                      "outstanding": _money(v.outstanding_paise), "status": v.status.label} for v in due[:MAX_ROWS])  # fmt: skip
        return ToolResult(_name("get_bills_due"), "Bills due", label, source, "Unpaid supplier bills with a due date in the period.",
                          facts, rows, period_start=start, period_end=end)  # fmt: skip

    def _no_balance(self, tool: str, today) -> ToolResult:
        return ToolResult(_name(tool), "Cash forecast", f"From {today:%d %b %Y}", FORECAST_SOURCE,
                          missing=("Forqen does not know the current bank and cash balance, so there is no forecast. Add today's "
                                   "balance on the Cash forecast page, or import a bank statement whose balances reconcile.",))  # fmt: skip

    def cash_forecast(self, ctx, args, names: Redactor) -> ToolResult:
        """The projected balance for the next 30, 60 or 90 days: an estimate (see forqen/modules/finance/forecast.py)."""
        today = self._finance.today()
        horizon = int(args.get("horizon_days") or 30)
        if horizon not in HORIZONS:
            return ToolResult(_name("get_cash_forecast"), "Cash forecast", "", FORECAST_SOURCE,
                              error="The forecast covers 30, 60 or 90 days.")  # fmt: skip
        fc = self._forecast.forecast(ctx, horizon)
        if fc is None:
            return self._no_balance("get_cash_forecast", today)
        facts = (
            Fact("Starting balance", _money(fc.start.amount_paise), amount=fc.start.amount_paise),
            Fact("Starting balance date", f"{fc.start.as_of:%d %b %Y}"),
            Fact("Lowest projected balance", _money(fc.lowest.closing_paise), amount=fc.lowest.closing_paise),
            Fact("Lowest on", f"{fc.lowest.day:%d %b %Y}"),
            Fact("Projected balance at the end", _money(fc.closing_paise), amount=fc.closing_paise),
            Fact("End date", f"{fc.end:%d %b %Y}"),
            Fact("Days below zero", str(len(fc.below_zero)), amount=len(fc.below_zero)),
            Fact("First day below zero", f"{fc.below_zero[0]:%d %b %Y}" if fc.below_zero else "none"),
            Fact("Days below the safety buffer", str(len(fc.below_buffer)), amount=len(fc.below_buffer)),
            Fact("Overdue invoices not counted", _money(fc.overdue_not_counted_paise), amount=fc.overdue_not_counted_paise),
        )
        weeks = tuple({"list": "week", "week": f"{w.start:%d %b} to {w.end:%d %b %Y}", "money_in": _money(w.in_paise),
                       "money_out": _money(w.out_paise), "balance_at_week_end": _money(w.closing_paise)} for w in fc.weeks)  # fmt: skip
        payments = tuple({"list": "payment", "date": f"{i.day:%d %b %Y}", "payment": i.label,
                          "to": names(i.party, "Supplier") if i.party else "", "amount": _money(i.amount_paise)}
                         for i in fc.biggest_payments)  # fmt: skip
        missing = (f"Starting balance is {fc.start.days_old(today)} days old.",) if fc.start.stale(today) else ()
        return ToolResult(_name("get_cash_forecast"), "Cash forecast (estimate)", f"{today:%d %b %Y} to {fc.end:%d %b %Y}",
                          FORECAST_SOURCE, fc.summary_line, facts, weeks + payments, missing, period_start=today, period_end=fc.end)  # fmt: skip

    def projected_balance(self, ctx, args, names: Redactor) -> ToolResult:
        """The projected balance at the end of one day within the next 90 days (an estimate)."""
        today = self._finance.today()
        tool = "get_projected_balance"
        try:
            day = date.fromisoformat(str(args.get("date") or ""))
        except ValueError:
            return ToolResult(_name(tool), "Projected balance", "", FORECAST_SOURCE, error="Give the date as YYYY-MM-DD.")
        if not today <= day < today + timedelta(days=90):
            return ToolResult(_name(tool), "Projected balance", "", FORECAST_SOURCE,
                              error=f"The forecast covers {today:%d %b %Y} to {today + timedelta(days=89):%d %b %Y}.")  # fmt: skip
        horizon = next(h for h in HORIZONS if day < today + timedelta(days=h))
        fc = self._forecast.forecast(ctx, horizon)
        if fc is None:
            return self._no_balance(tool, today)
        d = fc.balance_on(day)
        on_day = tuple({"date": f"{i.day:%d %b %Y}", "item": i.label, "party": names(i.party, "Party") if i.party else "",
                        "direction": "in" if i.kind.is_in else "out", "amount": _money(i.amount_paise)}
                       for i in fc.items if i.day == day and i.ref != "everyday")  # fmt: skip
        facts = (
            Fact(f"Projected balance on {day:%d %b %Y}", _money(d.closing_paise), amount=d.closing_paise),
            Fact("Money in that day", _money(d.in_paise), amount=d.in_paise),
            Fact("Money out that day", _money(d.out_paise), amount=d.out_paise),
            Fact("Starting balance", _money(fc.start.amount_paise), amount=fc.start.amount_paise),
            Fact("Overdue invoices not counted", _money(fc.overdue_not_counted_paise), amount=fc.overdue_not_counted_paise),
        )
        return ToolResult(_name(tool), "Projected balance (estimate)", f"{day:%d %b %Y}", FORECAST_SOURCE, fc.summary_line, facts, on_day,
                          period_start=day, period_end=day)  # fmt: skip

    def invoices_issued(self, ctx, args, names: Redactor) -> ToolResult:
        """Invoices dated in a period (made in Forqen or added and imported), with their total; cancelled Forqen
        invoices are counted separately and not in the total. Invoices are not revenue."""
        period = self._period(args)
        tool = _name("get_invoices_issued")
        source = "Your Forqen invoices" + names.when_redacted("; customer names replaced with labels")
        views = [v for v in self._finance.invoices(ctx)
                 if (period.start is None or v.invoice.issue_date >= period.start) and (period.end is None or v.invoice.issue_date <= period.end)]  # fmt: skip
        cancelled = [d for d in self._billing.docs(ctx, DocKind.INVOICE) if d.status is DocStatus.CANCELLED
                     and (period.start is None or d.doc_date >= period.start) and (period.end is None or d.doc_date <= period.end)]  # fmt: skip
        if not views and not cancelled:
            return ToolResult(tool, "Invoices issued", period.describe(), source, missing=(f"No invoices are dated {period.describe()}.",),
                              **_dates(period))  # fmt: skip
        total = sum(v.invoice.amount_paise for v in views)
        outstanding = sum(v.outstanding_paise for v in views)
        facts = (Fact("Invoices issued", str(len(views)), amount=len(views)), Fact("Amount invoiced", _money(total), amount=total),
                 Fact("Still unpaid", _money(outstanding), amount=outstanding),
                 Fact("Cancelled invoices (not counted)", str(len(cancelled)), amount=len(cancelled)))  # fmt: skip
        rows = tuple({"invoice": v.invoice.invoice_number, "customer": names(v.invoice.customer_name, "Customer"),
                      "date": f"{v.invoice.issue_date:%d %b %Y}", "amount": _money(v.invoice.amount_paise), "status": v.status_label}
                     for v in sorted(views, key=lambda v: (v.invoice.issue_date, v.invoice.invoice_number))[:MAX_ROWS])  # fmt: skip
        return ToolResult(tool, "Invoices issued", period.describe(), source,
                          "Invoices dated in the period (cancelled ones left out). Invoices are not revenue until paid.", facts, rows,
                          **_dates(period))  # fmt: skip

    def ca_pack_link(self, ctx, args, names: Redactor) -> ToolResult:
        """Where to download the CA pack for a period: a link to the CA pack page. The pack itself is built only when the
        user downloads it there, never in the chat."""
        period = self._period(args)
        tool = _name("get_ca_pack_link")
        source = "The CA pack page (Finance → CA pack)"
        if not ctx.can(Permission.FINANCE_PACK):
            return ToolResult(tool, "CA pack", period.describe(), source, missing=(
                f"Only the Owner and Accountants can download the CA pack; your role here is {ctx.role.label}.",), **_dates(period))
        fy = ctx.business.fy_start_month
        pack = period_matching(period.start, period.end, fy)
        today = self._finance.today()
        if pack is None and period.start is not None and period.end == today:  # a month, quarter or year still in progress
            pack = next((p for kind in PeriodKind if (p := period_containing(kind, period.start, fy)).start == period.start
                         and p.end >= today), None)  # fmt: skip
        if pack is None:
            return ToolResult(tool, "CA pack", period.describe(), source, missing=(
                f"The CA pack covers a month, a quarter or a financial year; {period.describe()} is none of these. Choose one "
                "on the CA pack page.",), link=("finance-ca-pack", "Open the CA pack page", ()), **_dates(period))  # fmt: skip
        return ToolResult(tool, "CA pack", pack.label, source, "The workbook and PDF cover are prepared when you download them.",
                          (Fact("CA pack period", pack.label),),
                          link=("finance-ca-pack", f"Open the CA pack for {pack.label}", (("kind", str(pack.kind)),
                                                                                          ("start", pack.start.isoformat()))),
                          **_dates(period))  # fmt: skip

    def open_quotations(self, ctx, args, names: Redactor) -> ToolResult:
        """Quotations sent and still valid (pending a reply), plus how many drafts and expired ones there are."""
        today = self._finance.today()
        tool = _name("get_open_quotations")
        source = "Your Forqen quotations" + names.when_redacted("; customer names replaced with labels")
        quotes = self._billing.docs(ctx, DocKind.QUOTATION)
        if not quotes:
            return ToolResult(tool, "Pending quotations", f"As of {today:%d %b %Y}", source, missing=("No quotations have been made in Forqen.",))
        pending = sorted((q for q in quotes if q.status is DocStatus.SENT and q.due_date >= today), key=lambda q: (q.due_date, q.number or ""))
        expired = [q for q in quotes if q.status is DocStatus.SENT and q.due_date < today]
        drafts = [q for q in quotes if q.status is DocStatus.DRAFT]
        value = sum(q.total_paise for q in pending)
        facts = (Fact("Pending quotations", str(len(pending)), amount=len(pending)), Fact("Pending value", _money(value), amount=value),
                 Fact("Expired without a reply", str(len(expired)), amount=len(expired)), Fact("Drafts not sent", str(len(drafts)), amount=len(drafts)))  # fmt: skip
        rows = tuple({"quotation": q.number, "customer": names(q.customer_name, "Customer"), "date": f"{q.doc_date:%d %b %Y}",
                      "valid_until": f"{q.due_date:%d %b %Y}", "total": _money(q.total_paise)} for q in pending[:MAX_ROWS])  # fmt: skip
        return ToolResult(tool, "Pending quotations", f"As of {today:%d %b %Y}", source,
                          "Pending = sent, not yet accepted or declined, and still valid.", facts, rows)  # fmt: skip

    def private_texts(self, ctx: BusinessContext) -> list[str]:
        """Follow-up notes and bill notes: free text the business typed, never sent to an AI provider (like Admin's task
        text)."""
        return ([f.note for f in self._finance.followups(ctx) if f.note.strip()]
                + [v.bill.notes for v in self._finance.bills(ctx) if v.bill.notes.strip() and v.bill.source != "purchase"])  # fmt: skip

    def unusual(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data(_name("find_unusual_transactions"), "Unusual transactions", period)
        found = find_unusual_transactions(txns)
        rows = tuple({"date": a.transaction.date.isoformat(), "type": a.transaction.txn_type.label,
                      "category": a.transaction.category, "amount": _money(a.transaction.amount_paise),
                      "counterparty": names(a.transaction.counterparty), "reason": a.reason}
                     for a in found[:MAX_ROWS])  # fmt: skip
        return ToolResult(_name("find_unusual_transactions"), "Unusual transactions", period.describe(), RECORDS_SOURCE,
                          "Rules: > 3× the category median (with ≥ 5 to compare); one expense > 25% of all expenses; "
                          "same date, amount, type and counterparty recorded twice.",
                          (Fact("Transactions checked", str(len(txns)), amount=len(txns)),
                           Fact("Flagged", str(len(found)), amount=len(found))), rows, **_dates(period))  # fmt: skip

    def advertising(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        tool = _name("get_advertising_performance")
        if not txns:
            return self._no_data(tool, "Advertising performance", period)
        categories = suggest_ad_categories({t.category for t in txns})
        if not categories:
            return ToolResult(tool, "Advertising performance", period.describe(), RECORDS_SOURCE,
                              missing=("No expense category looks like advertising (e.g. Marketing, Ads). "
                                       "Tell me which category holds ad spend, or record ad spend under a Marketing category.",),
                              **_dates(period))  # fmt: skip
        ad = compute_totals([t for t in txns if t.category in categories]).expenses_paise
        revenue = compute_totals(txns).revenue_paise
        share = percent(ad, revenue) if revenue > 0 else None
        facts = [Fact("Ad spend", _money(ad), amount=ad), Fact("Total revenue", _money(revenue), amount=revenue),
                 Fact("Ad spend as % of revenue", _pct(share), amount=share)]  # fmt: skip
        spend = Decimal(ad) / 100
        provided = {k: args[k] for k in ("attributed_revenue", "clicks", "impressions", "conversions") if args.get(k) is not None}
        computed = []
        for key, inputs in (
            ("roas", {"attributed_revenue": provided.get("attributed_revenue"), "ad_spend": spend}),
            ("cpc", {"ad_spend": spend, "clicks": provided.get("clicks")}),
            ("ctr", {"clicks": provided.get("clicks"), "impressions": provided.get("impressions")}),
            ("cpa", {"ad_spend": spend, "conversions": provided.get("conversions")}),
        ):
            if all(v is not None for v in inputs.values()):
                result = self._metrics.calculate(key, inputs)
                value = result.display if result.is_available else f"not available: {result.message}"
                computed.append(Fact(METRICS_BY_KEY[key].name, value, "provided"))
        missing = [] if "attributed_revenue" in provided else [
            "ROAS needs attributed revenue from your ad platform (e.g. Meta Ads or Google Ads Manager); it is not in your records."]
        return ToolResult(tool, "Advertising performance", period.describe(),
                          f"{RECORDS_SOURCE}; ad spend = expenses in {', '.join(sorted(categories))}"
                          + ("; platform figures as stated by you" if provided else ""),
                          "Ad spend % = ad spend ÷ revenue. ROAS = attributed revenue ÷ ad spend (attributed revenue is not "
                          "necessarily extra revenue, and ROAS is not profit).",
                          tuple(facts + computed), missing=tuple(missing), **_dates(period))  # fmt: skip

    def calculate_metric(self, ctx, args, names: Redactor) -> ToolResult:
        key = str(args.get("metric_key", ""))
        metric = METRICS_BY_KEY.get(key)
        if metric is None:
            return ToolResult(_name("calculate_metric"), "Metric", error=f"Unknown metric “{key}”.")
        inputs = {str(item.get("name")): item.get("value") for item in args.get("inputs") or [] if isinstance(item, dict)}
        result = self._metrics.calculate(key, inputs)
        facts = [Fact(spec.label, str(inputs[spec.key]), "provided") for spec in metric.inputs if spec.key in inputs]
        facts.append(Fact(metric.name, result.display if result.is_available else f"not available ({result.status.label})",
                          "estimate" if metric.always_estimate else "provided"))  # fmt: skip
        missing = () if result.is_available else (result.message,)
        return ToolResult(_name("calculate_metric"), metric.name, "", "Values stated by you in this conversation",
                          metric.formula, tuple(facts), missing=missing)  # fmt: skip

    def insights(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        # Insight texts are written for the owner and can name a customer (e.g. the oldest overdue invoice);
        # replace those names with the redactor's labels before the text leaves this tool.
        parties = sorted(self.party_names(ctx), key=len, reverse=True)
        pattern = re.compile("|".join(rf"(?<!\w){re.escape(p)}(?!\w)" for p in parties)) if parties else None

        def private(text: str) -> str:
            return pattern.sub(lambda m: names(m.group(0), "Customer"), text) if pattern else text

        rows = tuple({"kind": i.kind.value, "observation": private(i.title), "basis": private(i.explanation)}
                     for i in overview.insights)  # fmt: skip
        return ToolResult(_name("get_financial_insights"), "Rule-based insights", period.describe(), RECORDS_SOURCE,
                          "Transparent rules: ≥ 10% month-on-month changes, loss months, categories ≥ 35% of expenses, overdue invoices.",
                          rows=rows, **_dates(period))  # fmt: skip

    def coverage(self, ctx, args, names: Redactor) -> ToolResult:
        txns = self._finance.transactions(ctx)
        state = self._finance.data_state(ctx)
        unclassified = [t for t in txns if t.txn_type in (TransactionType.UNCATEGORISED_IN, TransactionType.UNCATEGORISED_OUT)]
        invoices = state.real_invoices + state.demo_invoices
        facts = [Fact("Transactions", str(len(txns)), amount=len(txns)), Fact("Invoices", str(invoices), amount=invoices)]
        if txns:
            facts.insert(0, Fact("Date range", f"{min(t.date for t in txns):%d %b %Y} – {max(t.date for t in txns):%d %b %Y}"))
        if unclassified:
            facts.append(Fact("Unclassified bank movements (not in profit)", f"{len(unclassified)} totalling "
                              f"{_money(sum(t.amount_paise for t in unclassified))}"))  # fmt: skip
        if state.has_demo:
            facts.append(Fact("Note", "Some records are DEMO DATA"))
        return ToolResult(_name("get_data_coverage"), "Data available", f"As of {self._finance.today():%d %b %Y}",
                          RECORDS_SOURCE, facts=tuple(facts), missing=() if txns else ("No transactions recorded yet.",))  # fmt: skip

    def billing_status(self, ctx, args, names: Redactor) -> ToolResult:
        """Invoices issued in the period: billed, paid within the period, still unpaid at its end; plus money
        received in the period for invoices issued before it, and refunds to customers in the period."""
        period = self._period(args)
        tool = _name("get_billing_status")
        in_period = lambda d: (period.start is None or d >= period.start) and (period.end is None or d <= period.end)  # noqa: E731
        before = lambda d: period.start is not None and d < period.start  # noqa: E731
        billed = paid_within = earlier_received = issued = 0
        all_payments = self._finance.payments_by_invoice(ctx)
        for view in self._finance.invoices(ctx):
            payments = all_payments.get(view.invoice.id, [])
            if in_period(view.invoice.issue_date):
                issued += 1
                billed += view.invoice.amount_paise
                paid_within += sum(p.amount_paise for p in payments if in_period(p.payment_date))
            elif before(view.invoice.issue_date):
                earlier_received += sum(p.amount_paise for p in payments if in_period(p.payment_date))
        txns = self._txns(ctx, period)
        if not issued and not earlier_received and not txns:
            return ToolResult(tool, "Invoices billed and paid", period.describe(), "Your Forqen invoices and recorded payments",
                              missing=(f"No invoices, payments or transactions are recorded for {period.describe()}.",),
                              period_start=period.start, period_end=period.end)  # fmt: skip
        totals = compute_totals(txns)
        unpaid = billed - paid_within
        facts = (
            Fact("Invoices issued", str(issued), amount=issued, unit="count"),
            Fact("Invoiced", _money(billed), amount=billed, unit="paise"),
            Fact("Paid within the period", _money(paid_within), amount=paid_within, unit="paise"),
            Fact("Still unpaid at the end of the period", _money(unpaid), amount=unpaid, unit="paise"),
            Fact("Received in the period for invoices issued earlier", _money(earlier_received), amount=earlier_received, unit="paise"),
            Fact("Refunds to customers", _money(totals.refunds_to_customers_paise), amount=totals.refunds_to_customers_paise,
                 unit="paise"),
        )  # fmt: skip
        missing = () if issued or earlier_received else ("No invoices were issued or paid in this period.",)
        return ToolResult(tool, "Invoices billed and paid", period.describe(), "Your Forqen invoices and recorded payments",
                          "Invoices issued in the period; payments counted by payment date. Still unpaid = invoiced − paid within "
                          "the period. Refunds to customers come from your transactions.", facts, missing=missing,
                          period_start=period.start, period_end=period.end)  # fmt: skip

    def reported_statements(self, ctx, args, names: Redactor) -> ToolResult:
        """Totals from uploaded summary documents (e.g. P&L statements), clearly labelled as reported."""
        rows = tuple(figures_from_documents(self._documents.documents(ctx))) if self._documents else ()
        return ToolResult(
            _name("get_reported_statements"), "Figures reported in uploaded documents", "As stated in each document",
            "Uploaded summary documents (e.g. profit and loss statements). These totals are as reported in the "
            "document and are NOT verified against your transactions.", rows=rows,
            missing=() if rows else ("No profit and loss or summary documents have been uploaded.",),
        )  # fmt: skip


def finance_manifest(finance: FinanceService, metrics: MetricsService, documents: DocumentService | None = None) -> ModuleManifest:
    tools = FinanceTools(finance, metrics, documents)
    view = Permission.FINANCE_VIEW

    def tool(name: str, description: str, handler, parameters: dict[str, Any], *, takes_period: bool = True) -> ToolSpec:
        return ToolSpec(_name(name), description, handler, view, read_only=True, parameters=parameters, takes_period=takes_period)

    specs = [
        tool("get_financial_summary", "Revenue, expenses, net profit, profit margin and amounts excluded from profit for a period.",
             tools.summary, _period_schema()),
        tool("compare_periods", "Compare revenue, expenses, net profit and the expense categories that changed most between "
             "period_a and period_b. Without arguments: the last complete month against the month before. For 'the last 3 "
             "months against the 3 months before' use period_a=last_3_months (period_b defaults to the period just before). "
             "Use for 'compare this month with last month' or 'why did profit fall'.",
             tools.compare, {"type": "object", "properties": COMPARE_PARAMETERS}, takes_period=False),
        tool("get_expense_breakdown", "Expenses by category for a period, largest first, with shares.", tools.expenses, _period_schema()),
        tool("get_revenue_breakdown", "Revenue by category and largest customers for a period.", tools.revenue, _period_schema()),
        tool("get_monthly_trend", "Month-by-month revenue, expenses and net profit for a period.", tools.trend, _period_schema()),
        tool("get_receivables", "Outstanding and overdue customer invoices as of today, with ageing.", tools.receivables, NO_PARAMS,
             takes_period=False),
        tool("find_unusual_transactions", "Transactions that look unusual (unusually large, large share of spending, possible duplicates).",
             tools.unusual, _period_schema()),
        tool("get_advertising_performance", "Advertising spend from the user's records (marketing/ads categories) and its share "
             "of revenue. ROAS, CPC, CTR etc. need figures from the ad platform; pass them only if the user stated them.",
             tools.advertising, _period_schema({
                 "attributed_revenue": {"type": "number", "description": "Ad-platform attributed revenue stated by the user"},
                 "clicks": {"type": "number"}, "impressions": {"type": "number"}, "conversions": {"type": "number"},
             })),
        tool("calculate_metric", "Calculate a Metrics Center metric from values the user stated in the conversation. "
             f"metric_key is one of: {', '.join(sorted(METRICS_BY_KEY))}.", tools.calculate_metric,
             {"type": "object", "properties": {
                 "metric_key": {"type": "string"},
                 "inputs": {"type": "array", "items": {"type": "object", "properties": {
                     "name": {"type": "string"}, "value": {"type": "number"}}, "required": ["name", "value"]}},
             }, "required": ["metric_key", "inputs"]}, takes_period=False),
        tool("get_financial_insights", "Rule-based observations (month-on-month changes, loss months, concentration, overdue invoices).",
             tools.insights, _period_schema()),
        tool("get_data_coverage", "What data Forqen has: date range, number of transactions and invoices, unclassified bank movements.",
             tools.coverage, NO_PARAMS, takes_period=False),
        tool("get_billing_status", "Invoices issued in a period: amount invoiced, paid within the period and still unpaid at its "
             "end; money received in the period for invoices issued earlier; refunds to customers.", tools.billing_status,
             _period_schema()),
        tool("get_cash_position", "Cash position: the bank balance on the latest uploaded statement, money in, money out "
             "and net cash flow for a period, and what customers owe as of today.", tools.cash_position, _period_schema()),
        tool("get_followup_list", "Who to call about overdue invoices, in order (oldest overdue first, then the largest "
             "amount), with each customer's last payment, last follow-up and any promised payment date; also payment promises "
             "falling in a period (this week unless a period is given).", tools.followup_list,
             {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS}}, takes_period=False),
        tool("get_payment_behaviour", "How each customer has paid past invoices: average days late and share paid on time "
             "(only with at least 3 fully paid invoices).", tools.payment_behaviour, NO_PARAMS, takes_period=False),
        tool("get_payables", "What the business owes suppliers as of today: total owed, overdue, due this week and in the next 30 "
             "days, by supplier (oldest due first), and the overdue supplier bills.", tools.payables, NO_PARAMS, takes_period=False),
        tool("get_bills_due", "Unpaid supplier bills with a due date in a period (this week unless a period is given).",
             tools.bills_due, {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS}}, takes_period=False),
        tool("get_cash_forecast", "Cash forecast (an estimate): projected bank and cash balance for the next 30, 60 or 90 days, the "
             "lowest balance and its date, days below zero or the safety buffer, money in and out by week, the biggest payments "
             "coming up, and overdue invoices not counted.", tools.cash_forecast,
             {"type": "object", "properties": {"horizon_days": {"type": "integer", "enum": list(HORIZONS),
                                                                "description": "30, 60 or 90 days from today (default 30)"}}},
             takes_period=False),
        tool("get_projected_balance", "Projected bank and cash balance (an estimate) at the end of one day within the next 90 days, "
             "with the money in and out that day. Use for questions like 'can I pay salaries on the 5th?'.", tools.projected_balance,
             {"type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD"}}, "required": ["date"]},
             takes_period=False),
        tool("get_invoices_issued", "Invoices dated in a period (made in Forqen or added): how many, the amount invoiced, what is still "
             "unpaid, and cancelled invoices (not counted). Invoices are not revenue.", tools.invoices_issued, _period_schema()),
        tool("get_ca_pack_link", "A link to the CA pack page for a month, quarter or financial year, where the user downloads the "
             "workbook and PDF for their accountant. It does not build the pack or give figures.", tools.ca_pack_link, _period_schema()),
        tool("get_open_quotations", "Quotations sent and still waiting for a reply, their value, and expired or draft quotations.",
             tools.open_quotations, NO_PARAMS, takes_period=False),
        tool("get_reported_statements", "Totals reported in uploaded profit and loss or summary documents "
             "(as reported; not reconciled with transactions).", tools.reported_statements, NO_PARAMS, takes_period=False),
    ]  # fmt: skip

    def route(pattern: str, *names: str) -> RouteRule:
        return RouteRule(pattern, tuple(_name(n) for n in names))

    return ModuleManifest(
        id=MODULE_ID,
        name="Finance AI",
        description="Revenue, expenses, profit, cash, invoices and money owed, unusual transactions, advertising spend "
        "and business metrics, from the business's own records.",
        status=ModuleStatus.AVAILABLE,
        tools=tuple(specs),
        assistant_role="financial assistant",
        general_example="what is ROAS?",
        planner_rules=(
            "Only pass platform figures (attributed revenue, clicks, impressions, conversions) or metric inputs the user actually stated.",
        ),
        answer_rules=(
            "Revenue is not cash received; profit is not cash flow; invoices are not revenue; ROAS is not ROI or profit.",
        ),
        data_keywords=("revenue", "expense", "profit", "invoice", "sales", "spend", "spent", "cash", "transactions", "customers"),
        intents=INTENTS,
        topics=TOPICS,
        in_every_prompt=True,
        routes=(
            route(r"report|summar|overall|overview|performance|how (am i|are we|is my business) doing|health",
                  "get_financial_summary", "compare_periods", "get_expense_breakdown", "get_receivables", "get_financial_insights"),
            route(r"unusual|anomal|suspicious|odd|strange|duplicate", "find_unusual_transactions"),
            route(r"forecast|run (?:short|out) of|lowest balance|will (?:i|we) have|cash outlook|can (?:i|we) (?:pay|afford)",
                  "get_cash_forecast"),
            route(r"invoice|outstanding|receivable|owe|overdue|unpaid|collect", "get_receivables"),
            route(r"\badvert|\bads?\b|roas|marketing|campaign|\bcpc\b|\bctr\b", "get_advertising_performance"),
            route(r"compare|versus|\bvs\.?\b|previous month|month.on.month|increase|decrease|grew|fell|drop|why", "compare_periods"),
            route(r"expense|spend|spent|cost|categor", "get_expense_breakdown"),
            route(r"revenue|sales|income|earn|customer", "get_financial_summary", "get_revenue_breakdown"),
            route(r"profit|loss|margin", "get_financial_summary"),
            route(r"trend|monthly|each month|by month", "get_monthly_trend"),
            route(r"insight|observation|risk|warning", "get_financial_insights"),
            route(r"what data|which data|coverage|how many transactions|date range", "get_data_coverage"),
        ),  # fmt: skip
        default_tools=(_name("get_financial_summary"),),
        party_names=tools.party_names,
        private_texts=tools.private_texts,
        fixed_phrases=("Meta Ads", "Google Ads Manager"),  # named in the advertising tool's guidance
    )


__all__ = ["FinanceTools", "finance_manifest"]
