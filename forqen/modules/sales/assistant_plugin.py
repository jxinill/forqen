"""Sales as an assistant plugin: read-only tools over orders, customers and products.

Every figure is Sales booked: completed orders placed in the period, on their order date. Cancelled orders are
excluded everywhere (and each result says so). Orders imported as totals only (no items) count in Sales booked but
cannot appear in product figures; results that rank products say how much was left out. Customer names go through
the core's redactor; product names are not personal data and are shown as they are.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from forqen.assistant.core.contracts import Fact, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from forqen.assistant.core.periods import COMPARE_PARAMETERS, Period, PeriodName, resolve_comparison, resolve_period
from forqen.data.parties import CustomerRepository
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.models.money import change_percent, divide_paise, format_money, format_percent, percent, record_exact
from forqen.models.parties import name_key
from forqen.models.wording import agree, count_noun
from forqen.services.auth import BusinessContext

from . import calculations as calc
from .models import Order
from .service import SalesService
from .assistant_templates import INTENTS, TOPICS

MODULE_ID = "sales"
MAX_ROWS = 12
SOURCE = "Your Forqen sales orders (Sales booked: completed orders placed, on their order date)"
EXCLUDED = "Cancelled orders are excluded."

# Fixed rules, decided in code and returned with every result that uses them.
LAPSED_MIN_EARLIER_ORDERS = 3
LAPSED_EARLIER_FROM_DAYS = 365
LAPSED_QUIET_DAYS = 60
NAMED_MIN_CUSTOMERS = 3
NAMED_MIN_SHARE_PCT = Decimal(20)
DAILY_MAX_DAYS = 31
WEEKLY_MAX_WEEKS = 16
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _name(tool: str) -> str:
    return f"{MODULE_ID}.{tool}"


def _money(paise: int) -> str:
    return format_money(paise)  # at the output's shared precision (the registry builds each output as one view)


def _pct(part: int, whole: int) -> Decimal | None:
    return percent(part, whole)  # exact; shown rounded half up by _pct_text


def _pct_text(value: Decimal | None) -> str:
    return "not available" if value is None else format_percent(value)


def _change(new: int, old: int) -> str:
    diff = new - old
    pct = f" ({format_percent(change_percent(new, old), signed=True)})" if old > 0 else ""
    return f"{_money(diff) if diff < 0 else '+' + _money(diff)}{pct}"


def _qty(value: Decimal) -> str:
    return record_exact("number", value, format(value.normalize(), "f"))  # exact: written out in full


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


def _period_schema(extra: dict[str, Any] | None = None, required: Sequence[str] = ("period",)) -> dict[str, Any]:
    return {"type": "object", "properties": {"period": PERIOD_PARAM, **DATE_PARAMS, **(extra or {})}, "required": list(required)}


class SalesTools:
    """The handlers behind the Sales tools. Every handler only reads data."""

    def __init__(self, sales: SalesService) -> None:
        self._sales = sales

    # ------------------------------------------------------------------ helpers

    def _period(self, args: dict[str, Any], key: str = "period") -> Period:
        return resolve_period(args.get(key), self._sales.today(), args.get("start_date"), args.get("end_date"))

    def _orders(self, ctx: BusinessContext, period: Period) -> list[Order]:
        return calc.in_period(self._sales.orders(ctx), period.start, period.end)

    @staticmethod
    def _dates(period: Period) -> dict[str, Any]:
        return {"period_start": period.start, "period_end": period.end}

    def _no_orders(self, tool: str, title: str, period: Period, everything: Sequence[Order]) -> ToolResult:
        why = "No sales orders are recorded yet." if not everything else f"No orders are recorded for {period.describe()}."
        return ToolResult(_name(tool), title, period.describe(), SOURCE, missing=(why,), **self._dates(period))

    @staticmethod
    def _totals_only_note(orders: Sequence[Order]) -> tuple[str, ...]:
        skipped = [o for o in calc.booked(orders) if not o.has_lines]
        if not skipped:
            return ()
        n = len(skipped)
        return (f"{count_noun(n, 'order')} worth {_money(sum(o.total_paise for o in skipped))} {agree(n, 'was', 'were')} imported "
                f"as totals only (no items), so {agree(n, 'it counts', 'they count')} in Sales booked but {agree(n, 'is', 'are')} "
                "not included in product figures.",)  # fmt: skip

    def party_names(self, ctx: BusinessContext) -> list[str]:
        """Raw customer names from the shared customers table, for the core's leak check."""
        return [c.name for c in ctx.repository(CustomerRepository).list()]

    # ------------------------------------------------------------------ tools

    def summary(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        everything = self._sales.orders(ctx)
        orders = calc.in_period(everything, period.start, period.end)
        if not orders:
            return self._no_orders("get_sales_summary", "Sales summary", period, everything)
        t = calc.totals(orders)
        cancelled = sum(o.total_paise for o in orders if not o.is_booked)
        facts = [
            Fact("Sales booked", _money(t.booked_paise), amount=t.booked_paise, unit="paise", headline=True),
            Fact("Orders", f"{t.orders:,}", amount=t.orders, unit="count"),
            Fact("Average order value", _money(t.average_order_paise or 0), amount=t.average_order_paise or 0, unit="paise"),
            Fact("Cancelled orders (not counted)", f"{t.cancelled_orders:,}", amount=t.cancelled_orders, unit="count"),
            Fact("Value of cancelled orders (not counted)", _money(cancelled), amount=cancelled, unit="paise"),
        ]  # fmt: skip
        if t.totals_only_orders:
            facts.append(Fact("Orders imported as totals only", f"{t.totals_only_orders:,}", amount=t.totals_only_orders, unit="count"))
        dates = [o.order_date for o in orders]
        facts += [Fact("First order date", min(dates).isoformat()), Fact("Last order date", max(dates).isoformat())]
        missing: list[str] = []
        if period.start and period.end:
            p_start, p_end = calc.previous_period(period.start, period.end)
            before = calc.totals(calc.in_period(everything, p_start, p_end))
            if before.orders:
                facts += [
                    Fact("Sales booked in the previous period", _money(before.booked_paise), amount=before.booked_paise, unit="paise"),
                    Fact("Change in Sales booked", _change(t.booked_paise, before.booked_paise), amount=t.booked_paise - before.booked_paise,
                         unit="paise"),
                    Fact("Change in orders", f"{t.orders - before.orders:+,}", amount=t.orders - before.orders, unit="count"),
                ]  # fmt: skip
            else:
                missing.append(f"No orders in the previous period of the same length ({p_start:%d %b %Y} – {p_end:%d %b %Y}), "
                               "so there is no change to compare.")  # fmt: skip
        return ToolResult(_name("get_sales_summary"), "Sales summary", period.describe(), SOURCE,
                          f"Sales booked = total of completed orders. Average order value = Sales booked ÷ number of completed orders. {EXCLUDED} "
                          "Change compares with the period of the same length just before, only when it has orders.",
                          tuple(facts), missing=tuple(missing), **self._dates(period))  # fmt: skip

    def trend(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        granularity = {"day": "day", "daily": "day", "week": "week", "weekly": "week", "month": "month",
                       "monthly": "month"}.get(str(args.get("granularity") or "month").strip().lower())  # fmt: skip
        if granularity is None:
            raise ValidationError("Granularity must be day, week or month.")
        everything = self._sales.orders(ctx)
        orders = calc.booked(calc.in_period(everything, period.start, period.end))
        if not orders:
            return self._no_orders("get_sales_trend", "Sales trend", period, everything)
        buckets: dict[date, list[int]] = {}
        for o in orders:
            key = {"day": o.order_date, "week": o.order_date - timedelta(days=o.order_date.weekday()),
                   "month": o.order_date.replace(day=1)}[granularity]  # fmt: skip
            bucket = buckets.setdefault(key, [0, 0])
            bucket[0] += o.total_paise
            bucket[1] += 1
        keys = sorted(buckets)
        notes = []
        limit = {"day": DAILY_MAX_DAYS, "week": WEEKLY_MAX_WEEKS, "month": MAX_ROWS}[granularity]
        if len(keys) > limit:
            notes.append(f"Showing the latest {limit} {granularity}s of {len(keys)}.")
            keys = keys[-limit:]
        label = {"day": lambda d: f"{d:%a %d %b %Y}", "week": lambda d: f"Week of {d:%d %b %Y}", "month": lambda d: f"{d:%b %Y}"}[granularity]
        rows = tuple({granularity: label(k), "sales_booked": _money(buckets[k][0]), "orders": buckets[k][1]} for k in keys)
        total = sum(o.total_paise for o in orders)
        return ToolResult(_name("get_sales_trend"), f"Sales booked by {granularity}", period.describe(), SOURCE,
                          f"Completed orders grouped by order date ({granularity}s; weeks start on Monday). {EXCLUDED}",
                          (Fact("Sales booked", _money(total), amount=total, unit="paise"),), rows, tuple(notes),
                          **self._dates(period))  # fmt: skip

    def top_products(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        rank_by = str(args.get("rank_by") or "value").lower()
        if rank_by not in ("value", "quantity"):
            raise ValidationError("rank_by must be value or quantity.")
        limit = max(1, min(int(args.get("limit") or 5), MAX_ROWS))
        everything = self._sales.orders(ctx)
        orders = calc.in_period(everything, period.start, period.end)
        if not orders:
            return self._no_orders("get_top_products", "Top products", period, everything)
        products = [p for p in calc.product_sales(orders) if p.orders]
        if rank_by == "quantity":
            products.sort(key=lambda p: (-p.quantity, p.name.lower()))
        notes = list(self._totals_only_note(orders))
        if rank_by == "quantity" and len({p.unit for p in products}) > 1:
            notes.append("Products are sold in different units (e.g. pieces and kg), so quantities are only comparable within a unit.")
        if not products:
            notes.append("No order in this period has items, so products cannot be ranked.")
        rows = tuple({"rank": i, "product": p.name, "quantity": f"{_qty(p.quantity)} {p.unit.label}", "sales_booked": _money(p.booked_paise),
                      "orders": p.orders} for i, p in enumerate(products[:limit], start=1))  # fmt: skip
        with_items = sum(p.booked_paise for p in products)
        return ToolResult(_name("get_top_products"), f"Top products by {'Sales booked' if rank_by == 'value' else 'quantity'}",
                          period.describe(), SOURCE, f"From the items of completed orders. {EXCLUDED}",
                          (Fact("Sales booked from orders with items", _money(with_items), amount=with_items, unit="paise"),
                           Fact("Products sold", str(len(products)), amount=len(products), unit="count")),
                          rows, tuple(notes), **self._dates(period))  # fmt: skip

    def top_customers(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        limit = max(1, min(int(args.get("limit") or 5), MAX_ROWS))
        everything = self._sales.orders(ctx)
        orders = calc.in_period(everything, period.start, period.end)
        if not orders:
            return self._no_orders("get_top_customers", "Top customers", period, everything)
        summary = [c for c in calc.customer_sales(orders) if c.orders]
        named = [c for c in summary if c.customer_id is not None]
        anonymous = sum(c.booked_paise for c in summary if c.customer_id is None)
        total = sum(c.booked_paise for c in summary)
        named_total = total - anonymous
        share = _pct(named_total, total)
        facts = (
            Fact("Sales booked", _money(total), amount=total, unit="paise"),
            Fact("Sales booked from named customers", _money(named_total), amount=named_total, unit="paise"),
            Fact("Sales booked with no named customer", _money(anonymous), amount=anonymous, unit="paise"),
            Fact("Share from named customers", _pct_text(share), amount=share, unit="percent" if share is not None else ""),
            Fact("Named customers who ordered", str(len(named)), amount=len(named), unit="count"),
        )  # fmt: skip
        rule = (f"A customer ranking is shown only when at least {NAMED_MIN_CUSTOMERS} named customers ordered and they account "
                f"for at least {NAMED_MIN_SHARE_PCT}% of Sales booked.")  # fmt: skip
        if len(named) < NAMED_MIN_CUSTOMERS or (share or 0) < NAMED_MIN_SHARE_PCT:
            return ToolResult(_name("get_top_customers"), "Top customers", period.describe(), SOURCE, f"{rule} {EXCLUDED}", facts,
                              missing=(f"Only {_pct_text(share)} of Sales booked comes from {count_noun(len(named), 'named customer')}; most "
                                       "orders have no customer name (walk-in, counter or delivery-platform orders). A customer "
                                       "ranking would be misleading, so none is given.",), **self._dates(period))  # fmt: skip
        rows = tuple({"rank": i, "customer": names(c.name, "Customer"), "sales_booked": _money(c.booked_paise), "orders": c.orders,
                      "last_order": c.last_order.isoformat() if c.last_order else ""} for i, c in enumerate(named[:limit], start=1))  # fmt: skip
        source = SOURCE + names.when_redacted("; customer names replaced with labels")
        return ToolResult(_name("get_top_customers"), "Top customers", period.describe(), source, f"{rule} {EXCLUDED}", facts, rows,
                          **self._dates(period))  # fmt: skip

    def by_channel(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        everything = self._sales.orders(ctx)
        orders = calc.in_period(everything, period.start, period.end)
        if not orders:
            return self._no_orders("get_sales_by_channel", "Sales booked by channel", period, everything)
        channels = calc.by_channel(orders)
        total = sum(c.booked_paise for c in channels)
        rows = tuple({"channel": c.channel.label, "sales_booked": _money(c.booked_paise), "orders": c.orders, "share": format_percent(c.share_pct)}
                     for c in channels)  # fmt: skip
        return ToolResult(_name("get_sales_by_channel"), "Sales booked by channel", period.describe(), SOURCE,
                          f"Share = channel's Sales booked ÷ all Sales booked. {EXCLUDED}",
                          (Fact("Sales booked", _money(total), amount=total, unit="paise"),), rows, **self._dates(period))  # fmt: skip

    def by_weekday(self, ctx, args, names: Redactor) -> ToolResult:
        period = self._period(args)
        everything = self._sales.orders(ctx)
        orders = calc.booked(calc.in_period(everything, period.start, period.end))
        if not orders:
            return self._no_orders("get_sales_by_weekday", "Sales booked by day of the week", period, everything)
        first, last = period.start or min(o.order_date for o in orders), period.end or max(o.order_date for o in orders)
        day_counts = [0] * 7
        day = first
        while day <= last:
            day_counts[day.weekday()] += 1
            day += timedelta(days=1)
        totals, counts = [0] * 7, [0] * 7
        for o in orders:
            totals[o.order_date.weekday()] += o.total_paise
            counts[o.order_date.weekday()] += 1
        rows = tuple({"day": WEEKDAYS[i], "sales_booked": _money(totals[i]), "orders": counts[i],
                      "average_per_day": _money(divide_paise(totals[i], day_counts[i])) if day_counts[i] else "—"} for i in range(7))  # fmt: skip
        total = sum(totals)
        weekend = totals[5] + totals[6]
        averages = [totals[i] / day_counts[i] if day_counts[i] else 0 for i in range(7)]
        busiest = max(range(7), key=lambda i: averages[i])
        weekend_share = _pct(weekend, total)
        return ToolResult(_name("get_sales_by_weekday"), "Sales booked by day of the week", period.describe(), SOURCE,
                          f"Average per day = that weekday's Sales booked ÷ number of those weekdays from {first:%d %b %Y} to "
                          f"{last:%d %b %Y}. {EXCLUDED}",
                          (Fact("Sales booked", _money(total), amount=total, unit="paise"),
                           Fact("Weekend share (Saturday and Sunday)", _pct_text(weekend_share), amount=weekend_share,
                                unit="percent" if weekend_share is not None else ""),
                           Fact("Busiest day on average", WEEKDAYS[busiest])),
                          rows, **self._dates(period))  # fmt: skip

    def lapsed_customers(self, ctx, args, names: Redactor) -> ToolResult:
        try:
            as_of = date.fromisoformat(str(args["as_of"])) if "as_of" in args else self._sales.today()
        except ValueError:
            raise ValidationError(f"as_of must be a date as YYYY-MM-DD, not “{args['as_of']}”.") from None
        earlier_from, earlier_to = as_of - timedelta(days=LAPSED_EARLIER_FROM_DAYS), as_of - timedelta(days=LAPSED_QUIET_DAYS + 1)
        quiet_from = as_of - timedelta(days=LAPSED_QUIET_DAYS)
        rule = (f"Lapsed = at least {LAPSED_MIN_EARLIER_ORDERS} completed orders between {earlier_from:%d %b %Y} and "
                f"{earlier_to:%d %b %Y} ({LAPSED_EARLIER_FROM_DAYS} to {LAPSED_QUIET_DAYS + 1} days before {as_of:%d %b %Y}), and "
                f"none from {quiet_from:%d %b %Y} to {as_of:%d %b %Y} (the last {LAPSED_QUIET_DAYS} days). Customers without a "
                f"name cannot be tracked. {EXCLUDED}")  # fmt: skip
        orders = [o for o in calc.booked(self._sales.orders(ctx)) if o.customer_id is not None and o.order_date <= as_of]
        title, period_text = "Customers who stopped buying", f"As of {as_of:%d %b %Y}"
        if not orders:
            return ToolResult(_name("get_lapsed_customers"), title, period_text, SOURCE, rule,
                              missing=("No orders from named customers are recorded, so lapsed customers cannot be identified.",))  # fmt: skip
        earlier: dict[int, list[Order]] = {}
        recent: set[int] = set()
        for o in orders:
            if earlier_from <= o.order_date <= earlier_to:
                earlier.setdefault(o.customer_id, []).append(o)
            elif quiet_from <= o.order_date <= as_of:
                recent.add(o.customer_id)
        lapsed = sorted(((cid, os_) for cid, os_ in earlier.items() if len(os_) >= LAPSED_MIN_EARLIER_ORDERS and cid not in recent),
                        key=lambda item: -sum(o.total_paise for o in item[1]))  # fmt: skip
        rows = tuple({"customer": names(os_[0].customer_name, "Customer"), "orders_in_earlier_window": len(os_),
                      "sales_booked_in_earlier_window": _money(sum(o.total_paise for o in os_)),
                      "last_order": max(o.order_date for o in os_).isoformat(),
                      "days_since_last_order": (as_of - max(o.order_date for o in os_)).days} for cid, os_ in lapsed[:MAX_ROWS])  # fmt: skip
        regulars = sum(1 for os_ in earlier.values() if len(os_) >= LAPSED_MIN_EARLIER_ORDERS)
        source = SOURCE + names.when_redacted("; customer names replaced with labels")
        return ToolResult(_name("get_lapsed_customers"), title, period_text, source, rule,
                          (Fact("Lapsed customers", str(len(lapsed)), amount=len(lapsed), unit="count"),
                           Fact("Regular customers in the earlier window", str(regulars), amount=regulars, unit="count")),
                          rows, () if lapsed else ("No regular customer has stopped buying under this rule.",))  # fmt: skip

    def compare_periods(self, ctx, args, names: Redactor) -> ToolResult:
        a, b = resolve_comparison(args, self._sales.today())
        everything = self._sales.orders(ctx)
        oa, ob = calc.in_period(everything, a.start, a.end), calc.in_period(everything, b.start, b.end)
        title, period_text = "Sales booked: period comparison", f"{a.describe()} vs {b.describe()}"
        dates = {"period_start": a.start, "period_end": a.end}
        if not oa or not ob:
            missing = [f"No orders are recorded for {p.describe()}." for p, os_ in ((a, oa), (b, ob)) if not os_]
            return ToolResult(_name("compare_periods"), title, period_text, SOURCE, missing=tuple(missing), **dates)
        ta, tb = calc.totals(oa), calc.totals(ob)
        facts = (
            Fact(f"Sales booked {a.label}", _money(ta.booked_paise), amount=ta.booked_paise, unit="paise"),
            Fact(f"Sales booked {b.label}", _money(tb.booked_paise), amount=tb.booked_paise, unit="paise"),
            Fact("Change in Sales booked", _change(ta.booked_paise, tb.booked_paise), amount=ta.booked_paise - tb.booked_paise, unit="paise"),
            Fact(f"Orders {a.label}", f"{ta.orders:,}", amount=ta.orders, unit="count"),
            Fact(f"Orders {b.label}", f"{tb.orders:,}", amount=tb.orders, unit="count"),
        )  # fmt: skip
        pa = {p.name: p.booked_paise for p in calc.product_sales(oa)}
        pb = {p.name: p.booked_paise for p in calc.product_sales(ob)}
        moves = sorted(set(pa) | set(pb), key=lambda n: (-abs(pa.get(n, 0) - pb.get(n, 0)), n))[:6]
        rows = [{"product": n, a.label: _money(pa.get(n, 0)), b.label: _money(pb.get(n, 0)), "change": _change(pa.get(n, 0), pb.get(n, 0))}
                for n in moves]  # fmt: skip
        ca = {c.name: c.booked_paise for c in calc.customer_sales(oa) if c.customer_id is not None}
        cb = {c.name: c.booked_paise for c in calc.customer_sales(ob) if c.customer_id is not None}
        for n in sorted(set(ca) | set(cb), key=lambda n: (-abs(ca.get(n, 0) - cb.get(n, 0)), n))[:6]:
            rows.append({"customer": names(n, "Customer"), a.label: _money(ca.get(n, 0)), b.label: _money(cb.get(n, 0)),
                         "change": _change(ca.get(n, 0), cb.get(n, 0))})  # fmt: skip
        notes = self._totals_only_note(oa + ob)
        source = SOURCE + names.when_redacted("; customer names replaced with labels")
        return ToolResult(_name("compare_periods"), title, period_text, source,
                          f"Change = {a.label} − {b.label}, overall and for the products and named customers that changed most. {EXCLUDED}",
                          facts, tuple(rows), notes, **dates)  # fmt: skip

    def product_performance(self, ctx, args, names: Redactor) -> ToolResult:
        wanted = str(args.get("product") or "").strip()
        if not wanted:
            raise ValidationError("get_product_performance needs the product's name.")
        period = self._period({"period": PeriodName.ALL.value, **args})  # all dates unless a period is given
        tool, title = _name("get_product_performance"), f"Product: {wanted or '—'}"
        everything = self._sales.orders(ctx)
        known = sorted({line.product_name for o in everything for line in o.lines})
        match = next((n for n in known if name_key(n) == name_key(wanted)), None)
        if match is None:
            words = set(name_key(wanted).split())
            close = [n for n in known if words & set(name_key(n).split())][:5]
            hint = f" Products with a similar name: {', '.join(close)}." if close else ""
            return ToolResult(tool, title, period.describe(), SOURCE,
                              missing=(f"No product called “{wanted}” has been sold.{hint}",), **self._dates(period))  # fmt: skip
        orders = calc.booked(calc.in_period(everything, period.start, period.end))
        lines = [(o, line) for o in orders for line in o.lines if line.product_name == match]
        if not lines:
            return ToolResult(tool, f"Product: {match}", period.describe(), SOURCE, missing=(f"{match} was not sold in {period.describe()}.",),
                              **self._dates(period))  # fmt: skip
        value = sum(line.line_total_paise for _, line in lines)
        quantity = sum((line.quantity for _, line in lines), Decimal(0))
        unit = lines[0][1].unit
        months: dict[date, int] = {}
        channels: dict[str, int] = {}
        for o, line in lines:
            months[o.order_date.replace(day=1)] = months.get(o.order_date.replace(day=1), 0) + line.line_total_paise
            channels[o.channel.label] = channels.get(o.channel.label, 0) + line.line_total_paise
        rows = [{"month": f"{m:%b %Y}", "sales_booked": _money(v)} for m, v in sorted(months.items())[-MAX_ROWS:]]
        shown = [] if len(months) <= MAX_ROWS else [f"Monthly rows: showing the latest {MAX_ROWS} months of {len(months)}."]
        rows += [{"channel": c, "sales_booked": _money(v), "share": _pct_text(_pct(v, value))}
                 for c, v in sorted(channels.items(), key=lambda kv: (-kv[1], kv[0]))]  # fmt: skip
        order_count = len({o.id for o, _ in lines})
        return ToolResult(tool, f"Product: {match}", period.describe(), SOURCE,
                          f"From the items of completed orders for this product (orders imported as totals only have no items). {EXCLUDED}",
                          (Fact("Sales booked", _money(value), amount=value, unit="paise"),
                           Fact("Quantity sold", f"{_qty(quantity)} {unit.label}", amount=quantity),
                           Fact("Orders", f"{order_count:,}", amount=order_count, unit="count")),
                          tuple(rows), tuple(shown), **self._dates(period))  # fmt: skip


def sales_manifest(sales: SalesService) -> ModuleManifest:
    tools = SalesTools(sales)
    view = Permission.SALES_VIEW

    def tool(name: str, description: str, handler, parameters: dict[str, Any], *, takes_period: bool = True) -> ToolSpec:
        return ToolSpec(_name(name), description, handler, view, read_only=True, parameters=parameters, takes_period=takes_period)

    limit = {"limit": {"type": "integer", "description": "How many to list (1–12, default 5)"}}
    specs = (
        tool("get_sales_summary", "Sales booked (orders placed), number of orders and average order value for a period, with the "
             "change against the previous period of the same length when that period has orders.", tools.summary, _period_schema()),
        tool("get_sales_trend", "Sales booked by day, week or month for a period.", tools.trend,
             _period_schema({"granularity": {"type": "string", "enum": ["day", "week", "month"]}})),
        tool("get_top_products", "Best-selling products in a period, ranked by Sales booked (value) or by quantity.", tools.top_products,
             _period_schema({"rank_by": {"type": "string", "enum": ["value", "quantity"]}, **limit})),
        tool("get_top_customers", "Named customers with the most Sales booked in a period, plus sales with no named customer. "
             "Says so when too few orders have a customer name for a ranking to mean anything.", tools.top_customers,
             _period_schema(limit)),
        tool("get_sales_by_channel", "Sales booked by channel (counter, phone, WhatsApp, delivery platform, B2B) for a period.",
             tools.by_channel, _period_schema()),
        tool("get_sales_by_weekday", "Sales booked by day of the week, average per day, busiest day and weekend share. Use for "
             "'which days are busiest' or 'what sells on weekends'.", tools.by_weekday, _period_schema()),
        tool("get_lapsed_customers", "Customers who used to buy regularly and have stopped, under a fixed rule returned with the "
             "result (at least 3 orders in the earlier window and none in the last 60 days).", tools.lapsed_customers,
             {"type": "object", "properties": {"as_of": {"type": "string", "description": "YYYY-MM-DD, default today"}}},
             takes_period=False),
        tool("compare_periods", "Compare Sales booked between period_a and period_b, overall and by product and by customer. "
             "For 'the last 3 months against the 3 months before' use period_a=last_3_months (period_b defaults to the period "
             "just before).", tools.compare_periods, {"type": "object", "properties": COMPARE_PARAMETERS, "required": ["period_a"]},
             takes_period=False),
        tool("get_product_performance", "One product's Sales booked, quantity, monthly trend and channel mix.",
             tools.product_performance, _period_schema({"product": {"type": "string"}}, required=("product",)), takes_period=False),
        # get_product_performance: period is optional and defaults to all recorded dates, as its result says.
    )  # fmt: skip

    def route(pattern: str, *names: str) -> RouteRule:
        return RouteRule(pattern, tuple(_name(n) for n in names))

    return ModuleManifest(
        id=MODULE_ID,
        name="Sales AI",
        description="Sales booked (orders placed): orders, products sold, customers, channels, busy days and customers who "
        "stopped buying.",
        status=ModuleStatus.AVAILABLE,
        tools=specs,
        assistant_role="sales assistant",
        general_example="what is average order value?",
        planner_rules=(
            "Sales tools report Sales booked (orders placed); Finance tools report money received. Use both when a question "
            "compares them.",
        ),
        answer_rules=(
            "Sales booked counts orders placed, not money received; never call Sales booked revenue.",
        ),
        data_keywords=("orders", "sold", "products", "booked", "busiest", "channel"),
        intents=INTENTS,
        topics=TOPICS,
        in_every_prompt=True,
        routes=(
            route(r"\bsold\b|best.?sell|top.?(selling|products?)|which products?|popular (items?|dish(es)?|products?)",
                  "get_top_products"),
            route(r"stopped (buying|ordering)|lapsed|(not|haven.?t|hasn.?t) (bought|ordered)|lost customers?", "get_lapsed_customers"),
            route(r"busiest|which days?|weekdays?|weekends?|day of (the )?week", "get_sales_by_weekday"),
            route(r"\bchannels?\b|delivery platform|whatsapp orders|counter sales", "get_sales_by_channel"),
            route(r"(top|best|biggest|largest) (customers|buyers)", "get_top_customers"),
            route(r"\borders?\b|sales booked|\bbooked\b", "get_sales_summary"),
            route(r"sales trend|orders? (by|per|each) (day|week|month)", "get_sales_trend"),
        ),  # fmt: skip
        party_names=tools.party_names,
    )


__all__ = ["SalesTools", "sales_manifest"]
