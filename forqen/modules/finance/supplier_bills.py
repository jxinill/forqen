"""Finance's implementation of the supplier bill port (forqen/services/supplier_bills.py)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from forqen.models.parties import name_key
from forqen.services.auth import BusinessContext
from forqen.services.salary_payments import is_salary_category
from forqen.services.supplier_bills import BillAmounts, ExpenseLine

from .bills import BillCategory, BillDraft
from .models import TransactionType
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
                            sgst_paise=amounts.sgst_paise, igst_paise=amounts.igst_paise, round_off_paise=amounts.round_off_paise)  # fmt: skip
        return self._finance.add_bill(ctx, draft, source="purchase", purchase_id=purchase_id)

    def has_bill(self, ctx: BusinessContext, *, supplier_name: str, bill_number: str, amount_paise: int) -> bool:
        supplier, number = name_key(supplier_name), name_key(bill_number)
        return any(name_key(v.bill.supplier_name) == supplier and name_key(v.bill.bill_number) == number and v.bill.amount_paise == amount_paise
                   for v in self._finance.bills(ctx))  # fmt: skip

    def suggested_due_date(self, ctx: BusinessContext, supplier_name: str, bill_date: date) -> date:
        return self._finance.suggested_due_date(ctx, supplier_name, bill_date)

    def record_purchase_expense(self, ctx: BusinessContext, *, day: date, amount_paise: int, supplier_name: str, reference: str) -> int:
        row = {"date": day.strftime("%d/%m/%Y"), "type": TransactionType.EXPENSE.label, "amount": f"{amount_paise // 100}.{amount_paise % 100:02d}", "category": "Stock purchases",
               "description": f"Stock purchase paid in cash{f', bill {reference}' if reference else ''}", "counterparty": supplier_name}  # fmt: skip
        result = self._finance.add_transaction(ctx, row, save_anyway=True)
        return next(t.id for t in self._finance.transactions(ctx) if t.batch_id == result.batch_id)

    def remove_expense(self, ctx: BusinessContext, transaction_id: int) -> None:
        found = next((t for t in self._finance.transactions(ctx) if t.id == transaction_id), None)
        if found is not None and found.batch_id is not None:
            self._finance.delete_import(ctx, found.batch_id)

    def payment_candidates(self, ctx: BusinessContext, start: date, end: date) -> list[ExpenseLine]:
        repo = self._finance._repo(ctx)
        linked, invoices = repo.linked_by_transaction(), repo.invoice_linked_transactions()
        return [ExpenseLine(t.id, t.date, t.amount_paise, t.description) for t in self._finance.transactions(ctx)
                if start <= t.date <= end and t.txn_type in (TransactionType.EXPENSE, TransactionType.UNCATEGORISED_OUT)
                and t.id not in linked and t.id not in invoices and not is_salary_category(t.category)]  # fmt: skip


__all__ = ["FinanceSupplierBills"]
