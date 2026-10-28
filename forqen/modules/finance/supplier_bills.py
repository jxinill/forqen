"""Finance's implementation of the supplier bill port (forqen/services/supplier_bills.py)."""

from __future__ import annotations

from datetime import date

from forqen.services.auth import BusinessContext

from .bills import BillCategory, BillDraft
from .service import FinanceService


class FinanceSupplierBills:
    def __init__(self, finance: FinanceService) -> None:
        self._finance = finance

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int) -> int:  # fmt: skip
        draft = BillDraft(supplier_name, bill_number, bill_date, due_date, amount_paise, BillCategory.STOCK_PURCHASES,
                          "Created from a stock purchase bought on credit.")  # fmt: skip
        return self._finance.add_bill(ctx, draft, source="purchase", purchase_id=purchase_id)

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        return self._finance.suggested_due_date(ctx, supplier_name, bill_date)


__all__ = ["FinanceSupplierBills"]
