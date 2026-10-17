"""Bridge plugin: why Sales booked differs from revenue received.

A bridge owns no data and imports no module code. It gets every figure by invoking module tools through the
core (same business, same permission checks, same per-answer name redactor), then explains the gap in code:

    Gap                = Sales booked − revenue received
    Explained          = still unpaid on invoices issued in the period
                         + refunds to customers (they reduce revenue, not orders)
                         − money received in the period for invoices issued earlier (received, not booked now)
    Not explained      = Gap − Explained      (always shown, to the paisa, even when zero)

It explains only the part of the requested period that the sales records cover (first to last order; "all dates"
means exactly that range), because each module's records can start on different dates, and says so when it narrows
the period. If a tool it needs is missing, not permitted, or has no data for the period, it says it cannot explain the gap
and returns no figures, rather than partial figures presented as complete.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from forqen.assistant.core.contracts import (
    Fact,
    Intent,
    Invoke,
    ModuleKind,
    ModuleManifest,
    ModuleStatus,
    Redactor,
    RouteRule,
    TemplateInput,
    ToolResult,
    ToolSpec,
)
from forqen.assistant.core.periods import PeriodName
from forqen.assistant.core.registry import DependencyUnavailable
from forqen.models.identity import Permission
from forqen.models.money import format_money
from forqen.services.auth import BusinessContext

BRIDGE_ID = "insights"
TOOL = f"{BRIDGE_ID}.explain_booked_vs_received"
SALES_SUMMARY = "sales.get_sales_summary"
FINANCE_SUMMARY = "finance.get_financial_summary"
BILLING = "finance.get_billing_status"

# The figures this bridge reads from each tool. tests/assistant/test_bridge_contracts.py checks every one of them
# against the real tools, so a change to a tool's output breaks a test instead of silently breaking this bridge.
# Text facts read as ISO dates (YYYY-MM-DD).
DATES = {"start_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"},
         "end_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"}}
REQUIRED_DATES: dict[str, tuple[str, ...]] = {SALES_SUMMARY: ("First order date", "Last order date")}
REQUIRED_FACTS: dict[str, tuple[str, ...]] = {
    SALES_SUMMARY: ("Sales booked", "Value of cancelled orders (not counted)"),
    FINANCE_SUMMARY: ("Revenue",),
    BILLING: ("Still unpaid at the end of the period", "Received in the period for invoices issued earlier", "Refunds to customers"),
}


def _cannot(period_text: str, why: str) -> ToolResult:
    return ToolResult(TOOL, "Why Sales booked differs from revenue received", period_text,
                      error=f"Can't explain the difference: {why}")  # fmt: skip


def explain(ctx: BusinessContext, args: dict[str, Any], names: Redactor, invoke: Invoke) -> ToolResult:
    # All dates (the range the sales records cover) unless a period is given; an empty or unknown period is refused by
    # the Sales summary below, never replaced.
    period_args = {"period": PeriodName.ALL.value, **{k: args[k] for k in ("period", "start_date", "end_date") if k in args}}
    notes: list[str] = []
    try:
        # Finance's records can start before (or run past) the sales records. Explain only the part of the requested
        # period that the sales records cover, so both sides describe the same orders and the same money.
        covered = invoke(SALES_SUMMARY, {"period": "all"})
        first, last = covered.fact("First order date"), covered.fact("Last order date")
        if covered.error or first is None or last is None:
            return _cannot(covered.period, "no sales orders are recorded.")
        first_day, last_day = date.fromisoformat(first.value), date.fromisoformat(last.value)
        requested = invoke(SALES_SUMMARY, period_args) if period_args != {"period": PeriodName.ALL.value} else None
        if requested is not None and requested.error:
            return _cannot(requested.period, f"{SALES_SUMMARY} could not run ({requested.error}).")
        start = max(requested.period_start or first_day, first_day) if requested else first_day
        end = min(requested.period_end or last_day, last_day) if requested else last_day
        if start > end:
            return _cannot(requested.period if requested else covered.period, "the sales records do not cover this period.")
        if requested is None or (start, end) != (requested.period_start, requested.period_end):
            notes.append(f"The sales records cover {first_day:%d %b %Y} – {last_day:%d %b %Y}, so this explains "
                         f"{start:%d %b %Y} – {end:%d %b %Y}" + ("" if requested is None else f" of the requested {requested.period}") + ".")
            period_args = {"period": "custom", "start_date": start.isoformat(), "end_date": end.isoformat()}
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
        # format_money: one precision for the whole output (the registry builds it as one view), so the figures add
        # up exactly as displayed
        return Fact(label, format_money(paise, signed=signed), amount=paise, unit="paise", source=source)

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
        facts, missing=tuple(notes), period_start=sales.period_start, period_end=sales.period_end,
    )  # fmt: skip


# ------------------------------------------------------------------ template answer (no AI)


def booked_vs_received(inp: TemplateInput) -> str:
    """The bridge's explanation in plain sentences, every figure exactly as displayed. Says what accounts for the
    gap and how much it does not account for; never more."""
    r = inp.result(TOOL)

    def value(label: str) -> str:
        return r.fact(label).value

    lines = [f"{inp.when}, you booked {value('Sales booked')} of sales and received {value('Revenue received')} in revenue, "
             f"a gap of {value('Gap (Sales booked minus revenue received)')}. What accounts for it:"]  # fmt: skip
    lines += [
        f"- Invoices issued in the period that are still unpaid: {value('Booked but still unpaid on invoices issued in the period')}",
        f"- Refunds to customers, which reduce revenue but not orders: {value('Refunds to customers (reduce revenue, not orders)')}",
        f"- Money received now for invoices issued earlier: {value('Received for invoices issued earlier (received now, booked before)')}",
        f"Together these account for {value('Explained by these')}; {value('Not explained by these')} is not explained by them "
        "(for example counter or platform takings recorded differently from orders, or payments not linked to an invoice).",
        f"Cancelled orders ({value('Cancelled orders (in neither figure)')}) are in neither figure.",
    ]  # fmt: skip
    lines += [note if note.endswith(".") else note + "." for note in r.missing]
    return "\n".join(lines)


INTENT = Intent(
    "insights.booked_vs_received",
    (
        r"why (?:are|is) (?:my |our )?sales(?: booked)? (?:higher|lower|more|less|bigger|smaller) than (?:my |our |the )?(?:revenue|money)(?: received)?",
        r"why (?:are|is) (?:my |our )?sales booked (?:different from|not the same as) (?:my |our |the )?(?:revenue|money) received",
        r"why (?:do|does) (?:my |our )?sales(?: booked)? (?:not match|differ from) (?:my |our |the )?(?:revenue|money)(?: received)?",
    ),
    (TOOL,), booked_vs_received, explains_causes=True, comparison=True,
)  # fmt: skip


def sales_finance_bridge() -> ModuleManifest:
    period = {"type": "string", "enum": [p.value for p in PeriodName],
              "description": "Reporting period, e.g. last_month, last_3_months, this_financial_year, all (the dates the sales "
                             "records cover) or custom with start_date and end_date. Default all."}
    tool = ToolSpec(
        TOOL, "Explain why Sales booked (orders placed) differs from revenue received for a period: unpaid invoices, refunds, "
        "payments for earlier invoices, and the part not explained by these.", explain, Permission.FINANCE_VIEW, read_only=True,
        parameters={"type": "object", "properties": {"period": period, **DATES}}, extra_permissions=(Permission.SALES_VIEW,),
    )  # fmt: skip
    return ModuleManifest(
        id=BRIDGE_ID,
        name="Sales and Finance together",
        description="Explains the difference between Sales booked and revenue received.",
        status=ModuleStatus.AVAILABLE,
        tools=(tool,),
        kind=ModuleKind.BRIDGE,
        in_every_prompt=True,
        depends_on=tuple(REQUIRED_FACTS),
        planner_rules=(f"To explain why Sales booked differs from revenue received, use {TOOL}.",),
        data_keywords=("revenue received",),
        intents=(INTENT,),
        topics=((r"\bbooked\b.{0,60}\b(?:received|revenue|collect)", 3), (r"\b(?:revenue|money) received\b", 3),
                (r"\bselling\b.{0,40}\bcollect", 3)),
        routes=(RouteRule(r"(sales|booked)\b.{0,40}\b(higher|lower|more|less|than|vs\.?|versus|differ\w*|compared?)\b.{0,40}"
                          r"\b(revenue|received|money)|revenue received|booked vs", (TOOL,)),),  # fmt: skip
    )


__all__ = ["INTENT", "REQUIRED_DATES", "REQUIRED_FACTS", "TOOL", "booked_vs_received", "explain", "sales_finance_bridge"]
