"""Finance template answers: common Finance questions answered by Forqen from fixed tool calls, without AI.

Each intent names the tools it needs and writes plain sentences that insert figures only exactly as the tools display
them. The assistant core matches questions to these intents conservatively and still runs the grounding check on
every answer written here (forqen/assistant/core/templates.py).
"""

from __future__ import annotations

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput, ToolResult

SUMMARY = "finance.get_financial_summary"
COMPARE = "finance.compare_periods"
EXPENSES = "finance.get_expense_breakdown"
REVENUE = "finance.get_revenue_breakdown"
TREND = "finance.get_monthly_trend"
RECEIVABLES = "finance.get_receivables"
UNUSUAL = "finance.find_unusual_transactions"
COVERAGE = "finance.get_data_coverage"
CASH = "finance.get_cash_position"
MY = r"(?:my |our |the )?"
LIST = 5


def _empty(inp: TemplateInput, *tools: str) -> str | None:
    """An honest answer when a tool found no records for the period, else None."""
    for tool in tools:
        result = inp.result(tool)
        if not result.facts and not result.rows:
            reason = next((m for m in result.missing if "DEMO DATA" not in m), "")
            if not reason or reason.startswith("No transactions"):
                return f"{inp.when}, your records have no transactions, so there is nothing to show yet."
            return f"{inp.when}, there is nothing to show yet: {_sentence(reason)}"
    return None


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _demo_note(*results: ToolResult) -> str:
    return "\n\nThese records include DEMO DATA, not real figures." if any(
        any("DEMO DATA" in m for m in r.missing) or any("DEMO DATA" in f.value for f in r.facts) for r in results) else ""


def _profit_sentence(inp: TemplateInput) -> str:
    profit, loss = inp.value(SUMMARY, "Net profit"), inp.value(SUMMARY, "Net loss")
    margin = inp.value(SUMMARY, "Profit margin")
    margin_text = f" (a profit margin of {margin})" if margin and margin != "not available" else ""
    if profit is not None:
        return f"you made a net profit of {profit}{margin_text}"
    return f"you made a net loss: your net result was {loss}{margin_text}"


def _excluded(inp: TemplateInput) -> str:
    items = [f"{f.label.removeprefix('Not counted in profit: ').lower()} {f.value}" for f in inp.result(SUMMARY).facts
             if f.label.startswith("Not counted in profit: ")]  # fmt: skip
    return f" Some money movements are not counted in profit: {_join(items)}." if items else ""


# ------------------------------------------------------------------ the answers


def performance(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    revenue, expenses = inp.value(SUMMARY, "Revenue"), inp.value(SUMMARY, "Expenses")
    count = inp.value(SUMMARY, "Transactions")
    return (f"{inp.when}, your revenue was {revenue} and your expenses were {expenses}, so {_profit_sentence(inp)}. "
            f"This is calculated from {count} transactions in your records.{_excluded(inp)}{_demo_note(inp.result(SUMMARY))}")


def profit(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    revenue, expenses = inp.value(SUMMARY, "Revenue"), inp.value(SUMMARY, "Expenses")
    return (f"{inp.when}, {_profit_sentence(inp)}: revenue of {revenue} less expenses of {expenses}."
            f"{_excluded(inp)}{_demo_note(inp.result(SUMMARY))}")


def revenue_and_expenses(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY, REVENUE, EXPENSES):
        return empty
    revenue, expenses = inp.value(SUMMARY, "Revenue"), inp.value(SUMMARY, "Expenses")
    sources = [f"{r['category']} ({r['revenue']})" for r in inp.result(REVENUE).rows if "category" in r][:3]
    costs = [f"{r['category']} ({r['amount']}, {r['share']})" for r in inp.result(EXPENSES).rows][:3]
    lines = [f"{inp.when}, your revenue was {revenue} and your expenses were {expenses}, so {_profit_sentence(inp)}."]
    if sources:
        lines.append(f"Most of your revenue came from {_join(sources)}.")
    if costs:
        lines.append(f"Your largest expenses were {_join(costs)}.")
    return " ".join(lines) + _excluded(inp) + _demo_note(inp.result(SUMMARY))


def top_expenses(inp: TemplateInput) -> str:
    if empty := _empty(inp, EXPENSES):
        return empty
    rows = inp.result(EXPENSES).rows
    lines = [f"{inp.when}, your expenses came to {inp.value(EXPENSES, 'Total expenses')}. The biggest were:"]
    lines += [f"- {r['category']}: {r['amount']} ({r['share']} of expenses)" for r in rows[:LIST]]
    if len(rows) > LIST:
        lines.append(f"- and {len(rows) - LIST} smaller categor{'y' if len(rows) - LIST == 1 else 'ies'}")
    return "\n".join(lines)


def expense_increase(inp: TemplateInput) -> str:
    """Says how expenses changed and which categories rose the most. Never claims to know why."""
    if empty := _empty(inp, COMPARE):
        return empty
    result = inp.result(COMPARE)
    latest, before = [f for f in result.facts if f.label.startswith("Expenses ") and f.label != "Expenses change"][:2]
    change = result.fact("Expenses change")
    before_label = before.label.removeprefix("Expenses ")
    latest_key = latest.label.removeprefix("Expenses ")
    # only categories that really rose: the compare tool writes an unchanged category as "+₹0 (+0.0%)"
    risen = [r for r in result.rows if str(r.get("change", "")).startswith("+") and r[latest_key] != r[before_label]][:3]
    if change.amount > 0:
        lines = [f"{inp.when}, your expenses went up. You spent {latest.value}, compared with {before.value} in "
                 f"{before_label}: a change of {change.value}."]  # fmt: skip
        if risen:
            lines.append("These categories went up the most:" if len(risen) > 1 else "This category went up the most:")
    else:
        lines = [f"{inp.when}, your expenses did not go up. You spent {latest.value}, compared with {before.value} in "
                 f"{before_label}: a change of {change.value}."]  # fmt: skip
        if risen:
            lines.append("A few categories still went up:" if len(risen) > 1 else "One category still went up:")
    lines += [f"- {r['category']}: from {r[before_label]} to {r[latest_key]}, a change of {r['change']}" for r in risen]
    lines.append("These are the categories that changed; your records don't show the reasons behind them. The "
                 "transactions in each category show what was bought or paid.")  # fmt: skip
    return "\n".join(lines)


def receivables(inp: TemplateInput) -> str:
    if empty := _empty(inp, RECEIVABLES):
        return empty
    open_count, overdue_count = inp.amount(RECEIVABLES, "Open invoices"), inp.amount(RECEIVABLES, "Overdue invoices")
    if not open_count:
        return f"{inp.when}, no customer owes you money: all your invoices are paid."
    opening = (f"{inp.when}, customers owe you {inp.value(RECEIVABLES, 'Outstanding')} on "
               f"{inp.value(RECEIVABLES, 'Open invoices')} open invoice{'s' if open_count != 1 else ''}.")  # fmt: skip
    if not overdue_count:
        return f"{opening} None of them is overdue yet."
    lines = [f"{opening} {inp.value(RECEIVABLES, 'Overdue invoices')} of them {'are' if overdue_count != 1 else 'is'} past "
             f"the due date, together {inp.value(RECEIVABLES, 'Overdue')}. The longest overdue:"]  # fmt: skip
    overdue = [r for r in inp.result(RECEIVABLES).rows if r.get("days_overdue")]
    lines += [f"- {r['invoice']} from {r['customer']}: {r['outstanding']} still due, {r['days_overdue']} days overdue"
              for r in overdue[:LIST]]  # fmt: skip
    return "\n".join(lines)


def cash(inp: TemplateInput) -> str:
    result = inp.result(CASH)
    lines = []
    if inp.value(CASH, "Net cash flow") is not None:
        lines.append(f"{inp.when}, {inp.value(CASH, 'Money in')} came in and {inp.value(CASH, 'Money out')} went out, a net "
                     f"cash flow of {inp.value(CASH, 'Net cash flow')}.")
    else:
        lines.append(f"{inp.when}, your records have no transactions, so there is no cash flow to show.")
    balance = inp.value(CASH, "Bank balance (latest statement)")
    if balance is not None:
        ends = inp.value(CASH, "Statement ends on")
        lines.append(f"Your latest uploaded bank statement{f' (to {ends})' if ends else ''} shows a balance of {balance}. "
                     "Forqen does not see your bank account directly, so payments after that statement are not included.")
    else:
        lines.append("Forqen doesn't know your bank balance yet: upload a bank statement (Documents & Imports) to see it.")
    if inp.amount(CASH, "Open invoices"):
        lines.append(f"Customers also owe you {inp.value(CASH, 'Owed by customers (today)')} on open invoices; that money "
                     "is not in the bank yet.")
    return " ".join(lines) + _demo_note(result)


def unusual(inp: TemplateInput) -> str:
    if empty := _empty(inp, UNUSUAL):
        return empty
    flagged = inp.amount(UNUSUAL, "Flagged")
    checked = inp.value(UNUSUAL, "Transactions checked")
    if not flagged:
        return f"{inp.when}, Forqen checked {checked} transactions and none looks unusual by its rules."
    lines = [f"{inp.when}, Forqen checked {checked} transactions and flagged {inp.value(UNUSUAL, 'Flagged')} as worth a look:"]
    lines += [f"- {r['date']} · {r['type']} · {r['category']} · {r['amount']} ({r['counterparty']}): {r['reason']}"
              for r in inp.result(UNUSUAL).rows[:LIST]]  # fmt: skip
    lines.append("Flagged does not mean wrong: check each one against your bills and statements.")
    return "\n".join(lines)


def monthly_trend(inp: TemplateInput) -> str:
    if empty := _empty(inp, TREND):
        return empty
    result = inp.result(TREND)
    lines = [f"{inp.when}, month by month:"]
    lines += [f"- {r['month']}: revenue {r['revenue']}, expenses {r['expenses']}, net profit {r['net_profit']}" for r in result.rows]
    lines += [_sentence(m) for m in result.missing if "DEMO DATA" not in m]
    return "\n".join(lines)


def data_coverage(inp: TemplateInput) -> str:
    transactions, invoices = inp.value(COVERAGE, "Transactions"), inp.value(COVERAGE, "Invoices")
    span = inp.value(COVERAGE, "Date range")
    if not inp.amount(COVERAGE, "Transactions"):
        return f"{inp.when}, Forqen has no transactions for this business yet, and {invoices} invoices. Import a file of your transactions to get started."
    lines = [f"{inp.when}, Forqen has {transactions} transactions from {span} and {invoices} invoices for this business."]
    if unclassified := inp.value(COVERAGE, "Unclassified bank movements (not in profit)"):
        lines.append(f"Unclassified bank movements, not counted in profit: {unclassified}.")
    if inp.value(COVERAGE, "Note"):
        lines.append("Some of these records are DEMO DATA.")
    return " ".join(lines)


# ------------------------------------------------------------------ the intents (questions are matched in full)

INTENTS = (
    Intent("finance.performance", (
        rf"(?:analy[sz]e|review|summari[sz]e|explain) {MY}(?:financial|business) performance",
        rf"how (?:did|has|have) {MY}business (?:perform(?:ed)?|done|been doing)",
        rf"how (?:is|was) {MY}business (?:doing|performing)",
        r"how (?:did|have) (?:i|we) do(?:ne)?",
        rf"(?:show )?{MY}(?:financial|business) (?:summary|overview|performance)",
        r"(?:show )?(?:my |our |a )?profit and loss(?: summary| statement)?",
    ), (SUMMARY,), performance),
    Intent("finance.revenue_and_expenses", (
        rf"(?:explain|show|summari[sz]e) {MY}revenue and expenses",
        rf"what (?:are|were) {MY}revenue and expenses",
        rf"{MY}revenue and expenses",
    ), (SUMMARY, REVENUE, EXPENSES), revenue_and_expenses),
    Intent("finance.profit", (
        rf"(?:what (?:is|was)|show) {MY}(?:net )?profit",
        r"did (?:i|we) make (?:a )?profit",
        r"how much (?:net )?profit did (?:i|we) make",
        r"(?:am i|are we|was i|were we) (?:profitable|making (?:a )?profit|making money)",
    ), (SUMMARY,), profit),
    Intent("finance.top_expenses", (
        rf"what (?:are|were) {MY}(?:top|biggest|largest|main) expenses",
        rf"(?:show )?{MY}(?:top|biggest|largest|main) expenses",
        rf"where (?:is|did|does) {MY}money (?:going|go)",
        r"what did (?:i|we) spend (?:the )?most (?:money )?on",
        rf"(?:show )?{MY}expenses by category",
    ), (EXPENSES,), top_expenses),
    Intent("finance.expense_increase", (
        rf"why (?:did|have|has) {MY}expenses (?:go up|gone up|increase|increased|rise|risen|grow|grown)",
        rf"why (?:are|were) {MY}expenses (?:up|higher|so high|increasing|rising)",
        r"why (?:did|have) (?:i|we) spend more",
    ), (COMPARE,), expense_increase, period=PeriodUse.SPECIFIC, explains_causes=True),
    Intent("finance.receivables", (
        rf"(?:review|show|list|check) {MY}(?:outstanding|unpaid|overdue|open) invoices",
        r"who owes (?:me|us)(?: money)?",
        r"(?:which|what) invoices (?:are|is) (?:overdue|outstanding|unpaid)",
        r"how much (?:money )?(?:is owed to (?:me|us)|am i owed|are we owed|do customers owe (?:me|us))",
        rf"{MY}(?:outstanding|unpaid|overdue) invoices",
    ), (RECEIVABLES,), receivables, period=PeriodUse.NONE),
    Intent("finance.cash", (
        r"how much (?:cash|money) (?:do (?:i|we) have|have (?:i|we) got)(?: in (?:the|my|our) bank)?",
        rf"what(?:'s| is| was) {MY}cash(?: position| balance)?",
        rf"(?:show )?{MY}cash position",
        rf"what(?:'s| is| was) {MY}bank balance",
    ), (CASH,), cash),
    Intent("finance.unusual", (
        r"(?:identify|find|show|list|check for|are there|any|flag) (?:any )?(?:unusual|suspicious|odd) transactions",
        r"(?:unusual|suspicious) transactions",
    ), (UNUSUAL,), unusual),
    Intent("finance.monthly_trend", (
        rf"(?:show )?{MY}monthly trend",
        rf"(?:show )?{MY}(?:revenue and expenses|revenue|profit|results) (?:by|each|per) month",
        r"month by month (?:revenue|figures|results)",
    ), (TREND,), monthly_trend),
    Intent("finance.data_coverage", (
        rf"what data do you have(?: about {MY}business)?",
        r"what (?:records|data) (?:do you have|have i uploaded|have we uploaded|is in forqen)",
    ), (COVERAGE,), data_coverage, period=PeriodUse.NONE),
)  # fmt: skip

TOPICS = (
    (r"\brevenue\b", 3), (r"\bexpenses?\b", 3), (r"\bspen(?:d|t|ding)\b", 3), (r"\bcosts?\b", 3), (r"\bprofit", 3),
    (r"\bloss(?:es)?\b", 3), (r"\bmargins?\b", 3), (r"\binvoices?\b", 3), (r"\bowe[sd]?\b|\bowing\b", 3),
    (r"\boutstanding\b", 3), (r"\boverdue\b", 3), (r"\breceivables?\b", 3), (r"\bcash\b", 3), (r"\bbank\b", 3),
    (r"\btransactions?\b", 3), (r"\btax(?:es)?\b", 3), (r"\badvert|\bads\b|\bmarketing\b|\broas\b", 3), (r"\bincome\b", 3),
    (r"\bsalar(?:y|ies)\b", 3), (r"\brent\b", 3), (r"\bfinanc", 3), (r"\bunusual\b", 3), (r"\bprofit and loss\b|\bp ?& ?l\b", 3),
    (r"\bcustomers?\b", 1), (r"\bsales?\b", 1), (r"\bmoney\b", 1), (r"\bbusiness\b", 1), (r"\bperform", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
