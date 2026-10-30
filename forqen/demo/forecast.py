"""Cash forecast inputs for the demo businesses, consistent with their demo Finance records: an entered bank balance
as of today, confirmed planned payments taken from the regular expenses already in the records (salaries, rent,
utilities) and a safety buffer. Nothing here adds or changes a transaction, so no existing figure changes.

* Demo Traders: the balance is modest against the supplier bills from the Diwali stock build-up that fall due in the
  coming weeks, so the forecast shows a realistic dip before customer invoices come in.
* Demo Spice Kitchen: steady everyday dine-in and delivery sales cover the regular costs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from forqen.modules.finance.forecast import Frequency, PlannedPaymentDraft
from forqen.modules.finance.models import Transaction, TransactionType

from .profiles import DemoProfile

PLANNED = {
    DemoProfile.TRADERS: (("Salaries", "Salaries"), ("Rent", "Shop and godown rent"), ("Electricity", "Electricity")),
    DemoProfile.KITCHEN: (("Staff wages", "Staff wages"), ("Rent", "Restaurant rent"), ("Utilities", "Electricity and water"),
                          ("Gas", "LPG cylinders")),
}
BALANCE = {DemoProfile.TRADERS: 4_75_000_00, DemoProfile.KITCHEN: 1_80_000_00}
BUFFER = {DemoProfile.TRADERS: 1_00_000_00, DemoProfile.KITCHEN: 50_000_00}


def _next_month(day: date, today: date) -> date:
    import calendar

    year, month = day.year, day.month
    while True:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        candidate = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
        if candidate >= today:
            return candidate


def demo_forecast(profile: DemoProfile, transactions: Sequence[Transaction], today: date) -> tuple[int, list[PlannedPaymentDraft], int]:
    """(starting balance in paise, planned payments, safety buffer in paise)."""
    planned = []
    for category, name in PLANNED[profile]:
        paid = sorted((t for t in transactions if t.txn_type is TransactionType.EXPENSE and t.category == category), key=lambda t: (t.date, t.id))
        if paid:
            latest = paid[-1]
            planned.append(PlannedPaymentDraft(name, latest.amount_paise, Frequency.MONTHLY, _next_month(latest.date, today), category))
    return BALANCE[profile], planned, BUFFER[profile]


__all__ = ["demo_forecast"]
