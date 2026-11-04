"""Payment follow-ups: who to call today, and how each customer has paid in the past. Pure calculations, no I/O.

Ranking (stated on the Collections page): customers with overdue invoices, first by how long their oldest overdue
invoice is past due (over 60 days, then 31 to 60, then 1 to 30), then by the amount overdue, largest first.

Payment behaviour is worked out only from invoices that are fully paid: days late = the date of the payment that
completed the invoice minus its due date (0 if paid on or before it). With fewer than three paid invoices there is not
enough history to say anything.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.models.money import percent
from forqen.models.parties import name_key

from .calculations import InvoiceView
from .models import Payment

NOTE_MAX = 500
MIN_PAID_INVOICES = 3  # payment behaviour needs at least this many fully paid invoices
RANKING_RULE = (lt("finance.followups.customers_are_ranked_by_how_long"))  # fmt: skip
BUCKETS = {3: lt("finance.followups.over_60_days"), 2: lt("finance.followups.31_to_60_days"), 1: lt("finance.followups.1_to_30_days")}


class FollowUpKind(StrEnum):
    WHATSAPP_OPENED = "whatsapp_opened"
    CALL = "call"
    VISIT = "visit"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {"whatsapp_opened": tr("finance.followups.reminder_opened_in_whatsapp"), "call": tr("finance.followups.call"), "visit": tr("finance.followups.visit"), "other": tr("finance.followups.other")}[self.value]


@dataclass(frozen=True)
class FollowUpDraft:
    customer_name: str
    kind: FollowUpKind
    followup_date: date
    note: str = ""  # free text: never sent to an AI provider
    promised_date: date | None = None
    customer_id: int | None = None
    invoice_id: int | None = None
    sent: bool = False

    def validated(self, today: date) -> FollowUpDraft:
        name = " ".join((self.customer_name or "").split())
        if not name:
            raise ValidationError(tr("finance.followups.choose_the_customer_this_follow_up"))
        if self.followup_date > today:
            raise ValidationError(tr("finance.followups.a_follow_up_cannot_be_dated"))
        note = (self.note or "").strip()
        if len(note) > NOTE_MAX:
            raise ValidationError(tr("finance.followups.the_note_can_be_at_most", NOTE_MAX=NOTE_MAX))
        if self.promised_date is not None and self.promised_date < self.followup_date:
            raise ValidationError(tr("finance.followups.a_promised_payment_date_cannot_be"))
        return FollowUpDraft(name, FollowUpKind(self.kind), self.followup_date, note, self.promised_date, self.customer_id,
                             self.invoice_id, bool(self.sent))  # fmt: skip


@dataclass(frozen=True)
class FollowUp:
    id: int
    customer_name: str
    customer_id: int | None
    invoice_id: int | None
    followup_date: date
    kind: FollowUpKind
    sent: bool
    note: str
    promised_date: date | None
    created_at: str

    @property
    def label(self) -> str:
        return tr("finance.followups.reminder_sent_on_whatsapp") if self.kind is FollowUpKind.WHATSAPP_OPENED and self.sent else self.kind.label


def customer_key(customer_id: int | None, customer_name: str) -> str:
    return f"id:{customer_id}" if customer_id is not None else f"name:{name_key(customer_name)}"


@dataclass(frozen=True)
class OverdueInvoice:
    invoice_id: int
    invoice_number: str
    due_date: date
    outstanding_paise: int
    days_overdue: int


@dataclass(frozen=True)
class CollectionRow:
    customer_name: str
    customer_id: int | None
    bucket: int  # 3: over 60 days, 2: 31 to 60, 1: 1 to 30
    overdue_paise: int
    owed_paise: int  # everything still unpaid, overdue or not
    invoices: tuple[OverdueInvoice, ...]  # overdue invoices, oldest first
    last_payment: date | None
    last_followup: FollowUp | None
    promised_date: date | None  # from the most recent follow-up that recorded a promise
    promise_passed: bool

    @property
    def key(self) -> str:
        return customer_key(self.customer_id, self.customer_name)

    @property
    def bucket_label(self) -> str:
        return str(BUCKETS[self.bucket])

    @property
    def oldest(self) -> OverdueInvoice:
        return self.invoices[0]


def bucket_for(days_overdue: int) -> int:
    return 3 if days_overdue > 60 else 2 if days_overdue > 30 else 1


def _latest(followups: Iterable[FollowUp]) -> FollowUp | None:
    return max(followups, key=lambda f: (f.followup_date, f.id), default=None)


def collection_list(invoices: Sequence[InvoiceView], payments: dict[int, list[Payment]], followups: Sequence[FollowUp],
                    today: date) -> list[CollectionRow]:  # fmt: skip
    """Every customer with at least one overdue invoice, ranked by RANKING_RULE."""
    groups: dict[str, list[InvoiceView]] = {}
    for view in invoices:
        groups.setdefault(customer_key(view.invoice.customer_id, view.invoice.customer_name), []).append(view)
    by_customer: dict[str, list[FollowUp]] = {}
    for f in followups:
        by_customer.setdefault(customer_key(f.customer_id, f.customer_name), []).append(f)
    rows = []
    for key, views in groups.items():
        overdue = sorted((v for v in views if v.outstanding_paise > 0 and v.invoice.due_date < today),
                         key=lambda v: (v.invoice.due_date, v.invoice.invoice_number))  # fmt: skip
        if not overdue:
            continue
        items = tuple(OverdueInvoice(v.invoice.id, v.invoice.invoice_number, v.invoice.due_date, v.outstanding_paise,
                                     (today - v.invoice.due_date).days) for v in overdue)  # fmt: skip
        paid_dates = [p.payment_date for v in views for p in payments.get(v.invoice.id, [])]
        mine = by_customer.get(key, [])
        promise = _latest(f for f in mine if f.promised_date is not None)
        promised = promise.promised_date if promise else None
        first = views[0].invoice
        rows.append(CollectionRow(first.customer_name, first.customer_id, bucket_for(items[0].days_overdue),
                                  sum(i.outstanding_paise for i in items), sum(v.outstanding_paise for v in views), items,
                                  max(paid_dates, default=None), _latest(mine), promised,
                                  promised is not None and promised < today))  # fmt: skip
    return sorted(rows, key=lambda r: (-r.bucket, -r.overdue_paise, r.customer_name.lower()))


@dataclass(frozen=True)
class PaymentBehaviour:
    customer_name: str
    customer_id: int | None
    paid_invoices: int
    avg_days_late: Decimal | None  # exact (shown rounded by the caller); None: not enough history
    on_time_pct: Decimal | None

    @property
    def enough_history(self) -> bool:
        return self.paid_invoices >= MIN_PAID_INVOICES


def payment_behaviour(invoices: Sequence[InvoiceView], payments: dict[int, list[Payment]]) -> list[PaymentBehaviour]:
    """One entry per customer with invoices; figures only from fully paid invoices, and only with enough of them."""
    groups: dict[str, list[InvoiceView]] = {}
    for view in invoices:
        groups.setdefault(customer_key(view.invoice.customer_id, view.invoice.customer_name), []).append(view)
    out = []
    for views in groups.values():
        late = []
        for v in views:
            paid = payments.get(v.invoice.id, [])
            if v.invoice.amount_paise > 0 and v.outstanding_paise == 0 and paid:
                late.append(max(0, (max(p.payment_date for p in paid) - v.invoice.due_date).days))
        first = views[0].invoice
        if len(late) >= MIN_PAID_INVOICES:
            out.append(PaymentBehaviour(first.customer_name, first.customer_id, len(late),
                                        Decimal(sum(late)) / len(late),
                                        percent(sum(d == 0 for d in late), len(late))))  # fmt: skip
        else:
            out.append(PaymentBehaviour(first.customer_name, first.customer_id, len(late), None, None))
    return sorted(out, key=lambda b: (b.avg_days_late is None, -(b.avg_days_late or 0), b.customer_name.lower()))


def week_of(today: date) -> tuple[date, date]:
    """Monday to Sunday of the week containing `today`."""
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def promises_between(followups: Sequence[FollowUp], start: date, end: date) -> list[FollowUp]:
    """Follow-ups whose promised payment date falls between `start` and `end` (latest promise per customer)."""
    latest: dict[str, FollowUp] = {}
    for f in followups:
        if f.promised_date is None:
            continue
        key = customer_key(f.customer_id, f.customer_name)
        if key not in latest or (f.followup_date, f.id) > (latest[key].followup_date, latest[key].id):
            latest[key] = f
    return sorted((f for f in latest.values() if start <= f.promised_date <= end), key=lambda f: (f.promised_date, f.customer_name))


__all__ = ["BUCKETS", "MIN_PAID_INVOICES", "NOTE_MAX", "RANKING_RULE", "CollectionRow", "FollowUp", "FollowUpDraft",
           "FollowUpKind", "OverdueInvoice", "PaymentBehaviour", "bucket_for", "collection_list", "customer_key",
           "payment_behaviour", "promises_between", "week_of"]  # fmt: skip
