"""Port: clear the links from invoices to sales orders that are being deleted.

Finance owns its invoices; Sales owns its orders. When a sales import is deleted, invoices that pointed at its orders
must stop pointing at them. The shared core defines this interface, the Finance module implements it, and
`app_factory` hands that implementation to Sales, so Sales never writes a Finance table. (The database's foreign key
also clears the link; the port makes the ownership explicit and lets Finance count what changed.)
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Protocol

from forqen.services.auth import BusinessContext


class OrderLinks(Protocol):
    """Implemented by the Finance module."""

    def unlink_orders(self, ctx: BusinessContext, order_ids: Collection[int]) -> int:
        """Clears every invoice link to these orders; returns how many invoices changed."""
        ...


class NoOrderLinks:
    """Used when no module keeps invoices: nothing points at orders."""

    def unlink_orders(self, ctx: BusinessContext, order_ids: Collection[int]) -> int:
        return 0


__all__ = ["NoOrderLinks", "OrderLinks"]
