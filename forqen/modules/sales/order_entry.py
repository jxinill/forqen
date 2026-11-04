"""Sales' implementation of the order entry port (forqen/services/order_entry.py)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from forqen.models.money import rupees_text
from forqen.services.auth import BusinessContext

from .service import SalesService


class SalesOrderEntry:
    def __init__(self, sales: SalesService) -> None:
        self._sales = sales

    def create_order(self, ctx: BusinessContext, *, customer: str, order_date: date, reference: str,
                     lines: Sequence[tuple[str, Decimal, int]]) -> int:  # fmt: skip
        rows = [{"date": order_date, "channel": "B2B", "customer": customer, "reference": reference, "product": product,
                 "quantity": format(quantity, "f"), "unit_price": rupees_text(unit_price)} for product, quantity, unit_price in lines]  # fmt: skip
        result = self._sales.add_order(ctx, rows, save_anyway=True)
        return next(iter(result.order_ids.values()))

    def remove_order(self, ctx: BusinessContext, order_id: int) -> None:
        self._sales.remove_order(ctx, order_id)


__all__ = ["SalesOrderEntry"]
