"""Sales template answers: common Sales questions answered by Forqen from fixed tool calls, without AI.

Figures are inserted only exactly as the tools display them; the assistant core still runs the grounding check on
every answer written here (forqen/assistant/core/templates.py). Sales booked is always called Sales booked: it
counts orders placed, not money received.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput

SUMMARY = "sales.get_sales_summary"
PRODUCTS = "sales.get_top_products"
CUSTOMERS = "sales.get_top_customers"
CHANNELS = "sales.get_sales_by_channel"
WEEKDAYS = "sales.get_sales_by_weekday"
LAPSED = "sales.get_lapsed_customers"
MY = r"(?:my |our |the )?"
LIST = 5
BOOKED_NOTE = lt("sales.assistant_templates.sales_booked_counts_orders_placed_not")


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def _empty(inp: TemplateInput, tool: str) -> str | None:
    result = inp.result(tool)
    if result.facts or result.rows:
        return None
    reason = result.missing[0] if result.missing else tr("sales.assistant_templates.no_sales_orders_are_recorded_yet")
    return tr("sales.assistant_templates.there_is_nothing_to_show", when=inp.when, reason=_sentence(reason))


def _orders(n: int) -> str:
    return f"{n} order{'' if n == 1 else 's'}"


def _notes(inp: TemplateInput, tool: str) -> list[str]:
    return [_sentence(m) for m in inp.result(tool).missing]


# ------------------------------------------------------------------ the answers


def sales_summary(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    orders = inp.amount(SUMMARY, tr("sales.assistant_templates.orders"))
    if not orders:
        return tr("sales.assistant_templates.no_completed_orders_were_placed", when=inp.when, BOOKED_NOTE=BOOKED_NOTE)
    lines = [tr("sales.assistant_templates.you_booked_of_sales_from_completed", when=inp.when, SUMMARY=inp.value(SUMMARY, tr("sales.assistant_templates.sales_booked")), SUMMARY2=inp.value(SUMMARY, tr("sales.assistant_templates.orders")), value='s' if orders != 1 else '', SUMMARY3=inp.value(SUMMARY, tr("sales.assistant_templates.average_order_value")))]  # fmt: skip
    if change := inp.value(SUMMARY, tr("sales.assistant_templates.change_in_sales_booked")):
        lines.append(tr("sales.assistant_templates.against_the_period_of_the_same", SUMMARY=inp.value(SUMMARY, tr("sales.assistant_templates.sales_booked_in_the_previous_period")), change=change))  # fmt: skip
    if inp.amount(SUMMARY, tr("sales.assistant_templates.cancelled_orders_not_counted")):
        lines.append(tr("sales.assistant_templates.cancelled_orders_worth_are_not_counted", SUMMARY=inp.value(SUMMARY, tr("sales.assistant_templates.cancelled_orders_not_counted")), SUMMARY2=inp.value(SUMMARY, tr("sales.assistant_templates.value_of_cancelled_orders_not_counted"))))  # fmt: skip
    lines.append(BOOKED_NOTE)
    return " ".join(lines)


def best_products(inp: TemplateInput) -> str:
    if empty := _empty(inp, PRODUCTS):
        return empty
    rows = inp.result(PRODUCTS).rows
    if not rows:
        return tr("sales.assistant_templates.no_products_were_sold", when=inp.when) + " ".join(_notes(inp, PRODUCTS))
    lines = [tr("sales.assistant_templates.your_best_selling_products_by_sales", when=inp.when)]
    lines += [f"{r['rank']}. {r['product']}: {r['sales_booked']} ({r['quantity']}, {_orders(r['orders'])})"
              for r in rows[:LIST]]  # fmt: skip
    lines += _notes(inp, PRODUCTS) + [BOOKED_NOTE]
    return "\n".join(lines)


def top_customers(inp: TemplateInput) -> str:
    if empty := _empty(inp, CUSTOMERS):
        return empty
    rows = inp.result(CUSTOMERS).rows
    share = (tr("sales.assistant_templates.named_customers_accounted_for_of_your", CUSTOMERS=inp.value(CUSTOMERS, tr("sales.assistant_templates.sales_booked_from_named_customers")), CUSTOMERS2=inp.value(CUSTOMERS, tr("sales.assistant_templates.share_from_named_customers")), CUSTOMERS3=inp.value(CUSTOMERS, tr("sales.assistant_templates.sales_booked")), CUSTOMERS4=inp.value(CUSTOMERS, tr("sales.assistant_templates.sales_booked_with_no_named_customer"))))  # fmt: skip
    if not rows:  # too few named customers for a ranking to mean anything: the tool says so
        return tr("sales.assistant_templates.there_is_no_customer_ranking_to", when=inp.when) + " ".join(_notes(inp, CUSTOMERS)) + f" {share}"
    lines = [tr("sales.assistant_templates.your_biggest_customers_by_sales_booked", when=inp.when)]
    lines += [tr("sales.assistant_templates.from_last_order", r=r['rank'], r2=r['customer'], r3=r['sales_booked'], r4=_orders(r['orders']), r5=r['last_order']) for r in rows[:LIST]]  # fmt: skip
    lines += [share, BOOKED_NOTE]
    return "\n".join(lines)


def channels(inp: TemplateInput) -> str:
    if empty := _empty(inp, CHANNELS):
        return empty
    rows = inp.result(CHANNELS).rows
    if not rows:
        return tr("sales.assistant_templates.no_completed_orders_were_placed", when=inp.when, BOOKED_NOTE=BOOKED_NOTE)
    most = max(rows, key=lambda r: r["orders"])
    lines = [tr("sales.assistant_templates.most_of_your_orders_came_through", when=inp.when, most=most['channel'], most2=_orders(most['orders']), most3=most['sales_booked'], most4=most['share'])]  # fmt: skip
    lines += [f"- {r['channel']}: {_orders(r['orders'])}, {r['sales_booked']} ({r['share']})" for r in rows]
    lines.append(BOOKED_NOTE)
    return "\n".join(lines)


def busiest_days(inp: TemplateInput) -> str:
    if empty := _empty(inp, WEEKDAYS):
        return empty
    busiest = inp.value(WEEKDAYS, tr("sales.assistant_templates.busiest_day_on_average"))
    row = next((r for r in inp.result(WEEKDAYS).rows if r["day"] == busiest), None)
    lines = [tr("sales.assistant_templates.your_busiest_day_on_average_was", when=inp.when, busiest=busiest)
             + (tr("sales.assistant_templates.with_of_sales_booked_per_in", row=row['average_per_day'], busiest=busiest, row2=_orders(row['orders'])) if row else ".")]  # fmt: skip
    if weekend := inp.value(WEEKDAYS, tr("sales.assistant_templates.weekend_share_saturday_and_sunday")):
        lines.append(tr("sales.assistant_templates.saturdays_and_sundays_together_brought_of", weekend=weekend))
    lines.append(tr("sales.assistant_templates.by_day_of_the_week"))
    lines += [tr("sales.assistant_templates.from_per_day_on_average", r=r['day'], r2=r['sales_booked'], r3=_orders(r['orders']), r4=r['average_per_day'])
              for r in inp.result(WEEKDAYS).rows]  # fmt: skip
    return " ".join(lines[:2]) + "\n" + "\n".join(lines[2:])


def lapsed_customers(inp: TemplateInput) -> str:
    if empty := _empty(inp, LAPSED):
        return empty
    lapsed, regulars = inp.amount(LAPSED, tr("sales.assistant_templates.lapsed_customers")), inp.value(LAPSED, tr("sales.assistant_templates.regular_customers_in_the_earlier_window"))
    rule = (tr("sales.assistant_templates.a_regular_customer_here_is_one"))  # fmt: skip
    if not lapsed:
        return tr("sales.assistant_templates.none_of_your_regular_customers_has", when=inp.when, regulars=regulars, rule=rule)
    lines = [tr("sales.assistant_templates.of_your_regular_customers_have_stopped", when=inp.when, LAPSED=inp.value(LAPSED, tr("sales.assistant_templates.lapsed_customers")), regulars=regulars, rule=rule)]
    lines += [tr("sales.assistant_templates.worth_earlier_last_order_on_days", r=r['customer'], r2=_orders(r['orders_in_earlier_window']), r3=r['sales_booked_in_earlier_window'], r4=r['last_order'], r5=r['days_since_last_order']) for r in inp.result(LAPSED).rows[:LIST]]  # fmt: skip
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
