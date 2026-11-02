"""Port: a supplier bill for a stock purchase bought on credit.

Inventory records the purchase; Finance owns bills. The shared core defines this interface, the Finance module
implements it, and `app_factory` hands that implementation to Inventory, so Inventory never imports Finance code or
writes a Finance table. The bill goes through Finance's own service, with its checks and activity log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class BillAmounts:
    """What a printed bill says, when it differs from the purchase's stock cost (which is before GST). Tax left None is not recorded."""

    total_paise: int
    supplier_gstin: str = ""
    taxable_paise: int | None = None
    cgst_paise: int | None = None
    sgst_paise: int | None = None
    igst_paise: int | None = None
    round_off_paise: int = 0


@dataclass(frozen=True)
class ExpenseLine:
    """A money-out transaction in Finance, as a purchase's payment sees it."""

    id: int
    day: date
    amount_paise: int
    description: str


class SupplierBills(Protocol):
    """Implemented by the Finance module."""

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int, amounts: BillAmounts | None = None) -> int:  # fmt: skip
        """Creates the bill for this purchase; returns its id."""
        ...

    def has_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, amount_paise: int) -> bool:
        """Whether a bill with this supplier, number and amount is already recorded."""
        ...

    def record_purchase_expense(self, ctx: BusinessContext, *, day: date, amount_paise: int, supplier_name: str, reference: str) -> int:
        """A Finance expense for a purchase paid in cash; returns its transaction id. The supplier's name goes through the redactor for AI like any other."""
        ...

    def remove_expense(self, ctx: BusinessContext, transaction_id: int) -> None:
        """Deletes a transaction that record_purchase_expense created."""
        ...

    def payment_candidates(self, ctx: BusinessContext, start: date, end: date) -> list[ExpenseLine]:
        """Money-out transactions in this range not already paying a bill or a salary."""
        ...

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        """The bill date plus the supplier's credit days (or the usual 30)."""
        ...


class NoSupplierBills:
    """Used when no module keeps bills: purchases can only be paid now."""

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int, amounts: BillAmounts | None = None) -> int:  # fmt: skip
        raise ValidationError("Supplier bills are not available in this copy of Forqen, so a purchase cannot be on credit.")

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        return bill_date

    def has_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, amount_paise: int) -> bool:
        return False

    def record_purchase_expense(self, ctx: BusinessContext, *, day: date, amount_paise: int, supplier_name: str, reference: str) -> int:
        raise ValidationError("Finance is not available in this copy of Forqen, so the expense cannot be recorded.")

    def remove_expense(self, ctx: BusinessContext, transaction_id: int) -> None:
        return None

    def payment_candidates(self, ctx: BusinessContext, start: date, end: date) -> list[ExpenseLine]:
        return []


__all__ = ["BillAmounts", "ExpenseLine", "NoSupplierBills", "SupplierBills"]
