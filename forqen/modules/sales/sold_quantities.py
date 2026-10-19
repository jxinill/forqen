"""Sales' implementation of the shared read-only port `forqen.services.sold_quantities` (quantities sold per product
per day). Only completed orders with lines count; cancelled orders and totals-only orders carry no quantities."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date

from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.sold_quantities import SoldQuantity

from .repository import SalesRepository


class SalesSoldQuantities:
    available = True

    def sold_quantities(self, ctx: BusinessContext, product_ids: Collection[int] | None = None, *,
                        start: date | None = None, end: date | None = None) -> list[SoldQuantity]:  # fmt: skip
        # Quantities alone (no customers or prices) are part of stock figures, so stock viewers may read them too.
        ctx.require_any(Permission.SALES_VIEW, Permission.INVENTORY_VIEW,
                        message="Your role ({role}) does not allow you to view quantities sold.")  # fmt: skip
        return ctx.repository(SalesRepository).sold_quantities(product_ids, start, end)


__all__ = ["SalesSoldQuantities"]
