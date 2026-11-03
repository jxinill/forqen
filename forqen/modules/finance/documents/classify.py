"""Deterministic document-type detection with human-readable reasons.

A document is not treated as a bank statement just because it has dates and amounts:
each type needs its own evidence, and weak evidence produces "Other financial document"
with low confidence so the user decides.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import re
from collections.abc import Iterable

from ..models import normalise_key
from .models import DocumentType

_TEXT_SIGNALS: dict[DocumentType, tuple[tuple[str, int, str], ...]] = {
    DocumentType.BANK_STATEMENT: (
        (lt("finance.documents.classify.statement_of_account_account_statement_bank"), 3, lt("finance.documents.classify.says_it_is_a_bank_account")),
        (lt("finance.documents.classify.opening_balance_closing_balance_balance_b"), 2, lt("finance.documents.classify.has_opening_closing_balances")),
        (lt("finance.documents.classify.bifsc_b_account_no_number_a"), 2, lt("finance.documents.classify.mentions_an_account_number_or_ifsc")),
        (lt("finance.documents.classify.b_neft_rtgs_imps_upi_b"), 1, lt("finance.documents.classify.has_bank_transfer_references_neft_rtgs")),
    ),
    DocumentType.PROFIT_AND_LOSS: (
        (lt("finance.documents.classify.profit_and_loss_income_statement_statement"), 4, "says it is a profit and loss statement"),
        (lt("finance.documents.classify.gross_profit_net_profit_net_loss"), 2, "reports profit totals"),
        (lt("finance.documents.classify.total_income_total_revenue_total_expenses"), 1, "reports income and expense totals"),
    ),
    DocumentType.EXPENSE_REPORT: (
        (lt("finance.documents.classify.expense_report_claim_statement_reimbursement"), 4, "says it is an expense report or claim"),
        (lt("finance.documents.classify.claimant_employee_name_id_approved_by"), 1, "has claim approval details"),
    ),
    DocumentType.SALES_REPORT: (
        (lt("finance.documents.classify.sales_report_register_summary"), 4, "says it is a sales report"),
        (lt("finance.documents.classify.invoice_no_number_bill_no"), 1, "lists invoice numbers"),
        (lt("finance.documents.classify.b_qty_quantity_units_sold_b"), 1, "lists quantities"),
    ),
}

_HEADER_SIGNALS: dict[DocumentType, tuple[tuple[set[str], int, str], ...]] = {
    DocumentType.BANK_STATEMENT: (
        ({"withdrawal", "withdrawals", "debit", "dr", "withdrawal amt"}, 2, lt("finance.documents.classify.has_a_withdrawal_debit_column")),
        ({"deposit", "deposits", "credit", "cr", "deposit amt"}, 2, lt("finance.documents.classify.has_a_deposit_credit_column")),
        ({"balance", "closing balance", "running balance", "available balance"}, 2, "has a running balance column"),
        ({"narration", "particulars"}, 1, "has a narration column"),
        ({"chq no", "cheque no", "ref no", "utr", "chq ref no"}, 1, lt("finance.documents.classify.has_cheque_reference_numbers")),
    ),
    DocumentType.TRANSACTION_EXPORT: (
        ({"transaction type", "type"}, 2, "has a transaction type column"),
        ({"category"}, 2, "has a category column"),
        ({"amount"}, 1, "has a single amount column"),
    ),
    DocumentType.SALES_REPORT: (
        ({"qty", "quantity", "units"}, 2, "has a quantity column"),
        ({"invoice no", "invoice number", "bill no"}, 2, "has an invoice number column"),
        ({"rate", "unit price", "price"}, 1, "has a price column"),
    ),
    DocumentType.EXPENSE_REPORT: (
        ({"claimant", "employee", "reimbursable", "receipt"}, 2, lt("finance.documents.classify.has_expense_claim_columns")),
    ),
}


def classify(headers: Iterable[str], text: str) -> tuple[DocumentType, str, list[str]]:
    header_keys = {normalise_key(h) for h in headers if h}
    lower = text.lower()
    scores: dict[DocumentType, int] = {t: 0 for t in DocumentType}
    reasons: dict[DocumentType, list[str]] = {t: [] for t in DocumentType}

    for doc_type, signals in _TEXT_SIGNALS.items():
        for pattern, weight, reason in signals:
            if re.search(pattern, lower):
                scores[doc_type] += weight
                reasons[doc_type].append(reason)
    for doc_type, signals in _HEADER_SIGNALS.items():
        for names, weight, reason in signals:
            if header_keys & {normalise_key(n) for n in names}:
                scores[doc_type] += weight
                reasons[doc_type].append(reason)

    # A balance column distinguishes bank statements from plain transaction exports.
    if scores[DocumentType.TRANSACTION_EXPORT] and scores[DocumentType.BANK_STATEMENT] >= 4:
        scores[DocumentType.TRANSACTION_EXPORT] -= 2

    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    (best, top), (_, second) = ranked[0], ranked[1]
    if top < 2:
        return DocumentType.OTHER, "low", [tr("finance.documents.classify.not_enough_clear_signs_of_a")]
    confidence = "high" if top >= 4 and top - second >= 2 else "medium" if top - second >= 1 else "low"
    return best, confidence, reasons[best]
