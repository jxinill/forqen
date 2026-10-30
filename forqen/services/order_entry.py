"""Port: turn an accepted quotation into a sales order.

Finance owns quotations; Sales owns orders. The shared core defines this interface, the Sales module implements it, and
`app_factory` hands that implementation to Finance, so Finance never imports Sales code or writes a Sales table. The
order goes through Sales' own manual entry, with its checks, permissions and activity log.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


class OrderEntry(Protocol):
    """Implemented by the Sales module."""

    def create_order(self, ctx: BusinessContext, *, customer: str, order_date: date, reference: str,
                     lines: Sequence[tuple[str, Decimal, int]]) -> int:  # fmt: skip
        """Creates one order from (product, quantity, unit price in paise) lines; returns its id."""
        ...


class NoOrderEntry:
    def create_order(self, ctx: BusinessContext, *, customer: str, order_date: date, reference: str,
                     lines: Sequence[tuple[str, Decimal, int]]) -> int:  # fmt: skip
        raise ValidationError("Sales orders are not available in this copy of Forqen.")


__all__ = ["NoOrderEntry", "OrderEntry"]
