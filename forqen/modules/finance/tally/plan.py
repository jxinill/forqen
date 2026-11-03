"""What a Tally file would become, worked out without writing anything: ledger roles, then one plan per voucher.

The dry run shows this plan and the import carries out the same plan, so the two cannot disagree. Nothing here reads or writes the database:
what Forqen already holds comes in as `Existing`. Journals are never guessed: one is imported only with the owner's explicit choice.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import copy
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.models.parties import name_key

from ..bills import DEFAULT_CREDIT_DAYS, MAX_ROUND_OFF_PAISE, BillCategory, BillDraft
from ..models import InvoiceDraft, TransactionDraft, TransactionType, normalise_key
from .parser import Entry, Item, TallyFile, Voucher


class Base(StrEnum):
    SALES = "Sales"
    PURCHASE = "Purchase"
    RECEIPT = "Receipt"
    PAYMENT = "Payment"
    CONTRA = "Contra"
    JOURNAL = "Journal"
    CREDIT_NOTE = "Credit Note"
    DEBIT_NOTE = "Debit Note"
    OPENING = "Opening balance"
    OPENING_MONEY = "Opening bank and cash"


class Role(StrEnum):
    CUSTOMER = "Customer"
    SUPPLIER = "Supplier"
    BANK = "Bank"
    CASH = "Cash"
    INCOME = "Income"
    EXPENSE = "Expense"
    TAX = "Tax"
    ROUND_OFF = "Round off"
    OTHER = "Other"


class Status(StrEnum):
    CREATE = "create"
    ALREADY = "already imported"
    CHANGED = "changed in Tally"
    SKIPPED = "skipped"
    REVIEW = "for review"
    JOURNAL = "journal, not mapped"
    CANCELLED = "cancelled in Tally"
    UNKNOWN = "unknown type"


_GROUP_ROLES = {"sundry debtors": Role.CUSTOMER, "sundry creditors": Role.SUPPLIER, "bank accounts": Role.BANK, "bank od a c": Role.BANK, "bank occ a c": Role.BANK, "bank od accounts": Role.BANK,
                "cash in hand": Role.CASH, "sales accounts": Role.INCOME, "direct incomes": Role.INCOME, "indirect incomes": Role.INCOME, "income direct": Role.INCOME, "income indirect": Role.INCOME,
                "purchase accounts": Role.EXPENSE, "direct expenses": Role.EXPENSE, "indirect expenses": Role.EXPENSE, "expenses direct": Role.EXPENSE, "expenses indirect": Role.EXPENSE,
                "duties taxes": Role.TAX}  # fmt: skip
ROLE_NEEDS_CATEGORY = (Role.INCOME, Role.EXPENSE)
OPENING_LABEL = lt("finance.tally.plan.opening_balance_from_tally")
_OTHER_IN = {"capital account": TransactionType.OWNER_INVESTMENT, "loans liability": TransactionType.LOAN_RECEIVED, "secured loans": TransactionType.LOAN_RECEIVED, "unsecured loans": TransactionType.LOAN_RECEIVED}
_OTHER_OUT = {"capital account": TransactionType.OWNER_WITHDRAWAL, "loans liability": TransactionType.LOAN_REPAYMENT, "secured loans": TransactionType.LOAN_REPAYMENT, "unsecured loans": TransactionType.LOAN_REPAYMENT,
              "fixed assets": TransactionType.ASSET_PURCHASE}  # fmt: skip


@dataclass(frozen=True)
class LedgerMap:
    name: str
    role: Role
    category: str = ""
    group: str = ""  # the primary group it sits under
    in_masters: bool = True
    remembered: bool = False


@dataclass(frozen=True)
class JournalChoice:
    """The owner's explicit decision for one journal voucher."""

    txn_type: TransactionType
    category: str


@dataclass
class Due:
    """One invoice or bill and what is still due on it. Its several names share one Due. No id: it comes from this same file."""

    id: int | None
    left_paise: int


@dataclass
class Existing:
    """What Forqen already holds, as far as a plan needs to know."""

    vouchers: dict[str, tuple[str, int]] = field(default_factory=dict)  # voucher key -> (status, amount)
    invoices: dict[str, Due] = field(default_factory=dict)  # number or Tally's bill name, as a key
    bills: dict[str, Due] = field(default_factory=dict)
    invoice_numbers: set[str] = field(default_factory=set)  # taken by anything, not only by Tally
    bill_keys: set[tuple[str, str]] = field(default_factory=set)  # (supplier, number)


@dataclass(frozen=True)
class PlannedTxn:
    draft: TransactionDraft
    link: str = ""  # "invoice" or "bill" and, in `link_ref`, Tally's bill name
    link_ref: str = ""
    note: str = ""


@dataclass
class Plan:
    voucher: Voucher
    base: Base | None
    amount_paise: int
    status: Status
    reason: str = ""
    creates: str = ""  # shown in the dry run
    invoice: InvoiceDraft | None = None
    bill: BillDraft | None = None
    tax: tuple[int, int, int, int, int] | None = None  # taxable, CGST, SGST, IGST, round off
    txns: tuple[PlannedTxn, ...] = ()
    note_ref: str = ""  # a credit or debit note: the bill name it reduces
    ref_names: tuple[str, ...] = ()  # what later vouchers may call this invoice or bill
    party: str = ""
    items: tuple[Item, ...] = ()
    paid_in: str = ""  # a sale or purchase settled on the spot: "cash" or "bank"
    opening: bool = False  # brought forward from before the period


@dataclass(frozen=True)
class TypeRow:
    base: str
    in_file: int
    in_file_paise: int
    create: int
    create_paise: int
    creates: str
    already: int
    not_created: int


@dataclass
class TallyPlan:
    plans: list[Plan]
    ledgers: dict[str, LedgerMap]
    unknown_types: dict[str, int]
    new_customers: list[str]
    new_suppliers: list[str]
    new_products: list[str]
    matched_products: list[str]

    def rows(self) -> list[TypeRow]:
        out = []
        names = [b.value for b in Base] + sorted({p.voucher.type_name or tr("finance.tally.plan.no_type") for p in self.plans if p.base is None})
        for name in names:
            group = [p for p in self.plans if (p.base.value if p.base else (p.voucher.type_name or "(no type)")) == name and p.status is not Status.CANCELLED]
            if group:
                made = [p for p in group if p.status is Status.CREATE]
                already = [p for p in group if p.status in (Status.ALREADY,)]
                out.append(TypeRow(name, len(group), sum(p.amount_paise for p in group), len(made), sum(p.amount_paise for p in made),
                                   ", ".join(sorted({part for p in made for part in p.creates.split(", ")})), len(already), len(group) - len(made) - len(already)))  # fmt: skip
        return out

    @property
    def has_work(self) -> bool:
        """Whether confirming would change anything: otherwise there is nothing to import, and nothing to record."""
        return any(p.status is Status.CREATE for p in self.plans) or bool(self.new_customers or self.new_suppliers or self.new_products)

    def not_created(self) -> list[Plan]:
        return [p for p in self.plans if p.status not in (Status.CREATE, Status.ALREADY, Status.JOURNAL)]

    def journals(self) -> list[Plan]:
        return [p for p in self.plans if p.base is Base.JOURNAL and p.status in (Status.JOURNAL, Status.CREATE)]


def _primary_group(name: str, groups: dict[str, str]) -> str:
    seen = set()
    while name and name not in seen:
        if normalise_key(name) in _GROUP_ROLES or not groups.get(name) or normalise_key(groups[name]) == "primary":
            return name
        seen.add(name)
        name = groups[name]
    return name


def default_role(ledger_name: str, parent: str, groups: dict[str, str]) -> tuple[Role, str]:
    """From the ledger's group chain, as Tally's own groups are named. Round off is told by its name, as it sits under an expense group."""
    primary = _primary_group(parent, groups)
    key = normalise_key(ledger_name)
    if "round" in key.split() or "rounded" in key or "roundoff" in key:
        return Role.ROUND_OFF, primary
    return _GROUP_ROLES.get(normalise_key(primary), Role.OTHER), primary


def ledger_maps(file: TallyFile, remembered: dict[str, tuple[Role, str]]) -> dict[str, LedgerMap]:
    """Every ledger in the masters and the vouchers. What the owner chose last time wins. A party named only in a voucher takes its role from that voucher."""
    used: dict[str, Role | None] = {}
    for v in file.vouchers:
        base = base_of(v.type_name, file)
        if v.party and base in (Base.SALES, Base.CREDIT_NOTE):
            used[v.party] = Role.CUSTOMER
        elif v.party and base in (Base.PURCHASE, Base.DEBIT_NOTE):
            used[v.party] = Role.SUPPLIER
        for e in v.entries:
            used.setdefault(e.ledger, None)
    out: dict[str, LedgerMap] = {}
    for name in sorted({*file.ledgers, *used}):
        master = file.ledgers.get(name)
        role, group = default_role(name, master.parent, file.groups) if master else (used.get(name) or (default_role(name, "", {})[0]), "")
        category = name if role in ROLE_NEEDS_CATEGORY else ""
        saved = remembered.get(normalise_key(name))
        if saved:
            out[name] = LedgerMap(name, saved[0], saved[1], group, master is not None, True)
        else:
            out[name] = LedgerMap(name, role, category, group, master is not None)
    return out


def base_of(type_name: str, file: TallyFile) -> Base | None:
    """The voucher's base type: by its own name, or a custom type's parents in the masters. None when neither says."""
    known = {b.value.lower(): b for b in Base}
    seen = set()
    name = type_name
    while name and name not in seen:
        if name.lower() in known:
            return known[name.lower()]
        seen.add(name)
        name = file.voucher_types.get(name, "")
    return None


def _debits(v: Voucher) -> int:
    return -sum(e.amount_paise for e in v.entries if e.amount_paise < 0)


def _party_entry(v: Voucher, ledgers: dict[str, LedgerMap], roles: tuple[Role, ...]) -> Entry | None:
    if v.party:
        found = next((e for e in v.entries if e.ledger == v.party), None)
        if found:
            return found
    return next((e for e in v.entries if ledgers[e.ledger].role in roles), None)


def voucher_total(v: Voucher, base: Base | None, ledgers: dict[str, LedgerMap]) -> int:
    if base in (Base.SALES, Base.PURCHASE, Base.CREDIT_NOTE, Base.DEBIT_NOTE):
        party = _party_entry(v, ledgers, (Role.CUSTOMER, Role.SUPPLIER, Role.BANK, Role.CASH))
        if party:
            return abs(party.amount_paise)
    if base in (Base.RECEIPT, Base.PAYMENT):
        money = sum(abs(e.amount_paise) for e in v.entries if ledgers[e.ledger].role in (Role.BANK, Role.CASH))
        if money:
            return money
    return _debits(v)


def _tax_split(v: Voucher, ledgers: dict[str, LedgerMap], total: int, sign: int) -> tuple[int, int, int, int, int]:
    """Taxable, CGST, SGST, IGST and round off from the voucher's ledger entries, together exactly the total. A round off above ₹1 is not a
    round off, so it stays in the taxable value rather than being refused later. `sign` turns Tally's debit or credit into a positive amount."""
    cgst = sgst = igst = rounded = 0
    for e in v.entries:
        role, key = ledgers[e.ledger].role, normalise_key(e.ledger)
        amount = e.amount_paise * sign
        if role is Role.ROUND_OFF:
            rounded += amount
        elif role is Role.TAX:
            if "cgst" in key or "central" in key:
                cgst += amount
            elif "sgst" in key or "utgst" in key or "state" in key:
                sgst += amount
            elif "igst" in key or "integrated" in key:
                igst += amount
    if abs(rounded) > MAX_ROUND_OFF_PAISE:
        rounded = 0
    return total - cgst - sgst - igst - rounded, cgst, sgst, igst, rounded


def _names_of(v: Voucher, party: Entry | None) -> tuple[str, ...]:
    names = [b.name for b in (party.bills if party else ()) if b.name]
    return tuple(dict.fromkeys(n for n in (*names, v.reference, v.number) if n))


def _invoice_plan(p: Plan, ledgers: dict[str, LedgerMap], existing: Existing, today: date) -> None:
    v = p.voucher
    party = _party_entry(v, ledgers, (Role.CUSTOMER, Role.BANK, Role.CASH))
    if party is None:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_has_no_customer_or_bank"))
    if not v.number:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_has_no_voucher_number_which"))
    if normalise_key(v.number) in existing.invoice_numbers:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.invoice_number_is_already_in_forqen", number=v.number))
    p.tax = _tax_split(v, ledgers, p.amount_paise, 1)
    role = ledgers[party.ledger].role
    p.party = party.ledger
    if role in (Role.BANK, Role.CASH):  # a sale settled on the spot: the money came in with it
        p.paid_in = "cash" if role is Role.CASH else "bank"
        p.party = tr("finance.tally.plan.cash_sales") if role is Role.CASH else tr("finance.tally.plan.bank_sales")
        p.txns = (PlannedTxn(TransactionDraft(v.day, f"Tally Sales {v.number}", "Sales", TransactionType.INCOME, p.amount_paise, p.party), "invoice", v.number),)
    elif role is not Role.CUSTOMER:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.is_mapped_as_not_as_a", ledger=party.ledger, value=role.value))
    p.invoice = InvoiceDraft(v.number, p.party, v.day, v.day + timedelta(days=DEFAULT_CREDIT_DAYS), p.amount_paise)
    p.items = v.items
    p.ref_names = _names_of(v, party)
    p.creates = "invoice" + (tr("finance.tally.plan.order") if v.items else "")
    due = Due(None, 0 if p.paid_in else p.amount_paise)
    for name in p.ref_names:
        existing.invoices.setdefault(normalise_key(name), due)
    existing.invoice_numbers.add(normalise_key(v.number))
    return None


def _bill_plan(p: Plan, ledgers: dict[str, LedgerMap], existing: Existing, today: date, gstins: dict[str, str]) -> None:
    v = p.voucher
    party = _party_entry(v, ledgers, (Role.SUPPLIER, Role.BANK, Role.CASH))
    if party is None:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_has_no_supplier_or_bank"))
    number = v.reference or v.number
    if not number:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_has_no_bill_or_voucher"))
    role = ledgers[party.ledger].role
    p.party = party.ledger
    if role in (Role.BANK, Role.CASH):
        p.paid_in = "cash" if role is Role.CASH else "bank"
        p.party = tr("finance.tally.plan.cash_purchases") if role is Role.CASH else tr("finance.tally.plan.bank_purchases")
        p.txns = (PlannedTxn(TransactionDraft(v.day, f"Tally Purchase {number}", "Stock purchases", TransactionType.EXPENSE, p.amount_paise, p.party), "bill", number),)
    elif role is not Role.SUPPLIER:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.is_mapped_as_not_as_a_2", ledger=party.ledger, value=role.value))
    if (name_key(p.party), name_key(number)) in existing.bill_keys:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.bill_from_is_already_in_forqen", number=number, party=p.party))
    p.tax = _tax_split(v, ledgers, p.amount_paise, -1)
    taxable, cgst, sgst, igst, rounded = p.tax
    with_tax = BillDraft(p.party, number, v.day, v.day + timedelta(days=DEFAULT_CREDIT_DAYS), p.amount_paise, BillCategory.STOCK_PURCHASES if v.items else BillCategory.OTHER,
                         "Imported from Tally", gstins.get(party.ledger, ""), taxable, cgst, sgst, igst, rounded)  # fmt: skip
    p.bill = _valid_bill(with_tax, today, p)
    p.items = v.items
    p.ref_names = _names_of(v, party)
    p.creates = "supplier bill" + (tr("finance.tally.plan.purchase") if v.items else "")
    due = Due(None, 0 if p.paid_in else p.amount_paise)
    for name in p.ref_names:
        existing.bills.setdefault(normalise_key(name), due)
    existing.bill_keys.add((name_key(p.party), name_key(number)))
    return None


def _valid_bill(draft: BillDraft, today: date, p: Plan) -> BillDraft:
    try:
        return draft.validated(today)
    except ValidationError:  # such as a bad GSTIN or a voucher with both CGST and IGST: the bill still counts, its tax is left as not recorded
        p.tax = None
        return replace(draft, supplier_gstin="", taxable_paise=None, cgst_paise=None, sgst_paise=None, igst_paise=None, round_off_paise=0).validated(today)


def _take(store: dict[str, Due], name: str, amount: int) -> bool:
    """Whether this much can go against that invoice or bill: it exists and still has this much due. Keeps count across the file."""
    found = store.get(normalise_key(name))
    if found is None or found.left_paise < amount:
        return False
    found.left_paise -= amount
    return True


def _transaction_type(base: Base, m: LedgerMap) -> tuple[TransactionType, str]:
    if base is Base.RECEIPT:
        if m.role is Role.CUSTOMER:
            return TransactionType.INCOME, tr("finance.tally.plan.sales")
        if m.role is Role.SUPPLIER:
            return TransactionType.REFUND_FROM_SUPPLIER, tr("finance.tally.plan.supplier_refund")
        if m.role is Role.INCOME:
            return TransactionType.INCOME, m.category or m.name
        return _OTHER_IN.get(normalise_key(m.group), TransactionType.UNCATEGORISED_IN), m.category or m.name
    if m.role is Role.SUPPLIER:
        return TransactionType.EXPENSE, tr("finance.tally.plan.stock_purchases")
    if m.role is Role.CUSTOMER:
        return TransactionType.REFUND_TO_CUSTOMER, tr("finance.tally.plan.customer_refund")
    if m.role is Role.EXPENSE:
        return TransactionType.EXPENSE, m.category or m.name
    if m.role is Role.TAX:
        return TransactionType.TAX_PAYMENT, tr("finance.tally.plan.tax")
    return _OTHER_OUT.get(normalise_key(m.group), TransactionType.UNCATEGORISED_OUT), m.category or m.name


def _money_plan(p: Plan, ledgers: dict[str, LedgerMap], existing: Existing) -> None:
    """A receipt or payment: one transaction for each ledger on the other side, and one for each bill it settles, as a transaction pays one invoice."""
    v, base = p.voucher, p.base
    sign = 1 if base is Base.RECEIPT else -1  # the other side of a receipt is a credit
    money = [e for e in v.entries if ledgers[e.ledger].role in (Role.BANK, Role.CASH)]
    others = [e for e in v.entries if ledgers[e.ledger].role not in (Role.BANK, Role.CASH)]
    if not money:
        return _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_has_no_bank_or_cash"))
    if not others:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.all_its_ledgers_are_bank_or"))
    if any(e.amount_paise * sign <= 0 for e in others) or sum(e.amount_paise * sign for e in others) != p.amount_paise:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.its_entries_run_both_ways_for"))
    txns = []
    label = tr("finance.tally.plan.tally", value=base.value, number=v.number).strip()
    for e in others:
        m = ledgers[e.ledger]
        txn_type, category = _transaction_type(base, m)
        left = abs(e.amount_paise)
        store, link = (existing.invoices, "invoice") if base is Base.RECEIPT and m.role is Role.CUSTOMER else (existing.bills, "bill") if base is Base.PAYMENT and m.role is Role.SUPPLIER else (None, "")
        for b in e.bills if store is not None else ():
            if b.bill_type.lower().startswith("agst") and 0 < b.amount_paise <= left:
                matched = _take(store, b.name, b.amount_paise)
                note = "" if matched else tr("finance.tally.plan.tally_s_bill_was_not_found", name=b.name)
                txns.append(PlannedTxn(TransactionDraft(v.day, label, category, txn_type, b.amount_paise, e.ledger), link if matched else "", b.name if matched else "", note))
                left -= b.amount_paise
        if left:
            txns.append(PlannedTxn(TransactionDraft(v.day, label, category, txn_type, left, e.ledger)))
    p.txns = tuple(txns)
    linked = sum(1 for t in txns if t.link)
    p.creates = "transaction" + (tr("finance.tally.plan.link_to_its_bill") if linked else "")
    return None


def _contra_plan(p: Plan, ledgers: dict[str, LedgerMap]) -> None:
    v = p.voucher
    if any(ledgers[e.ledger].role not in (Role.BANK, Role.CASH) for e in v.entries):
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.a_contra_should_only_move_money"))
    into = next((e.ledger for e in v.entries if e.amount_paise < 0), "")
    out = next((e.ledger for e in v.entries if e.amount_paise > 0), "")
    p.txns = (PlannedTxn(TransactionDraft(v.day, f"Tally Contra {v.number}: {out} to {into}".strip(), "Transfer", TransactionType.TRANSFER, p.amount_paise)),)
    p.creates = "transfer"
    return None


def _note_plan(p: Plan, ledgers: dict[str, LedgerMap], existing: Existing) -> None:
    v, credit = p.voucher, p.base is Base.CREDIT_NOTE
    party = _party_entry(v, ledgers, (Role.CUSTOMER,) if credit else (Role.SUPPLIER,))
    names = [b.name for b in (party.bills if party else ()) if b.bill_type.lower().startswith("agst") and b.name] + ([v.reference] if v.reference else [])
    what = "invoice" if credit else "bill"
    store = existing.invoices if credit else existing.bills
    if not names:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.it_names_no_to_reduce", what=what))
    name = next((n for n in names if _take(store, n, p.amount_paise)), None)
    if name is None:
        return _not_created(p, Status.REVIEW, tr("finance.tally.plan.was_not_found_with_this_much", title=what.title(), names=names[0]))
    p.note_ref = name
    p.party = party.ledger if party else ""
    p.creates = tr("finance.tally.plan.reduces_its", what=what)
    return None


def _not_created(p: Plan, status: Status, reason: str) -> None:
    p.status, p.reason = status, reason


def period_start(file: TallyFile, today: date) -> date:
    days = [v.day for v in file.vouchers if v.day]
    return file.period_start or (min(days) if days else today)


def _opening_plan(file: TallyFile, ledger_name: str, number: str, key_part: str, day: date, due: date, amount: int, role: Role, state: Existing, today: date) -> Plan:
    gstin = file.ledgers[ledger_name].gstin
    voucher = Voucher(f"opening:{ledger_name}:{key_part}", Base.OPENING.value, number, day, party=ledger_name)
    p = Plan(voucher, Base.OPENING, amount, Status.CREATE, party=ledger_name, opening=True, ref_names=(number,))
    seen = state.vouchers.get(voucher.key)
    if seen and seen[0] == "imported":
        if seen[1] == amount:
            _not_created(p, Status.ALREADY, "")
        else:
            _not_created(p, Status.CHANGED, tr("finance.tally.plan.it_was_imported_before_and_its"))
    elif role is Role.CUSTOMER:
        if normalise_key(number) in state.invoice_numbers:
            _not_created(p, Status.SKIPPED, tr("finance.tally.plan.invoice_number_is_already_in_forqen_2", number=number))
        else:
            p.invoice, p.creates = InvoiceDraft(number, ledger_name, day, due, amount), "opening invoice"
            state.invoice_numbers.add(normalise_key(number))
            state.invoices.setdefault(normalise_key(number), Due(None, amount))
    elif (name_key(ledger_name), name_key(number)) in state.bill_keys:
        _not_created(p, Status.SKIPPED, tr("finance.tally.plan.bill_from_is_already_in_forqen_2", number=number, ledger_name=ledger_name))
    else:
        p.bill = _valid_bill(BillDraft(ledger_name, number, day, due, amount, BillCategory.OTHER, OPENING_LABEL, gstin), today, p)
        p.creates = "opening bill"
        state.bill_keys.add((name_key(ledger_name), name_key(number)))
        state.bills.setdefault(normalise_key(number), Due(None, amount))
    return p


def _openings(file: TallyFile, ledgers: dict[str, LedgerMap], state: Existing, today: date) -> list[Plan]:
    """What customers and suppliers owed at the start of the period, bill by bill where Tally keeps them, and the bank and cash balances.
    Other ledgers' opening balances, such as capital, stay in Tally: no record in Forqen holds them."""
    out: list[Plan] = []
    start = period_start(file, today)
    for name, master in file.ledgers.items():
        role = ledgers[name].role
        if master.problem and role in (Role.CUSTOMER, Role.SUPPLIER, Role.BANK, Role.CASH):
            p = Plan(Voucher(f"opening:{name}", Base.OPENING.value, name, start, party=name), Base.OPENING, 0, Status.SKIPPED, master.problem)
            out.append(p)
        elif role in (Role.BANK, Role.CASH) and master.opening_paise:
            amount = -master.opening_paise  # a debit is money held
            v = Voucher(f"opening:{name}", Base.OPENING_MONEY.value, name, start, party=name)
            p = Plan(v, Base.OPENING_MONEY, amount, Status.CREATE, creates=tr("finance.tally.plan.forecast_starting_point_if_there_is"), opening=True, party=name)
            seen = state.vouchers.get(v.key)
            if seen and seen[0] == "imported":
                _not_created(p, Status.ALREADY if seen[1] == amount else Status.CHANGED, "" if seen[1] == amount else tr("finance.tally.plan.it_was_imported_before_and_has"))
            out.append(p)
        elif role in (Role.CUSTOMER, Role.SUPPLIER) and (master.opening_paise or master.opening_bills):
            sign = -1 if role is Role.CUSTOMER else 1  # customers owe a debit, suppliers are owed a credit
            placed = 0
            for b in master.opening_bills:
                amount = b.amount_paise * sign
                placed += amount
                day = b.day or start
                if amount > 0 and b.name:
                    out.append(_opening_plan(file, name, b.name, b.name, day, day + timedelta(days=DEFAULT_CREDIT_DAYS if b.credit_days is None else b.credit_days), amount, role, state, today))
                elif amount:
                    p = Plan(Voucher(f"opening:{name}:{b.name}", Base.OPENING.value, b.name or name, day, party=name), Base.OPENING, abs(amount), Status.REVIEW,
                             tr("finance.tally.plan.an_advance_or_a_bill_with"))  # fmt: skip
                    out.append(p)
            left = master.opening_paise * sign - placed
            if left > 0:
                number = tr("finance.tally.plan.ob", name=name)[:60]
                out.append(_opening_plan(file, name, number, "balance", start, start + timedelta(days=DEFAULT_CREDIT_DAYS), left, role, state, today))
            elif left < 0:
                out.append(Plan(Voucher(f"opening:{name}:balance", Base.OPENING.value, name, start, party=name), Base.OPENING, -left, Status.REVIEW,
                                tr("finance.tally.plan.the_ledger_s_balance_runs_the")))  # fmt: skip
    return out


def _order(p: Voucher, file: TallyFile) -> tuple[int, date]:
    """Invoices and bills first, so a later payment finds what it pays even within one file."""
    ranks = {Base.SALES: 0, Base.PURCHASE: 0, Base.CREDIT_NOTE: 1, Base.DEBIT_NOTE: 1, Base.RECEIPT: 2, Base.PAYMENT: 2}
    return ranks.get(base_of(p.type_name, file), 3), p.day or date.min


def _gstins(file: TallyFile) -> dict[str, str]:
    return {name: x.gstin for name, x in file.ledgers.items() if x.gstin}


def build_plan(file: TallyFile, ledgers: dict[str, LedgerMap], existing: Existing, today: date, journal_choices: dict[str, JournalChoice] | None = None,
               known_customers: set[str] = frozenset(), known_suppliers: set[str] = frozenset(), known_products: set[str] = frozenset()) -> TallyPlan:  # fmt: skip
    """`existing` is copied, not altered, so the owner can change a mapping and see the dry run again."""
    state = copy.deepcopy(existing)
    choices = journal_choices or {}
    gstins = _gstins(file)
    plans, unknown = _openings(file, ledgers, state, today), Counter()  # first, so a receipt finds the bill it settles
    for v in sorted(file.vouchers, key=lambda x: _order(x, file)):
        base = base_of(v.type_name, file)
        p = Plan(v, base, voucher_total(v, base, ledgers), Status.CREATE)
        plans.append(p)
        seen = state.vouchers.get(v.key)
        if v.cancelled:
            _not_created(p, Status.CANCELLED, tr("finance.tally.plan.cancelled_or_optional_in_tally"))
        elif base is None:
            unknown[v.type_name or "(no type)"] += 1
            _not_created(p, Status.UNKNOWN, tr("finance.tally.plan.forqen_does_not_know_the_voucher", type_name=v.type_name))
        elif v.problem:
            _not_created(p, Status.SKIPPED, v.problem)
        elif v.day is None or v.day > today:
            _not_created(p, Status.SKIPPED, tr("finance.tally.plan.it_is_dated_after_today"))
        elif sum(e.amount_paise for e in v.entries) != 0:
            _not_created(p, Status.SKIPPED, tr("finance.tally.plan.its_debits_and_credits_do_not"))
        elif p.amount_paise <= 0:
            _not_created(p, Status.SKIPPED, tr("finance.tally.plan.its_amount_is_zero"))
        elif seen and seen[0] == "imported":
            if seen[1] == p.amount_paise:
                _not_created(p, Status.ALREADY, "")
            else:
                _not_created(p, Status.CHANGED, tr("finance.tally.plan.it_was_imported_before_and_its"))
        elif base is Base.SALES:
            _invoice_plan(p, ledgers, state, today)
        elif base is Base.PURCHASE:
            _bill_plan(p, ledgers, state, today, gstins)
        elif base in (Base.RECEIPT, Base.PAYMENT):
            _money_plan(p, ledgers, state)
        elif base is Base.CONTRA:
            _contra_plan(p, ledgers)
        elif base in (Base.CREDIT_NOTE, Base.DEBIT_NOTE):
            _note_plan(p, ledgers, state)
        elif v.key in choices:
            c = choices[v.key]
            p.txns = (PlannedTxn(TransactionDraft(v.day, f"Tally Journal {v.number}".strip(), c.category, c.txn_type, p.amount_paise)),)
            p.creates = tr("finance.tally.plan.transaction_as_you_mapped_it")
        else:
            _not_created(p, Status.JOURNAL, tr("finance.tally.plan.journals_are_imported_only_when_you"))
    made = [p for p in plans if p.status is Status.CREATE]
    customers = sorted({m.name for m in ledgers.values() if m.role is Role.CUSTOMER} | {p.party for p in made if p.invoice})
    suppliers = sorted({m.name for m in ledgers.values() if m.role is Role.SUPPLIER} | {p.party for p in made if p.bill})  # names in the masters too, used or not
    items = sorted({*file.stock_items, *(i.name for p in made for i in p.items if i.name)})
    return TallyPlan(plans, ledgers, dict(unknown), [c for c in customers if normalise_key(c) not in known_customers], [s for s in suppliers if normalise_key(s) not in known_suppliers],
                     [i for i in items if i not in known_products], [i for i in items if i in known_products])  # fmt: skip


def months_of(plans: list[Plan]) -> dict[tuple[str, str], tuple[int, int]]:
    """(voucher type, month) -> (vouchers, total) of a file, leaving out what Tally itself cancelled."""
    out: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for p in plans:
        if p.status is not Status.CANCELLED and p.voucher.day:
            cell = out[(p.base.value if p.base else p.voucher.type_name, f"{p.voucher.day:%Y-%m}")]
            cell[0] += 1
            cell[1] += p.amount_paise
    return {k: (v[0], v[1]) for k, v in out.items()}


__all__ = ["OPENING_LABEL", "ROLE_NEEDS_CATEGORY", "Base", "Due", "Existing", "JournalChoice", "LedgerMap", "Plan", "PlannedTxn", "Role", "Status", "TallyPlan", "TypeRow", "base_of", "build_plan", "default_role", "ledger_maps", "months_of", "voucher_total"]
