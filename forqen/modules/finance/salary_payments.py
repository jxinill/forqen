"""Finance's implementation of the salary payment port (forqen/services/salary_payments.py)."""

from __future__ import annotations

from forqen.i18n import lt, tr

import re
from datetime import date

from forqen.errors import NotFoundError
from forqen.services.auth import BusinessContext
from forqen.services.salary_payments import SALARY_CATEGORY, SalaryTransaction, is_salary_category

from .models import Transaction, TransactionType
from .service import FinanceService

_LOOKS_LIKE_SALARY = re.compile(r"\b(?:salar(?:y|ies)|wages?|payroll)\b", re.IGNORECASE)
COUNTERPARTY = lt("finance.salary_payments.staff_payroll")  # never a person's name: anyone who may view Finance sees this


def _view(t: Transaction) -> SalaryTransaction:
    return SalaryTransaction(t.id, t.date, t.amount_paise, t.description)


class FinanceSalaryPayments:
    def __init__(self, finance: FinanceService) -> None:
        self._finance = finance

    def record(self, ctx: BusinessContext, *, day: date, amount_paise: int, description: str) -> int:
        row = {"date": day.strftime("%d/%m/%Y"), "type": TransactionType.EXPENSE.label, "amount": _rupees(amount_paise),
               "category": SALARY_CATEGORY, "description": description, "counterparty": COUNTERPARTY}
        result = self._finance.add_transaction(ctx, row, save_anyway=True)
        return next(t.id for t in self._finance.transactions(ctx) if t.batch_id == result.batch_id)

    def remove(self, ctx: BusinessContext, transaction_id: int) -> None:
        found = next((t for t in self._finance.transactions(ctx) if t.id == transaction_id), None)
        if found is None:
            return  # already deleted in Finance
        if found.batch_id is None:
            raise NotFoundError(tr("finance.salary_payments.that_transaction_cannot_be_removed_from"))
        self._finance.delete_import(ctx, found.batch_id)

    def candidates(self, ctx: BusinessContext, start: date, end: date) -> list[SalaryTransaction]:
        return [_view(t) for t in self._finance.transactions(ctx) if start <= t.date <= end and t.txn_type is TransactionType.EXPENSE
                and (is_salary_category(t.category) or _LOOKS_LIKE_SALARY.search(t.description))]  # fmt: skip

    def known(self, ctx: BusinessContext, transaction_id: int) -> SalaryTransaction | None:
        return next((_view(t) for t in self._finance.transactions(ctx) if t.id == transaction_id and t.txn_type is TransactionType.EXPENSE), None)


def _rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


__all__ = ["FinanceSalaryPayments"]
