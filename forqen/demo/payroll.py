"""Payroll for the sample businesses: pay realistic for the role and city, attendance for the last three months and two
advances being recovered. Deterministic. Each month's payroll comes to exactly the sample's existing salary transactions,
which are linked to it, so no headline figure changes.

The trader's salary transactions say "3 staff" and come to ₹42,000 a month, which cannot pay six people, so three of its staff
are on payroll and the others show as having no pay set up. No phone numbers or bank details.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from forqen.modules.admin.payroll import AdvanceDraft, AdvancePlan, Attendance, PaySetupDraft, PayType, month_days, month_key
from forqen.modules.admin.models import Staff
from forqen.services.salary_payments import SalaryTransaction

from .profiles import DemoProfile

HOLIDAYS = ((8, 15), (10, 2))  # Independence Day, Gandhi Jayanti
MONTHS = 3
PAY_DAY = 30  # the samples' salary transactions are dated the 30th


@dataclass(frozen=True)
class DemoPay:
    rupees: int
    weekly_off: int  # weekday number, Monday = 0


@dataclass(frozen=True)
class DemoAdvance:
    staff: str
    rupees: int
    monthly_rupees: int
    reason: str


# Pay less the monthly recovery below comes to each sample's salary transaction: ₹42,000 and ₹1,46,000.
PAY = {
    DemoProfile.TRADERS: {"Ramesh Kulkarni": DemoPay(16_500, 6), "Prakash Jadhav": DemoPay(14_000, 6), "Santosh More": DemoPay(13_000, 6)},
    DemoProfile.KITCHEN: {"Mahesh Gowda": DemoPay(32_000, 0), "Lakshmi Naik": DemoPay(21_000, 1), "Abdul Rahman": DemoPay(22_000, 2),
                          "Ravi Hegde": DemoPay(13_000, 3), "Shanthamma": DemoPay(13_000, 0), "Manjunath": DemoPay(14_000, 1),
                          "Kiran Shetty": DemoPay(14_500, 2), "Divya Rao": DemoPay(18_000, 3)},
}  # fmt: skip
ADVANCES = {
    DemoProfile.TRADERS: (DemoAdvance("Santosh More", 9_000, 1_000, "Two-wheeler repair"), DemoAdvance("Ramesh Kulkarni", 5_000, 500, "School fees")),
    DemoProfile.KITCHEN: (DemoAdvance("Lakshmi Naik", 8_000, 1_000, "Medical expenses"), DemoAdvance("Kiran Shetty", 4_000, 500, "Family function")),
}


@dataclass(frozen=True)
class PayrollDemo:
    setups: tuple[PaySetupDraft, ...]
    attendance: tuple[tuple[int, date, Attendance], ...]
    advances: tuple[AdvanceDraft, ...]
    months: dict[str, tuple[SalaryTransaction, ...]]  # the finalised months and the salary transactions that pay them
    pay_day: int = PAY_DAY


def _status(n: int, person: int, day: date, off: int) -> Attendance:
    if day.weekday() == off:
        return Attendance.WEEKLY_OFF
    if (day.month, day.day) in HOLIDAYS:
        return Attendance.HOLIDAY
    if (n + person * 7) % 37 == 0:
        return Attendance.ABSENT
    if (n + person * 5) % 53 == 0:
        return Attendance.HALF_DAY
    if (n + person * 11) % 61 == 0:
        return Attendance.PAID_LEAVE
    return Attendance.PRESENT


def payroll_demo(profile: DemoProfile, staff: list[Staff], salaries: list[SalaryTransaction], as_of: date) -> PayrollDemo | None:
    """`salaries`: every salary transaction of the sample."""
    plan = PAY.get(profile)
    if not plan or not salaries:
        return None
    by_month: dict[str, list[SalaryTransaction]] = {}
    for t in salaries:
        by_month.setdefault(month_key(t.day), []).append(t)
    chosen = sorted(by_month)[-MONTHS:]
    first = date.fromisoformat(f"{chosen[0]}-01")
    ids = {s.name: s for s in staff}
    setups = tuple(PaySetupDraft(ids[name].id, PayType.MONTHLY, pay.rupees * 100, max(first, ids[name].joined_on or first), (pay.weekly_off,))
                   for name, pay in plan.items())  # fmt: skip
    advances = tuple(AdvanceDraft(ids[a.staff].id, first - timedelta(days=12), a.rupees * 100, a.reason, AdvancePlan.MONTHLY, a.monthly_rupees * 100)
                     for a in ADVANCES[profile])  # fmt: skip
    rows, n = [], 0
    yesterday = as_of - timedelta(days=1)
    months = list(chosen) + ([month_key(as_of)] if month_key(as_of) not in chosen else [])
    for month in months:
        for day in month_days(month):
            n += 1
            if day > yesterday:
                continue
            rows += [(ids[name].id, day, _status(n, person, day, pay.weekly_off)) for person, (name, pay) in enumerate(plan.items())]
    return PayrollDemo(setups, tuple(rows), advances, {m: tuple(by_month[m]) for m in chosen})


__all__ = ["PayrollDemo", "payroll_demo"]
