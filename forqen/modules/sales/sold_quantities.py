"""Sales' implementation of the shared read-only port `forqen.services.sold_quantities` (quantities sold per product
per day). Only completed orders with lines count; cancelled orders and totals-only orders carry no quantities."""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Collection
from datetime import date
from decimal import Decimal

from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.sold_quantities import SoldQuantity

from .models import OrderStatus
from .repository import SalesRepository


class SalesSoldQuantities:
    available = True

    def sold_quantities(self, ctx: BusinessContext, product_ids: Collection[int] | None = None, *,
                        start: date | None = None, end: date | None = None) -> list[SoldQuantity]:  # fmt: skip
        # Quantities alone (no customers or prices) are part of stock figures, so stock viewers may read them too.
        ctx.require_any(Permission.SALES_VIEW, Permission.INVENTORY_VIEW,
                        message=tr("sales.sold_quantities.your_role_does_not_allow_you"))  # fmt: skip
        return ctx.repository(SalesRepository).sold_quantities(product_ids, start, end)

    def average_selling_prices(self, ctx: BusinessContext, product_ids: Collection[int], *, start: date, end: date) -> dict[int, Decimal]:
        """Line value ÷ quantity of completed orders in the period, per product. Prices are Sales figures: nothing for a
        user who may not view sales."""
        if not ctx.can(Permission.SALES_VIEW):
            return {}
        wanted, quantity, value = set(product_ids), {}, {}
        for order in ctx.repository(SalesRepository).orders(start, end):
            if order.status is OrderStatus.COMPLETED:
                for line in order.lines:
                    if line.product_id in wanted:
                        quantity[line.product_id] = quantity.get(line.product_id, Decimal(0)) + line.quantity
                        value[line.product_id] = value.get(line.product_id, 0) + line.line_total_paise
        return {pid: Decimal(value[pid]) / q for pid, q in quantity.items() if q > 0}


__all__ = ["SalesSoldQuantities"]
