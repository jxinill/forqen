"""Port: a supplier bill for a stock purchase bought on credit.

Inventory records the purchase; Finance owns bills. The shared core defines this interface, the Finance module
implements it, and `app_factory` hands that implementation to Inventory, so Inventory never imports Finance code or
writes a Finance table. The bill goes through Finance's own service, with its checks and activity log.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


class SupplierBills(Protocol):
    """Implemented by the Finance module."""

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int) -> int:  # fmt: skip
        """Creates the bill for this purchase; returns its id."""
        ...

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        """The bill date plus the supplier's credit days (or the usual 30)."""
        ...


class NoSupplierBills:
    """Used when no module keeps bills: purchases can only be paid now."""

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int) -> int:  # fmt: skip
        raise ValidationError("Supplier bills are not available in this copy of Forqen, so a purchase cannot be on credit.")

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        return bill_date


__all__ = ["NoSupplierBills", "SupplierBills"]
