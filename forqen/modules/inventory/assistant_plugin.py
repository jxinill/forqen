"""Inventory as an assistant plugin: read-only tools over stock, purchases, counts and usage.

Expected stock comes from counts, purchases, adjustments and (for products that are sold and tracked) quantities sold
in completed orders, read through the shared sold-quantities port. Stock is valued at the weighted average cost of
purchases up to the day it is valued for; products with stock but no purchase cost are left out of every value and
counted. Days of stock left is the only estimate: expected stock ÷ average daily sales over the last 30 days. Nothing
here forecasts demand or suggests how much to reorder.

Supplier names go through the core's redactor; product names are not personal data and are shown as they are.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from forqen.assistant.core.contracts import Fact, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from forqen.assistant.core.periods import Period, PeriodName, resolve_period
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.models.money import format_money, format_number, format_percent, record_exact, round_half_up
from forqen.models.parties import Product, ProductKind, name_key
from forqen.models.wording import agree, count_noun, quantity_noun
from forqen.services.auth import BusinessContext

from .assistant_templates import INTENTS, TOPICS
from .expiry import ESTIMATE_LABEL
from .service import InventoryService

MODULE_ID = "inventory"
MAX_ROWS = 12
MOVEMENTS = 10
SOURCE = "Your Forqen inventory records (purchases, stock counts and adjustments) and quantities sold in completed orders"
PURCHASE_SOURCE = "Your Forqen inventory purchase records"
COSTING = ("Stock value = expected stock × weighted average purchase cost (total cost of purchases ÷ quantity purchased, "
           "up to the day valued). Stock below zero counts as zero. Products with no purchase cost are left out.")  # fmt: skip
NO_FORECAST = "Forqen does not forecast demand or suggest reorder quantities."
ESTIMATE = "Days of stock left is an estimate: expected stock ÷ average daily quantity sold over the last 30 days."


def _name(tool: str) -> str:
    return f"{MODULE_ID}.{tool}"


def _money(paise: int) -> str:
    return format_money(paise)  # at the output's shared precision (the registry builds each output as one view)


def _qty(value: Decimal) -> str:
    """A quantity exactly as recorded ('2.5', '120'): written out in full, never rounded."""
    return record_exact("number", value, format(value.normalize() if value != value.to_integral_value() else value.quantize(Decimal(1)), "f"))


def _quantity(value: Decimal | None, product: Product) -> str:
    return "not known" if value is None else quantity_noun(_qty(value), product.unit.label)


def _days(value: Decimal | None, product: Product) -> str:
    if not product.sales_reduce_stock:
        return "not sold, so no estimate"
    if value is None:
        return "no sales in the last 30 days, so no estimate"
    return f"about {format_number(value, 0)} days (estimate)"


def _value(paise: int | None) -> str:
    return "cost unknown" if paise is None else _money(paise)


def _in(period: Period) -> str:
    """The period's dates in words for a note: 'between 01 Sep 2026 and 30 Sep 2026'."""
    if period.start is None or period.end is None:
        return "on any date"
    return f"between {period.start:%d %b %Y} and {period.end:%d %b %Y}"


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


def _period_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS}, "required": ["period"]}


class InventoryTools:
    """The handlers behind the Inventory tools. Every handler only reads data."""

    def __init__(self, inventory: InventoryService) -> None:
        self._inventory = inventory

    # ------------------------------------------------------------------ helpers

    def _period(self, args: dict[str, Any]) -> Period:
        return resolve_period(args.get("period"), self._inventory.today(), args.get("start_date"), args.get("end_date"))

    @staticmethod
    def _dates(period: Period) -> dict[str, Any]:
        return {"period_start": period.start, "period_end": period.end}

    def _empty(self, ctx: BusinessContext, tool: str, title: str, period_text: str, **dates) -> ToolResult | None:
        """A result saying there is nothing to show, when the business has no inventory records at all."""
        if not self._inventory.data_state(ctx).is_empty:
            return None
        return ToolResult(_name(tool), title, period_text, SOURCE, missing=(
            "No inventory records yet: no purchases, stock counts or adjustments have been recorded.",), **dates)  # fmt: skip

    def _demo(self, ctx: BusinessContext) -> list[str]:
        return ["Records include DEMO DATA, not real figures."] if self._inventory.data_state(ctx).has_demo else []

    @staticmethod
    def _notes(overview, *, values: bool = True) -> list[str]:
        """The honest limits of a stock figure, stated with every result that uses it."""
        stocks, s = overview.stocks, overview.summary
        notes = []
        if stocks and all(x.product.reorder_level is None for x in stocks):
            notes.append("No reorder levels are set, so no product is marked low on stock.")
        if s.not_counted_products:
            n = s.not_counted_products
            notes.append(f"{count_noun(n, 'tracked product')} {agree(n, 'has', 'have')} never been counted; {agree(n, 'its', 'their')} "
                         "expected stock comes from purchases, adjustments and sales only.")  # fmt: skip
        if values and s.cost_unknown_products:
            names = ", ".join(x.product.name for x in stocks if x.cost_unknown)
            n = s.cost_unknown_products
            notes.append(f"{count_noun(n, 'product')} with stock {agree(n, 'has', 'have')} no purchase cost and {agree(n, 'is', 'are')} "
                         f"left out of every value: {names}.")  # fmt: skip
        below = [x.product.name for x in stocks if x.expected is not None and x.expected < 0]
        if below:
            notes.append(f"Expected stock is below zero for {', '.join(below)}: check with a count.")
        if not overview.sales_available:
            notes.append("Quantities sold are not available, so expected stock is not shown for products that are sold.")
        if s.has_untracked_sold_items:
            notes.append("The items you sell (for example dishes) do not track stock. Ingredients and supplies are followed "
                         "through purchases and counts; the difference between counts is shown as usage. Forqen has no "
                         "recipes linking what you sell to what you use.")  # fmt: skip
        return notes

    def party_names(self, ctx: BusinessContext) -> list[str]:
        """Raw supplier names on inventory purchases, for the core's leak check."""
        return self._inventory.supplier_names(ctx)

    # ------------------------------------------------------------------ tools

    def price_changes(self, ctx, args, names: Redactor) -> ToolResult:
        tool = _name("get_price_changes")
        today = self._inventory.today()
        if empty := self._empty(ctx, "get_price_changes", "Supplier price rises", f"As of {today:%d %b %Y}"):
            return empty
        threshold = self._inventory.rise_threshold(ctx)
        rises = self._inventory.price_rises(ctx)
        effects = self._inventory.margin_effects(ctx, rises)
        source = "Your purchase records" + names.when_redacted("; supplier names replaced with labels")
        how = (f"A rise of {threshold}% or more (a product may set its own) against the previous purchase from the same supplier or that "
               "supplier's average over the 90 days before it, as set per product, in the same unit, in the last 90 days and still in force. "
               "Gross margin assumes the selling price stays the same.")  # fmt: skip
        rows = []
        for r in rises[:MAX_ROWS]:
            effect = effects.get((r.product_id, r.supplier))
            rows.append({"product": r.product_name, "supplier": names(r.supplier, "Supplier"), "unit": r.unit.label,
                         "old_cost": _money(int(round_half_up(r.old_cost_paise))), "compared_with": r.old_basis,
                         "new_cost": _money(r.new_cost_paise), "rise": format_percent(r.rise_percent), "rose_on": f"{r.risen_on:%d %b %Y}",
                         "gross_margin_old": format_percent(effect.old_margin_percent) if effect else "no selling price",
                         "gross_margin_new": format_percent(effect.new_margin_percent) if effect else "no selling price"})  # fmt: skip
        return ToolResult(tool, "Supplier price rises", f"As of {today:%d %b %Y}", source, how,
                          (Fact("Price rises", str(len(rises)), amount=len(rises), unit="count"),
                           Fact("Counts as a rise from", f"{threshold}%", amount=threshold, unit="percent")), tuple(rows), missing=tuple(self._demo(ctx)))  # fmt: skip

    def supplier_comparison(self, ctx, args, names: Redactor) -> ToolResult:
        """Each supplier's latest price for products bought from more than one in the last 180 days. "Cheapest" only between
        prices in the same unit. `subject` (from a template): the product must match by name exactly, otherwise nothing is found."""
        tool = _name("get_supplier_comparison")
        today = self._inventory.today()
        when = f"As of {today:%d %b %Y}"
        if empty := self._empty(ctx, "get_supplier_comparison", "Supplier comparison", when):
            return empty
        wanted = str(args.get("subject") or args.get("product") or "").strip()
        source = "Your purchase records" + names.when_redacted("; supplier names replaced with labels")
        how = "Each supplier's latest price in the last 180 days. Cheapest is said only between prices in the same unit."
        comparisons = self._inventory.supplier_comparison(ctx)
        if wanted:
            exact = [c for c in comparisons if name_key(c.product_name) == name_key(wanted)]
            partial = [c for c in comparisons if name_key(wanted) in name_key(c.product_name)]
            comparisons = exact or ([] if args.get("subject") or len(partial) != 1 else partial)
            if not comparisons:
                return ToolResult(tool, "Supplier comparison", when, source, how,
                                  missing=(f"No product called “{wanted}” was bought from more than one supplier in the last 180 days.",))  # fmt: skip
        rows = tuple({"product": c.product_name, "supplier": names(x.supplier, "Supplier"), "unit": x.unit.label, "latest_price": _money(x.unit_cost_paise),
                      "date": f"{x.day:%d %b %Y}", "cheapest_for_this_unit": "yes" if c.cheapest.get(x.unit) is x else "no"}
                     for c in comparisons[:MAX_ROWS] for x in c.prices)  # fmt: skip
        return ToolResult(tool, "Supplier comparison", when, source, how,
                          (Fact("Products compared", str(len(comparisons)), amount=len(comparisons), unit="count"),), rows, missing=tuple(self._demo(ctx)))  # fmt: skip

    def expiring_stock(self, ctx, args, names: Redactor) -> ToolResult:
        tool = _name("get_expiring_stock")
        today = self._inventory.today()
        if empty := self._empty(ctx, "get_expiring_stock", "Expired and expiring stock", f"As of {today:%d %b %Y}"):
            return empty
        products = self._inventory.expiry_overview(ctx)
        how = (f"Quantities are {ESTIMATE_LABEL}. Value at the batch's own purchase cost. Expiring soon: within each product's window "
               "(the default is 30 days).")  # fmt: skip
        rows = []
        for status, pick in (("expired", lambda p: p.expired), ("expiring soon", lambda p: p.expiring)):
            for p in products:
                for b in pick(p):
                    rows.append({"status": status, "product": p.product_name, "batch": b.label, "expiry": f"{b.expiry_date:%d %b %Y}",
                                 "quantity": quantity_noun(format(b.remaining.normalize(), 'f'), p.unit),
                                 "value_at_cost": _value(b.value_paise)})  # fmt: skip
        expired, expiring = sum(p.expired_value for p in products), sum(p.expiring_value for p in products)
        count = (sum(len(p.expired) for p in products), sum(len(p.expiring) for p in products))
        return ToolResult(tool, "Expired and expiring stock", f"As of {today:%d %b %Y}", SOURCE, how,
                          (Fact("Products tracking expiry", str(len(products)), amount=len(products), unit="count"),
                           Fact("Expired batches", str(count[0]), amount=count[0], unit="count"), Fact("Expired value at cost", _money(expired), amount=expired, unit="paise"),
                           Fact("Batches expiring soon", str(count[1]), amount=count[1], unit="count"),
                           Fact("Expiring soon value at cost", _money(expiring), amount=expiring, unit="paise")), tuple(rows[:MAX_ROWS]),
                          missing=(*(() if products else ("No product tracks expiry.",)), *self._demo(ctx)))  # fmt: skip

    def stock_summary(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_stock_summary"), "Stock summary"
        today = self._inventory.today()
        raw = args.get("as_of")
        try:
            as_of = date.fromisoformat(raw) if raw else today
        except (TypeError, ValueError):
            raise ValidationError("as_of must be a date as YYYY-MM-DD.") from None
        when = f"As of {as_of:%d %b %Y}" + ("" if as_of == today else " (end of day)")
        if empty := self._empty(ctx, "get_stock_summary", title, when, period_start=as_of, period_end=as_of):
            return empty
        overview = self._inventory.overview(ctx, as_of)
        s, stocks = overview.summary, overview.stocks
        starts = [x.records_start for x in stocks if x.records_start is not None]
        facts = [
            Fact("Stock value at cost", _money(s.stock_value_paise), amount=s.stock_value_paise, unit="paise", headline=True),
            Fact("Costing method", "weighted average purchase cost"),
            Fact("Products tracked", f"{s.tracked_products:,}", amount=s.tracked_products, unit="count"),
            Fact("Products low on stock", f"{s.low_stock_products:,}", amount=s.low_stock_products, unit="count"),
            Fact("Products never counted", f"{s.not_counted_products:,}", amount=s.not_counted_products, unit="count"),
            Fact("Products with cost unknown (left out of values)", f"{s.cost_unknown_products:,}", amount=s.cost_unknown_products,
                 unit="count"),
            Fact(f"Dead stock value (no sales in {overview.slow_moving_days} days)", _money(s.dead_stock_value_paise),
                 amount=s.dead_stock_value_paise, unit="paise"),
            Fact("Dead stock products", f"{s.dead_stock_products:,}", amount=s.dead_stock_products, unit="count"),
        ]  # fmt: skip
        if starts:
            facts.append(Fact("Stock records begin", min(starts).isoformat()))
        notes = self._notes(overview) + self._demo(ctx)
        if as_of != today:
            notes.insert(0, f"Stock as it was at the end of {as_of:%d %b %Y}: purchases, counts, adjustments and sales after that "
                            "day are left out, and costs are the average of purchases up to that day.")  # fmt: skip
        return ToolResult(tool, title, when, SOURCE, COSTING + " Dead stock: products sold and tracked, with stock, and no sales "
                          f"in the last {overview.slow_moving_days} days.", tuple(facts), missing=tuple(notes),
                          period_start=as_of, period_end=as_of)  # fmt: skip

    def low_stock(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_low_stock"), "Products low on stock"
        today = self._inventory.today()
        when = f"As of {today:%d %b %Y}"
        if empty := self._empty(ctx, "get_low_stock", title, when):
            return empty
        overview = self._inventory.overview(ctx)
        low = sorted((x for x in overview.stocks if x.low),
                     key=lambda x: (x.days_left is None, x.days_left if x.days_left is not None else 0, x.product.name))  # fmt: skip
        rows = tuple({"product": x.product.name, "expected_stock": _quantity(x.expected, x.product),
                      "reorder_level": _quantity(x.product.reorder_level, x.product),
                      "days_of_stock_left": _days(x.days_left, x.product)} for x in low[:MAX_ROWS])  # fmt: skip
        notes = [f"Showing {MAX_ROWS} of {len(low)}."] if len(low) > MAX_ROWS else []
        with_level = sum(1 for x in overview.stocks if x.product.reorder_level is not None)
        notes += self._notes(overview, values=False) + [ESTIMATE, NO_FORECAST] + self._demo(ctx)
        return ToolResult(tool, title, when, SOURCE, "Low = expected stock at or below the product's own reorder level.",
                          (Fact("Products low on stock", f"{len(low):,}", amount=len(low), unit="count", headline=True),
                           Fact("Products with a reorder level", f"{with_level:,}", amount=with_level, unit="count")),
                          rows, tuple(notes))  # fmt: skip

    def slow_moving(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_slow_moving"), "Slow-moving stock"
        today = self._inventory.today()
        when = f"As of {today:%d %b %Y}"
        if empty := self._empty(ctx, "get_slow_moving", title, when):
            return empty
        overview = self._inventory.overview(ctx)
        days = overview.slow_moving_days
        slow = sorted((x for x in overview.stocks if x.slow_moving), key=lambda x: (x.value_paise is None, -(x.value_paise or 0)))
        rows = tuple({"product": x.product.name, "expected_stock": _quantity(x.expected, x.product),
                      "value_at_cost": _value(x.value_paise)} for x in slow[:MAX_ROWS])  # fmt: skip
        s = overview.summary
        notes = [f"Showing {MAX_ROWS} of {len(slow)}."] if len(slow) > MAX_ROWS else []
        if not any(x.product.sales_reduce_stock for x in overview.stocks):
            notes.append("No product is both sold and tracked, so nothing can be slow moving: stock items that are not sold "
                         "(for example ingredients) are followed through usage instead.")  # fmt: skip
        notes += self._notes(overview) + self._demo(ctx)
        return ToolResult(tool, title, when, SOURCE,
                          f"Slow moving = sold and tracked, with stock, no sales in the last {days} days, and stock records at "
                          f"least {days} days old. {COSTING}",
                          (Fact("Dead stock value", _money(s.dead_stock_value_paise), amount=s.dead_stock_value_paise, unit="paise",
                                headline=True),
                           Fact("Slow-moving products", f"{len(slow):,}", amount=len(slow), unit="count"),
                           Fact("Days without sales", f"{days}", amount=days, unit="count")),
                          rows, tuple(notes))  # fmt: skip

    def product_stock(self, ctx, args, names: Redactor) -> ToolResult:
        tool = _name("get_product_stock")
        today = self._inventory.today()
        when = f"As of {today:%d %b %Y}"
        wanted = str(args.get("product") or "").strip()
        if not wanted:
            raise ValidationError("Name the product.")
        products = [p for p in self._inventory.products(ctx) if p.tracks_stock]
        exact = [p for p in products if name_key(p.name) == name_key(wanted)]
        partial = [p for p in products if name_key(wanted) in name_key(p.name)]
        match = exact or (partial if len(partial) == 1 else [])
        if not match:
            hint = f" Products with a similar name: {', '.join(p.name for p in partial[:5])}." if partial else ""
            return ToolResult(tool, "Product stock", when, SOURCE, missing=(f"No tracked product called “{wanted}”.{hint}",))
        detail = self._inventory.product_detail(ctx, match[0].id)
        x, p = detail.stock, match[0]
        avg = None if x.average_cost_paise is None else int(round_half_up(x.average_cost_paise))
        facts = [
            Fact("Expected stock", _quantity(x.expected, p), amount=x.expected),
            Fact("Reorder level", _quantity(p.reorder_level, p) if p.reorder_level is not None else "not set", amount=p.reorder_level),
            Fact("Last count", "never counted" if x.last_count_date is None else
                 f"{_quantity(x.last_count_quantity, p)} on {x.last_count_date:%d %b %Y}"),
            Fact("Average purchase cost per unit (to the paisa)", "cost unknown" if avg is None else f"{_money(avg)} per {p.unit.label}",
                 amount=avg, unit="paise" if avg is not None else ""),
            Fact("Value at cost", _value(x.value_paise), amount=x.value_paise, unit="paise" if x.value_paise is not None else ""),
            Fact("Days of stock left", _days(x.days_left, p)),
            Fact("Status", ", ".join(st.label for st in x.statuses) or "no flags"),
        ]  # fmt: skip
        rows = tuple({"date": f"{r.movement.when:%d %b %Y}", "movement": r.movement.kind.label,
                      "change": "sets stock" if r.change is None else _qty(r.change),
                      "expected_after": "before stock records began" if r.balance is None else _qty(r.balance)}
                     for r in detail.timeline[-MOVEMENTS:])  # fmt: skip
        notes = [f"Latest {MOVEMENTS} movements of {len(detail.timeline)}."] if len(detail.timeline) > MOVEMENTS else []
        if x.expected is not None and x.expected < 0:
            notes.append("Expected stock is below zero: check with a count.")
        if x.days_left is not None:
            notes.append(ESTIMATE)
        notes += [NO_FORECAST] + self._demo(ctx)
        return ToolResult(tool, f"Product stock: {p.name}", when, SOURCE, COSTING, tuple(facts), rows, tuple(notes))

    def count_variances(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_count_variances"), "Stock count differences"
        period = self._period(args)
        if empty := self._empty(ctx, "get_count_variances", title, period.describe(), **self._dates(period)):
            return empty
        found = [(s, d) for s, d in self._inventory.count_differences(ctx, period.start, period.end) if s.product.sales_reduce_stock]
        differ = sorted(((s, d) for s, d in found if d.difference != 0),
                        key=lambda sd: (sd[1].value_paise is None, -(sd[1].value_paise or 0), -abs(sd[1].difference)))  # fmt: skip
        short = sum(d.value_paise or 0 for _, d in differ if d.difference < 0)
        over = sum(d.value_paise or 0 for _, d in differ if d.difference > 0)
        rows = tuple({"product": s.product.name, "count_date": f"{d.count_date:%d %b %Y}", "counted": _quantity(d.counted, s.product),
                      "expected": _quantity(d.expected, s.product), "difference": _qty(d.difference),
                      "value_at_cost": _value(d.value_paise)} for s, d in differ[:MAX_ROWS])  # fmt: skip
        notes = [f"Showing the {MAX_ROWS} largest of {len(differ)}."] if len(differ) > MAX_ROWS else []
        sold_and_tracked = any(p.sales_reduce_stock for p in self._inventory.products(ctx))
        if not sold_and_tracked:
            notes.append("No product is both sold and tracked, so there are no count differences to compare: stock items "
                         "that are not sold (for example ingredients) are followed through usage instead.")  # fmt: skip
        elif not found:
            notes.append(f"No stock counts of products that are sold and tracked were recorded {_in(period)}.")
        unknown = sum(1 for _, d in differ if d.value_paise is None)
        if unknown:
            notes.append(f"{count_noun(unknown, 'difference')} {agree(unknown, 'has', 'have')} no purchase cost and "
                         f"{agree(unknown, 'is', 'are')} left out of the values.")  # fmt: skip
        if sold_and_tracked:
            notes.append("Stock items that are not sold (for example ingredients) are not included: their count differences are usage.")
        notes += self._demo(ctx)
        return ToolResult(tool, title, period.describe(), SOURCE,
                          "Difference = counted − expected just before the count (negative: less on the shelf than expected). "
                          "Valued at the average purchase cost on the last day of the period. Sold and tracked products only.",
                          (Fact("Counts compared", f"{len(found):,}", amount=len(found), unit="count"),
                           Fact("Counts with a difference", f"{len(differ):,}", amount=len(differ), unit="count"),
                           Fact("Value of shortfalls (less than expected)", _money(short), amount=short, unit="paise", headline=True),
                           Fact("Value of surpluses (more than expected)", _money(over), amount=over, unit="paise")),
                          rows, tuple(notes), **self._dates(period))  # fmt: skip

    def usage(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_usage"), "Stock used between counts"
        period = self._period(args)
        if empty := self._empty(ctx, "get_usage", title, period.describe(), **self._dates(period)):
            return empty
        found = [(s, d) for s, d in self._inventory.count_differences(ctx, period.start, period.end) if d.is_usage]
        by_product: dict[int, list] = {}
        for s, d in found:
            entry = by_product.setdefault(s.product.id, [s, Decimal(0), 0, False])
            entry[1] += d.used
            if d.value_paise is None:
                entry[3] = True
            else:
                entry[2] += d.value_paise if d.used >= 0 else -d.value_paise
        used = sorted((e for e in by_product.values() if e[1] != 0), key=lambda e: (e[3], -e[2], e[0].product.name))
        total = sum(e[2] for e in used if not e[3])
        rows = tuple({"product": s.product.name, "used": _quantity(q, s.product), "value_at_cost": _value(None if unknown else v)}
                     for s, q, v, unknown in used[:MAX_ROWS])  # fmt: skip
        notes = [f"Showing {MAX_ROWS} of {len(used)}."] if len(used) > MAX_ROWS else []
        has_stock_items = any(p.tracks_stock and p.kind is ProductKind.STOCK for p in self._inventory.products(ctx))
        if not has_stock_items:
            notes.append("No stock items that are not sold are tracked, so there is no usage to work out: usage is for items "
                         "such as ingredients and supplies. Count differences of products you sell are shown as count "
                         "differences instead.")  # fmt: skip
        elif not found:
            notes.append(f"No counts of stock items that are not sold were recorded {_in(period)}, so no usage can be worked out.")
        if any(e[3] for e in used):
            notes.append("Products with no purchase cost are left out of the value.")
        if has_stock_items:
            notes += ["Usage includes everything that left between counts: cooking or consumption, wastage and any loss.",
                      "A negative figure means more was counted than expected."]  # fmt: skip
        notes += self._demo(ctx)
        return ToolResult(tool, title, period.describe(), SOURCE,
                          "Used = expected stock just before each count − counted, for stock items that are not sold, for counts "
                          "in the period. Valued at the average purchase cost on the last day of the period.",
                          (Fact("Value used at cost", _money(total), amount=total, unit="paise", headline=True),
                           Fact("Stock items with usage", f"{len(used):,}", amount=len(used), unit="count"),
                           Fact("Counts compared", f"{len(found):,}", amount=len(found), unit="count")),
                          rows, tuple(notes), **self._dates(period))  # fmt: skip

    def purchases_summary(self, ctx, args, names: Redactor) -> ToolResult:
        tool, title = _name("get_purchases_summary"), "Stock purchases"
        period = self._period(args)
        if empty := self._empty(ctx, "get_purchases_summary", title, period.describe(), **self._dates(period)):
            return empty
        purchases = self._inventory.purchases(ctx, period.start, period.end)
        total = sum(p.total_paise for p in purchases)
        products: dict[str, list] = {}
        suppliers: dict[str, int] = {}
        for p in purchases:
            supplier = names(p.supplier_name, "Supplier") if p.supplier_name else "(no supplier recorded)"
            suppliers[supplier] = suppliers.get(supplier, 0) + p.total_paise
            for line in p.lines:
                entry = products.setdefault(line.product_name, [Decimal(0), 0, line.unit])
                entry[0] += line.quantity
                entry[1] += line.line_total_paise
        rows = [{"product": n, "quantity": f"{_qty(q)} {u.label}", "purchased": _money(v)}
                for n, (q, v, u) in sorted(products.items(), key=lambda kv: (-kv[1][1], kv[0]))[:MAX_ROWS]]  # fmt: skip
        rows += [{"supplier": n, "purchased": _money(v)} for n, v in sorted(suppliers.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_ROWS]]
        notes = []
        if len(products) > MAX_ROWS:
            notes.append(f"Products: the {MAX_ROWS} largest of {len(products)} are listed.")
        if len(suppliers) > MAX_ROWS:
            notes.append(f"Suppliers: the {MAX_ROWS} largest of {len(suppliers)} are listed.")
        if not purchases:
            notes.append(f"No purchases are recorded in Inventory {_in(period)}.")
        notes += ["Purchases recorded in Inventory can differ from payments recorded in Finance because of credit and timing."]
        notes += self._demo(ctx)
        return ToolResult(tool, title, period.describe(), PURCHASE_SOURCE,
                          "Total = the sum of purchase totals dated in the period (quantity × unit cost for each line).",
                          (Fact("Stock purchases (Inventory purchase records)", _money(total), amount=total, unit="paise", headline=True),
                           Fact("Purchases", f"{len(purchases):,}", amount=len(purchases), unit="count"),
                           Fact("Products bought", f"{len(products):,}", amount=len(products), unit="count"),
                           Fact("Suppliers", f"{len(suppliers):,}", amount=len(suppliers), unit="count")),
                          tuple(rows), tuple(notes), **self._dates(period))  # fmt: skip


def _routes(*pairs: tuple[str, Sequence[str]]) -> tuple[RouteRule, ...]:
    return tuple(RouteRule(pattern, tuple(_name(n) for n in tools)) for pattern, tools in pairs)


def inventory_manifest(inventory: InventoryService) -> ModuleManifest:
    tools = InventoryTools(inventory)
    view = Permission.INVENTORY_VIEW

    def tool(name: str, description: str, handler, parameters: dict[str, Any], *, takes_period: bool = True) -> ToolSpec:
        return ToolSpec(_name(name), description, handler, view, read_only=True, parameters=parameters, takes_period=takes_period)

    none: dict[str, Any] = {"type": "object", "properties": {}}
    specs = (
        tool("get_stock_summary", "Stock value at cost (weighted average purchase cost), products tracked, low on stock, never "
             "counted, with cost unknown, and dead stock value. As of today, or as it was at the end of an earlier day (as_of).",
             tools.stock_summary, {"type": "object", "properties": {"as_of": {"type": "string", "description": "YYYY-MM-DD, default today"}}},
             takes_period=False),
        tool("get_low_stock", "Products at or below their reorder level, with expected stock, reorder level and an estimate of "
             "days of stock left. No reorder quantities.", tools.low_stock, none, takes_period=False),
        tool("get_slow_moving", "Sold and tracked products with stock and no sales in the configured window (dead stock), with "
             "their value at cost.", tools.slow_moving, none, takes_period=False),
        tool("get_product_stock", "One product's expected stock, last count, average cost, value, days of stock left (estimate) "
             "and recent movements.", tools.product_stock,
             {"type": "object", "properties": {"product": {"type": "string"}}, "required": ["product"]}, takes_period=False),
        tool("get_count_variances", "Stock count differences (counted minus expected) for products that are sold and tracked, for "
             "counts in a period, with their value at cost.", tools.count_variances, _period_schema()),
        tool("get_usage", "Stock used between counts for stock items that are not sold (for example a kitchen's ingredients), "
             "with value at cost, for counts in a period.", tools.usage, _period_schema()),
        tool("get_purchases_summary", "Stock purchases recorded in Inventory for a period: total, by product and by supplier.",
             tools.purchases_summary, _period_schema()),
        tool("get_price_changes", "Recent supplier price rises: old and new unit cost, the rise and the gross margin effect, assuming "
             "the selling price stays the same.", tools.price_changes, none, takes_period=False),
        tool("get_supplier_comparison", "For products bought from more than one supplier in the last 180 days: each supplier's latest "
             "price and date, and which is cheapest in the same unit. Optionally for one product.", tools.supplier_comparison,
             {"type": "object", "properties": {"product": {"type": "string"}}}, takes_period=False),
        tool("get_expiring_stock", "Expired and expiring stock by batch for products that track expiry: quantity (an estimate, first "
             "expiry first out) and value at cost.", tools.expiring_stock, none, takes_period=False),
    )  # fmt: skip
    return ModuleManifest(
        id=MODULE_ID,
        name="Inventory AI",
        description="Stock: what is on hand and its value at cost, low stock, dead stock, stock counts and their differences, "
        "usage of ingredients and supplies, and stock purchases.",
        status=ModuleStatus.AVAILABLE,
        tools=specs,
        assistant_role="inventory assistant",
        general_example="what is dead stock?",
        planner_rules=(
            "Inventory tools report stock and stock purchases recorded in Inventory; Finance tools report money paid. Use "
            "Inventory for stock questions and Finance for spending.",
        ),
        answer_rules=(
            "Days of stock left is an estimate; never forecast demand or suggest how much to reorder.",
        ),
        data_keywords=("stock", "inventory", "reorder", "dead stock", "usage", "stock count"),
        intents=INTENTS,
        topics=TOPICS,
        # Every pattern names stock explicitly, so a question about another module never picks up an Inventory tool here.
        routes=_routes(
            (r"running low|low (on )?stock|reorder|re-order|run(ning)? out of stock", ("get_low_stock",)),
            (r"dead stock|slow.?moving|stock (is )?not (selling|moving)|isn.?t (selling|moving)", ("get_slow_moving",)),
            (r"(missing|lost) stock|stock (is )?missing|stock (count )?(differences?|variances?|shortages?)|shrinkage",
             ("get_count_variances",)),
            (r"\busage\b|ingredients?|\buse[ds]? (the )?most\b|\bused up\b", ("get_usage",)),
            (r"stock purchases?|purchases? of stock|bought .{0,20}stock|inventory purchases?", ("get_purchases_summary",)),
            (r"\bstock\b|inventory", ("get_stock_summary",)),
        ),  # fmt: skip
        default_tools=(_name("get_stock_summary"),),
        party_names=tools.party_names,
    )


__all__ = ["InventoryTools", "inventory_manifest"]
