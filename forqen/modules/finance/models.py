"""Finance data models and the transaction-type rules used by every calculation."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from forqen.errors import ValidationError
from forqen.services.importing.text import clean_text  # shared; re-exported for Finance code

from .money import MAX_AMOUNT_PAISE, format_inr

DEFAULT_CATEGORY = "Uncategorised"
CATEGORY_MAX_LENGTH = 60
DESCRIPTION_MAX_LENGTH = 200
COUNTERPARTY_MAX_LENGTH = 120
INVOICE_NUMBER_MAX_LENGTH = 40


def normalise_key(value: str) -> str:
    """Case- and spacing-insensitive key used for matching (invoice numbers, labels)."""
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


# --------------------------------------------------------------------------------------
# Transaction types and their effect on profit
# --------------------------------------------------------------------------------------


class ProfitEffect(StrEnum):
    REVENUE = "revenue"
    REVENUE_REDUCTION = "revenue_reduction"
    EXPENSE = "expense"
    EXPENSE_REDUCTION = "expense_reduction"
    EXCLUDED = "excluded"

    @property
    def label(self) -> str:
        return {
            "revenue": "Adds to revenue",
            "revenue_reduction": "Reduces revenue",
            "expense": "Adds to expenses",
            "expense_reduction": "Reduces expenses",
            "excluded": "Not counted in profit",
        }[self.value]


class TransactionType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    REFUND_TO_CUSTOMER = "refund_to_customer"
    REFUND_FROM_SUPPLIER = "refund_from_supplier"
    OWNER_INVESTMENT = "owner_investment"
    OWNER_WITHDRAWAL = "owner_withdrawal"
    LOAN_RECEIVED = "loan_received"
    LOAN_REPAYMENT = "loan_repayment"
    ASSET_PURCHASE = "asset_purchase"
    TAX_PAYMENT = "tax_payment"
    TRANSFER = "transfer"
    UNCATEGORISED_IN = "uncategorised_in"
    UNCATEGORISED_OUT = "uncategorised_out"

    @property
    def label(self) -> str:
        return _TYPE_INFO[self][0]

    @property
    def cash_direction(self) -> str | None:
        """'in' or 'out' for real money movements; None for transfers between your own accounts."""
        return _CASH_DIRECTION.get(self)

    @property
    def effect(self) -> ProfitEffect:
        return _TYPE_INFO[self][1]

    @property
    def description(self) -> str:
        return _TYPE_INFO[self][2]

    @classmethod
    def parse(cls, text: object) -> TransactionType | None:
        """Match a value, label or known synonym, ignoring case and punctuation."""
        key = normalise_key(clean_text(text))
        return _TYPE_LOOKUP.get(key) if key else None


_TYPE_INFO: dict[TransactionType, tuple[str, ProfitEffect, str]] = {
    TransactionType.INCOME: (
        "Income", ProfitEffect.REVENUE,
        "Money earned from selling goods or services.",
    ),
    TransactionType.EXPENSE: (
        "Expense", ProfitEffect.EXPENSE,
        "Day-to-day business costs: rent, salaries, stock purchases, utilities, loan interest.",
    ),
    TransactionType.REFUND_TO_CUSTOMER: (
        "Refund to customer", ProfitEffect.REVENUE_REDUCTION,
        "Money returned to a customer. Reduces revenue rather than counting as an expense.",
    ),
    TransactionType.REFUND_FROM_SUPPLIER: (
        "Refund from supplier", ProfitEffect.EXPENSE_REDUCTION,
        "Money returned by a supplier. Reduces expenses rather than counting as revenue.",
    ),
    TransactionType.OWNER_INVESTMENT: (
        "Owner investment", ProfitEffect.EXCLUDED,
        "Money the owner puts into the business. It is capital, not revenue.",
    ),
    TransactionType.OWNER_WITHDRAWAL: (
        "Owner withdrawal", ProfitEffect.EXCLUDED,
        "Money the owner takes out (drawings). It is not a business expense.",
    ),
    TransactionType.LOAN_RECEIVED: (
        "Loan received", ProfitEffect.EXCLUDED,
        "Borrowed money. It must be repaid, so it is not revenue.",
    ),
    TransactionType.LOAN_REPAYMENT: (
        "Loan repayment", ProfitEffect.EXCLUDED,
        "Repaying loan principal. Record the interest part separately as an Expense.",
    ),
    TransactionType.ASSET_PURCHASE: (
        "Asset purchase", ProfitEffect.EXCLUDED,
        "Buying equipment, vehicles or other long-term assets. Not treated as a monthly expense here.",
    ),
    TransactionType.TAX_PAYMENT: (
        "Tax payment", ProfitEffect.EXCLUDED,
        "Payments to tax authorities (e.g. GST, TDS, income tax). Shown separately; "
        "ask your accountant how they affect your profit.",
    ),
    TransactionType.TRANSFER: (
        "Transfer", ProfitEffect.EXCLUDED,
        "Moving money between your own accounts. Not income or spending.",
    ),
    TransactionType.UNCATEGORISED_IN: (
        "Uncategorised money in", ProfitEffect.EXCLUDED,
        "Money received (e.g. from a bank statement) that is not yet classified. Not counted as revenue until you classify it.",
    ),
    TransactionType.UNCATEGORISED_OUT: (
        "Uncategorised money out", ProfitEffect.EXCLUDED,
        "Money paid out (e.g. from a bank statement) that is not yet classified. Not counted as an expense until you classify it.",
    ),
}  # fmt: skip

_CASH_DIRECTION: dict[TransactionType, str] = {
    **dict.fromkeys((TransactionType.INCOME, TransactionType.REFUND_FROM_SUPPLIER, TransactionType.OWNER_INVESTMENT,
                     TransactionType.LOAN_RECEIVED, TransactionType.UNCATEGORISED_IN), "in"),
    **dict.fromkeys((TransactionType.EXPENSE, TransactionType.REFUND_TO_CUSTOMER, TransactionType.OWNER_WITHDRAWAL,
                     TransactionType.LOAN_REPAYMENT, TransactionType.ASSET_PURCHASE, TransactionType.TAX_PAYMENT,
                     TransactionType.UNCATEGORISED_OUT), "out"),
}  # fmt: skip

_TYPE_SYNONYMS: dict[TransactionType, tuple[str, ...]] = {
    TransactionType.INCOME: ("income", "sale", "sales", "revenue", "service income", "sales income"),
    TransactionType.EXPENSE: ("expense", "expenses", "purchase", "purchases", "cost", "bill", "spend"),
    TransactionType.REFUND_TO_CUSTOMER: ("customer refund", "refund to customer", "sales return", "refund given"),
    TransactionType.REFUND_FROM_SUPPLIER: ("supplier refund", "refund from supplier", "purchase return", "refund received"),
    TransactionType.OWNER_INVESTMENT: ("owner investment", "capital", "capital introduced", "owner contribution"),
    TransactionType.OWNER_WITHDRAWAL: ("owner withdrawal", "drawings", "drawing", "owner drawings"),
    TransactionType.LOAN_RECEIVED: ("loan received", "loan", "borrowing"),
    TransactionType.LOAN_REPAYMENT: ("loan repayment", "loan principal"),
    TransactionType.ASSET_PURCHASE: ("asset purchase", "asset", "capital expenditure", "capex", "equipment purchase"),
    TransactionType.TAX_PAYMENT: ("tax payment", "tax", "gst payment", "tds payment", "advance tax"),
    TransactionType.TRANSFER: ("transfer", "internal transfer", "contra", "self transfer"),
    TransactionType.UNCATEGORISED_IN: ("uncategorised in", "unclassified in", "money in"),
    TransactionType.UNCATEGORISED_OUT: ("uncategorised out", "unclassified out", "money out"),
}

_TYPE_LOOKUP: dict[str, TransactionType] = {}
for _type in TransactionType:
    for _key in (_type.value, _type.label, *_TYPE_SYNONYMS[_type]):
        _TYPE_LOOKUP[normalise_key(_key)] = _type

# Words that only say which way money moved. They are never mapped automatically.
AMBIGUOUS_TYPE_WORDS = frozenset({"credit", "debit", "cr", "dr", "receipt", "payment", "refund", "in", "out", "deposit", "withdrawal"})


class PaymentStatus(StrEnum):
    PAID = "paid"
    PENDING = "pending"
    NOT_SPECIFIED = "not_specified"

    @property
    def label(self) -> str:
        return {"paid": "Paid", "pending": "Pending", "not_specified": "Not specified"}[self.value]

    @classmethod
    def parse(cls, text: object) -> PaymentStatus | None:
        key = normalise_key(clean_text(text))
        if not key:
            return cls.NOT_SPECIFIED
        return _STATUS_LOOKUP.get(key)


_STATUS_LOOKUP = {
    normalise_key(word): status
    for status, words in {
        PaymentStatus.PAID: ("paid", "received", "completed", "complete", "cleared", "done", "settled"),
        PaymentStatus.PENDING: ("pending", "unpaid", "due", "outstanding", "not paid", "awaiting"),
        PaymentStatus.NOT_SPECIFIED: ("not specified", "not_specified", "unknown"),
    }.items()
    for word in words
}


class TransactionSource(StrEnum):
    IMPORT = "import"
    INVOICE_PAYMENT = "invoice_payment"
    DEMO = "demo"
    DOCUMENT = "document"
    TALLY = "tally"

    @property
    def label(self) -> str:
        return {"import": "Imported file", "invoice_payment": "Invoice payment", "demo": "DEMO DATA", "tally": "Imported from Tally",
                "document": "Uploaded statement"}[self.value]  # fmt: skip


# --------------------------------------------------------------------------------------
# Transactions
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TransactionDraft:
    """A validated transaction that has not been saved yet."""

    date: date
    description: str
    category: str
    txn_type: TransactionType
    amount_paise: int
    counterparty: str = ""
    payment_status: PaymentStatus = PaymentStatus.NOT_SPECIFIED
    invoice_number: str = ""

    def fingerprint_base(self) -> str:
        """Identity used for duplicate detection. Category is excluded on purpose:
        re-categorising a row must not make it look like a new transaction."""
        return "|".join(
            (
                self.date.isoformat(),
                str(self.amount_paise),
                self.txn_type.value,
                normalise_key(self.description),
                normalise_key(self.counterparty),
            )
        )


def transaction_fingerprint(draft: TransactionDraft, occurrence: int) -> str:
    """`occurrence` is 1 for the first identical row in a file, 2 for the second, ...

    This lets a user deliberately keep two genuinely identical transactions from one file,
    while re-importing the same file still matches every row and adds nothing.
    """
    payload = f"{draft.fingerprint_base()}#{occurrence}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Transaction:
    id: int
    date: date
    description: str
    category: str
    txn_type: TransactionType
    amount_paise: int
    counterparty: str
    payment_status: PaymentStatus
    source: TransactionSource
    is_demo: bool
    batch_id: int | None = None
    invoice_id: int | None = None
    invoice_number: str = ""
    document_id: int | None = None
    document_name: str = ""
    source_ref: str = ""
    original_description: str = ""


@dataclass(frozen=True)
class ImportBatch:
    id: int
    source_name: str
    rows_in_file: int
    rows_imported: int
    is_demo: bool
    created_at: str
    created_by: str | None


@dataclass(frozen=True)
class ImportResult:
    batch_id: int
    imported: int
    skipped_already_imported: int


# --------------------------------------------------------------------------------------
# Invoices and payments
# --------------------------------------------------------------------------------------


class InvoiceStatus(StrEnum):
    PAID = "paid"
    PARTIALLY_PAID = "partially_paid"
    UNPAID = "unpaid"
    OVERDUE = "overdue"

    @property
    def label(self) -> str:
        return {"paid": "Paid", "partially_paid": "Partially paid", "unpaid": "Unpaid", "overdue": "Overdue"}[self.value]


@dataclass(frozen=True)
class InvoiceDraft:
    invoice_number: str
    customer_name: str
    issue_date: date
    due_date: date
    amount_paise: int

    def validated(self) -> InvoiceDraft:
        errors: list[str] = []
        number = clean_text(self.invoice_number)
        customer = clean_text(self.customer_name)
        if not number:
            errors.append("Invoice number is required.")
        elif len(number) > INVOICE_NUMBER_MAX_LENGTH:
            errors.append(f"Invoice number must be at most {INVOICE_NUMBER_MAX_LENGTH} characters.")
        if not customer:
            errors.append("Customer name is required.")
        elif len(customer) > COUNTERPARTY_MAX_LENGTH:
            errors.append(f"Customer name must be at most {COUNTERPARTY_MAX_LENGTH} characters.")
        if self.due_date < self.issue_date:
            errors.append("Due date cannot be before the issue date.")
        if self.amount_paise <= 0:
            errors.append("Invoice amount must be greater than zero.")
        elif self.amount_paise > MAX_AMOUNT_PAISE:
            errors.append("Invoice amount is too large.")
        if errors:
            raise ValidationError(" ".join(errors))
        return InvoiceDraft(number, customer, self.issue_date, self.due_date, self.amount_paise)


@dataclass(frozen=True)
class Invoice:
    id: int
    invoice_number: str
    customer_name: str
    issue_date: date
    due_date: date
    amount_paise: int
    paid_paise: int
    is_demo: bool
    customer_id: int | None = None  # shared customer record (forqen/data/parties.py)
    order_id: int | None = None  # the Sales order this invoice bills, if any
    opening: bool = False  # brought forward from Tally: owed from before the period, never this period's sale


@dataclass(frozen=True)
class PaymentDraft:
    amount_paise: int
    payment_date: date
    note: str = ""
    add_as_income: bool = False
    income_category: str = "Sales"

    def validated(self, *, outstanding_paise: int, today: date) -> PaymentDraft:
        errors: list[str] = []
        if self.amount_paise <= 0:
            errors.append("Payment amount must be greater than zero.")
        elif self.amount_paise > outstanding_paise:
            errors.append(
                f"Payment of {format_inr(self.amount_paise, decimals=2)} is more than the "
                f"{format_inr(outstanding_paise, decimals=2)} still due. Overpayments are not supported."
            )
        if self.payment_date > today:
            errors.append("Payment date cannot be in the future.")
        category = clean_text(self.income_category) or "Sales"
        if errors:
            raise ValidationError(" ".join(errors))
        return PaymentDraft(self.amount_paise, self.payment_date, clean_text(self.note)[:200], self.add_as_income, category[:CATEGORY_MAX_LENGTH])


@dataclass(frozen=True)
class Payment:
    id: int
    invoice_id: int
    payment_date: date
    amount_paise: int
    note: str
    transaction_id: int | None


@dataclass(frozen=True)
class FinanceDataState:
    real_transactions: int
    demo_transactions: int
    real_invoices: int
    demo_invoices: int

    @property
    def has_demo(self) -> bool:
        return bool(self.demo_transactions or self.demo_invoices)

    @property
    def has_real(self) -> bool:
        return bool(self.real_transactions or self.real_invoices)

    @property
    def is_empty(self) -> bool:
        return not (self.has_demo or self.has_real)
