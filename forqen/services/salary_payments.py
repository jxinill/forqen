"""Port: salary payments in Finance.

Admin runs payroll; Finance owns transactions. The shared core defines this interface, the Finance module implements it,
and `app_factory` hands that implementation to Admin, so Admin never imports Finance code or writes a Finance table. A
payment goes through Finance's own add-transaction path, with its checks and activity log.

The description never names the person: anyone who may view Finance sees the transaction, and only members with payroll
permission may see who was paid what.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from dataclasses import dataclass
from datetime import date
from typing import Protocol

from forqen.errors import ValidationError
from forqen.models.parties import name_key
from forqen.services.auth import BusinessContext

SALARY_CATEGORY = lt("services.salary_payments.salaries")
SALARY_CATEGORIES = frozenset({"salaries", "salary", "staff wages", "wages", "payroll", "staff salaries"})


def is_salary_category(category: str) -> bool:
    return name_key(category) in SALARY_CATEGORIES


@dataclass(frozen=True)
class SalaryTransaction:
    id: int
    day: date
    amount_paise: int
    description: str


class SalaryPayments(Protocol):
    """Implemented by the Finance module."""

    def record(self, ctx: BusinessContext, *, day: date, amount_paise: int, description: str) -> int:
        """A new expense in the Salaries category; returns its transaction id."""
        ...

    def remove(self, ctx: BusinessContext, transaction_id: int) -> None:
        """Deletes a transaction that `record` created."""
        ...

    def candidates(self, ctx: BusinessContext, start: date, end: date) -> list[SalaryTransaction]:
        """Salary-looking expenses dated in this range: their category, or their description, says so."""
        ...

    def known(self, ctx: BusinessContext, transaction_id: int) -> SalaryTransaction | None:
        ...


class NoSalaryPayments:
    """Used when no module keeps transactions."""

    def record(self, ctx: BusinessContext, *, day: date, amount_paise: int, description: str) -> int:
        raise ValidationError(tr("services.salary_payments.finance_is_not_available_in_this"))

    def remove(self, ctx: BusinessContext, transaction_id: int) -> None:
        return None

    def candidates(self, ctx: BusinessContext, start: date, end: date) -> list[SalaryTransaction]:
        return []

    def known(self, ctx: BusinessContext, transaction_id: int) -> SalaryTransaction | None:
        return None


__all__ = ["NoSalaryPayments", "SALARY_CATEGORIES", "SALARY_CATEGORY", "SalaryPayments", "SalaryTransaction", "is_salary_category"]
