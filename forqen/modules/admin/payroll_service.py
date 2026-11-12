"""Payroll use cases: pay setup, attendance, advances, the monthly run, finalising and payments. Every method takes a
BusinessContext and checks permissions first.

Permissions. PAYROLL_VIEW (Owner, Accountant) to see pay, advances and payslips; PAYROLL_EDIT to change them. Attendance
carries no amounts: ADMIN_VIEW to see it, ADMIN_EDIT or PAYROLL_EDIT to mark it. The proration rule and accepting days not
marked as an assumption are for the Owner.

The activity log can be read by members who may not see pay, so its entries here never carry an amount or a reason. Payments
reach Finance through a port, and their descriptions never name the person (forqen/services/salary_payments.py).
"""

from __future__ import annotations

from forqen.i18n import tr


from forqen.i18n import lt

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.identity import Permission, Role
from forqen.models.money import format_inr, percent
from forqen.models.wording import count_noun
from forqen.services.auth import BusinessContext
from forqen.services.payroll_reader import AdvanceLine, PayrollOutlook, RegisterLine, SalaryDue
from forqen.services.salary_payments import NoSalaryPayments, SalaryPayments, SalaryTransaction

from .models import Staff
from .payroll import (
    ADVANCE_DESCRIPTION,
    DEFAULT_PRORATION,
    MAX_LABEL,
    NOT_MARKED,
    Advance,
    AdvanceDraft,
    Attendance,
    ItemKind,
    PayLine,
    PaySetup,
    PaySetupDraft,
    PayrollMonth,
    Proration,
    calculate_pay,
    month_end,
    month_key,
    month_label,
    month_start,
    next_month,
    pay_date,
    recovery_for,
    setup_on,
)
from .payroll_repository import PayrollRepository
from .repository import AdminRepository

LINK_WINDOW_DAYS = 15  # a salary may be paid up to this long after its month ends
ADVANCE_LINK_DAYS = 7  # how far an advance's date and its transaction may be apart
METHODS = (lt("admin.payroll_service.bank_transfer"), "UPI", lt("admin.payroll_service.cash"), lt("admin.payroll_service.cheque"))


# Attended days per marked working day: weekly offs and holidays are not working days.
ATTENDANCE_CREDIT = {Attendance.PRESENT: Decimal(1), Attendance.HALF_DAY: Decimal("0.5"), Attendance.ABSENT: Decimal(0),
                     Attendance.PAID_LEAVE: Decimal(0), Attendance.UNPAID_LEAVE: Decimal(0)}  # fmt: skip


@dataclass(frozen=True)
class AttendanceRow:
    staff_id: int
    name: str
    job_title: str
    status: Attendance | None
    weekly_off: bool  # a weekly off from the pay setup: unmarked, it counts as a weekly off, not as "not marked"
    locked: bool  # the month is finalised
    optional: bool = False  # not paid through payroll: they can be marked, but nothing is waiting for it

    @property
    def label(self) -> str:
        if self.status is not None:
            return self.status.label
        return Attendance.WEEKLY_OFF.label if self.weekly_off else NOT_MARKED


@dataclass(frozen=True)
class AdvanceBalance:
    staff_id: int
    name: str
    given_paise: int
    recovered_paise: int
    advances: tuple[Advance, ...]

    @property
    def balance_paise(self) -> int:
        return self.given_paise - self.recovered_paise


@dataclass(frozen=True)
class LinkSuggestion:
    transaction: SalaryTransaction
    staff_ids: tuple[int, ...]
    who: str

    @property
    def key(self) -> str:
        return f"{self.transaction.id}:{','.join(map(str, self.staff_ids))}"


class PayrollService:
    def __init__(self, clock: Callable[[], date] = date.today, salaries: SalaryPayments | None = None) -> None:
        self._clock = clock
        self.salaries: SalaryPayments = salaries or NoSalaryPayments()  # Finance's, plugged in by the app factory

    def today(self) -> date:
        return self._clock()

    @staticmethod
    def _repo(ctx: BusinessContext) -> PayrollRepository:
        return ctx.repository(PayrollRepository)

    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    @staticmethod
    def _refuse_sample(ctx: BusinessContext) -> None:
        if ctx.business.is_sample:
            raise ValidationError(tr("admin.payroll_service.this_is_a_sample_business_its"))

    @staticmethod
    def _require_owner(ctx: BusinessContext, what: str) -> None:
        if ctx.current_role() is not Role.OWNER:
            raise PermissionDeniedError(tr("admin.payroll_service.only_the_owner_can", what=what))

    @staticmethod
    def _staff(ctx: BusinessContext) -> list[Staff]:
        return ctx.repository(AdminRepository).staff()

    def _on_payroll(self, ctx: BusinessContext, staff_id: int) -> Staff:
        person = self._person(ctx, staff_id)
        if person.not_on_payroll:
            raise ValidationError(tr("admin.payroll_service.is_marked_as_not_paid_through", name=person.name))
        return person

    def _person(self, ctx: BusinessContext, staff_id: int) -> Staff:
        found = next((s for s in self._staff(ctx) if s.id == staff_id), None)
        if found is None:
            raise NotFoundError(tr("admin.payroll_service.staff_member_not_found"))
        return found

    # ------------------------------------------------------------------ settings

    def settings(self, ctx: BusinessContext) -> tuple[Proration, bool, int | None]:
        """(the proration rule, whether it is the default, the pay day). Shown on every payslip."""
        ctx.require(Permission.PAYROLL_VIEW)
        proration, pay_day = self._repo(ctx).settings()
        return proration or DEFAULT_PRORATION, proration is None, pay_day

    def save_settings(self, ctx: BusinessContext, proration: Proration | None, pay_day: int | None) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._require_owner(ctx, tr("admin.payroll_service.choose_how_salary_is_prorated"))
        self._refuse_sample(ctx)
        if pay_day is not None and not 1 <= pay_day <= 31:
            raise ValidationError(tr("admin.payroll_service.the_pay_day_must_be_between"))
        self._repo(ctx).save_settings(Proration(proration) if proration else None, pay_day)
        self._audit(ctx, "payroll.settings", f"Payroll settings: monthly salary prorated by {(proration or DEFAULT_PRORATION).label.lower()}"
                    f"{' (the default)' if proration is None else ''}.")  # fmt: skip

    # ------------------------------------------------------------------ pay setup

    def setups(self, ctx: BusinessContext, staff_id: int | None = None) -> list[PaySetup]:
        ctx.require(Permission.PAYROLL_VIEW)
        return [s for s in self._repo(ctx).setups() if staff_id is None or s.staff_id == staff_id]

    def save_setup(self, ctx: BusinessContext, draft: PaySetupDraft) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        draft = draft.validated()
        person = self._on_payroll(ctx, draft.staff_id)
        if (row := self._repo(ctx).month_row(month_key(draft.effective_from))) is not None and row["status"] == "finalised":
            raise ValidationError(tr("admin.payroll_service.is_finalised_reopen_it_or_start", effective_from=month_label(month_key(draft.effective_from))))
        self._repo(ctx).save_setup(draft)
        self._audit(ctx, "payroll.pay_set", f"Set the pay of {person.name} from {draft.effective_from:%d %b %Y}.")

    def is_set_up(self, ctx: BusinessContext) -> bool:
        return bool(self._repo(ctx).setups())

    def payroll_staff(self, ctx: BusinessContext) -> list[Staff]:
        """Active staff who are paid through payroll."""
        ctx.require(Permission.PAYROLL_VIEW)
        return [s for s in self._staff(ctx) if s.active and not s.not_on_payroll]

    # ------------------------------------------------------------------ attendance (no amounts)

    def attendance_sheet(self, ctx: BusinessContext, day: date) -> list[AttendanceRow]:
        ctx.require(Permission.ADMIN_VIEW)
        repo = self._repo(ctx)
        marks = repo.attendance(day, day)
        setups = self._by_staff(repo.setups())
        locked = self._is_finalised(repo, month_key(day))
        rows = []
        for s in self._staff(ctx):
            if s.active:
                current = setup_on(setups.get(s.id, []), day)
                rows.append(AttendanceRow(s.id, s.name, s.job_title, marks.get(s.id, {}).get(day), bool(current and day.weekday() in current.weekly_off), locked, s.not_on_payroll))
        return rows

    def mark(self, ctx: BusinessContext, staff_id: int, day: date, status: Attendance | None) -> None:
        """`status` None clears the mark: the day is "not marked" again."""
        ctx.require_any(Permission.ADMIN_EDIT, Permission.PAYROLL_EDIT, message=tr("admin.payroll_service.your_role_cannot_mark_attendance"))
        self._refuse_sample(ctx)
        if day > self.today():
            raise ValidationError(tr("admin.payroll_service.attendance_cannot_be_marked_for_a"))
        repo = self._repo(ctx)
        if self._is_finalised(repo, month_key(day)):
            raise ValidationError(tr("admin.payroll_service.is_finalised_reopen_it_to_change", day=month_label(month_key(day))))
        person = self._person(ctx, staff_id)
        repo.mark(staff_id, day, Attendance(status) if status else None, who=ctx.principal.user.display_name)
        self._audit(ctx, "payroll.attendance", f"Marked {person.name} {(Attendance(status).label if status else NOT_MARKED).lower()} on {day:%d %b %Y}.")

    def absences(self, ctx: BusinessContext, start: date, end: date) -> list[tuple[str, date, Attendance]]:
        """(name, day, status) for absent, half day and unpaid leave."""
        ctx.require(Permission.ADMIN_VIEW)
        names = {s.id: s.name for s in self._staff(ctx)}
        marks = self._repo(ctx).attendance(start, end)
        wanted = (Attendance.ABSENT, Attendance.HALF_DAY, Attendance.UNPAID_LEAVE)
        rows = [(names[s], d, a) for s, days in marks.items() if s in names for d, a in days.items() if a in wanted]
        return sorted(rows, key=lambda r: (r[1], r[0].lower()))

    def attendance_rate(self, ctx: BusinessContext, start: date, end: date) -> tuple[Decimal | None, int]:
        """(attended as a percentage of marked working days, marked working days). Weekly offs and holidays are not working days."""
        ctx.require(Permission.ADMIN_VIEW)
        worked, days = Decimal(0), 0
        for marks in self._repo(ctx).attendance(start, end).values():
            for status in marks.values():
                if status in ATTENDANCE_CREDIT:
                    worked += ATTENDANCE_CREDIT[status]
                    days += 1
        return percent(worked, days), days

    def attendance_by_person(self, ctx: BusinessContext, start: date, end: date) -> dict[int, tuple[Decimal, int]]:
        """Each person's (days attended, marked working days), by the same rule as attendance_rate (Team → People)."""
        ctx.require(Permission.ADMIN_VIEW)
        out: dict[int, tuple[Decimal, int]] = {}
        for staff_id, marks in self._repo(ctx).attendance(start, end).items():
            counted = [ATTENDANCE_CREDIT[s] for s in marks.values() if s in ATTENDANCE_CREDIT]
            out[staff_id] = (sum(counted, Decimal(0)), len(counted))
        return out

    # ------------------------------------------------------------------ advances

    def advance_balances(self, ctx: BusinessContext) -> list[AdvanceBalance]:
        ctx.require(Permission.PAYROLL_VIEW)
        return self._balances(ctx)

    def _balances(self, ctx: BusinessContext) -> list[AdvanceBalance]:
        repo = self._repo(ctx)
        recovered = repo.recovered_by_staff()
        names = {s.id: s.name for s in self._staff(ctx)}
        by_staff: dict[int, list[Advance]] = {}
        for a in repo.advances():
            by_staff.setdefault(a.staff_id, []).append(a)
        rows = [AdvanceBalance(s, names.get(s, "Former staff"), sum(a.amount_paise for a in given), recovered.get(s, 0), tuple(given))
                for s, given in by_staff.items()]  # fmt: skip
        return sorted(rows, key=lambda r: r.name.lower())

    def add_advance(self, ctx: BusinessContext, draft: AdvanceDraft, *, record_in_finance: bool = False) -> int:
        """`record_in_finance`: the cash paid also becomes a Salaries expense in Finance, described as a staff advance with no
        name in the description. Otherwise a matching transaction can be linked from the suggestions."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        draft = draft.validated()
        person = self._on_payroll(ctx, draft.staff_id)
        if draft.given_on > self.today():
            raise ValidationError(tr("admin.payroll_service.an_advance_cannot_be_dated_in"))
        advance_id = self._repo(ctx).add_advance(draft)
        self._audit(ctx, "payroll.advance_added", f"Recorded an advance to {person.name}.")
        if record_in_finance:
            self.record_advance_cash(ctx, advance_id)
        return advance_id

    def _advance(self, ctx: BusinessContext, advance_id: int) -> Advance:
        found = next((a for a in self._repo(ctx).advances() if a.id == advance_id), None)
        if found is None:
            raise NotFoundError(tr("admin.payroll_service.advance_not_found"))
        return found

    def record_advance_cash(self, ctx: BusinessContext, advance_id: int) -> int:
        """A Salaries expense in Finance for the cash paid, through the port."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        found = self._advance(ctx, advance_id)
        if found.txn_id is not None:
            raise ValidationError(tr("admin.payroll_service.the_cash_of_this_advance_is"))
        txn = self.salaries.record(ctx, day=found.given_on, amount_paise=found.amount_paise, description=ADVANCE_DESCRIPTION)
        self._repo(ctx).link_advance(advance_id, txn, created=True)
        self._audit(ctx, "payroll.advance_cash", "Recorded the cash of an advance in Finance.")
        return txn

    def advance_suggestions(self, ctx: BusinessContext) -> list[tuple[Advance, SalaryTransaction]]:
        """Transactions already in Finance that may be an advance's cash: same amount, within a few days. Never linked by itself."""
        ctx.require(Permission.PAYROLL_VIEW)
        repo = self._repo(ctx)
        taken = repo.linked_transactions()
        out = []
        for a in repo.advances():
            if a.txn_id is not None:
                continue
            rejected = repo.dismissed(f"advance:{a.id}")
            out += [(a, t) for t in self.salaries.candidates(ctx, a.given_on - timedelta(days=ADVANCE_LINK_DAYS), a.given_on + timedelta(days=ADVANCE_LINK_DAYS))
                    if t.amount_paise == a.amount_paise and t.id not in taken and t.id not in rejected]  # fmt: skip
        return out

    def link_advance(self, ctx: BusinessContext, advance_id: int, transaction_id: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        found, repo = self._advance(ctx, advance_id), self._repo(ctx)
        txn = self.salaries.known(ctx, transaction_id)
        if txn is None:
            raise NotFoundError(tr("admin.payroll_service.that_transaction_was_not_found"))
        if found.txn_id is not None or transaction_id in repo.linked_transactions():
            raise ValidationError(tr("admin.payroll_service.that_transaction_or_advance_is_already"))
        if txn.amount_paise != found.amount_paise:
            raise ValidationError(tr("admin.payroll_service.that_transaction_s_amount_is_not"))
        repo.link_advance(advance_id, transaction_id, created=False)
        self._audit(ctx, "payroll.advance_linked", "Linked a Finance transaction to an advance.")

    def reject_advance_link(self, ctx: BusinessContext, advance_id: int, transaction_id: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        self._repo(ctx).dismiss(f"advance:{self._advance(ctx, advance_id).id}", transaction_id)

    def delete_advance(self, ctx: BusinessContext, advance_id: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        repo = self._repo(ctx)
        found = next((a for a in repo.advances() if a.id == advance_id), None)
        if found is None:
            raise NotFoundError(tr("admin.payroll_service.advance_not_found"))
        given = [a for a in repo.advances() if a.staff_id == found.staff_id and a.id != advance_id]
        if sum(a.amount_paise for a in given) < repo.recovered_by_staff().get(found.staff_id, 0):
            raise ValidationError(tr("admin.payroll_service.part_of_this_advance_has_been"))
        repo.delete_advance(advance_id)
        if found.txn_id is not None and found.created_txn:
            self.salaries.remove(ctx, found.txn_id)
        self._audit(ctx, "payroll.advance_deleted", f"Deleted an advance to {self._person(ctx, found.staff_id).name}.")

    # ------------------------------------------------------------------ the month

    @staticmethod
    def _by_staff(setups: Iterable[PaySetup]) -> dict[int, list[PaySetup]]:
        out: dict[int, list[PaySetup]] = {}
        for s in setups:
            out.setdefault(s.staff_id, []).append(s)
        return out

    @staticmethod
    def _is_finalised(repo: PayrollRepository, month: str) -> bool:
        row = repo.month_row(month)
        return row is not None and row["status"] == "finalised"

    def month(self, ctx: BusinessContext, month: str) -> PayrollMonth:
        ctx.require(Permission.PAYROLL_VIEW)
        return self._month(ctx, month)

    def _month(self, ctx: BusinessContext, month: str) -> PayrollMonth:
        repo = self._repo(ctx)
        month_start(month)
        setting, _ = repo.settings()
        row = repo.month_row(month)
        if row is not None and row["status"] == "finalised":
            used = Proration(row["proration"])
            return PayrollMonth(month, True, used, False, tuple(repo.lines(month)), row["assumption"])
        proration = setting or DEFAULT_PRORATION
        setups = self._by_staff(repo.setups())
        marks = repo.attendance(month_start(month), month_end(month))
        items = repo.items(month)
        recovered = repo.recovered_by_staff(except_month=month)
        advances: dict[int, list[Advance]] = {}
        for a in repo.advances():
            advances.setdefault(a.staff_id, []).append(a)
        lines, missing = [], []
        for s in self._staff(ctx):
            if s.not_on_payroll or (not s.active and not marks.get(s.id)):
                continue
            calc = calculate_pay(setups.get(s.id, []), month, marks.get(s.id, {}), s.joined_on, proration, active=s.active, today=self.today())
            if calc is None:
                if s.active:
                    missing.append(s.name)
                continue
            own = tuple(items.get(s.id, ()))
            add = sum(i.amount_paise for i in own if i.kind is ItemKind.ADDITION)
            cut = sum(i.amount_paise for i in own if i.kind is ItemKind.DEDUCTION)
            taken, left = recovery_for(advances.get(s.id, []), recovered.get(s.id, 0), month, calc.gross_paise, add, cut)
            lines.append(PayLine(s.id, s.name, s.job_title, calc.pay_type, calc.rate_paise, calc.paid_days, calc.gross_paise, own, taken, left, calc.unmarked))
        accepted, assumption = frozenset(), ""
        if row is not None and row["assumption"]:
            accepted = frozenset((s, date.fromisoformat(d)) for s, d in json.loads(row["accepted_days"]))
            assumption = row["assumption"]
        return PayrollMonth(month, False, proration, setting is None, tuple(lines), assumption, accepted, tuple(missing))

    def add_item(self, ctx: BusinessContext, month: str, staff_id: int, kind: ItemKind, label: str, amount_paise: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        self._open_month(ctx, month)
        person = self._person(ctx, staff_id)
        label = " ".join(str(label or "").split())
        if not label or len(label) > MAX_LABEL:
            raise ValidationError(tr("admin.payroll_service.give_it_a_label_of_at", MAX_LABEL=MAX_LABEL))
        if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise <= 0:
            raise ValidationError(tr("admin.payroll_service.enter_an_amount_of_more_than"))
        self._repo(ctx).add_item(month, staff_id, ItemKind(kind), label, amount_paise)
        self._audit(ctx, "payroll.item_added", f"Added {'an addition' if ItemKind(kind) is ItemKind.ADDITION else 'a deduction'} for {person.name}, {month_label(month)}.")

    def delete_item(self, ctx: BusinessContext, month: str, item_id: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        self._open_month(ctx, month)
        if not self._repo(ctx).delete_item(item_id, month):
            raise NotFoundError(tr("admin.payroll_service.that_addition_or_deduction_was_not"))
        self._audit(ctx, "payroll.item_deleted", f"Deleted an addition or deduction for {month_label(month)}.")

    def _open_month(self, ctx: BusinessContext, month: str) -> None:
        if self._is_finalised(self._repo(ctx), month):
            raise ValidationError(tr("admin.payroll_service.is_finalised_reopen_it_to_change_2", month=month_label(month)))

    def accept_unmarked(self, ctx: BusinessContext, month: str) -> str:
        """The Owner accepts every day still not marked, as a stated assumption: they count as paid."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._require_owner(ctx, tr("admin.payroll_service.accept_days_not_marked_as_an"))
        self._refuse_sample(ctx)
        self._open_month(ctx, month)
        current = self._month(ctx, month)
        days = [(x.staff_id, d) for x in current.lines for d in x.unmarked]
        if not days:
            raise ValidationError(tr("admin.payroll_service.every_day_is_marked_so_there"))
        assumption = (tr("admin.payroll_service.not_marked_counted_as_paid_an", days=count_noun(len(days), 'day'), display_name=ctx.principal.user.display_name, today=self.today()))  # fmt: skip
        self._repo(ctx).accept_unmarked(month, days, assumption)
        self._audit(ctx, "payroll.unmarked_accepted", f"{month_label(month)}: {assumption}")
        return assumption

    def finalise(self, ctx: BusinessContext, month: str) -> None:
        """Locks the month's figures. Changing them needs an explicit reopen."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        self._open_month(ctx, month)
        if month_start(month) > self.today():
            raise ValidationError(tr("admin.payroll_service.a_month_that_has_not_started"))
        current = self._month(ctx, month)
        if not current.lines:
            raise ValidationError(tr("admin.payroll_service.no_one_has_pay_set_up"))
        if current.blocking:
            raise ValidationError(tr("admin.payroll_service.not_marked_mark_them_or_have", blocking=count_noun(len(current.blocking), 'day')))
        if negative := [x.staff_name for x in current.lines if x.net_paise < 0]:
            raise ValidationError(tr("admin.payroll_service.deductions_are_more_than_the_pay", negative=', '.join(negative)))
        assumption = current.assumption
        if month_end(month) > self.today():
            assumption = tr("admin.payroll_service.finalised_on_the_days_after_it", assumption=assumption, today=self.today()).strip()
        self._repo(ctx).finalise(month, current.proration, current.lines, assumption, ctx.principal.user.display_name)
        self._audit(ctx, "payroll.finalised", f"Finalised payroll for {month_label(month)} ({count_noun(len(current.lines), 'person', 'people')}).")

    def reopen(self, ctx: BusinessContext, month: str) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        repo = self._repo(ctx)
        if not self._is_finalised(repo, month):
            raise ValidationError(tr("admin.payroll_service.is_not_finalised", month=month_label(month)))
        if any(x.payments for x in repo.lines(month)):
            raise ValidationError(tr("admin.payroll_service.payments_are_recorded_for_this_month"))
        if later := [r["month"] for r in repo.month_rows() if r["month"] > month and r["status"] == "finalised"]:
            raise ValidationError(tr("admin.payroll_service.is_finalised_and_its_advance_balances", later=month_label(later[-1])))
        repo.reopen(month)
        self._audit(ctx, "payroll.reopened", f"Reopened payroll for {month_label(month)}.")

    # ------------------------------------------------------------------ payments

    def _payment_lines(self, ctx: BusinessContext, month: str, staff_ids: Sequence[int] | None) -> list[PayLine]:
        repo = self._repo(ctx)
        if not self._is_finalised(repo, month):
            raise ValidationError(tr("admin.payroll_service.finalise_before_recording_its_payment", month=month_label(month)))
        lines = [x for x in repo.lines(month) if x.unpaid_paise > 0 and (staff_ids is None or x.staff_id in staff_ids)]
        if not lines:
            raise ValidationError(tr("admin.payroll_service.nothing_is_left_to_pay_for"))
        return lines

    def suggestions(self, ctx: BusinessContext, month: str) -> list[LinkSuggestion]:
        """Salary transactions already in Finance that match what is unpaid: for the whole month, or for one person. Offered
        for the owner to accept or reject; never linked automatically."""
        ctx.require(Permission.PAYROLL_VIEW)
        repo = self._repo(ctx)
        if not self._is_finalised(repo, month):
            return []
        unpaid = [x for x in repo.lines(month) if x.unpaid_paise > 0]
        taken, rejected = repo.linked_transactions(), repo.dismissed(month)
        total = sum(x.unpaid_paise for x in unpaid)
        out = []
        for t in self.salaries.candidates(ctx, month_start(month), month_end(month) + timedelta(days=LINK_WINDOW_DAYS)):
            if t.id in taken or t.id in rejected:
                continue
            if len(unpaid) > 1 and t.amount_paise == total:
                out.append(LinkSuggestion(t, tuple(x.staff_id for x in unpaid), "everyone"))
                continue
            out += [LinkSuggestion(t, (x.staff_id,), x.staff_name) for x in unpaid if x.unpaid_paise == t.amount_paise]
        return out

    def record_payment(self, ctx: BusinessContext, month: str, *, staff_ids: Sequence[int] | None = None, day: date | None = None, method: str = METHODS[0],
                       ignore_matches: bool = False) -> list[int]:  # fmt: skip
        """Creates a Finance expense in the Salaries category through the port: one for everyone chosen together, or one for
        one person. Refused while a matching transaction is waiting to be linked, so a salary is never counted twice."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        when = day or self.today()
        if when > self.today():
            raise ValidationError(tr("admin.payroll_service.a_payment_cannot_be_dated_in"))
        if method not in METHODS:
            raise ValidationError(tr("admin.payroll_service.choose_how_it_was_paid"))
        lines = self._payment_lines(ctx, month, staff_ids)
        chosen = {x.staff_id for x in lines}
        if not ignore_matches and any(set(s.staff_ids) & chosen for s in self.suggestions(ctx, month)):
            raise ValidationError(tr("admin.payroll_service.finance_already_has_a_salary_transaction"))
        who = "everyone" if staff_ids is None else count_noun(len(lines), "person", "people")
        description = tr("admin.payroll_service.salary_payroll", month=month_label(month), who=who)
        amount = sum(x.unpaid_paise for x in lines)
        txn = self.salaries.record(ctx, day=when, amount_paise=amount, description=description)
        try:
            self._repo(ctx).add_payments([(x.id, txn, x.unpaid_paise, when, method, True) for x in lines])
        except Exception:
            self.salaries.remove(ctx, txn)  # never a payment in Finance that payroll does not know about
            raise
        self._audit(ctx, "payroll.paid", f"Recorded the payment of {month_label(month)} salaries for {who} in Finance.")
        return [txn]

    def accept_link(self, ctx: BusinessContext, month: str, transaction_id: int, staff_ids: Sequence[int], method: str = METHODS[0]) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        lines = self._payment_lines(ctx, month, staff_ids)
        repo = self._repo(ctx)
        found = self.salaries.known(ctx, transaction_id)
        if found is None:
            raise NotFoundError(tr("admin.payroll_service.that_transaction_was_not_found"))
        if transaction_id in repo.linked_transactions():
            raise ValidationError(tr("admin.payroll_service.that_transaction_is_already_linked_to"))
        if found.amount_paise != sum(x.unpaid_paise for x in lines):
            raise ValidationError(tr("admin.payroll_service.that_transaction_s_amount_is_not_2"))
        repo.add_payments([(x.id, transaction_id, x.unpaid_paise, found.day, method, False) for x in lines])
        self._audit(ctx, "payroll.linked", f"Linked a Finance transaction to {month_label(month)} salaries.")

    def reject_link(self, ctx: BusinessContext, month: str, transaction_id: int) -> None:
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        self._repo(ctx).dismiss(month, transaction_id)
        self._audit(ctx, "payroll.link_rejected", f"Said a Finance transaction is not {month_label(month)} salaries.")

    def remove_payment(self, ctx: BusinessContext, month: str, transaction_id: int) -> None:
        """Undoes a payment: a transaction payroll created is deleted from Finance; a linked one stays, only the link goes."""
        ctx.require(Permission.PAYROLL_EDIT)
        self._refuse_sample(ctx)
        repo = self._repo(ctx)
        pays = [p for x in repo.lines(month) for p in x.payments if p.txn_id == transaction_id]
        if not pays:
            raise NotFoundError(tr("admin.payroll_service.that_payment_was_not_found_in"))
        repo.delete_payment_of_transaction(transaction_id)
        if pays[0].created_txn:
            self.salaries.remove(ctx, transaction_id)
        self._audit(ctx, "payroll.payment_removed", f"Removed a payment of {month_label(month)} salaries.")

    # ------------------------------------------------------------------ for Finance, through the port

    def outlook(self, ctx: BusinessContext, start: date, end: date) -> PayrollOutlook:
        """Monthly totals only, for the cash forecast of anyone who may view Finance."""
        ctx.require(Permission.FINANCE_VIEW)
        repo = self._repo(ctx)
        setups = repo.setups()
        if not setups:
            return PayrollOutlook(False)
        _, pay_day = repo.settings()
        staff = self._staff(ctx)
        by_staff = self._by_staff(setups)
        advances: dict[int, list[Advance]] = {}
        for a in repo.advances():
            advances.setdefault(a.staff_id, []).append(a)
        recovered = dict(repo.recovered_by_staff())
        proration = repo.settings()[0] or DEFAULT_PRORATION
        due, months, month = [], set(), month_key(start)
        last = month_key(end)
        while month <= last:
            months.add(month)
            day = pay_date(month, pay_day)
            if self._is_finalised(repo, month):
                amount, source = sum(x.unpaid_paise for x in repo.lines(month)), "finalised"
            else:
                amount, source = 0, "projected"
                linked = repo.linked_transactions()
                paid_elsewhere = day < start and any(t.id not in linked for t in self.salaries.candidates(ctx, month_start(month), start))
                for s in staff:
                    if not s.active or s.not_on_payroll:
                        continue
                    calc = calculate_pay(by_staff.get(s.id, []), month, {}, s.joined_on, proration)
                    if calc is None:
                        continue
                    items = repo.items(month).get(s.id, [])
                    add = sum(i.amount_paise for i in items if i.kind is ItemKind.ADDITION)
                    cut = sum(i.amount_paise for i in items if i.kind is ItemKind.DEDUCTION)
                    taken, _ = recovery_for(advances.get(s.id, []), recovered.get(s.id, 0), month, calc.gross_paise, add, cut)
                    recovered[s.id] = recovered.get(s.id, 0) + taken
                    amount += calc.gross_paise + add - cut - taken
                if paid_elsewhere:
                    amount = 0
            when = max(day, start)
            if amount > 0 and when <= end:
                due.append(SalaryDue(when, amount, month, source))
            month = next_month(month)
        return PayrollOutlook(True, tuple(due), frozenset(months), frozenset(repo.linked_transactions()))

    def register(self, ctx: BusinessContext, start: date, end: date) -> tuple[RegisterLine, ...] | None:
        if not ctx.can(Permission.PAYROLL_VIEW):
            return None
        repo = self._repo(ctx)
        if not repo.setups():
            return None
        rows = []
        for month, x in repo.lines_in_months(month_key(start), month_key(end)):
            paid = max((p.paid_on for p in x.payments), default=None)
            rows.append(RegisterLine(month, x.staff_name, x.paid_days, x.gross_paise, x.additions_paise, x.deductions_paise, x.advance_recovered_paise, x.net_paise, paid))
        return tuple(rows)

    def advances_given(self, ctx: BusinessContext, start: date, end: date) -> tuple[AdvanceLine, ...]:
        if not ctx.can(Permission.PAYROLL_VIEW):
            return ()
        names = {s.id: s.name for s in self._staff(ctx)}
        return tuple(AdvanceLine(names.get(a.staff_id, "Former staff"), a.given_on, a.amount_paise, a.txn_id is not None)
                     for a in self._repo(ctx).advances() if start <= a.given_on <= end)  # fmt: skip

    # ------------------------------------------------------------------ alerts

    def salaries_due_within(self, ctx: BusinessContext, days: int) -> tuple[int, date] | None:
        """(the total, the first date) of salaries due from today within `days` days."""
        today = self.today()
        found = [d for d in self.outlook(ctx, today, today + timedelta(days=days)).due if d.amount_paise > 0]
        return (sum(d.amount_paise for d in found), min(d.day for d in found)) if found else None

    def yesterday_unmarked(self, ctx: BusinessContext) -> tuple[date, int] | None:
        """(yesterday, how many active staff are not marked), once attendance or payroll is in use."""
        repo = self._repo(ctx)
        if not repo.setups() and not repo.has_attendance():
            return None
        day = self.today() - timedelta(days=1)
        missing = sum(1 for r in self.attendance_sheet(ctx, day) if r.status is None and not r.weekly_off and not r.locked and not r.optional)
        return (day, missing) if missing else None

    def stale_advances(self, ctx: BusinessContext, months: int = 3) -> list[AdvanceBalance]:
        """Balances where nothing has been recovered for three months or more, counted from the advance or the last recovery."""
        today, repo = self.today(), self._repo(ctx)
        out = []
        family = {s.id for s in self._staff(ctx) if s.not_on_payroll}
        for b in self._balances(ctx):
            if b.balance_paise <= 0 or b.staff_id in family:
                continue
            last = repo.last_recovery_month(b.staff_id)
            since = max([a.given_on for a in b.advances] + ([month_end(last)] if last else []))
            if (today.year - since.year) * 12 + today.month - since.month > months or (
                    (today.year - since.year) * 12 + today.month - since.month == months and today.day >= since.day):  # fmt: skip
                out.append(b)
        return out

    # ------------------------------------------------------------------ sample businesses

    def insert_demo(self, ctx: BusinessContext, setups: Sequence[PaySetupDraft], attendance: Sequence[tuple[int, date, Attendance]],
                    advances: Sequence[tuple[AdvanceDraft, int | None]], months: dict[str, Sequence[SalaryTransaction]], pay_day: int) -> int:  # fmt: skip
        """DEMO DATA for a sample business. Each month comes to exactly its salary transactions, which are linked to it: a day's
        pay lost to an absence is made up by an extra shift, and what is left over (a festival bonus) is shared by pay."""
        ctx.require(Permission.PAYROLL_EDIT)
        repo = self._repo(ctx)
        repo.save_settings(None, pay_day, is_demo=True)
        for draft in setups:
            repo.save_setup(draft.validated(), is_demo=True)
        repo.mark_many(attendance, is_demo=True)
        for draft, txn in advances:
            advance_id = repo.add_advance(draft.validated(), is_demo=True)
            if txn is not None:
                repo.link_advance(advance_id, txn, created=False)
        for month in sorted(months):
            target = sum(t.amount_paise for t in months[month])
            for x in self._month(ctx, month).lines:
                if (short := x.rate_paise - x.gross_paise) > 0:
                    repo.add_item(month, x.staff_id, ItemKind.ADDITION, tr("admin.payroll_service.extra_shifts_covered"), short, is_demo=True)
            lines = self._month(ctx, month).lines
            left = target - sum(x.net_paise for x in lines)
            if left < 0:
                raise ValidationError(tr("admin.payroll_service.the_sample_s_pay_for_is", month=month))
            if left:
                bonus = tr("admin.payroll_service.festival_bonus") if any("bonus" in t.description.lower() for t in months[month]) else tr("admin.payroll_service.extra_pay")
                whole = sum(x.rate_paise for x in lines)
                parts = [left * x.rate_paise // whole for x in lines]
                parts[0] += left - sum(parts)
                for x, part in zip(lines, parts, strict=True):
                    if part:
                        repo.add_item(month, x.staff_id, ItemKind.ADDITION, bonus, part, is_demo=True)
            current = self._month(ctx, month)
            assumption = tr("admin.payroll_service.not_marked_counted_as_paid", unmarked=count_noun(len(current.unmarked), 'day')) if current.unmarked else ""
            repo.finalise(month, current.proration, current.lines, assumption, tr("admin.payroll_service.demo_data"), is_demo=True)
            payments, queue = [], [[t, t.amount_paise] for t in sorted(months[month], key=lambda t: (-t.amount_paise, t.id))]
            for x in repo.lines(month):
                owed = x.net_paise
                for slot in queue:
                    taken = min(owed, slot[1])
                    if taken:
                        payments.append((x.id, slot[0].id, taken, slot[0].day, tr("admin.payroll_service.bank_transfer"), False))
                        slot[1] -= taken
                        owed -= taken
            repo.add_payments(payments, is_demo=True)
        return len(attendance)

    # ------------------------------------------------------------------ the assistant: individual figures stay local

    def private_values(self, ctx: BusinessContext) -> list[str]:
        """Free text that must never reach an AI provider: advance reasons and bank or UPI details."""
        repo = self._repo(ctx)
        return [t for t in ([a.reason for a in repo.advances()] + [s.payment_details for s in repo.setups()]) if t]

    def private_amounts(self, ctx: BusinessContext) -> list[str]:
        """Individual pay and advance balances, as written in answers: removed from conversation history before an AI sees it."""
        repo = self._repo(ctx)
        amounts = {s.amount_paise for s in repo.setups()} | {a.amount_paise for a in repo.advances()} | {b.balance_paise for b in self._balances(ctx)}
        for x in repo.lines():
            amounts |= {x.gross_paise, x.net_paise, x.advance_balance_paise, x.advance_recovered_paise}
        out = []
        for paise in sorted(a for a in amounts if a > 0):
            out += [format_inr(paise), format_inr(paise, decimals=2)]
        return out


__all__ = ["METHODS", "AdvanceBalance", "AttendanceRow", "LinkSuggestion", "PayrollService"]
