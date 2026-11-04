"""Read-only port: quantities sold per product per day, for modules that need them without owning sales data.

Inventory needs how much of each product was sold, but modules never import each other. So the shared core defines
this interface; the Sales module implements it from completed order lines, and `app_factory` hands that
implementation to Inventory. Only product ids, dates, Decimal quantities and (for users who may view sales) a product's
average selling price cross the boundary: no customers or order details.

Cancelled orders are never included. Orders imported as totals only have no lines, so they carry no quantities.
"""

from __future__ import annotations


from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class SoldQuantity:
    product_id: int
    sale_date: date
    quantity: Decimal  # the day's total for this product, never a float


class SoldQuantitiesReader(Protocol):
    """Implemented by the Sales module. Raises PermissionDeniedError when the user may not read stock or sales."""

    available: bool  # False when no module provides sales (callers must not treat that as "nothing sold")

    def sold_quantities(self, ctx: BusinessContext, product_ids: Collection[int] | None = None, *,
                        start: date | None = None, end: date | None = None) -> list[SoldQuantity]: ...  # fmt: skip

    def average_selling_prices(self, ctx: BusinessContext, product_ids: Collection[int], *, start: date,
                               end: date) -> dict[int, Decimal]: ...  # fmt: skip
    """Average selling price per product in the period (exact paise), for those sold in it. Empty for a user who may not
    view sales: prices, unlike quantities, are Sales figures."""


class NoSalesSource:
    """Used when no module provides sales. Callers see `available = False` and must say so, never assume zero."""

    available = False

    def sold_quantities(self, ctx: BusinessContext, product_ids: Collection[int] | None = None, *,
                        start: date | None = None, end: date | None = None) -> list[SoldQuantity]:  # fmt: skip
        return []

    def average_selling_prices(self, ctx: BusinessContext, product_ids: Collection[int], *, start: date, end: date) -> dict[int, Decimal]:
        return {}


__all__ = ["NoSalesSource", "SoldQuantitiesReader", "SoldQuantity"]
