"""Inventory's template answers: common stock questions answered by Forqen itself from fixed tool calls, without AI.

Each answer names its period (or "As of" date) first, inserts figures exactly as the tools display them, repeats the
tools' own notes (what was left out and why), and never forecasts: days of stock left is the tools' estimate, and no
answer suggests how much to reorder.
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput
from forqen.models.wording import count_noun

STOCK = "inventory.get_stock_summary"
PRICES = "inventory.get_price_changes"
COMPARE = "inventory.get_supplier_comparison"
EXPIRY = "inventory.get_expiring_stock"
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
    reason = result.missing[0] if result.missing else tr("inventory.assistant_templates.no_inventory_records_yet")
    return tr("inventory.assistant_templates.there_is_nothing_to_show", when=inp.when, reason=_sentence(reason))


_plural = count_noun  # "1 product is" / "3 products are"


# ------------------------------------------------------------------ the answers


def low_stock(inp: TemplateInput) -> str:
    if empty := _empty(inp, LOW):
        return empty
    n = inp.amount(LOW, tr("inventory.assistant_templates.products_low_on_stock"))
    if not n:
        return " ".join([tr("inventory.assistant_templates.no_product_is_at_or_below", when=inp.when)] + _notes(inp, LOW))
    lines = [tr("inventory.assistant_templates.at_or_below_the_reorder_level", when=inp.when, n=_plural(n, 'product is', 'products are'))]
    lines += [tr("inventory.assistant_templates.expected_in_stock_reorder_level_days", r=r['product'], r2=r['expected_stock'], r3=r['reorder_level'], r4=r['days_of_stock_left']) for r in inp.result(LOW).rows[:LIST]]  # fmt: skip
    return "\n".join(lines + _notes(inp, LOW))


def slow_moving(inp: TemplateInput) -> str:
    if empty := _empty(inp, SLOW):
        return empty
    n, days = inp.amount(SLOW, tr("inventory.assistant_templates.slow_moving_products")), inp.value(SLOW, tr("inventory.assistant_templates.days_without_sales"))
    if not n:
        return " ".join([tr("inventory.assistant_templates.no_product_that_you_sell_and", when=inp.when, days=days)] + _notes(inp, SLOW))
    lines = [tr("inventory.assistant_templates.stock_but_no_sales_in_the", when=inp.when, n=_plural(n, 'product has', 'products have'), days=days, SLOW=inp.value(SLOW, tr("inventory.assistant_templates.dead_stock_value")))]  # fmt: skip
    lines += [f"- {r['product']}: {r['expected_stock']}, {r['value_at_cost']}" for r in inp.result(SLOW).rows[:LIST]]
    return "\n".join(lines + _notes(inp, SLOW))


def stock_value(inp: TemplateInput) -> str:
    if empty := _empty(inp, STOCK):
        return empty
    tracked = inp.amount(STOCK, tr("inventory.assistant_templates.products_tracked"))
    lines = [tr("inventory.assistant_templates.your_stock_is_worth_at_cost", when=inp.when, STOCK=inp.value(STOCK, tr("inventory.assistant_templates.stock_value_at_cost")), tracked=_plural(tracked, 'tracked product'))]  # fmt: skip
    low, never = inp.amount(STOCK, tr("inventory.assistant_templates.products_low_on_stock")), inp.amount(STOCK, tr("inventory.assistant_templates.products_never_counted"))
    low_text = tr("inventory.assistant_templates.low_on_stock", low=_plural(low, 'product is', 'products are')) if low else tr("inventory.assistant_templates.no_product_is_low_on_stock")
    never_text = (tr("inventory.assistant_templates.never_been_counted", never=_plural(never, 'product has', 'products have')) if never else
                  "every tracked product has been counted at least once")  # fmt: skip
    lines.append(tr("inventory.assistant_templates.and", low_text=low_text, never_text=never_text))
    if inp.amount(STOCK, tr("inventory.assistant_templates.dead_stock_products")):
        lines.append(tr("inventory.assistant_templates.dead_stock_sold_and_tracked_no", STOCK=inp.value(STOCK, next(f.label for f in inp.result(STOCK).facts if f.label.startswith('Dead stock value')))))
    return " ".join(lines + _notes(inp, STOCK))


def purchases(inp: TemplateInput) -> str:
    if empty := _empty(inp, PURCHASES):
        return empty
    count = inp.amount(PURCHASES, tr("inventory.assistant_templates.purchases"))
    if not count:
        return " ".join([tr("inventory.assistant_templates.no_stock_purchases_are_recorded_in", when=inp.when)] + _notes(inp, PURCHASES)[1:])
    rows = inp.result(PURCHASES).rows
    lines = [tr("inventory.assistant_templates.your_inventory_purchase_records_show_of", when=inp.when, PURCHASES=inp.value(PURCHASES, tr("inventory.assistant_templates.stock_purchases_inventory_purchase_records")), count=_plural(count, 'purchase'), PURCHASES2=_plural(inp.amount(PURCHASES, tr("inventory.assistant_templates.suppliers")), 'supplier'))]  # fmt: skip
    products = [r for r in rows if "product" in r][:SHORT]
    suppliers = [r for r in rows if "supplier" in r][:SHORT]
    total_products = inp.amount(PURCHASES, tr("inventory.assistant_templates.products_bought"))
    lines.append(tr("inventory.assistant_templates.largest_by_product_of", products=len(products), total_products=_plural(total_products, 'product')))
    lines += [f"- {r['product']}: {r['purchased']} ({r['quantity']})" for r in products]
    lines.append(tr("inventory.assistant_templates.largest_by_supplier_of", suppliers=len(suppliers), PURCHASES=inp.amount(PURCHASES, tr("inventory.assistant_templates.suppliers"))))
    lines += [f"- {r['supplier']}: {r['purchased']}" for r in suppliers]
    notes = [n for n in _notes(inp, PURCHASES) if not n.startswith(("Products:", "Suppliers:"))]
    return "\n".join(lines + notes)


def usage(inp: TemplateInput) -> str:
    if empty := _empty(inp, USAGE):
        return empty
    items = inp.amount(USAGE, tr("inventory.assistant_templates.stock_items_with_usage"))
    if not items:
        return " ".join([tr("inventory.assistant_templates.no_usage_can_be_worked_out", when=inp.when)] + _notes(inp, USAGE))
    lines = [tr("inventory.assistant_templates.stock_items_worth_at_cost_were", when=inp.when, USAGE=inp.value(USAGE, tr("inventory.assistant_templates.value_used_at_cost")))]  # fmt: skip
    lines += [f"- {r['product']}: {r['used']} ({r['value_at_cost']})" for r in inp.result(USAGE).rows[:LIST]]
    return "\n".join(lines + _notes(inp, USAGE))


def variances(inp: TemplateInput) -> str:
    if empty := _empty(inp, VARIANCES):
        return empty
    compared, differ = inp.amount(VARIANCES, tr("inventory.assistant_templates.counts_compared")), inp.amount(VARIANCES, tr("inventory.assistant_templates.counts_with_a_difference"))
    if not compared:
        return " ".join([tr("inventory.assistant_templates.there_are_no_stock_counts_to", when=inp.when)] + _notes(inp, VARIANCES))
    lines = [tr("inventory.assistant_templates.of_products_you_sell_and_track", when=inp.when, compared=_plural(compared, 'stock count'), differ=differ, VARIANCES=inp.value(VARIANCES, tr("inventory.assistant_templates.value_of_shortfalls_less_than_expected")), VARIANCES2=inp.value(VARIANCES, tr("inventory.assistant_templates.value_of_surpluses_more_than_expected")))]  # fmt: skip
    if differ:
        lines.append(tr("inventory.assistant_templates.the_largest_differences"))
        lines += [tr("inventory.assistant_templates.counted_counted_expected_difference", r=r['product'], r2=r['count_date'], r3=r['counted'], r4=r['expected'], r5=r['difference'], r6=r['value_at_cost']) for r in inp.result(VARIANCES).rows[:LIST]]  # fmt: skip
        lines.append(tr("inventory.assistant_templates.a_shortfall_can_be_loss_theft"))
    return "\n".join(lines + _notes(inp, VARIANCES))


def price_rises(inp: TemplateInput) -> str:
    if empty := _empty(inp, PRICES):
        return empty
    n = inp.amount(PRICES, tr("inventory.assistant_templates.price_rises"))
    if not n:
        return " ".join([tr("inventory.assistant_templates.no_supplier_has_raised_a_price", when=inp.when, PRICES=inp.value(PRICES, tr("inventory.assistant_templates.counts_as_a_rise_from")))]
                        + _notes(inp, PRICES))  # fmt: skip
    lines = [tr("inventory.assistant_templates.gone_up_by_or_more", when=inp.when, n=_plural(n, 'supplier price has', 'supplier prices have'), PRICES=inp.value(PRICES, tr("inventory.assistant_templates.counts_as_a_rise_from")))]
    for r in inp.result(PRICES).rows[:LIST]:
        margin = "" if r["gross_margin_old"] == "no selling price" else tr("inventory.assistant_templates.gross_margin_to", r=r['gross_margin_old'], r2=r['gross_margin_new'])
        lines.append(tr("inventory.assistant_templates.from_to_per_up_since", r=r['product'], r2=r['supplier'], r3=r['old_cost'], r4=r['new_cost'], r5=r['unit'], r6=r['rise'], r7=r['rose_on'], margin=margin))
    if any(r["gross_margin_old"] != "no selling price" for r in inp.result(PRICES).rows[:LIST]):
        lines.append(tr("inventory.assistant_templates.gross_margin_assumes_your_selling_price"))
    return "\n".join(lines + _notes(inp, PRICES))


def cheapest(inp: TemplateInput) -> str | None:
    """Only for a product matched exactly and bought from several suppliers; otherwise the normal path answers it."""
    rows = inp.result(COMPARE).rows
    if not rows:
        return None
    product = rows[0]["product"]
    best = [r for r in rows if r["cheapest_for_this_unit"] == "yes"]
    lines = [tr("inventory.assistant_templates.for", when=inp.when, product=product)] if best else [tr("inventory.assistant_templates.for_no_supplier_is_clearly_cheapest", when=inp.when, product=product)]
    lines += [tr("inventory.assistant_templates.per_on", r=r['supplier'], r2=r['latest_price'], r3=r['unit'], r4=r['date']) + (" (cheapest)" if r["cheapest_for_this_unit"] == "yes" else "") for r in rows]
    return "\n".join(lines)


def _batches(rows) -> list[str]:
    return [tr("inventory.assistant_templates.batch_expiry", r=r['product'], r2=r['batch'], r3=r['quantity'], r4=r['value_at_cost'], r5=r['expiry']) for r in rows]


def expiring(inp: TemplateInput) -> str:
    if empty := _empty(inp, EXPIRY):
        return empty
    rows = [r for r in inp.result(EXPIRY).rows if r["status"] == "expiring soon"]
    if not rows:
        return " ".join([tr("inventory.assistant_templates.nothing_is_expiring_soon_among_the", when=inp.when)] + _notes(inp, EXPIRY))
    return "\n".join([tr("inventory.assistant_templates.of_stock_at_cost_is_expiring", when=inp.when, EXPIRY=inp.value(EXPIRY, tr("inventory.assistant_templates.expiring_soon_value_at_cost"))), *_batches(rows[:LIST]), *_notes(inp, EXPIRY)])  # fmt: skip


def expired(inp: TemplateInput) -> str:
    if empty := _empty(inp, EXPIRY):
        return empty
    rows = [r for r in inp.result(EXPIRY).rows if r["status"] == "expired"]
    if not rows:
        return " ".join([tr("inventory.assistant_templates.no_stock_has_expired_among_the", when=inp.when)] + _notes(inp, EXPIRY))
    return "\n".join([tr("inventory.assistant_templates.you_have_of_expired_stock_at", when=inp.when, EXPIRY=inp.value(EXPIRY, tr("inventory.assistant_templates.expired_value_at_cost"))), *_batches(rows[:LIST]), *_notes(inp, EXPIRY)])  # fmt: skip


INTENTS = (
    Intent("inventory.price_rises", (
        r"which supplier prices? (?:went|have gone|has gone) up",
        r"(?:have|did) (?:any )?supplier prices? (?:gone|go) up",
        r"which suppliers? (?:raised|increased|has raised|have raised) (?:their |its )?prices?",
        rf"(?:show )?{MY}supplier price (?:rises|increases)",
    ), (PRICES,), price_rises, period=PeriodUse.NONE),
    Intent("inventory.cheapest", (), (COMPARE,), cheapest, period=PeriodUse.NONE, subject_phrasings=(
        r"(?:please )?who is (?:the )?cheapest(?: supplier)? for (?P<subject>[a-z0-9].*)",
        r"(?:please )?which supplier is (?:the )?cheapest for (?P<subject>[a-z0-9].*)",
    )),
    Intent("inventory.expiring", (
        r"what is expiring(?: soon)?",
        r"what (?:stock|items|products) (?:is|are) expiring(?: soon)?",
        rf"(?:show )?{MY}expiring stock",
    ), (EXPIRY,), expiring, period=PeriodUse.NONE),
    Intent("inventory.expired", (
        r"do (?:i|we) have (?:any )?expired stock",
        r"(?:is|are) (?:there )?any(?:thing)? expired",
        r"what (?:stock )?has expired",
    ), (EXPIRY,), expired, period=PeriodUse.NONE),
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
    (r"\bsupplier prices?\b|\bcheapest\b|\bprices? (?:went|gone) up\b", 3), (r"\bexpir", 3), (r"\bstock\b", 3), (r"\binventory\b", 3), (r"\bre-?order", 3), (r"\brunning low\b|\blow on\b|\bgetting low\b", 3),
    (r"\bslow[- ]moving\b", 3), (r"\bingredients?\b", 3), (r"\busage\b|\bused up\b|\buse[ds]? (?:the )?most\b", 3),
    (r"\bwastage\b|\bspoil", 3), (r"\bshortages?\b|\bshrinkage\b", 3), (r"\bwarehouse\b|\bgodown\b", 3),
    (r"\bon hand\b|\bunits? left\b", 3),
    (r"\bmissing\b", 1), (r"\bsuppliers?\b", 1), (r"\bpurchas", 1), (r"\bbought\b|\bbuy\b", 1), (r"\bitems?\b", 1),
    (r"\bproducts?\b", 1), (r"\bcount(?:ed|s)?\b", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
