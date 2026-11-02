"""Port: what Finance reads from payroll, for the cash forecast and the CA pack.

Admin runs payroll; the shared core defines this interface, the Admin module implements it and `app_factory` hands it to
Finance, so Finance never imports Admin code or reads an Admin table. Read only.

`outlook` gives monthly totals, never individual pay: the forecast shows anyone who may view Finance the same balance, as
it did with a planned "Salaries" payment. `register` gives one line per person and needs PAYROLL_VIEW.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class SalaryDue:
    day: date
    amount_paise: int
    month: str  # "YYYY-MM"
    source: str  # "finalised" | "projected"


@dataclass(frozen=True)
class PayrollOutlook:
    set_up: bool  # payroll is in use: its figures replace any planned "Salaries" payment
    due: tuple[SalaryDue, ...] = ()
    months: frozenset[str] = frozenset()  # the months payroll speaks for, even when nothing is left to pay in them
    linked_transactions: frozenset[int] = frozenset()  # Finance transactions that are payments of payroll


@dataclass(frozen=True)
class RegisterLine:
    month: str
    staff_name: str
    paid_days: Decimal
    gross_paise: int
    additions_paise: int
    deductions_paise: int
    advance_recovered_paise: int
    net_paise: int
    paid_on: date | None


@dataclass(frozen=True)
class AdvanceLine:
    staff_name: str
    given_on: date
    amount_paise: int
    in_finance: bool  # its cash has a Finance transaction


class PayrollReader(Protocol):
    """Implemented by the Admin module."""

    def outlook(self, ctx: BusinessContext, start: date, end: date) -> PayrollOutlook:
        ...

    def register(self, ctx: BusinessContext, start: date, end: date) -> tuple[RegisterLine, ...] | None:
        """Finalised payroll for months in the range. None without PAYROLL_VIEW or when payroll is not in use."""
        ...

    def advances_given(self, ctx: BusinessContext, start: date, end: date) -> tuple[AdvanceLine, ...]:
        """Advances given in the range. Empty without PAYROLL_VIEW."""
        ...


class NoPayroll:
    """Used when no module keeps payroll."""

    def outlook(self, ctx: BusinessContext, start: date, end: date) -> PayrollOutlook:
        return PayrollOutlook(False)

    def register(self, ctx: BusinessContext, start: date, end: date) -> tuple[RegisterLine, ...] | None:
        return None

    def advances_given(self, ctx: BusinessContext, start: date, end: date) -> tuple[AdvanceLine, ...]:
        return ()


__all__ = ["AdvanceLine", "NoPayroll", "PayrollOutlook", "PayrollReader", "RegisterLine", "SalaryDue"]
