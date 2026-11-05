"""Supplier bills and payables: what the business owes, to whom and by when. Models and pure calculations.

A bill is paid only by real payments: a payment recorded by hand on the bill, or a link to a Finance expense
transaction (the money that actually left). A transaction can be linked to bills only up to its own amount, so the
same money is never counted twice. Status is never stored: paid, part paid, unpaid or overdue follow from the bill's
amount, its payments and today's date. Bills are not expenses: profit still comes from transactions only, so adding
bills never changes revenue, expenses or profit.
"""

from __future__ import annotations

from forqen.i18n import reads_any_language, tr

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.models.gst import normalise_gstin
from forqen.models.money import format_inr
from forqen.models.parties import clean_name, name_key

NOTES_MAX = 500
NUMBER_MAX = 60
DEFAULT_CREDIT_DAYS = 30  # suggested when the supplier has no credit days of its own
MAX_ROUND_OFF_PAISE = 100


def signed_paise(text: object) -> int | None:
    """An amount that may be negative, such as a round off, in paise. None when empty. ValueError for anything else."""
    cleaned = str(text if text is not None else "").replace(",", "").replace("₹", "").replace("Rs.", "").replace("−", "-").replace(" ", "").strip()
    if not cleaned:
        return None
    try:
        rupees = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(cleaned) from None
    if not rupees.is_finite() or rupees * 100 != (rupees * 100).to_integral_value():
        raise ValueError(cleaned)
    return int(rupees * 100)


class BillCategory(StrEnum):
    STOCK_PURCHASES = "stock_purchases"
    RENT = "rent"
    UTILITIES = "utilities"
    TRANSPORT = "transport"
    SERVICES = "services"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {"stock_purchases": tr("finance.bills.stock_purchases"), "rent": tr("finance.bills.rent"), "utilities": tr("finance.bills.utilities"), "transport": tr("finance.bills.transport"),
                "services": tr("finance.bills.services"), "other": tr("finance.bills.other")}[self.value]  # fmt: skip

    @classmethod
    @reads_any_language
    def parse(cls, text: object) -> BillCategory | None:
        key = " ".join(str(text or "").lower().replace("_", " ").split())
        if not key:
            return cls.OTHER
        aliases = {"stock": cls.STOCK_PURCHASES, "stock purchase": cls.STOCK_PURCHASES, "purchases": cls.STOCK_PURCHASES,
                   "electricity": cls.UTILITIES, "gas": cls.UTILITIES, "water": cls.UTILITIES, "freight": cls.TRANSPORT}  # fmt: skip
        return next((c for c in cls if key in (c.value.replace("_", " "), c.label.lower())), aliases.get(key))


class BillStatus(StrEnum):
    UNPAID = "unpaid"
    PART_PAID = "part_paid"
    PAID = "paid"
    OVERDUE = "overdue"

    @property
    def label(self) -> str:
        return {"unpaid": tr("finance.bills.unpaid"), "part_paid": tr("finance.bills.part_paid"), "paid": tr("finance.bills.paid"), "overdue": tr("finance.bills.overdue")}[self.value]


@dataclass(frozen=True)
class BillDraft:
    supplier_name: str
    bill_number: str
    bill_date: date
    due_date: date
    amount_paise: int
    category: BillCategory = BillCategory.OTHER
    notes: str = ""  # free text: never sent to an AI provider
    # Optional GST (Phase 6.1). Taxable value None = tax not recorded (never read as zero tax); when given, CGST, SGST
    # and IGST default to zero and taxable + CGST + SGST + IGST + round off must equal the amount.
    supplier_gstin: str = ""
    taxable_paise: int | None = None
    cgst_paise: int | None = None
    sgst_paise: int | None = None
    igst_paise: int | None = None
    round_off_paise: int = 0  # between −₹1 and +₹1, as printed

    def _validated_tax(self, errors: list[str]) -> tuple[int | None, int | None, int | None, int | None]:
        taxes = (self.cgst_paise, self.sgst_paise, self.igst_paise)
        if not isinstance(self.round_off_paise, int) or isinstance(self.round_off_paise, bool) or abs(self.round_off_paise) > MAX_ROUND_OFF_PAISE:
            errors.append(tr("finance.bills.round_off_must_be_between_1"))
            return None, None, None, None
        if self.taxable_paise is None:
            if any(t for t in taxes) or self.round_off_paise:
                errors.append(tr("finance.bills.enter_the_taxable_value_as_well"))
            return None, None, None, None
        values = (self.taxable_paise, *(t or 0 for t in taxes))
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in values):
            errors.append(tr("finance.bills.taxable_value_and_gst_amounts_cannot"))
            return None, None, None, None
        taxable, cgst, sgst, igst = values
        if igst and (cgst or sgst):
            errors.append(tr("finance.bills.a_bill_has_either_cgst_and"))
        if isinstance(self.amount_paise, int) and taxable + cgst + sgst + igst + self.round_off_paise != self.amount_paise:
            difference = self.amount_paise - (taxable + cgst + sgst + igst + self.round_off_paise)
            errors.append(tr("finance.bills.taxable_value_plus_gst_plus_round", amount_paise=format_inr(self.amount_paise, decimals=2), difference=format_inr(abs(difference), decimals=2), value=tr("finance.bills.short") if difference > 0 else tr("finance.bills.over")))
        return taxable, cgst, sgst, igst

    def validated(self, today: date) -> BillDraft:
        supplier = clean_name(self.supplier_name)
        number = " ".join((self.bill_number or "").split())
        errors = []
        if not supplier:
            errors.append(tr("finance.bills.supplier_is_required"))
        if not number:
            errors.append(tr("finance.bills.bill_number_is_required"))
        elif len(number) > NUMBER_MAX:
            errors.append(tr("finance.bills.bill_number_can_be_at_most", NUMBER_MAX=NUMBER_MAX))
        if not isinstance(self.bill_date, date) or not isinstance(self.due_date, date):
            errors.append(tr("finance.bills.bill_date_and_due_date_are"))
        else:
            if self.bill_date > today:
                errors.append(tr("finance.bills.the_bill_date_cannot_be_in"))
            if self.due_date < self.bill_date:
                errors.append(tr("finance.bills.the_due_date_cannot_be_before"))
        if not isinstance(self.amount_paise, int) or isinstance(self.amount_paise, bool) or self.amount_paise <= 0:
            errors.append(tr("finance.bills.amount_must_be_more_than_zero"))
        notes = (self.notes or "").strip()
        if len(notes) > NOTES_MAX:
            errors.append(tr("finance.bills.notes_can_be_at_most_characters", NOTES_MAX=NOTES_MAX))
        try:
            gstin = normalise_gstin(self.supplier_gstin)
        except ValidationError as exc:
            errors.append(tr("finance.bills.supplier_gstin_2", user_message=exc.user_message))
            gstin = ""
        taxable, cgst, sgst, igst = self._validated_tax(errors)
        if errors:
            raise ValidationError(" ".join(errors))
        return BillDraft(supplier, number, self.bill_date, self.due_date, self.amount_paise, BillCategory(self.category), notes,
                         gstin, taxable, cgst, sgst, igst, self.round_off_paise)


@dataclass(frozen=True)
class Bill:
    id: int
    supplier_id: int | None
    supplier_name: str
    bill_number: str
    bill_date: date
    due_date: date
    amount_paise: int
    category: BillCategory
    notes: str
    purchase_id: int | None
    source: str
    is_demo: bool
    supplier_gstin: str = ""
    taxable_paise: int | None = None  # None: tax not recorded
    cgst_paise: int | None = None
    sgst_paise: int | None = None
    igst_paise: int | None = None
    round_off_paise: int = 0
    opening: bool = False  # brought forward from Tally: owed from before the period, never this period's purchase

    @property
    def tax_recorded(self) -> bool:
        return self.taxable_paise is not None


@dataclass(frozen=True)
class BillPayment:
    id: int
    bill_id: int
    payment_date: date
    amount_paise: int
    note: str
    transaction_id: int | None


@dataclass(frozen=True)
class BillView:
    bill: Bill
    paid_paise: int
    outstanding_paise: int
    status: BillStatus
    days_overdue: int
    last_paid: date | None


def bill_view(bill: Bill, payments: Sequence[BillPayment], today: date) -> BillView:
    paid = sum(p.amount_paise for p in payments)
    outstanding = max(bill.amount_paise - paid, 0)
    if outstanding == 0:
        status, overdue = BillStatus.PAID, 0
    elif bill.due_date < today:
        status, overdue = BillStatus.OVERDUE, (today - bill.due_date).days
    elif paid:
        status, overdue = BillStatus.PART_PAID, 0
    else:
        status, overdue = BillStatus.UNPAID, 0
    return BillView(bill, paid, outstanding, status, overdue, max((p.payment_date for p in payments), default=None))


def suggested_due_date(bill_date: date, credit_days: int | None) -> date:
    """The bill date plus the supplier's credit days (or DEFAULT_CREDIT_DAYS when it has none)."""
    return bill_date + timedelta(days=DEFAULT_CREDIT_DAYS if credit_days is None else credit_days)


@dataclass(frozen=True)
class SupplierOwed:
    supplier_name: str
    owed_paise: int
    overdue_paise: int
    bills: tuple[BillView, ...]  # unpaid bills, oldest due date first

    @property
    def oldest_due(self) -> date:
        return self.bills[0].bill.due_date


@dataclass(frozen=True)
class PayablesSummary:
    owed_paise: int
    overdue_paise: int
    due_this_week_paise: int  # due from today to Sunday (not yet overdue)
    due_next_30_days_paise: int  # due from today to 30 days from today (not yet overdue)
    open_bills: int
    overdue_bills: int
    by_supplier: tuple[SupplierOwed, ...]  # oldest due date first


def payables_summary(views: Sequence[BillView], today: date) -> PayablesSummary:
    open_views = [v for v in views if v.outstanding_paise > 0]
    week_end = today + timedelta(days=6 - today.weekday())
    groups: dict[str, list[BillView]] = {}
    for v in sorted(open_views, key=lambda v: (v.bill.due_date, v.bill.bill_number)):
        groups.setdefault(name_key(v.bill.supplier_name), []).append(v)
    suppliers = tuple(SupplierOwed(g[0].bill.supplier_name, sum(v.outstanding_paise for v in g),
                                   sum(v.outstanding_paise for v in g if v.status is BillStatus.OVERDUE), tuple(g))
                      for g in groups.values())  # fmt: skip
    not_overdue = [v for v in open_views if v.bill.due_date >= today]
    return PayablesSummary(
        sum(v.outstanding_paise for v in open_views),
        sum(v.outstanding_paise for v in open_views if v.status is BillStatus.OVERDUE),
        sum(v.outstanding_paise for v in not_overdue if v.bill.due_date <= week_end),
        sum(v.outstanding_paise for v in not_overdue if v.bill.due_date <= today + timedelta(days=30)),
        len(open_views), sum(v.status is BillStatus.OVERDUE for v in open_views),
        tuple(sorted(suppliers, key=lambda s: (s.oldest_due, s.supplier_name.lower()))),
    )  # fmt: skip


__all__ = ["DEFAULT_CREDIT_DAYS", "NOTES_MAX", "Bill", "BillCategory", "BillDraft", "BillPayment", "BillStatus", "BillView",
           "PayablesSummary", "SupplierOwed", "bill_view", "payables_summary", "suggested_due_date"]  # fmt: skip
