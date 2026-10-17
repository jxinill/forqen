"""Bridge plugin: how much of a loss is spending still held as stock.

A management view, not accounting. It owns no data and imports no module code: every figure comes from module tools
invoked through the core (same business, same permission checks, same per-answer name redactor), then:

    Loss                      = − net profit                         (Finance, for the period)
    Stock purchases           = purchases dated in the period        (Inventory purchase records)
    Change in stock value     = value at cost at the end − at the start
                                (Inventory, each valued from movements and average purchase costs as they were then:
                                 the start is the end of the day before the period begins)
    Not explained             = Loss − change in stock value         (always shown, computed, may be negative)

The loss in the records is never changed or restated. Purchases recorded in Inventory can differ from payments recorded
in Finance (credit, timing); that difference is part of what is not explained. Products with unknown cost are left out
of both stock values and counted. It refuses, with no figures, when there was no loss, when the stock records begin
after the period starts (the value at the start is not known), when either module has no records, or when a tool it
needs is missing or not permitted.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from forqen.assistant.core.contracts import (
    Fact,
    Intent,
    Invoke,
    ModuleKind,
    ModuleManifest,
    ModuleStatus,
    PeriodUse,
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
from forqen.models.wording import agree, count_noun
from forqen.services.auth import BusinessContext

BRIDGE_ID = "profitstock"
TOOL = f"{BRIDGE_ID}.explain_loss_with_stock"
TITLE = "How much of the loss is still held as stock"
FINANCE_SUMMARY = "finance.get_financial_summary"
PURCHASES = "inventory.get_purchases_summary"
STOCK = "inventory.get_stock_summary"
PURCHASES_LABEL = "Stock purchases (Inventory purchase records)"
STOCK_LABEL = "Stock value at cost"
UNKNOWN_LABEL = "Products with cost unknown (left out of values)"
MANAGEMENT_VIEW = ("This is a management view of how much of the period's spending is still held as stock, not an "
                   "accounting adjustment: the loss in your records stays the same.")  # fmt: skip
TIMING = "Purchases recorded in Inventory can differ from payments recorded in Finance because of credit and timing."

# The figures this bridge reads from each tool. tests/assistant/test_bridge_contracts.py checks every one of them
# against the real tools, so a change to a tool's output breaks a test instead of silently breaking this bridge.
REQUIRED_DATES: dict[str, tuple[str, ...]] = {STOCK: ("Stock records begin",)}
REQUIRED_FACTS: dict[str, tuple[str, ...]] = {
    FINANCE_SUMMARY: ("Revenue", "Expenses"),
    PURCHASES: (PURCHASES_LABEL,),
    STOCK: (STOCK_LABEL, UNKNOWN_LABEL),
}
DATES = {"start_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"},
         "end_date": {"type": "string", "description": "YYYY-MM-DD, only with period=custom"}}  # fmt: skip


def _cannot(period_text: str, why: str) -> ToolResult:
    return ToolResult(TOOL, TITLE, period_text, error=f"Can't explain the loss with stock: {why}")


def _paise(result: ToolResult, label: str) -> int | None:
    fact = result.fact(label)
    return fact.amount if fact is not None and fact.unit == "paise" and isinstance(fact.amount, int) else None


def explain(ctx: BusinessContext, args: dict[str, Any], names: Redactor, invoke: Invoke) -> ToolResult:
    period_args = {k: args[k] for k in ("period", "start_date", "end_date") if k in args}
    period_args.setdefault("period", PeriodName.LAST_MONTH.value)
    try:
        finance = invoke(FINANCE_SUMMARY, period_args)
        if finance.error:
            return _cannot(finance.period, f"{FINANCE_SUMMARY} could not run ({finance.error}).")
        start, end = finance.period_start, finance.period_end
        if start is None or end is None:
            return _cannot(finance.period, "all recorded dates have no start to value stock at. Choose a specific period.")
        if not finance.facts:
            return _cannot(finance.period, "no finance transactions are recorded for this period.")
        revenue, expenses = _paise(finance, "Revenue"), _paise(finance, "Expenses")
        if revenue is None or expenses is None:
            return _cannot(finance.period, f"{FINANCE_SUMMARY} did not return revenue and expenses in paise.")
        period_text = finance.period
        after = invoke(STOCK, {"as_of": end.isoformat()})
        if after.error:
            return _cannot(period_text, f"{STOCK} could not run ({after.error}).")
        begins = after.fact("Stock records begin")
        if not after.facts or begins is None:
            return _cannot(period_text, "no stock records are kept for this period.")
        if begins.value > start.isoformat():  # ISO dates compare as text
            return _cannot(period_text, f"stock records begin on {begins.value}, after the period starts, so the stock value "
                                        "at the start is not known.")  # fmt: skip
        net = revenue - expenses
        if net >= 0:
            return _cannot(period_text, f"there was no loss in this period (net profit {format_money(net)}).")
        purchases = invoke(PURCHASES, period_args)
        before = invoke(STOCK, {"as_of": (start - timedelta(days=1)).isoformat()})
    except DependencyUnavailable as exc:
        return _cannot("", str(exc))
    for result in (purchases, before):
        if result.error:
            return _cannot(period_text, f"{result.tool} could not run ({result.error}).")
    bought = _paise(purchases, PURCHASES_LABEL)
    value_start = _paise(before, STOCK_LABEL)
    value_end = _paise(after, STOCK_LABEL)
    if bought is None or value_start is None or value_end is None:
        return _cannot(period_text, "an Inventory tool did not return its figure in paise.")
    loss = -net
    change = value_end - value_start
    remainder = loss - change
    unknown = max((r.fact(UNKNOWN_LABEL).amount for r in (before, after) if r.fact(UNKNOWN_LABEL) is not None), default=0)

    def fact(label: str, paise: int, source: str, *, signed: bool = False) -> Fact:
        # format_money: one precision for the whole output (the registry builds it as one view), so the figures add
        # up exactly as displayed
        return Fact(label, format_money(paise, signed=signed), amount=paise, unit="paise", source=source)

    day_before = start - timedelta(days=1)
    facts = (
        fact("Net loss", net, FINANCE_SUMMARY),
        fact("Loss to explain", loss, "− net profit"),
        fact(PURCHASES_LABEL, bought, PURCHASES),
        fact(f"Stock value at cost at the start (end of {day_before:%d %b %Y})", value_start, STOCK),
        fact(f"Stock value at cost at the end (end of {end:%d %b %Y})", value_end, STOCK),
        fact("Change in stock value at cost (spending still held as stock)", change, "end value − start value", signed=True),
        fact("Not explained by the change in stock value", remainder, "loss − change in stock value", signed=True),
        Fact(UNKNOWN_LABEL, f"{unknown:,}", amount=unknown, unit="count", source=STOCK),
    )
    notes = [MANAGEMENT_VIEW, TIMING]
    if unknown:
        notes.append(f"{count_noun(unknown, 'product')} with no purchase cost {agree(unknown, 'is', 'are')} left out of both stock "
                     "values.")  # fmt: skip
    return ToolResult(
        TOOL, TITLE, period_text,
        "Finance: net profit from your transactions. Inventory: purchase records, and stock valued at weighted average "
        "purchase cost from movements and costs as they were on each date.",
        "Loss = − net profit. Change in stock value = value at cost at the end of the period − value at the end of the day "
        "before it starts. Loss not explained by stock = loss − change in stock value (for example stock sold or used, wastage, other "
        "costs, or purchases recorded differently in Finance and Inventory).",
        facts, missing=tuple(notes), period_start=start, period_end=end,
    )  # fmt: skip


# ------------------------------------------------------------------ template answer (no AI)


def loss_with_stock(inp: TemplateInput) -> str | None:
    """Answers "why did I make a loss" only when there was a loss and stock value rose; otherwise declines (None), and
    the question takes the normal path. The conclusion comes first in plain words, then the exact figures (each as
    displayed, without its sign inside a sentence), then one short note."""
    r = inp.result(TOOL)
    change = r.fact("Change in stock value at cost (spending still held as stock)")
    if change is None or change.amount <= 0:
        return None
    loss = r.fact("Loss to explain")
    remainder = r.fact("Not explained by the change in stock value")
    unknown = r.fact(UNKNOWN_LABEL)

    def unsigned(fact: Fact) -> str:
        return fact.value.lstrip("+−-")

    held, bought = unsigned(change), r.fact(PURCHASES_LABEL).value
    if change.amount >= loss.amount:
        conclusion = (f"{inp.when} your records show a loss of {unsigned(loss)}, but all of it is stock you are still holding: "
                      f"your stock value rose by {held} because you bought {bought} of stock.")  # fmt: skip
        rest = (f"The stock build-up is larger than the loss by {unsigned(remainder)}." if remainder.amount < 0 else
                "The stock build-up equals the loss.")  # fmt: skip
    else:
        share = "most of it" if change.amount * 2 > loss.amount else "part of it"
        conclusion = (f"{inp.when} your records show a loss of {unsigned(loss)}, but {share} is stock you are still holding: "
                      f"your stock value rose by {held} because you bought {bought} of stock.")  # fmt: skip
        rest = f"The remaining {unsigned(remainder)} is not explained by the stock build-up."
    left_out = unknown.amount if unknown is not None else 0
    note = ("This is a management view, not an accounting adjustment: your recorded loss stays the same. Purchases "
            "recorded in Inventory can differ from payments in Finance because of credit and timing"
            + (f", and {count_noun(left_out, 'product')} with no purchase cost {agree(left_out, 'is', 'are')} left out of "
               "the stock values." if left_out else "."))  # fmt: skip
    return f"{conclusion} {rest}\n{note}"


INTENT = Intent(
    "profitstock.loss_with_stock",
    (
        r"why did (?:i|we) (?:make|have|run|post|get) a (?:net )?loss",
        r"why (?:do|did) (?:i|we) have a (?:net )?loss",
        r"why (?:is|was) there a (?:net )?loss",
        r"why did (?:i|we) lose money",
        r"why (?:am i|are we|was i|were we) (?:in|at|making) a loss",
    ),
    (TOOL,), loss_with_stock, period=PeriodUse.SPECIFIC, explains_causes=True, extra_periods=("month",),
)  # fmt: skip


def finance_inventory_bridge() -> ModuleManifest:
    period = {"type": "string", "enum": [p.value for p in PeriodName if p is not PeriodName.ALL],
              "description": "Reporting period, e.g. last_month, last_3_months, or custom with start_date and end_date. "
                             "Default last_month."}  # fmt: skip
    tool = ToolSpec(
        TOOL, "For a period with a net loss: net loss (Finance), stock purchases and the change in stock value at cost "
        "(Inventory), showing how much of the spending is still held as stock and how much of the loss that does not "
        "explain. A management view, not accounting.", explain, Permission.FINANCE_VIEW, read_only=True,
        parameters={"type": "object", "properties": {"period": period, **DATES}}, extra_permissions=(Permission.INVENTORY_VIEW,),
    )  # fmt: skip
    return ModuleManifest(
        id=BRIDGE_ID,
        name="Finance and Inventory together",
        description="Explains how much of a loss is spending still held as stock.",
        status=ModuleStatus.AVAILABLE,
        tools=(tool,),
        kind=ModuleKind.BRIDGE,
        depends_on=tuple(REQUIRED_FACTS),
        planner_rules=(f"To explain a loss in a period where stock was built up, use {TOOL}.",),
        answer_rules=("Never call a loss with the stock change taken off an adjusted profit or a real profit; the loss in the "
                      "records stays the same.",),  # fmt: skip
        intents=(INTENT,),
        topics=((r"\bloss(?:es)?\b.{0,60}\bstock\b|\bstock\b.{0,60}\bloss(?:es)?\b", 3), (r"\bstock build[- ]?up\b", 3)),
        routes=(RouteRule(r"\bloss(es)?\b.{0,60}\bstock\b|\bstock\b.{0,60}\bloss(es)?\b|stock build.?up", (TOOL,)),),
    )


__all__ = ["INTENT", "REQUIRED_DATES", "REQUIRED_FACTS", "TOOL", "explain", "finance_inventory_bridge", "loss_with_stock"]
