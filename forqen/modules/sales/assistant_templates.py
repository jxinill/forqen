"""Sales template answers: common Sales questions answered by Forqen from fixed tool calls, without AI.

Figures are inserted only exactly as the tools display them; the assistant core still runs the grounding check on
every answer written here (forqen/assistant/core/templates.py). Sales booked is always called Sales booked: it
counts orders placed, not money received.
"""

from __future__ import annotations

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput

SUMMARY = "sales.get_sales_summary"
PRODUCTS = "sales.get_top_products"
CUSTOMERS = "sales.get_top_customers"
CHANNELS = "sales.get_sales_by_channel"
WEEKDAYS = "sales.get_sales_by_weekday"
LAPSED = "sales.get_lapsed_customers"
MY = r"(?:my |our |the )?"
LIST = 5
BOOKED_NOTE = "Sales booked counts orders placed, not money received."


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def _empty(inp: TemplateInput, tool: str) -> str | None:
    result = inp.result(tool)
    if result.facts or result.rows:
        return None
    reason = result.missing[0] if result.missing else "No sales orders are recorded yet."
    return f"{inp.when}, there is nothing to show: {_sentence(reason)}"


def _orders(n: int) -> str:
    return f"{n} order{'' if n == 1 else 's'}"


def _notes(inp: TemplateInput, tool: str) -> list[str]:
    return [_sentence(m) for m in inp.result(tool).missing]


# ------------------------------------------------------------------ the answers


def sales_summary(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    orders = inp.amount(SUMMARY, "Orders")
    if not orders:
        return f"{inp.when}, no completed orders were placed. {BOOKED_NOTE}"
    lines = [f"{inp.when}, you booked {inp.value(SUMMARY, 'Sales booked')} of sales from {inp.value(SUMMARY, 'Orders')} "
             f"completed order{'s' if orders != 1 else ''}, an average order value of {inp.value(SUMMARY, 'Average order value')}."]  # fmt: skip
    if change := inp.value(SUMMARY, "Change in Sales booked"):
        lines.append(f"Against the period of the same length just before ({inp.value(SUMMARY, 'Sales booked in the previous period')} "
                     f"of Sales booked), that is a change of {change}.")  # fmt: skip
    if inp.amount(SUMMARY, "Cancelled orders (not counted)"):
        lines.append(f"{inp.value(SUMMARY, 'Cancelled orders (not counted)')} cancelled orders worth "
                     f"{inp.value(SUMMARY, 'Value of cancelled orders (not counted)')} are not counted.")  # fmt: skip
    lines.append(BOOKED_NOTE)
    return " ".join(lines)


def best_products(inp: TemplateInput) -> str:
    if empty := _empty(inp, PRODUCTS):
        return empty
    rows = inp.result(PRODUCTS).rows
    if not rows:
        return f"{inp.when}, no products were sold. " + " ".join(_notes(inp, PRODUCTS))
    lines = [f"{inp.when}, your best-selling products by Sales booked were:"]
    lines += [f"{r['rank']}. {r['product']}: {r['sales_booked']} ({r['quantity']}, {_orders(r['orders'])})"
              for r in rows[:LIST]]  # fmt: skip
    lines += _notes(inp, PRODUCTS) + [BOOKED_NOTE]
    return "\n".join(lines)


def top_customers(inp: TemplateInput) -> str:
    if empty := _empty(inp, CUSTOMERS):
        return empty
    rows = inp.result(CUSTOMERS).rows
    share = (f"Named customers accounted for {inp.value(CUSTOMERS, 'Sales booked from named customers')} "
             f"({inp.value(CUSTOMERS, 'Share from named customers')}) of your {inp.value(CUSTOMERS, 'Sales booked')} of Sales "
             f"booked; {inp.value(CUSTOMERS, 'Sales booked with no named customer')} came from orders with no customer name.")  # fmt: skip
    if not rows:  # too few named customers for a ranking to mean anything: the tool says so
        return f"{inp.when}, there is no customer ranking to give. " + " ".join(_notes(inp, CUSTOMERS)) + f" {share}"
    lines = [f"{inp.when}, your biggest customers by Sales booked were:"]
    lines += [f"{r['rank']}. {r['customer']}: {r['sales_booked']} from {_orders(r['orders'])} "
              f"(last order {r['last_order']})" for r in rows[:LIST]]  # fmt: skip
    lines += [share, BOOKED_NOTE]
    return "\n".join(lines)


def channels(inp: TemplateInput) -> str:
    if empty := _empty(inp, CHANNELS):
        return empty
    rows = inp.result(CHANNELS).rows
    if not rows:
        return f"{inp.when}, no completed orders were placed. {BOOKED_NOTE}"
    most = max(rows, key=lambda r: r["orders"])
    lines = [f"{inp.when}, most of your orders came through {most['channel']}: {_orders(most['orders'])}, "
             f"{most['sales_booked']} of Sales booked ({most['share']}). All channels:"]  # fmt: skip
    lines += [f"- {r['channel']}: {_orders(r['orders'])}, {r['sales_booked']} ({r['share']})" for r in rows]
    lines.append(BOOKED_NOTE)
    return "\n".join(lines)


def busiest_days(inp: TemplateInput) -> str:
    if empty := _empty(inp, WEEKDAYS):
        return empty
    busiest = inp.value(WEEKDAYS, "Busiest day on average")
    row = next((r for r in inp.result(WEEKDAYS).rows if r["day"] == busiest), None)
    lines = [f"{inp.when}, your busiest day on average was {busiest}"
             + (f", with {row['average_per_day']} of Sales booked per {busiest} ({_orders(row['orders'])} in all)." if row else ".")]  # fmt: skip
    if weekend := inp.value(WEEKDAYS, "Weekend share (Saturday and Sunday)"):
        lines.append(f"Saturdays and Sundays together brought {weekend} of Sales booked.")
    lines.append("By day of the week:")
    lines += [f"- {r['day']}: {r['sales_booked']} from {_orders(r['orders'])} ({r['average_per_day']} per day on average)"
              for r in inp.result(WEEKDAYS).rows]  # fmt: skip
    return " ".join(lines[:2]) + "\n" + "\n".join(lines[2:])


def lapsed_customers(inp: TemplateInput) -> str:
    if empty := _empty(inp, LAPSED):
        return empty
    lapsed, regulars = inp.amount(LAPSED, "Lapsed customers"), inp.value(LAPSED, "Regular customers in the earlier window")
    rule = ("a regular customer here is one with at least 3 completed orders in the earlier window, and one who stopped "
            "has placed none in the last 60 days")  # fmt: skip
    if not lapsed:
        return f"{inp.when}, none of your {regulars} regular customers has stopped buying ({rule})."
    lines = [f"{inp.when}, {inp.value(LAPSED, 'Lapsed customers')} of your {regulars} regular customers have stopped buying ({rule}):"]
    lines += [f"- {r['customer']}: {_orders(r['orders_in_earlier_window'])} worth {r['sales_booked_in_earlier_window']} earlier; "
              f"last order on {r['last_order']}, {r['days_since_last_order']} days ago" for r in inp.result(LAPSED).rows[:LIST]]  # fmt: skip
    return "\n".join(lines)


# ------------------------------------------------------------------ the intents (questions are matched in full)

INTENTS = (
    Intent("sales.summary", (
        rf"how (?:were|was|are|is|did) {MY}sales(?: do| doing| go| going)?",
        r"how many orders did (?:i|we) (?:get|receive|have|take)",
        rf"what (?:is|was) {MY}average order value",
        rf"(?:show )?{MY}sales summary",
    ), (SUMMARY,), sales_summary),
    Intent("sales.best_products", (
        r"(?:which|what) products? (?:sold|sell|sells) (?:the )?best",
        rf"(?:which|what) (?:are|were) {MY}(?:top|best)(?: selling| sellers?)? products",
        rf"(?:show )?{MY}(?:top|best)(?:[ -]selling) products",
        rf"what (?:are|were) {MY}best sellers",
        rf"(?:show )?{MY}best sellers",
    ), (PRODUCTS,), best_products, tool_args={PRODUCTS: {"rank_by": "value", "limit": LIST}}),
    Intent("sales.top_customers", (
        rf"who (?:are|were) {MY}(?:top|biggest|best|largest) customers(?: by sales)?",
        rf"(?:show )?{MY}(?:top|biggest|best|largest) customers(?: by sales)?",
    ), (CUSTOMERS,), top_customers, tool_args={CUSTOMERS: {"limit": LIST}}),
    Intent("sales.channels", (
        r"which channels? (?:brings?|gives?|gets?) (?:us |me )?(?:the )?most (?:of )?(?:my |our )?orders",
        rf"(?:show )?{MY}(?:sales|orders) by channel",
        r"(?:which|what) channels? do (?:my |our )?orders come from",
        r"where do (?:my |our )?orders come from",
    ), (CHANNELS,), channels),
    Intent("sales.busiest_days", (
        r"which days? (?:are|is|was|were) (?:the )?busiest",
        rf"what (?:is|are|was|were) {MY}busiest days?(?: of the week)?",
        r"(?:the )?busiest days? of the week",
    ), (WEEKDAYS,), busiest_days),
    Intent("sales.lapsed_customers", (
        r"which customers (?:have )?stopped (?:buying|ordering)(?: from (?:me|us))?",
        r"who (?:has |have )?stopped (?:buying|ordering)(?: from (?:me|us))?",
        r"(?:which|what) customers (?:have )?(?:lapsed|gone quiet)",
    ), (LAPSED,), lapsed_customers, period=PeriodUse.NONE),
)  # fmt: skip

TOPICS = (
    (r"\borders?\b", 3), (r"\bproducts?\b", 3), (r"\bsold\b|\bsell(?:s|ing)?\b", 3), (r"\bitems?\b", 3), (r"\bchannels?\b", 3),
    (r"\bwhatsapp\b", 3), (r"\bdelivery\b", 3), (r"\bcounter\b", 3), (r"\bweek(?:day|end)s?\b", 3), (r"\bbusiest\b|\bbusy\b", 3),
    (r"\bstopped (?:buying|ordering)\b|\blapsed\b", 3), (r"\baverage order value\b|\baov\b", 3), (r"\bquantit(?:y|ies)\b", 3),
    (r"\bbooked\b", 3), (r"\bbest[- ]?sellers?\b", 3),
    (r"\bsales\b", 3),  # in Forqen "sales" means Sales booked; for Finance it is only a shared word
    (r"\bcustomers?\b", 1), (r"\bsale\b", 1), (r"\bbuy(?:s|ing)?\b", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
