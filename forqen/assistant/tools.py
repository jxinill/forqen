"""Read-only assistant tools.

Each tool retrieves only what it needs and computes figures with the existing Finance AI
functions (FinanceService.overview, calculations, insights, anomalies, the Metrics Center
engine). Results carry the period, data source and calculation used. Customer and supplier
names are replaced with neutral labels unless the user chooses to share them.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from forqen.ai.providers import ToolCall, ToolSpec
from forqen.errors import ForqenError
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.calculations import (
    TransactionFilter,
    compute_totals,
    expense_breakdown,
    filter_transactions,
)
from forqen.modules.finance.metrics.catalog import METRICS_BY_KEY
from forqen.modules.finance.metrics.service import MetricsService
from forqen.modules.finance.metrics.sources import suggest_ad_categories
from forqen.modules.finance.models import ProfitEffect, TransactionType
from forqen.modules.finance.money import format_inr
from forqen.modules.finance.service import FinanceService
from forqen.services.auth import BusinessContext

from .periods import Period, PeriodName, comparison_pair, resolve_period

MAX_ROWS = 12
RECORDS_SOURCE = "Your Forqen transaction records (imported files, uploaded statements and invoice payments)"


@dataclass(frozen=True)
class Fact:
    label: str
    value: str
    kind: str = "verified"  # verified | provided (typed by the user) | estimate


@dataclass(frozen=True)
class ToolResult:
    tool: str
    title: str
    period: str = ""
    source: str = ""
    calculation: str = ""
    facts: tuple[Fact, ...] = ()
    rows: tuple[dict[str, Any], ...] = ()
    missing: tuple[str, ...] = ()
    error: str = ""

    def payload(self) -> dict[str, Any]:
        """Compact form sent to the model."""
        data: dict[str, Any] = {"tool": self.tool, "title": self.title}
        for key in ("period", "source", "calculation", "error"):
            if getattr(self, key):
                data[key] = getattr(self, key)
        if self.facts:
            data["facts"] = [{"label": f.label, "value": f.value, "kind": f.kind} for f in self.facts]
        if self.rows:
            data["rows"] = list(self.rows)
        if self.missing:
            data["missing"] = list(self.missing)
        return data

    def as_text(self) -> str:
        return json.dumps(self.payload(), ensure_ascii=False)


def _money(paise: int) -> str:
    return format_inr(paise)


def _pct(value: float | Decimal | None) -> str:
    return "not available" if value is None else f"{value:.1f}%"


class _Names:
    """Replaces counterparty names with stable neutral labels unless sharing is allowed."""

    def __init__(self, share: bool) -> None:
        self.share = share
        self._labels: dict[str, str] = {}

    def __call__(self, name: str, prefix: str = "Party") -> str:
        name = (name or "").strip()
        if not name:
            return "(no name recorded)"
        if self.share:
            return name
        key = name.lower()
        if key not in self._labels:
            self._labels[key] = f"{prefix} {chr(65 + len(self._labels) % 26)}{'' if len(self._labels) < 26 else len(self._labels) // 26}"
        return self._labels[key]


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


def _period_schema(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS, **(extra or {})}, "required": ["period"]}


class AssistantTools:
    def __init__(self, finance: FinanceService, metrics: MetricsService, extra: Sequence[tuple[ToolSpec, Callable]] = ()) -> None:
        self._finance = finance
        self._metrics = metrics
        self._handlers: dict[str, Callable[..., ToolResult]] = {
            "get_financial_summary": self._summary,
            "compare_periods": self._compare,
            "get_expense_breakdown": self._expenses,
            "get_revenue_breakdown": self._revenue,
            "get_monthly_trend": self._trend,
            "get_receivables": self._receivables,
            "find_unusual_transactions": self._unusual,
            "get_advertising_performance": self._advertising,
            "calculate_metric": self._calculate_metric,
            "get_financial_insights": self._insights,
            "get_data_coverage": self._coverage,
        }
        self._specs = [
            ToolSpec("get_financial_summary", "Revenue, expenses, net profit, profit margin and amounts excluded from profit for a period.", _period_schema()),
            ToolSpec("compare_periods", "Compare the two most recent complete calendar months (revenue, expenses, net profit and the "
                     "expense categories that changed most). Use for 'compare this month with last month' or 'why did profit fall'.",
                     {"type": "object", "properties": {}}),
            ToolSpec("get_expense_breakdown", "Expenses by category for a period, largest first, with shares.", _period_schema()),
            ToolSpec("get_revenue_breakdown", "Revenue by category and largest customers for a period.", _period_schema()),
            ToolSpec("get_monthly_trend", "Month-by-month revenue, expenses and net profit for a period.", _period_schema()),
            ToolSpec("get_receivables", "Outstanding and overdue customer invoices as of today, with ageing.", {"type": "object", "properties": {}}),
            ToolSpec("find_unusual_transactions", "Transactions that look unusual (unusually large, large share of spending, possible duplicates).", _period_schema()),
            ToolSpec("get_advertising_performance", "Advertising spend from the user's records (marketing/ads categories) and its share "
                     "of revenue. ROAS, CPC, CTR etc. need figures from the ad platform; pass them only if the user stated them.",
                     _period_schema({
                         "attributed_revenue": {"type": "number", "description": "Ad-platform attributed revenue stated by the user"},
                         "clicks": {"type": "number"}, "impressions": {"type": "number"}, "conversions": {"type": "number"},
                     })),  # fmt: skip
            ToolSpec("calculate_metric", "Calculate a Metrics Center metric from values the user stated in the conversation. "
                     f"metric_key is one of: {', '.join(sorted(METRICS_BY_KEY))}.",
                     {"type": "object", "properties": {
                         "metric_key": {"type": "string"},
                         "inputs": {"type": "array", "items": {"type": "object", "properties": {
                             "name": {"type": "string"}, "value": {"type": "number"}}, "required": ["name", "value"]}},
                     }, "required": ["metric_key", "inputs"]}),  # fmt: skip
            ToolSpec("get_financial_insights", "Rule-based observations (month-on-month changes, loss months, concentration, overdue invoices).", _period_schema()),
            ToolSpec("get_data_coverage", "What data Forqen has: date range, number of transactions and invoices, unclassified bank movements.",
                     {"type": "object", "properties": {}}),
        ]  # fmt: skip
        for spec, handler in extra:
            self._specs.append(spec)
            self._handlers[spec.name] = handler

    def today(self):
        return self._finance.today()

    @property
    def specs(self) -> list[ToolSpec]:
        return list(self._specs)

    def run(self, ctx: BusinessContext, call: ToolCall, *, share_names: bool = False) -> ToolResult:
        handler = self._handlers.get(call.name)
        if handler is None:
            return ToolResult(call.name, "Unknown tool", error=f"Forqen has no tool called {call.name}.")
        try:
            return handler(ctx, dict(call.arguments or {}), _Names(share_names))
        except ForqenError as exc:
            return ToolResult(call.name, call.name, error=exc.user_message)

    # ------------------------------------------------------------------ helpers

    def _period(self, args: dict[str, Any]) -> Period:
        return resolve_period(args.get("period"), self._finance.today(), args.get("start_date"), args.get("end_date"))

    def _txns(self, ctx: BusinessContext, period: Period):
        return filter_transactions(self._finance.transactions(ctx), TransactionFilter(period.start, period.end))

    @staticmethod
    def _no_data(tool: str, title: str, period: Period) -> ToolResult:
        return ToolResult(tool, title, period.describe(), RECORDS_SOURCE,
                          missing=(f"No transactions are recorded for {period.describe()}.",))  # fmt: skip

    # ------------------------------------------------------------------ tools

    def _summary(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        t = overview.totals
        if t.transaction_count == 0:
            return self._no_data("get_financial_summary", "Financial summary", period)
        facts = [
            Fact("Revenue", _money(t.revenue_paise)),
            Fact("Expenses", _money(t.expenses_paise)),
            Fact("Net profit" if t.net_profit_paise >= 0 else "Net loss", _money(t.net_profit_paise)),
            Fact("Profit margin", _pct(t.profit_margin_pct)),
            Fact("Transactions", str(t.transaction_count)),
        ]
        for txn_type, paise in sorted(t.excluded_paise.items(), key=lambda kv: -kv[1]):
            facts.append(Fact(f"Not counted in profit: {txn_type.label}", _money(paise)))
        state = overview.state
        missing = ("Records include DEMO DATA, not real figures.",) if state.has_demo else ()
        return ToolResult(
            "get_financial_summary", "Financial summary", period.describe(), RECORDS_SOURCE,
            "Revenue = Income − Refunds to customers; Expenses = Expense − Refunds from suppliers; "
            "Net profit = Revenue − Expenses; Margin = Net profit ÷ Revenue. Owner money, loans, assets, tax, "
            "transfers and uncategorised bank movements are excluded.",
            tuple(facts), missing=missing,
        )  # fmt: skip

    def _compare(self, ctx, args, names) -> ToolResult:
        latest, before = comparison_pair(self._finance.today())
        all_txns = self._finance.transactions(ctx)
        a = filter_transactions(all_txns, TransactionFilter(latest.start, latest.end))
        b = filter_transactions(all_txns, TransactionFilter(before.start, before.end))
        if not a or not b:
            missing = [f"No transactions recorded in {p.label}." for p, txns in ((latest, a), (before, b)) if not txns]
            return ToolResult("compare_periods", "Month-on-month comparison", f"{before.label} vs {latest.label}",
                              RECORDS_SOURCE, missing=tuple(missing))  # fmt: skip
        ta, tb = compute_totals(a), compute_totals(b)

        def change(new: int, old: int) -> str:
            diff = new - old
            pct = f" ({diff / old * 100:+.1f}%)" if old > 0 else ""
            return f"{_money(diff) if diff < 0 else '+' + _money(diff)}{pct}"

        facts = [
            Fact(f"Revenue {latest.label}", _money(ta.revenue_paise)), Fact(f"Revenue {before.label}", _money(tb.revenue_paise)),
            Fact("Revenue change", change(ta.revenue_paise, tb.revenue_paise)),
            Fact(f"Expenses {latest.label}", _money(ta.expenses_paise)), Fact(f"Expenses {before.label}", _money(tb.expenses_paise)),
            Fact("Expenses change", change(ta.expenses_paise, tb.expenses_paise)),
            Fact(f"Net profit {latest.label}", _money(ta.net_profit_paise)), Fact(f"Net profit {before.label}", _money(tb.net_profit_paise)),
            Fact("Net profit change", change(ta.net_profit_paise, tb.net_profit_paise)),
        ]  # fmt: skip
        ca = {c.category: c.amount_paise for c in expense_breakdown(a)}
        cb = {c.category: c.amount_paise for c in expense_breakdown(b)}
        moves = sorted(({"category": k, latest.label: _money(ca.get(k, 0)), before.label: _money(cb.get(k, 0)),
                         "change": change(ca.get(k, 0), cb.get(k, 0)), "_d": ca.get(k, 0) - cb.get(k, 0)}
                        for k in set(ca) | set(cb)), key=lambda r: -abs(r["_d"]))  # fmt: skip
        rows = tuple({k: v for k, v in r.items() if k != "_d"} for r in moves[:MAX_ROWS])
        return ToolResult(
            "compare_periods", "Month-on-month comparison", f"{before.label} vs {latest.label} (complete months)",
            RECORDS_SOURCE, "Same definitions as the Finance overview; category changes are net expenses per category.",
            tuple(facts), rows,
        )  # fmt: skip

    def _expenses(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data("get_expense_breakdown", "Expenses by category", period)
        rows = tuple({"category": c.category, "amount": _money(c.amount_paise), "share": f"{c.share_pct:.1f}%"}
                     for c in expense_breakdown(txns)[:MAX_ROWS])  # fmt: skip
        total = compute_totals(txns).expenses_paise
        return ToolResult("get_expense_breakdown", "Expenses by category", period.describe(), RECORDS_SOURCE,
                          "Per category: Expense − Refunds from suppliers.", (Fact("Total expenses", _money(total)),), rows)  # fmt: skip

    def _revenue(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data("get_revenue_breakdown", "Revenue breakdown", period)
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
        source = RECORDS_SOURCE + ("" if names.share else "; customer names replaced with labels for privacy")
        return ToolResult("get_revenue_breakdown", "Revenue breakdown", period.describe(), source,
                          "Income − Refunds to customers, grouped by category and by customer.",
                          (Fact("Total revenue", _money(total)),), tuple(rows))  # fmt: skip

    def _trend(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        if not overview.monthly:
            return self._no_data("get_monthly_trend", "Monthly trend", period)
        rows = tuple({"month": m.label, "revenue": _money(m.revenue_paise), "expenses": _money(m.expenses_paise),
                      "net_profit": _money(m.net_profit_paise)} for m in overview.monthly[-MAX_ROWS:])  # fmt: skip
        return ToolResult("get_monthly_trend", "Monthly trend", period.describe(), RECORDS_SOURCE,
                          "Calendar months; same definitions as the Finance overview.", rows=rows)  # fmt: skip

    def _receivables(self, ctx, args, names) -> ToolResult:
        views = self._finance.invoices(ctx)
        today = self._finance.today()
        open_views = [v for v in views if v.outstanding_paise > 0]
        source = "Your Forqen invoices and recorded payments" + ("" if names.share else "; customer names replaced with labels")
        if not views:
            return ToolResult("get_receivables", "Money owed to you", f"As of {today:%d %b %Y}", source,
                              missing=("No invoices have been added in Forqen.",))  # fmt: skip
        overdue = [v for v in open_views if v.days_overdue > 0]
        facts = (
            Fact("Outstanding", _money(sum(v.outstanding_paise for v in open_views))),
            Fact("Overdue", _money(sum(v.outstanding_paise for v in overdue))),
            Fact("Open invoices", str(len(open_views))),
            Fact("Overdue invoices", str(len(overdue))),
        )
        rows = tuple({"invoice": v.invoice.invoice_number, "customer": names(v.invoice.customer_name, "Customer"),
                      "outstanding": _money(v.outstanding_paise), "status": v.status_label, "days_overdue": v.days_overdue}
                     for v in sorted(open_views, key=lambda v: -v.days_overdue)[:MAX_ROWS])  # fmt: skip
        return ToolResult("get_receivables", "Money owed to you", f"As of {today:%d %b %Y}", source,
                          "Outstanding = invoice amount − payments recorded; overdue = past due date. Invoices are not revenue.",
                          facts, rows)  # fmt: skip

    def _unusual(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data("find_unusual_transactions", "Unusual transactions", period)
        found = find_unusual_transactions(txns)
        rows = tuple({"date": a.transaction.date.isoformat(), "type": a.transaction.txn_type.label,
                      "category": a.transaction.category, "amount": _money(a.transaction.amount_paise),
                      "counterparty": names(a.transaction.counterparty), "reason": a.reason}
                     for a in found[:MAX_ROWS])  # fmt: skip
        return ToolResult("find_unusual_transactions", "Unusual transactions", period.describe(), RECORDS_SOURCE,
                          "Rules: > 3× the category median (with ≥ 5 to compare); one expense > 25% of all expenses; "
                          "same date, amount, type and counterparty recorded twice.",
                          (Fact("Transactions checked", str(len(txns))), Fact("Flagged", str(len(found)))), rows)  # fmt: skip

    def _advertising(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        txns = self._txns(ctx, period)
        if not txns:
            return self._no_data("get_advertising_performance", "Advertising performance", period)
        categories = suggest_ad_categories({t.category for t in txns})
        if not categories:
            return ToolResult("get_advertising_performance", "Advertising performance", period.describe(), RECORDS_SOURCE,
                              missing=("No expense category looks like advertising (e.g. Marketing, Ads). "
                                       "Tell me which category holds ad spend, or record ad spend under a Marketing category.",))  # fmt: skip
        ad = compute_totals([t for t in txns if t.category in categories]).expenses_paise
        revenue = compute_totals(txns).revenue_paise
        facts = [Fact("Ad spend", _money(ad)), Fact("Total revenue", _money(revenue)),
                 Fact("Ad spend as % of revenue", _pct(ad / revenue * 100 if revenue > 0 else None))]  # fmt: skip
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
        return ToolResult("get_advertising_performance", "Advertising performance", period.describe(),
                          f"{RECORDS_SOURCE}; ad spend = expenses in {', '.join(sorted(categories))}"
                          + ("; platform figures as stated by you" if provided else ""),
                          "Ad spend % = ad spend ÷ revenue. ROAS = attributed revenue ÷ ad spend (attributed revenue is not "
                          "necessarily extra revenue, and ROAS is not profit).",
                          tuple(facts + computed), missing=tuple(missing))  # fmt: skip

    def _calculate_metric(self, ctx, args, names) -> ToolResult:
        key = str(args.get("metric_key", ""))
        metric = METRICS_BY_KEY.get(key)
        if metric is None:
            return ToolResult("calculate_metric", "Metric", error=f"Unknown metric “{key}”.")
        inputs = {str(item.get("name")): item.get("value") for item in args.get("inputs") or [] if isinstance(item, dict)}
        result = self._metrics.calculate(key, inputs)
        facts = [Fact(spec.label, str(inputs[spec.key]), "provided") for spec in metric.inputs if spec.key in inputs]
        facts.append(Fact(metric.name, result.display if result.is_available else f"not available ({result.status.label})",
                          "estimate" if metric.always_estimate else "provided"))  # fmt: skip
        missing = () if result.is_available else (result.message,)
        return ToolResult("calculate_metric", metric.name, "", "Values stated by you in this conversation",
                          metric.formula, tuple(facts), missing=missing)  # fmt: skip

    def _insights(self, ctx, args, names) -> ToolResult:
        period = self._period(args)
        overview = self._finance.overview(ctx, TransactionFilter(period.start, period.end))
        rows = tuple({"kind": i.kind.value, "observation": i.title, "basis": i.explanation} for i in overview.insights)
        return ToolResult("get_financial_insights", "Rule-based insights", period.describe(), RECORDS_SOURCE,
                          "Transparent rules: ≥ 10% month-on-month changes, loss months, categories ≥ 35% of expenses, overdue invoices.",
                          rows=rows)  # fmt: skip

    def _coverage(self, ctx, args, names) -> ToolResult:
        txns = self._finance.transactions(ctx)
        state = self._finance.data_state(ctx)
        unclassified = [t for t in txns if t.txn_type in (TransactionType.UNCATEGORISED_IN, TransactionType.UNCATEGORISED_OUT)]
        facts = [Fact("Transactions", str(len(txns))), Fact("Invoices", str(state.real_invoices + state.demo_invoices))]
        if txns:
            facts.insert(0, Fact("Date range", f"{min(t.date for t in txns):%d %b %Y} – {max(t.date for t in txns):%d %b %Y}"))
        if unclassified:
            facts.append(Fact("Unclassified bank movements (not in profit)", f"{len(unclassified)} totalling "
                              f"{_money(sum(t.amount_paise for t in unclassified))}"))  # fmt: skip
        if state.has_demo:
            facts.append(Fact("Note", "Some records are DEMO DATA"))
        return ToolResult("get_data_coverage", "Data available", f"As of {self._finance.today():%d %b %Y}", RECORDS_SOURCE,
                          facts=tuple(facts), missing=() if txns else ("No transactions recorded yet.",))  # fmt: skip


def results_payload(results: Sequence[ToolResult]) -> str:
    return json.dumps([r.payload() for r in results], ensure_ascii=False, indent=1)


__all__ = ["AssistantTools", "Fact", "ToolResult", "results_payload"]


def reported_statements_tool(documents) -> tuple[ToolSpec, Callable]:
    """Totals from uploaded summary documents (e.g. P&L statements), clearly labelled as reported."""
    from forqen.modules.finance.documents.service import figures_from_documents

    def handler(ctx: BusinessContext, args: dict[str, Any], names: _Names) -> ToolResult:
        rows = tuple(figures_from_documents(documents.documents(ctx)))
        return ToolResult(
            "get_reported_statements", "Figures reported in uploaded documents", "As stated in each document",
            "Uploaded summary documents (e.g. profit and loss statements). These totals are as reported in the "
            "document and are NOT verified against your transactions.", rows=rows,
            missing=() if rows else ("No profit and loss or summary documents have been uploaded.",),
        )

    spec = ToolSpec("get_reported_statements", "Totals reported in uploaded profit and loss or summary documents "
                    "(as reported; not reconciled with transactions).", {"type": "object", "properties": {}})
    return spec, handler
