"""Inventory's template answers: common stock questions answered by Forqen itself from fixed tool calls, without AI.

Each answer names its period (or "As of" date) first, inserts figures exactly as the tools display them, repeats the
tools' own notes (what was left out and why), and never forecasts: days of stock left is the tools' estimate, and no
answer suggests how much to reorder.
"""

from __future__ import annotations

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput
from forqen.models.wording import count_noun

STOCK = "inventory.get_stock_summary"
LOW = "inventory.get_low_stock"
SLOW = "inventory.get_slow_moving"
VARIANCES = "inventory.get_count_variances"
USAGE = "inventory.get_usage"
PURCHASES = "inventory.get_purchases_summary"
LIST = 12  # every row a tool returns (its own notes say when it listed only the largest)
SHORT = 5  # purchases: the largest products and suppliers only
MY = r"(?:my |our |the )?"


def _sentence(text: str) -> str:
    return text if text.endswith(".") else text + "."


def _notes(inp: TemplateInput, tool: str) -> list[str]:
    return [_sentence(m) for m in inp.result(tool).missing]


def _empty(inp: TemplateInput, tool: str) -> str | None:
    result = inp.result(tool)
    if result.facts:
        return None
    reason = result.missing[0] if result.missing else "No inventory records yet."
    return f"{inp.when}, there is nothing to show: {_sentence(reason)}"


_plural = count_noun  # "1 product is" / "3 products are"


# ------------------------------------------------------------------ the answers


def low_stock(inp: TemplateInput) -> str:
    if empty := _empty(inp, LOW):
        return empty
    n = inp.amount(LOW, "Products low on stock")
    if not n:
        return " ".join([f"{inp.when}, no product is at or below its reorder level."] + _notes(inp, LOW))
    lines = [f"{inp.when}, {_plural(n, 'product is', 'products are')} at or below the reorder level you set:"]
    lines += [f"- {r['product']}: {r['expected_stock']} expected in stock (reorder level {r['reorder_level']}), "
              f"days of stock left: {r['days_of_stock_left']}" for r in inp.result(LOW).rows[:LIST]]  # fmt: skip
    return "\n".join(lines + _notes(inp, LOW))


def slow_moving(inp: TemplateInput) -> str:
    if empty := _empty(inp, SLOW):
        return empty
    n, days = inp.amount(SLOW, "Slow-moving products"), inp.value(SLOW, "Days without sales")
    if not n:
        return " ".join([f"{inp.when}, no product that you sell and track has gone {days} days without a sale."] + _notes(inp, SLOW))
    lines = [f"{inp.when}, {_plural(n, 'product has', 'products have')} stock but no sales in the last {days} days, worth "
             f"{inp.value(SLOW, 'Dead stock value')} at cost:"]  # fmt: skip
    lines += [f"- {r['product']}: {r['expected_stock']}, {r['value_at_cost']}" for r in inp.result(SLOW).rows[:LIST]]
    return "\n".join(lines + _notes(inp, SLOW))


def stock_value(inp: TemplateInput) -> str:
    if empty := _empty(inp, STOCK):
        return empty
    tracked = inp.amount(STOCK, "Products tracked")
    lines = [f"{inp.when}, your stock is worth {inp.value(STOCK, 'Stock value at cost')} at cost (weighted average purchase "
             f"cost), across {_plural(tracked, 'tracked product')}."]  # fmt: skip
    low, never = inp.amount(STOCK, "Products low on stock"), inp.amount(STOCK, "Products never counted")
    low_text = f"{_plural(low, 'product is', 'products are')} low on stock" if low else "No product is low on stock"
    never_text = (f"{_plural(never, 'product has', 'products have')} never been counted" if never else
                  "every tracked product has been counted at least once")  # fmt: skip
    lines.append(f"{low_text} and {never_text}.")
    if inp.amount(STOCK, "Dead stock products"):
        lines.append(f"Dead stock (sold and tracked, no recent sales) is worth "
                     f"{inp.value(STOCK, next(f.label for f in inp.result(STOCK).facts if f.label.startswith('Dead stock value')))}.")
    return " ".join(lines + _notes(inp, STOCK))


def purchases(inp: TemplateInput) -> str:
    if empty := _empty(inp, PURCHASES):
        return empty
    count = inp.amount(PURCHASES, "Purchases")
    if not count:
        return " ".join([f"{inp.when}, no stock purchases are recorded in Inventory."] + _notes(inp, PURCHASES)[1:])
    rows = inp.result(PURCHASES).rows
    lines = [f"{inp.when}, your Inventory purchase records show {inp.value(PURCHASES, 'Stock purchases (Inventory purchase records)')} "
             f"of stock bought in {_plural(count, 'purchase')} from {_plural(inp.amount(PURCHASES, 'Suppliers'), 'supplier')}."]  # fmt: skip
    products = [r for r in rows if "product" in r][:SHORT]
    suppliers = [r for r in rows if "supplier" in r][:SHORT]
    total_products = inp.amount(PURCHASES, "Products bought")
    lines.append(f"Largest by product ({len(products)} of {_plural(total_products, 'product')}):")
    lines += [f"- {r['product']}: {r['purchased']} ({r['quantity']})" for r in products]
    lines.append(f"Largest by supplier ({len(suppliers)} of {inp.amount(PURCHASES, 'Suppliers')}):")
    lines += [f"- {r['supplier']}: {r['purchased']}" for r in suppliers]
    notes = [n for n in _notes(inp, PURCHASES) if not n.startswith(("Products:", "Suppliers:"))]
    return "\n".join(lines + notes)


def usage(inp: TemplateInput) -> str:
    if empty := _empty(inp, USAGE):
        return empty
    items = inp.amount(USAGE, "Stock items with usage")
    if not items:
        return " ".join([f"{inp.when}, no usage can be worked out."] + _notes(inp, USAGE))
    lines = [f"{inp.when}, stock items worth {inp.value(USAGE, 'Value used at cost')} at cost were used between counts. "
             "The largest:"]  # fmt: skip
    lines += [f"- {r['product']}: {r['used']} ({r['value_at_cost']})" for r in inp.result(USAGE).rows[:LIST]]
    return "\n".join(lines + _notes(inp, USAGE))


def variances(inp: TemplateInput) -> str:
    if empty := _empty(inp, VARIANCES):
        return empty
    compared, differ = inp.amount(VARIANCES, "Counts compared"), inp.amount(VARIANCES, "Counts with a difference")
    if not compared:
        return " ".join([f"{inp.when}, there are no stock counts to compare."] + _notes(inp, VARIANCES))
    lines = [f"{inp.when}, {_plural(compared, 'stock count')} of products you sell and track were compared with expected "
             f"stock, and {differ} showed a difference. Less on the shelf than expected: "
             f"{inp.value(VARIANCES, 'Value of shortfalls (less than expected)')} at cost; more than expected: "
             f"{inp.value(VARIANCES, 'Value of surpluses (more than expected)')}."]  # fmt: skip
    if differ:
        lines.append("The largest differences:")
        lines += [f"- {r['product']}, counted {r['count_date']}: {r['counted']} counted, {r['expected']} expected "
                  f"(difference {r['difference']}, {r['value_at_cost']})" for r in inp.result(VARIANCES).rows[:LIST]]  # fmt: skip
        lines.append("A shortfall can be loss, theft, breakage or a recording mistake; the records cannot tell which.")
    return "\n".join(lines + _notes(inp, VARIANCES))


INTENTS = (
    Intent("inventory.low_stock", (
        r"what is (?:running|getting) low(?: on stock)?",
        r"what (?:am i|are we) (?:running|getting) low on",
        r"(?:what|which (?:items|products|stock)) (?:should|do|must) (?:i|we) reorder",
        r"(?:what|which (?:items|products)) (?:need|needs) (?:to be )?reorder(?:ing|ed)?",
        r"(?:is|are) (?:anything|any (?:items|products|stock)) (?:running )?low(?: on stock)?",
        rf"(?:show )?{MY}low stock(?: items| products| list)?",
    ), (LOW,), low_stock, period=PeriodUse.NONE),
    Intent("inventory.slow_moving", (
        r"what is not (?:selling|moving)",
        r"which (?:items|products|stock) (?:are|is) not (?:selling|moving)",
        r"(?:do|have) (?:i|we) (?:have |got )?(?:any )?dead stock",
        r"is there (?:any )?dead stock",
        rf"(?:show )?{MY}(?:dead stock|slow[- ]moving (?:stock|items|products))",
    ), (SLOW,), slow_moving, period=PeriodUse.NONE),
    Intent("inventory.stock_value", (
        r"how much stock do (?:i|we) have",
        rf"(?:what|how much) is {MY}stock worth",
        rf"what is the (?:total )?value of {MY}stock",
        rf"(?:what is )?{MY}(?:total )?stock value",
        rf"(?:show )?{MY}stock summary",
    ), (STOCK,), stock_value, period=PeriodUse.NONE),
    Intent("inventory.purchases", (
        r"how much (?:stock )?did (?:i|we) (?:buy|purchase)",
        r"what (?:stock )?did (?:i|we) (?:buy|purchase)",
    ), (PURCHASES,), purchases),
    Intent("inventory.usage", (
        r"what did (?:i|we) use (?:the )?most",
        r"what (?:ingredients|stock|supplies) did (?:i|we) use(?: (?:the )?most)?",
        rf"(?:show )?{MY}(?:stock |ingredient )?usage",
    ), (USAGE,), usage, extra_periods=("week",)),
    Intent("inventory.variances", (
        r"is (?:any )?stock missing",
        r"(?:is|was) (?:anything|any stock) missing(?: from {MY}stock)?".replace("{MY}", MY),
        r"(?:are there |any )?(?:stock )?count differences",
        r"(?:are there |any )?stock shortages",
    ), (VARIANCES,), variances),
)  # fmt: skip

# Stock words are Inventory's own. Words shared with Finance ("purchase", "bought") or Sales ("products", "items") weigh
# 1, so "how much did I spend on stock purchases" brings in Finance (spend) and Inventory (stock) together, and "which
# products sold best" stays with Sales.
TOPICS = (
    (r"\bstock\b", 3), (r"\binventory\b", 3), (r"\bre-?order", 3), (r"\brunning low\b|\blow on\b|\bgetting low\b", 3),
    (r"\bslow[- ]moving\b", 3), (r"\bingredients?\b", 3), (r"\busage\b|\bused up\b|\buse[ds]? (?:the )?most\b", 3),
    (r"\bwastage\b|\bspoil", 3), (r"\bshortages?\b|\bshrinkage\b", 3), (r"\bwarehouse\b|\bgodown\b", 3),
    (r"\bon hand\b|\bunits? left\b", 3),
    (r"\bmissing\b", 1), (r"\bsuppliers?\b", 1), (r"\bpurchas", 1), (r"\bbought\b|\bbuy\b", 1), (r"\bitems?\b", 1),
    (r"\bproducts?\b", 1), (r"\bcount(?:ed|s)?\b", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
