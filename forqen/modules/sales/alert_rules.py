"""Sales' alert rules (forqen/services/alerts.py), read only."""

from __future__ import annotations

from collections.abc import Mapping

from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity
from forqen.services.auth import BusinessContext

from . import calculations as calc
from .assistant_plugin import LAPSED_EARLIER_FROM_DAYS, LAPSED_MIN_EARLIER_ORDERS, LAPSED_QUIET_DAYS


def sales_alerts(sales) -> AlertManifest:
    """`sales`: SalesService."""

    def lapsed(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        as_of = sales.today()
        orders = [o for o in calc.booked(sales.orders(ctx)) if o.customer_id is not None and o.order_date <= as_of]
        found, _ = calc.lapsed_customers(orders, as_of, min_orders=LAPSED_MIN_EARLIER_ORDERS,
                                         earlier_from_days=LAPSED_EARLIER_FROM_DAYS, quiet_days=LAPSED_QUIET_DAYS)  # fmt: skip
        out = []
        for cid, earlier in found:
            last = max(o.order_date for o in earlier)
            booked = sum(o.total_paise for o in earlier)
            out.append(Alert(f"sales.lapsed:{cid}", "sales.lapsed", "sales", Severity.INFO, f"{earlier[0].customer_name} has stopped buying",
                             f"{len(earlier)} orders in the year before, none since {last:%d %b %Y} ({(as_of - last).days} days).",
                             (("Earlier orders", str(len(earlier))), ("Booked then", format_inr(booked, decimals=2 if booked % 100 else 0)),
                              ("Last order", f"{last:%d %b %Y}")),
                             ("sales-customers", "Open Customers"), last.isoformat(), 0, parties=((earlier[0].customer_name, "Customer"),)))  # fmt: skip
        return out

    return AlertManifest("sales", "Sales", (
        AlertRule("sales.lapsed", "Customer stopped buying", f"When a customer with at least {LAPSED_MIN_EARLIER_ORDERS} orders in the "
                  f"year before has placed none in the last {LAPSED_QUIET_DAYS} days.", Permission.SALES_VIEW, lapsed),
    ))  # fmt: skip


__all__ = ["sales_alerts"]
