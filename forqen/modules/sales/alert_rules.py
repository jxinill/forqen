"""Sales' alert rules (forqen/services/alerts.py), read only."""

from __future__ import annotations

from forqen.i18n import lt, tr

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
            out.append(Alert(f"sales.lapsed:{cid}", "sales.lapsed", "sales", Severity.INFO, tr("sales.alert_rules.has_stopped_buying", customer_name=earlier[0].customer_name),
                             tr("sales.alert_rules.orders_in_the_year_before_none", earlier=len(earlier), last=last, days=(as_of - last).days),
                             ((tr("sales.alert_rules.earlier_orders"), str(len(earlier))), (tr("sales.alert_rules.booked_then"), format_inr(booked, decimals=2 if booked % 100 else 0)),
                              (tr("sales.alert_rules.last_order"), f"{last:%d %b %Y}")),
                             ("sales-customers", tr("sales.alert_rules.open_customers")), last.isoformat(), 0, parties=((earlier[0].customer_name, tr("sales.alert_rules.customer")),)))  # fmt: skip
        return out

    return AlertManifest("sales", lt("sales.alert_rules.sales"), (
        AlertRule("sales.lapsed", lt("sales.alert_rules.customer_stopped_buying"), lt("sales.alert_rules.when_a_customer_with_at_least", LAPSED_MIN_EARLIER_ORDERS=LAPSED_MIN_EARLIER_ORDERS, LAPSED_QUIET_DAYS=LAPSED_QUIET_DAYS), Permission.SALES_VIEW, lapsed),
    ))  # fmt: skip


__all__ = ["sales_alerts"]
