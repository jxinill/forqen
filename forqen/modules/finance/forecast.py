"""Cash forecast: a projected daily bank-and-cash balance for the next 30, 60 or 90 days. Pure, deterministic
calculations in integer paise (Decimal only for averages, rounded half up); no floats, no I/O.

What counts, and on which day:
* Starting balance: the latest reconciled bank statement's closing balance, or the balance the owner entered. Never
  assumed to be zero: without one there is no forecast.
* Money in: unpaid invoices not yet due, on their due date. For a customer with at least 3 fully paid invoices the date
  can be moved by their average days late (a setting, on by default). Overdue invoices count only on a promised payment
  date recorded in a follow-up; without a promise they are not counted and are reported as "Overdue, not counted".
* Money out: unpaid supplier bills on their due date (overdue bills on day one), and the owner's confirmed planned
  payments (salaries, rent, EMIs, utilities...) on each date of their schedule.
* Estimated everyday sales and spending: the average of the last 8 weeks, by day of the week, of income and expense
  transactions that are NOT linked to an invoice or bill payment (by link, or by the same date and amount as a recorded
  payment) and NOT matched to a planned payment (same category, or the payment's name as payee). So nothing is counted
  twice. A
  separate, labelled line that the owner can switch off.

It is an estimate, not a guarantee; every figure carries the rows it came from (ForecastItem.ref).
"""

from __future__ import annotations

from forqen.i18n import lt, tr


import calendar
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.models.money import divide_paise, format_money, round_half_up
from forqen.models.parties import name_key
from forqen.services.payroll_reader import PayrollOutlook
from forqen.services.salary_payments import is_salary_category

from .bills import BillView
from .calculations import InvoiceView
from .followups import FollowUp, PaymentBehaviour, customer_key
from .models import Transaction, TransactionType

HORIZONS = (30, 60, 90)
EVERYDAY_WEEKS = 8
STALE_DAYS = 7  # a starting balance older than this is flagged
PLANNED_MATCH = Decimal("0.10")  # suggestions: payments within 10% of the latest amount count as the same payment
NAME_MAX = 80


class Frequency(StrEnum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    YEARLY = "yearly"

    @property
    def label(self) -> str:
        return {"weekly": tr("finance.forecast.every_week"), "monthly": tr("finance.forecast.every_month"), "quarterly": tr("finance.forecast.every_3_months"), "yearly": tr("finance.forecast.every_year")}[self.value]


PAYROLL_SOURCE = {"finalised": lt("finance.forecast.finalised_payroll"), "projected": lt("finance.forecast.projected_from_pay_setup")}
_SALARY_NAME = re.compile(r"\b(?:salar(?:y|ies)|wages?|payroll)\b", re.IGNORECASE)


class ItemKind(StrEnum):
    INVOICE = "invoice"
    PROMISE = "promise"
    BILL = "bill"
    PLANNED = "planned"
    PAYROLL = "payroll"
    EVERYDAY_IN = "everyday_in"
    EVERYDAY_OUT = "everyday_out"

    @property
    def label(self) -> str:
        return {"invoice": tr("finance.forecast.invoices_due"), "promise": tr("finance.forecast.promised_payments"), "bill": tr("finance.forecast.supplier_bills"), "planned": tr("finance.forecast.planned_payments"),
                "payroll": tr("finance.forecast.salaries_from_payroll"), "everyday_in": tr("finance.forecast.estimated_everyday_sales"), "everyday_out": tr("finance.forecast.estimated_everyday_spending")}[self.value]  # fmt: skip

    @property
    def is_in(self) -> bool:
        return self in (ItemKind.INVOICE, ItemKind.PROMISE, ItemKind.EVERYDAY_IN)


@dataclass(frozen=True)
class StartingBalance:
    amount_paise: int
    as_of: date
    source: str  # "statement" | "entered" | "tally"
    detail: str  # e.g. the statement's file name, or "Bank ₹X + cash ₹Y entered by you"

    def days_old(self, today: date) -> int:
        return (today - self.as_of).days

    def stale(self, today: date) -> bool:
        return self.days_old(today) > STALE_DAYS


@dataclass(frozen=True)
class PlannedPayment:
    id: int
    name: str
    category: str
    amount_paise: int
    frequency: Frequency
    next_date: date
    active: bool = True
    source: str = "manual"  # "manual" | "suggestion" | "demo"


@dataclass(frozen=True)
class PlannedPaymentDraft:
    name: str
    amount_paise: int
    frequency: Frequency
    next_date: date
    category: str = ""

    def validated(self) -> PlannedPaymentDraft:
        name = " ".join((self.name or "").split())
        if not name:
            raise ValidationError(tr("finance.forecast.give_the_payment_a_name_for"))
        if len(name) > NAME_MAX:
            raise ValidationError(tr("finance.forecast.the_name_can_be_at_most", NAME_MAX=NAME_MAX))
        if not isinstance(self.amount_paise, int) or isinstance(self.amount_paise, bool) or self.amount_paise <= 0:
            raise ValidationError(tr("finance.forecast.amount_must_be_more_than_zero"))
        if not isinstance(self.next_date, date):
            raise ValidationError(tr("finance.forecast.choose_the_next_payment_date"))
        return PlannedPaymentDraft(name, self.amount_paise, Frequency(self.frequency), self.next_date, " ".join((self.category or "").split()))


def _add_months(day: date, months: int, anchor_day: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(anchor_day, calendar.monthrange(year, month)[1]))


def occurrences(payment: PlannedPayment, start: date, end: date) -> list[date]:
    """Every date of the payment's schedule from `start` to `end`. Monthly, quarterly and yearly payments keep their
    day of the month, moved to the month's last day when the month is shorter (31 Jan, 28 Feb, 31 Mar...)."""
    if not payment.active or end < start:
        return []
    anchor = payment.next_date
    out, n, current = [], 0, anchor
    step = {Frequency.MONTHLY: 1, Frequency.QUARTERLY: 3, Frequency.YEARLY: 12}.get(payment.frequency)
    while current <= end:
        if current >= start:
            out.append(current)
        n += 1
        current = anchor + timedelta(days=7 * n) if step is None else _add_months(anchor, step * n, anchor.day)
    return out


@dataclass(frozen=True)
class ForecastItem:
    day: date
    amount_paise: int  # always positive; ItemKind says in or out
    kind: ItemKind
    label: str
    ref: str  # the source rows, e.g. "invoice:12", "bill:7", "planned:3", "followup:5", "everyday"
    party: str = ""  # customer or supplier name, when there is one
    note: str = ""

    @property
    def signed(self) -> int:
        return self.amount_paise if self.kind.is_in else -self.amount_paise


@dataclass(frozen=True)
class EverydayEstimate:
    sales_by_weekday: tuple[int, ...]  # Monday first, average paise per day
    spending_by_weekday: tuple[int, ...]
    weeks: int
    transactions_used: int
    excluded_linked: int  # linked to an invoice or bill payment
    excluded_planned: int  # matched to a planned payment
    used_ids: frozenset[int] = field(default_factory=frozenset)


def is_salary_payment(p: PlannedPayment) -> bool:
    """A planned payment for salaries: its category says so, or with no category, its name."""
    return is_salary_category(p.category) if p.category else bool(_SALARY_NAME.search(p.name))


def _matches_planned(t: Transaction, planned: Sequence[PlannedPayment]) -> bool:
    """A transaction stands for a planned payment when it has the payment's category (or, for a payment without a
    category, its name as the payee). Amounts are not compared: an electricity bill that varies month to month is still
    the electricity payment, so it is never counted again as everyday spending."""
    return any(p.active and (name_key(p.category) == name_key(t.category) if p.category else name_key(p.name) == name_key(t.counterparty))
               for p in planned)  # fmt: skip


def everyday_estimate(transactions: Iterable[Transaction], today: date, *, linked_ids: set[int],
                      invoice_payments: set[tuple[date, int]], bill_payments: set[tuple[date, int]],
                      planned: Sequence[PlannedPayment]) -> EverydayEstimate | None:  # fmt: skip
    """Average income and expense per day of the week over the last 8 weeks (fewer when the records are younger), from
    transactions not linked to invoices, bills or planned payments. None when there is no such history."""
    start = today - timedelta(days=7 * EVERYDAY_WEEKS)
    window = [t for t in transactions if start <= t.date < today and t.txn_type in (TransactionType.INCOME, TransactionType.EXPENSE)]
    if not window:
        return None
    sales, spending = [0] * 7, [0] * 7
    used, linked, matched = [], 0, 0
    for t in window:
        if (t.id in linked_ids or t.invoice_id is not None
                or (t.txn_type is TransactionType.INCOME and (t.date, t.amount_paise) in invoice_payments)
                or (t.txn_type is TransactionType.EXPENSE and (t.date, t.amount_paise) in bill_payments)):  # fmt: skip
            linked += 1
            continue
        if t.txn_type is TransactionType.EXPENSE and _matches_planned(t, planned):
            matched += 1
            continue
        (sales if t.txn_type is TransactionType.INCOME else spending)[t.date.weekday()] += t.amount_paise
        used.append(t.id)
    weeks = max(1, min(EVERYDAY_WEEKS, (today - min(t.date for t in window)).days // 7))
    return EverydayEstimate(tuple(divide_paise(v, weeks) for v in sales), tuple(divide_paise(v, weeks) for v in spending), weeks,
                            len(used), linked, matched, frozenset(used))  # fmt: skip


@dataclass(frozen=True)
class Suggestion:
    key: str
    name: str
    category: str
    amount_paise: int
    next_date: date
    months_seen: int
    transaction_ids: tuple[int, ...]


def suggest_planned(transactions: Iterable[Transaction], today: date, *, linked_ids: set[int],
                    existing: Sequence[PlannedPayment], dismissed: set[str]) -> list[Suggestion]:  # fmt: skip
    """Expenses that look like a monthly payment: the same category and payee, a similar amount (within 10% of the
    latest) in at least 3 of the last 4 calendar months. Suggestions only: none counts until the owner confirms it."""
    first_month = _add_months(today.replace(day=1), -4, 1)
    groups: dict[tuple[str, str], list[Transaction]] = {}
    for t in transactions:
        if t.txn_type is TransactionType.EXPENSE and t.date >= first_month and t.id not in linked_ids and t.category:
            groups.setdefault((name_key(t.category), name_key(t.counterparty)), []).append(t)
    taken = {(name_key(p.category), name_key(p.name)) for p in existing} | {(name_key(p.category), "") for p in existing}
    out = []
    for (category_key, payee_key), txns in groups.items():
        txns.sort(key=lambda t: (t.date, t.id))
        latest = txns[-1]
        similar = [t for t in txns if abs(t.amount_paise - latest.amount_paise) <= latest.amount_paise * PLANNED_MATCH]
        months = {(t.date.year, t.date.month) for t in similar}
        key = f"{category_key}|{payee_key}"
        if len(months) < 3 or key in dismissed or (category_key, payee_key) in taken or (category_key, "") in taken:
            continue
        nxt = _add_months(latest.date, 1, latest.date.day)
        while nxt < today:
            nxt = _add_months(nxt, 1, latest.date.day)
        out.append(Suggestion(key, latest.counterparty or latest.category, latest.category, latest.amount_paise, nxt, len(months),
                              tuple(t.id for t in similar)))  # fmt: skip
    return sorted(out, key=lambda s: (-s.amount_paise, s.name.lower()))


@dataclass(frozen=True)
class DayBalance:
    day: date
    opening_paise: int
    in_paise: int
    out_paise: int

    @property
    def closing_paise(self) -> int:
        return self.opening_paise + self.in_paise - self.out_paise


@dataclass(frozen=True)
class WeekRow:
    start: date
    end: date
    by_kind: dict[ItemKind, int]
    closing_paise: int

    @property
    def in_paise(self) -> int:
        return sum(v for k, v in self.by_kind.items() if k.is_in)

    @property
    def out_paise(self) -> int:
        return sum(v for k, v in self.by_kind.items() if not k.is_in)


@dataclass(frozen=True)
class Dip:
    reason: str  # "lowest" | "below_zero" | "below_buffer"
    day: DayBalance
    drivers: tuple[ForecastItem, ...]  # the largest payments out in the 7 days up to it


@dataclass(frozen=True)
class NotCounted:
    customer: str
    amount_paise: int
    oldest_due: date
    reason: str


@dataclass(frozen=True)
class Forecast:
    today: date
    horizon: int
    start: StartingBalance
    days: tuple[DayBalance, ...]
    items: tuple[ForecastItem, ...]
    lowest: DayBalance
    below_zero: tuple[date, ...]
    below_buffer: tuple[date, ...]
    safety_buffer_paise: int | None
    biggest_payments: tuple[ForecastItem, ...]
    dips: tuple[Dip, ...]
    weeks: tuple[WeekRow, ...]
    not_counted: tuple[NotCounted, ...]
    everyday: EverydayEstimate | None
    everyday_included: bool
    shifted_by_history: bool
    planned_count: int

    @property
    def end(self) -> date:
        return self.days[-1].day

    @property
    def closing_paise(self) -> int:
        return self.days[-1].closing_paise

    @property
    def overdue_not_counted_paise(self) -> int:
        return sum(n.amount_paise for n in self.not_counted)

    def total(self, kind: ItemKind) -> int:
        return sum(i.amount_paise for i in self.items if i.kind is kind)

    def balance_on(self, day: date) -> DayBalance | None:
        return next((d for d in self.days if d.day == day), None)

    @property
    def summary_line(self) -> str:
        parts = [tr("finance.forecast.unpaid_invoices_on_their_due_dates") + (tr("finance.forecast.moved_for_customers_who_usually_pay") if self.shifted_by_history else ""),
                 tr("finance.forecast.payments_customers_promised"), tr("finance.forecast.supplier_bills_2"), tr("finance.forecast.planned_payment_2", planned_count=self.planned_count, value='s' if self.planned_count != 1 else '')]
        if self.everyday_included and self.everyday is not None:
            parts.append(tr("finance.forecast.estimated_everyday_sales_and_spending"))
        missing = [tr("finance.forecast.overdue_invoices_without_a_promise") + (f" ({format_money(self.overdue_not_counted_paise)})" if self.not_counted else ""),
                   tr("finance.forecast.supplier_bills_you_have_not_received"), tr("finance.forecast.loans_taxes_and_owner_money"), tr("finance.forecast.anything_not_yet_recorded_in_forqen")]  # fmt: skip
        if not self.everyday_included:
            missing.insert(1, tr("finance.forecast.everyday_sales_and_spending"))
        return tr("finance.forecast.an_estimate_not_a_guarantee_includes") + ", ".join(parts) + tr("finance.forecast.not_included") + ", ".join(missing) + "."


def _items(today: date, end: date, *, invoices: Sequence[InvoiceView], behaviour: dict[str, PaymentBehaviour],
           promises: dict[str, FollowUp], bills: Sequence[BillView], planned: Sequence[PlannedPayment],
           everyday: EverydayEstimate | None, include_everyday: bool, shift_by_history: bool,
           payroll: PayrollOutlook | None = None) -> tuple[list[ForecastItem], list[NotCounted]]:  # fmt: skip
    items: list[ForecastItem] = []
    overdue: dict[str, list[InvoiceView]] = {}
    for v in invoices:
        if v.outstanding_paise <= 0:
            continue
        inv = v.invoice
        key = customer_key(inv.customer_id, inv.customer_name)
        if inv.due_date < today:
            overdue.setdefault(key, []).append(v)
            continue
        expected, note = inv.due_date, ""
        b = behaviour.get(key)
        if shift_by_history and b is not None and b.enough_history and b.avg_days_late:
            days = int(round_half_up(b.avg_days_late))
            if days:
                expected, note = inv.due_date + timedelta(days=days), tr("finance.forecast.moved_days_this_customer_pays_on", days=days)
        if expected <= end:
            items.append(ForecastItem(expected, v.outstanding_paise, ItemKind.INVOICE, tr("finance.forecast.invoice", invoice_number=inv.invoice_number), f"invoice:{inv.id}",
                                      inv.customer_name, note))  # fmt: skip
    not_counted = []
    for key, views in overdue.items():
        amount = sum(v.outstanding_paise for v in views)
        oldest = min(v.invoice.due_date for v in views)
        name = views[0].invoice.customer_name
        promise = promises.get(key)
        if promise is not None and promise.promised_date is not None and today <= promise.promised_date <= end:
            items.append(ForecastItem(promise.promised_date, amount, ItemKind.PROMISE, tr("finance.forecast.promised_payment_overdue_invoice", views=len(views), value='s' if len(views) != 1 else ''), f"followup:{promise.id}", name))  # fmt: skip
        else:
            reason = (tr("finance.forecast.promised_for_after_this_forecast") if promise is not None and promise.promised_date and promise.promised_date > end
                      else tr("finance.forecast.the_promised_date_has_passed") if promise is not None and promise.promised_date else tr("finance.forecast.no_promised_date"))  # fmt: skip
            not_counted.append(NotCounted(name, amount, oldest, reason))
    for v in bills:
        if v.outstanding_paise <= 0:
            continue
        day = max(v.bill.due_date, today)
        if day <= end:
            items.append(ForecastItem(day, v.outstanding_paise, ItemKind.BILL, tr("finance.forecast.bill", bill_number=v.bill.bill_number), f"bill:{v.bill.id}",
                                      v.bill.supplier_name, tr("finance.forecast.overdue_since", due_date=v.bill.due_date) if v.bill.due_date < today else ""))  # fmt: skip
    for p in planned:
        for day in occurrences(p, today, end):
            if payroll is not None and payroll.set_up and is_salary_payment(p) and f"{day:%Y-%m}" in payroll.months:
                continue  # payroll speaks for this month's salaries: never both
            items.append(ForecastItem(day, p.amount_paise, ItemKind.PLANNED, p.name, f"planned:{p.id}", note=p.frequency.label))
    for due in (payroll.due if payroll is not None else ()):
        if today <= due.day <= end:
            items.append(ForecastItem(due.day, due.amount_paise, ItemKind.PAYROLL, tr("finance.forecast.salaries", PAYROLL_SOURCE=PAYROLL_SOURCE[due.source]), f"payroll:{due.month}"))
    if include_everyday and everyday is not None:
        day = today + timedelta(days=1)
        while day <= end:
            if amount := everyday.sales_by_weekday[day.weekday()]:
                items.append(ForecastItem(day, amount, ItemKind.EVERYDAY_IN, tr("finance.forecast.estimated_everyday_sales"), "everyday",
                                          note=f"average {day:%A} over the last {everyday.weeks} weeks"))  # fmt: skip
            if amount := everyday.spending_by_weekday[day.weekday()]:
                items.append(ForecastItem(day, amount, ItemKind.EVERYDAY_OUT, tr("finance.forecast.estimated_everyday_spending"), "everyday",
                                          note=f"average {day:%A} over the last {everyday.weeks} weeks"))  # fmt: skip
            day += timedelta(days=1)
    return sorted(items, key=lambda i: (i.day, not i.kind.is_in, -i.amount_paise, i.ref)), not_counted


def build_forecast(start: StartingBalance, today: date, horizon: int, *, invoices: Sequence[InvoiceView] = (),
                   behaviour: dict[str, PaymentBehaviour] | None = None, promises: dict[str, FollowUp] | None = None,
                   bills: Sequence[BillView] = (), planned: Sequence[PlannedPayment] = (), everyday: EverydayEstimate | None = None,
                   include_everyday: bool = True, shift_by_history: bool = True, safety_buffer_paise: int | None = None,
                   payroll: PayrollOutlook | None = None) -> Forecast:  # fmt: skip
    if horizon not in HORIZONS:
        raise ValidationError(tr("finance.forecast.choose_a_forecast_of_30_60"))
    end = today + timedelta(days=horizon - 1)
    items, not_counted = _items(today, end, invoices=invoices, behaviour=behaviour or {}, promises=promises or {}, bills=bills,
                                planned=planned, everyday=everyday, include_everyday=include_everyday,
                                shift_by_history=shift_by_history, payroll=payroll)  # fmt: skip
    by_day: dict[date, list[ForecastItem]] = {}
    for i in items:
        by_day.setdefault(i.day, []).append(i)
    days, balance = [], start.amount_paise
    for n in range(horizon):
        day = today + timedelta(days=n)
        todays = by_day.get(day, [])
        d = DayBalance(day, balance, sum(i.amount_paise for i in todays if i.kind.is_in), sum(i.amount_paise for i in todays if not i.kind.is_in))
        days.append(d)
        balance = d.closing_paise
    lowest = min(days, key=lambda d: (d.closing_paise, d.day))
    below_zero = tuple(d.day for d in days if d.closing_paise < 0)
    below_buffer = tuple(d.day for d in days if safety_buffer_paise is not None and d.closing_paise < safety_buffer_paise)
    outs = [i for i in items if not i.kind.is_in and i.kind is not ItemKind.EVERYDAY_OUT]

    def drivers(day: date) -> tuple[ForecastItem, ...]:
        return tuple(sorted((i for i in outs if day - timedelta(days=6) <= i.day <= day), key=lambda i: (-i.amount_paise, i.day))[:3])

    dips = [Dip("lowest", lowest, drivers(lowest.day))]
    for reason, dates in (("below_zero", below_zero), ("below_buffer", below_buffer)):
        if dates and dates[0] != lowest.day:
            first = next(d for d in days if d.day == dates[0])
            dips.append(Dip(reason, first, drivers(first.day)))
    weeks = []
    for w in range(0, horizon, 7):
        chunk = days[w:w + 7]
        totals: dict[ItemKind, int] = {}
        for i in items:
            if chunk[0].day <= i.day <= chunk[-1].day:
                totals[i.kind] = totals.get(i.kind, 0) + i.amount_paise
        weeks.append(WeekRow(chunk[0].day, chunk[-1].day, totals, chunk[-1].closing_paise))
    return Forecast(today, horizon, start, tuple(days), tuple(items), lowest, below_zero, below_buffer, safety_buffer_paise,
                    tuple(sorted(outs, key=lambda i: (-i.amount_paise, i.day))[:5]), tuple(dips), tuple(weeks),
                    tuple(sorted(not_counted, key=lambda n: -n.amount_paise)), everyday, include_everyday and everyday is not None,
                    shift_by_history, sum(1 for p in planned if p.active))  # fmt: skip


__all__ = ["EVERYDAY_WEEKS", "HORIZONS", "STALE_DAYS", "DayBalance", "Dip", "EverydayEstimate", "Forecast", "ForecastItem", "Frequency",
           "ItemKind", "NotCounted", "PlannedPayment", "PlannedPaymentDraft", "StartingBalance", "Suggestion", "WeekRow", "build_forecast",
           "everyday_estimate", "occurrences", "suggest_planned"]  # fmt: skip
