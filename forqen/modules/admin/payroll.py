"""Payroll calculations: paid days, gross pay, advance recovery and net payable. Pure functions; money is integer paise.

Monthly salary. A month is worth a number of days under the business's proration rule: the calendar days in the month, a
fixed 30 or a fixed 26. A day that is not paid takes one such day off, so a fully paid month is always exactly the salary,
whichever the rule. Under the 26 day rule only working days count (weekly offs are neither worth anything nor deducted).
When pay changes mid month, each day is worth its share at the pay in force that day. Absent and unpaid leave are not paid,
a half day is half paid; present, paid leave, holiday and weekly off are paid. Days before someone joined or had pay set up
are not paid.

Daily wage. Present and paid leave earn the day's wage, a half day half of it. Holiday, weekly off, absent and unpaid leave
earn nothing.

Unmarked days are never assumed to be "present": a configured weekly off counts as a weekly off, every other unmarked day
up to today is listed and blocks finalising until it is marked or the owner accepts, as a stated assumption, that it counts
as paid. Days still to come are never "not marked". Draft figures count both as paid, and say so.

Advances are recovered oldest first, from the plan: never more than the remaining balance or the gross pay, and never so
much that net pay falls below zero.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import calendar
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction

from forqen.errors import ValidationError
from forqen.models.money import round_half_up

MAX_REASON = 200
MAX_LABEL = 60
MAX_DETAILS = 200
ADVANCE_DESCRIPTION = lt("admin.payroll.staff_advance_payroll")
ADVANCE_NOTE = (lt("admin.payroll.an_advance_is_paid_early_its"))  # fmt: skip
STATUTORY_NOTE = (lt("admin.payroll.forqen_does_not_calculate_pf_esi"))  # fmt: skip
WEEKDAYS = (lt("admin.payroll.monday"), lt("admin.payroll.tuesday"), lt("admin.payroll.wednesday"), lt("admin.payroll.thursday"), lt("admin.payroll.friday"), lt("admin.payroll.saturday"), lt("admin.payroll.sunday"))


class PayType(StrEnum):
    MONTHLY = "monthly"
    DAILY = "daily"

    @property
    def label(self) -> str:
        return {"monthly": tr("admin.payroll.monthly_salary"), "daily": tr("admin.payroll.daily_wage")}[self.value]


class Proration(StrEnum):
    CALENDAR = "calendar"
    FIXED_30 = "fixed_30"
    FIXED_26 = "fixed_26"

    @property
    def label(self) -> str:
        return {"calendar": tr("admin.payroll.calendar_days_in_the_month"), "fixed_30": tr("admin.payroll.a_fixed_30_day_month"), "fixed_26": tr("admin.payroll.a_fixed_26_day_month_working")}[self.value]


DEFAULT_PRORATION = Proration.CALENDAR


class Attendance(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    HALF_DAY = "half_day"
    PAID_LEAVE = "paid_leave"
    UNPAID_LEAVE = "unpaid_leave"
    HOLIDAY = "holiday"
    WEEKLY_OFF = "weekly_off"

    @property
    def label(self) -> str:
        return tr(f"admin.payroll.attendance_{self.value}")


NOT_MARKED = lt("admin.payroll.not_marked")
UNMARKED_SHOWN = 6  # groups of people listed before the list folds away


def day_ranges(days: Iterable[date]) -> str:
    """'1–5, 8, 11–12' for those days of one month."""
    ordered = sorted(set(days))
    runs: list[list[date]] = []
    for day in ordered:
        if runs and (day - runs[-1][-1]).days == 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    return ", ".join(str(r[0].day) if len(r) == 1 else f"{r[0].day}–{r[-1].day}" for r in runs)


def unmarked_groups(unmarked: Iterable[tuple[str, date]]) -> list[tuple[list[str], str]]:
    """Days not marked, shortest to read: people missing the same days together, most people first, days as ranges."""
    per_person: dict[str, list[date]] = {}
    for name, day in unmarked:
        per_person.setdefault(name, []).append(day)
    together: dict[str, list[str]] = {}
    for name, days in per_person.items():
        together.setdefault(day_ranges(days), []).append(name)
    return [(names, days) for days, names in sorted(together.items(), key=lambda kv: (-len(kv[1]), kv[1][0]))]
_MONTHLY_UNPAID = {Attendance.ABSENT: Fraction(1), Attendance.UNPAID_LEAVE: Fraction(1), Attendance.HALF_DAY: Fraction(1, 2)}
_DAILY_EARNED = {Attendance.PRESENT: Fraction(1), Attendance.PAID_LEAVE: Fraction(1), Attendance.HALF_DAY: Fraction(1, 2)}


class AdvancePlan(StrEnum):
    MONTHLY = "monthly"
    ONE_TIME = "one_time"

    @property
    def label(self) -> str:
        return {"monthly": tr("admin.payroll.fixed_amount_per_month"), "one_time": tr("admin.payroll.one_time")}[self.value]


class ItemKind(StrEnum):
    ADDITION = "addition"
    DEDUCTION = "deduction"


def month_key(day: date) -> str:
    return f"{day:%Y-%m}"


def month_start(month: str) -> date:
    try:
        return date.fromisoformat(f"{month}-01")
    except (TypeError, ValueError):
        raise ValidationError(tr("admin.payroll.choose_a_month")) from None


def month_end(month: str) -> date:
    start = month_start(month)
    return start.replace(day=calendar.monthrange(start.year, start.month)[1])


def month_label(month: str) -> str:
    return f"{month_start(month):%B %Y}"


def next_month(month: str) -> str:
    return month_key(month_end(month) + timedelta(days=1))


def month_days(month: str) -> list[date]:
    start, end = month_start(month), month_end(month)
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def pay_date(month: str, pay_day: int | None) -> date:
    """The day salaries are paid: the setting (the month's last day when it is shorter), by default the last day."""
    end = month_end(month)
    return end if pay_day is None else end.replace(day=min(pay_day, end.day))


def to_paise(value: Fraction) -> int:
    return int(round_half_up(Decimal(value.numerator) / Decimal(value.denominator)))


def days_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def parse_rupees(text: object, label: str = lt("admin.payroll.amount")) -> int:
    """Rupees as typed ("15,000" or "15000.50") in paise. Blank, negative or more than two decimals is refused."""
    try:
        value = Decimal(str(text or "").replace(",", "").replace("₹", "").strip())
    except InvalidOperation:
        raise ValidationError(tr("admin.payroll.enter_an_amount_in_rupees", label=label)) from None
    paise = value * 100
    if not value.is_finite() or value <= 0 or paise != paise.to_integral_value():
        raise ValidationError(tr("admin.payroll.enter_an_amount_of_more_than", label=label))
    return int(paise)


# -------------------------------------------------------------------------------------------------- records


@dataclass(frozen=True)
class PaySetupDraft:
    staff_id: int
    pay_type: PayType
    amount_paise: int
    effective_from: date
    weekly_off: tuple[int, ...] = ()  # weekday numbers, Monday = 0
    payment_details: str = ""  # bank or UPI details, shown only with PAYROLL_VIEW and never sent to an AI provider

    def validated(self) -> PaySetupDraft:
        if not isinstance(self.amount_paise, int) or isinstance(self.amount_paise, bool) or self.amount_paise <= 0:
            raise ValidationError(tr("admin.payroll.enter_a_pay_amount_of_more"))
        if not isinstance(self.effective_from, date):
            raise ValidationError(tr("admin.payroll.choose_the_date_this_pay_starts"))
        off = tuple(sorted(set(self.weekly_off)))
        if any(d not in range(7) for d in off) or len(off) == 7:
            raise ValidationError(tr("admin.payroll.choose_the_weekly_off_days_from"))
        details = " ".join(str(self.payment_details or "").split())
        if len(details) > MAX_DETAILS:
            raise ValidationError(tr("admin.payroll.bank_or_upi_details_can_be", MAX_DETAILS=MAX_DETAILS))
        return PaySetupDraft(self.staff_id, PayType(self.pay_type), self.amount_paise, self.effective_from, off, details)


@dataclass(frozen=True)
class PaySetup:
    id: int
    staff_id: int
    pay_type: PayType
    amount_paise: int
    effective_from: date
    weekly_off: tuple[int, ...]
    payment_details: str


@dataclass(frozen=True)
class AdvanceDraft:
    staff_id: int
    given_on: date
    amount_paise: int
    reason: str
    plan: AdvancePlan
    monthly_paise: int | None = None

    def validated(self) -> AdvanceDraft:
        if not isinstance(self.amount_paise, int) or isinstance(self.amount_paise, bool) or self.amount_paise <= 0:
            raise ValidationError(tr("admin.payroll.enter_an_advance_of_more_than"))
        plan = AdvancePlan(self.plan)
        monthly = self.monthly_paise if plan is AdvancePlan.MONTHLY else None
        if plan is AdvancePlan.MONTHLY and (not isinstance(monthly, int) or monthly <= 0):
            raise ValidationError(tr("admin.payroll.enter_the_amount_to_recover_each"))
        reason = " ".join(str(self.reason or "").split())
        if len(reason) > MAX_REASON:
            raise ValidationError(tr("admin.payroll.the_reason_can_be_at_most", MAX_REASON=MAX_REASON))
        return AdvanceDraft(self.staff_id, self.given_on, self.amount_paise, reason, plan, monthly)


@dataclass(frozen=True)
class Advance:
    id: int
    staff_id: int
    given_on: date
    amount_paise: int
    reason: str
    plan: AdvancePlan
    monthly_paise: int | None
    txn_id: int | None = None  # the Finance transaction that stands for the cash paid
    created_txn: bool = False  # payroll created it (an existing one was linked otherwise)


@dataclass(frozen=True)
class PayItem:
    kind: ItemKind
    label: str
    amount_paise: int
    id: int = 0


@dataclass(frozen=True)
class Payment:
    id: int
    txn_id: int
    amount_paise: int
    paid_on: date
    method: str
    created_txn: bool


@dataclass(frozen=True)
class PayLine:
    staff_id: int | None
    staff_name: str
    job_title: str
    pay_type: PayType
    rate_paise: int  # the pay in force at the end of the month
    paid_days: Decimal
    gross_paise: int
    items: tuple[PayItem, ...] = ()
    advance_recovered_paise: int = 0
    advance_balance_paise: int = 0  # after this month's recovery
    unmarked: tuple[date, ...] = ()
    payments: tuple[Payment, ...] = ()
    id: int | None = None  # set once the month is finalised

    @property
    def additions_paise(self) -> int:
        return sum(i.amount_paise for i in self.items if i.kind is ItemKind.ADDITION)

    @property
    def deductions_paise(self) -> int:
        return sum(i.amount_paise for i in self.items if i.kind is ItemKind.DEDUCTION)

    @property
    def net_paise(self) -> int:
        return self.gross_paise + self.additions_paise - self.deductions_paise - self.advance_recovered_paise

    @property
    def paid_paise(self) -> int:
        return sum(p.amount_paise for p in self.payments)

    @property
    def unpaid_paise(self) -> int:
        return self.net_paise - self.paid_paise


@dataclass(frozen=True)
class PayrollMonth:
    month: str
    finalised: bool
    proration: Proration
    proration_is_default: bool
    lines: tuple[PayLine, ...]
    assumption: str = ""  # the owner's stated assumption for days not marked
    accepted: frozenset[tuple[int, date]] = field(default_factory=frozenset)  # the days it covers
    not_set_up: tuple[str, ...] = ()  # active staff with no pay set up for this month

    @property
    def unmarked(self) -> tuple[tuple[str, date], ...]:
        return tuple((x.staff_name, d) for x in self.lines for d in x.unmarked)

    @property
    def blocking(self) -> tuple[tuple[str, date], ...]:
        """Days not marked that the owner has not accepted as an assumption."""
        return tuple((x.staff_name, d) for x in self.lines for d in x.unmarked if (x.staff_id, d) not in self.accepted)

    @property
    def gross_paise(self) -> int:
        return sum(x.gross_paise for x in self.lines)

    @property
    def net_paise(self) -> int:
        return sum(x.net_paise for x in self.lines)

    @property
    def unpaid_paise(self) -> int:
        return sum(x.unpaid_paise for x in self.lines)


# -------------------------------------------------------------------------------------------------- pay for a month


def setup_on(setups: Sequence[PaySetup], day: date) -> PaySetup | None:
    """The pay in force on a day. `setups`: oldest first."""
    return next((s for s in reversed(setups) if s.effective_from <= day), None)


@dataclass(frozen=True)
class PayCalc:
    paid_days: Decimal
    gross_paise: int
    rate_paise: int
    pay_type: PayType
    unmarked: tuple[date, ...]


def _is_off(setups: Sequence[PaySetup], day: date) -> bool:
    current = setup_on(setups, day) or setups[0]
    return day.weekday() in current.weekly_off


def calculate_pay(setups: Sequence[PaySetup], month: str, attendance: Mapping[date, Attendance], joined_on: date | None,
                  proration: Proration, *, active: bool = True, today: date | None = None) -> PayCalc | None:  # fmt: skip
    """One person's paid days and gross pay. None when no pay applies in this month. Unmarked days count as paid here; those up
    to `today` are listed (None: every day of the month). `active`: an inactive person's unmarked days are not paid and not
    listed (they have left)."""
    days = month_days(month)
    setups = sorted(setups, key=lambda s: s.effective_from)
    if not setups or setups[0].effective_from > days[-1] or (joined_on is not None and joined_on > days[-1]):
        return None
    last = setup_on(setups, days[-1])

    def employed(day: date) -> bool:
        return setup_on(setups, day) is not None and (joined_on is None or day >= joined_on)

    unmarked = tuple(d for d in days if active and employed(d) and d not in attendance and not _is_off(setups, d) and (today is None or d <= today))
    if last.pay_type is PayType.DAILY and all(s.pay_type is PayType.DAILY for s in setups if s.effective_from <= days[-1]):
        return _daily(setups, days, attendance, employed, last, unmarked, active)
    return _monthly(setups, days, attendance, employed, last, unmarked, proration, active)


def _daily(setups, days, attendance, employed, last, unmarked, active) -> PayCalc:
    earned, paid = Fraction(0), Fraction(0)
    for day in days:
        if not employed(day):
            continue
        credit = _DAILY_EARNED.get(attendance[day], Fraction(0)) if day in attendance else Fraction(1 if active and not _is_off(setups, day) else 0)
        paid += credit
        earned += credit * setup_on(setups, day).amount_paise
    return PayCalc(_days(paid), to_paise(earned), last.amount_paise, PayType.DAILY, unmarked)


def _monthly(setups, days, attendance, employed, last, unmarked, proration, active) -> PayCalc:
    if proration is Proration.CALENDAR:
        worth, shares = Fraction(len(days)), dict.fromkeys(days, Fraction(1))
    elif proration is Proration.FIXED_30:
        worth = Fraction(30)
        shares = dict.fromkeys(days, Fraction(30, len(days)))
    else:
        worth = Fraction(26)
        working = [d for d in days if not _is_off(setups, d)]
        shares = {d: Fraction(26, len(working)) if d in working else Fraction(0) for d in days}
    paid, earned = Fraction(0), Fraction(0)
    for day in days:
        current = setup_on(setups, day)
        share = shares[day]
        if not employed(day):
            continue
        status = attendance.get(day)
        unpaid = _MONTHLY_UNPAID.get(status, Fraction(0)) if share else Fraction(0)
        if status is None and not active:
            unpaid = share if day not in unmarked and share else Fraction(0)
        amount = current.amount_paise if current.pay_type is PayType.MONTHLY else current.amount_paise * worth
        paid += share - unpaid
        earned += amount * (share - unpaid) / worth
    return PayCalc(_days(max(paid, Fraction(0))), to_paise(max(earned, Fraction(0))), last.amount_paise, PayType.MONTHLY, unmarked)


def _days(value: Fraction) -> Decimal:
    return round_half_up(Decimal(value.numerator) / Decimal(value.denominator), 2)


# -------------------------------------------------------------------------------------------------- advances


def advance_balance(advances: Iterable[Advance], recovered_paise: int, as_of: date | None = None) -> int:
    """Advances given minus recovered. Always."""
    return sum(a.amount_paise for a in advances if as_of is None or a.given_on <= as_of) - recovered_paise


def planned_recovery(advances: Sequence[Advance], recovered_paise: int, month: str) -> int:
    """What the plans ask for this month. What was recovered so far has paid off the oldest advances first."""
    end, left, due = month_end(month), recovered_paise, 0
    for a in sorted(advances, key=lambda x: (x.given_on, x.id)):
        taken = min(left, a.amount_paise)
        left -= taken
        remaining = a.amount_paise - taken
        if remaining > 0 and a.given_on <= end:
            due += remaining if a.plan is AdvancePlan.ONE_TIME else min(a.monthly_paise or 0, remaining)
    return due


def recovery_for(advances: Sequence[Advance], recovered_paise: int, month: str, gross_paise: int, additions_paise: int = 0,
                 deductions_paise: int = 0) -> tuple[int, int]:  # fmt: skip
    """(recovered this month, balance after it): from the plan, never more than the balance or the gross pay, and never so
    much that net pay falls below zero."""
    balance = advance_balance(advances, recovered_paise, month_end(month))
    room = max(0, gross_paise + additions_paise - deductions_paise)
    recovered = max(0, min(planned_recovery(advances, recovered_paise, month), balance, gross_paise, room))
    return recovered, balance - recovered


__all__ = ["ADVANCE_DESCRIPTION", "ADVANCE_NOTE", "DEFAULT_PRORATION", "MAX_LABEL", "NOT_MARKED", "STATUTORY_NOTE", "WEEKDAYS", "Advance", "AdvanceDraft", "AdvancePlan", "Attendance",
           "ItemKind", "PayCalc", "PayItem", "PayLine", "PaySetup", "PaySetupDraft", "PayType", "PayrollMonth", "Payment", "Proration",
           "advance_balance", "calculate_pay", "days_text", "month_days", "month_end", "month_key", "month_label", "month_start", "next_month",
           "parse_rupees", "pay_date", "planned_recovery", "recovery_for", "setup_on", "to_paise"]  # fmt: skip
