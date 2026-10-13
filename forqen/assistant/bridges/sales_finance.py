"""Bridge plugin: why Sales booked differs from revenue received.

A bridge owns no data and imports no module code. It gets every figure by invoking module tools through the
core (same business, same permission checks, same per-answer name redactor), then explains the gap in code:

    Gap                = Sales booked − revenue received
    Explained          = still unpaid on invoices issued in the period
                         + refunds to customers (they reduce revenue, not orders)
                         − money received in the period for invoices issued earlier (received, not booked now)
    Not explained      = Gap − Explained      (always shown, to the paisa, even when zero)

For "all dates" it explains the dates the sales records cover (first to last order), because each module's records
start on different dates. If a tool it needs is missing, not permitted, or has no data for the period, it says it cannot explain the gap
and returns no figures, rather than partial figures presented as complete.
"""

from __future__ import annotations

from typing import Any

from forqen.assistant.core.contracts import (
    Fact,
    Invoke,
    ModuleKind,
    ModuleManifest,
    ModuleStatus,
    Redactor,
    RouteRule,
    ToolResult,
    ToolSpec,
)
from forqen.assistant.core.registry import DependencyUnavailable
from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.services.auth import BusinessContext

BRIDGE_ID = "insights"
TOOL = f"{BRIDGE_ID}.explain_booked_vs_received"
SALES_SUMMARY = "sales.get_sales_summary"
FINANCE_SUMMARY = "finance.get_financial_summary"
BILLING = "finance.get_billing_status"

# The figures this bridge reads from each tool. tests/assistant/test_bridge_contracts.py checks every one of them
# against the real tools, so a change to a tool's output breaks a test instead of silently breaking this bridge.
# Text facts read as ISO dates (YYYY-MM-DD).
REQUIRED_DATES: dict[str, tuple[str, ...]] = {SALES_SUMMARY: ("First order date", "Last order date")}
REQUIRED_FACTS: dict[str, tuple[str, ...]] = {
    SALES_SUMMARY: ("Sales booked", "Value of cancelled orders (not counted)"),
    FINANCE_SUMMARY: ("Revenue",),
    BILLING: ("Still unpaid at the end of the period", "Received in the period for invoices issued earlier", "Refunds to customers"),
}


def _money(paise: int, *, signed: bool = False) -> str:
    text = format_inr(paise)
    return f"+{text}" if signed and paise > 0 else text


def _cannot(period_text: str, why: str) -> ToolResult:
    return ToolResult(TOOL, "Why Sales booked differs from revenue received", period_text,
                      error=f"Can't explain the difference: {why}")  # fmt: skip


def explain(ctx: BusinessContext, args: dict[str, Any], names: Redactor, invoke: Invoke) -> ToolResult:
    period_args = {k: args[k] for k in ("period", "start_date", "end_date") if args.get(k)} or {"period": "all"}
    try:
        if period_args.get("period", "all") == "all":
            # "All dates" means different things to each module (Finance's records can start before the first
            # recorded order). Explain over the dates the sales records cover, so both sides use the same period.
            covered = invoke(SALES_SUMMARY, {"period": "all"})
            first, last = covered.fact("First order date"), covered.fact("Last order date")
            if covered.error or first is None or last is None:
                return _cannot(covered.period, "no sales orders are recorded.")
            period_args = {"period": "custom", "start_date": first.value, "end_date": last.value}
        results = {tool: invoke(tool, period_args) for tool in REQUIRED_FACTS}
    except DependencyUnavailable as exc:
        return _cannot("", str(exc))
    sales = results[SALES_SUMMARY]
    period_text = sales.period
    for tool, result in results.items():
        if result.error:
            return _cannot(period_text, f"{tool} could not run ({result.error}).")
    if not sales.facts:
        return _cannot(period_text, "no sales orders are recorded for this period.")
    if not results[FINANCE_SUMMARY].facts:
        return _cannot(period_text, "no finance transactions are recorded for this period.")
    figures: dict[tuple[str, str], int] = {}
    for tool, labels in REQUIRED_FACTS.items():
        for label in labels:
            fact = results[tool].fact(label)
            if fact is None or fact.unit != "paise" or not isinstance(fact.amount, int):
                return _cannot(period_text, f"{tool} did not return “{label}” in paise.")
            figures[(tool, label)] = fact.amount

    booked = figures[(SALES_SUMMARY, "Sales booked")]
    received = figures[(FINANCE_SUMMARY, "Revenue")]
    unpaid = figures[(BILLING, "Still unpaid at the end of the period")]
    earlier = figures[(BILLING, "Received in the period for invoices issued earlier")]
    refunds = figures[(BILLING, "Refunds to customers")]
    cancelled = figures[(SALES_SUMMARY, "Value of cancelled orders (not counted)")]
    gap = booked - received
    explained = unpaid + refunds - earlier
    remainder = gap - explained

    def fact(label: str, paise: int, source: str, *, signed: bool = False) -> Fact:
        return Fact(label, _money(paise, signed=signed), amount=paise, unit="paise", source=source)

    facts = (
        fact("Sales booked", booked, SALES_SUMMARY),
        fact("Revenue received", received, FINANCE_SUMMARY),
        fact("Gap (Sales booked minus revenue received)", gap, f"{SALES_SUMMARY} and {FINANCE_SUMMARY}", signed=True),
        fact("Booked but still unpaid on invoices issued in the period", unpaid, BILLING, signed=True),
        fact("Refunds to customers (reduce revenue, not orders)", refunds, BILLING, signed=True),
        fact("Received for invoices issued earlier (received now, booked before)", -earlier, BILLING, signed=True),
        fact("Explained by these", explained, "computed from the three lines above", signed=True),
        fact("Not explained by these", remainder, "gap minus explained", signed=True),
        fact("Cancelled orders (in neither figure)", cancelled, SALES_SUMMARY),
    )
    return ToolResult(
        TOOL, "Why Sales booked differs from revenue received", period_text,
        "Sales: completed orders placed in the period. Finance: revenue from your transactions. Invoices and payments from Finance.",
        "Gap = Sales booked − revenue received. Explained = still unpaid on invoices issued in the period + refunds to customers "
        "− money received in the period for invoices issued earlier. Not explained = Gap − Explained (for example counter "
        "or platform takings recorded differently from orders, or payments not linked to an invoice).",
        facts, period_start=sales.period_start, period_end=sales.period_end,
    )  # fmt: skip


def sales_finance_bridge() -> ModuleManifest:
    period = {"type": "string", "description": "Reporting period, e.g. last_month, last_3_months, this_financial_year or all"}
    tool = ToolSpec(
        TOOL, "Explain why Sales booked (orders placed) differs from revenue received for a period: unpaid invoices, refunds, "
        "payments for earlier invoices, and the part not explained by these.", explain, Permission.FINANCE_VIEW, read_only=True,
        parameters={"type": "object", "properties": {"period": period}}, extra_permissions=(Permission.SALES_VIEW,),
    )  # fmt: skip
    return ModuleManifest(
        id=BRIDGE_ID,
        name="Sales and Finance together",
        description="Explains the difference between Sales booked and revenue received.",
        status=ModuleStatus.AVAILABLE,
        tools=(tool,),
        kind=ModuleKind.BRIDGE,
        depends_on=tuple(REQUIRED_FACTS),
        planner_rules=(f"To explain why Sales booked differs from revenue received, use {TOOL}.",),
        data_keywords=("revenue received",),
        routes=(RouteRule(r"(sales|booked)\b.{0,40}\b(higher|lower|more|less|than|vs\.?|versus|differ\w*|compared?)\b.{0,40}"
                          r"\b(revenue|received|money)|revenue received|booked vs", (TOOL,)),),  # fmt: skip
    )


__all__ = ["REQUIRED_DATES", "REQUIRED_FACTS", "TOOL", "explain", "sales_finance_bridge"]
