"""Finance's implementation of the supplier bill port (forqen/services/supplier_bills.py)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from forqen.models.parties import name_key
from forqen.services.auth import BusinessContext
from forqen.services.supplier_bills import BillAmounts

from .bills import BillCategory, BillDraft
from .service import FinanceService


class FinanceSupplierBills:
    def __init__(self, finance: FinanceService) -> None:
        self._finance = finance

    def create_purchase_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, bill_date: date,
                             due_date: date, amount_paise: int, purchase_id: int, amounts: BillAmounts | None = None) -> int:  # fmt: skip
        draft = BillDraft(supplier_name, bill_number, bill_date, due_date, amount_paise if amounts is None else amounts.total_paise, BillCategory.STOCK_PURCHASES,
                          "Created from a stock purchase bought on credit.")  # fmt: skip
        if amounts is not None:
            draft = replace(draft, supplier_gstin=amounts.supplier_gstin, taxable_paise=amounts.taxable_paise, cgst_paise=amounts.cgst_paise,
                            sgst_paise=amounts.sgst_paise, igst_paise=amounts.igst_paise)  # fmt: skip
        return self._finance.add_bill(ctx, draft, source="purchase", purchase_id=purchase_id)

    def has_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, amount_paise: int) -> bool:
        supplier, number = name_key(supplier_name), name_key(bill_number)
        return any(name_key(v.bill.supplier_name) == supplier and name_key(v.bill.bill_number) == number and v.bill.amount_paise == amount_paise
                   for v in self._finance.bills(ctx))  # fmt: skip

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        return self._finance.suggested_due_date(ctx, supplier_name, bill_date)


__all__ = ["FinanceSupplierBills"]
