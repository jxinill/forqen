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
        (r"statement of account|account statement|bank statement", 3, lt("finance.documents.classify.says_it_is_a_bank_account")),
        (r"opening balance|closing balance|balance b/?f|brought forward", 2, lt("finance.documents.classify.has_opening_closing_balances")),
        (r"\bifsc\b|account (no|number)|a/c no", 2, lt("finance.documents.classify.mentions_an_account_number_or_ifsc")),
        (r"\b(neft|rtgs|imps|upi)\b", 1, lt("finance.documents.classify.has_bank_transfer_references_neft_rtgs")),
    ),
    DocumentType.PROFIT_AND_LOSS: (
        (r"profit (and|&) loss|income statement|statement of profit", 4, lt("finance.documents.classify.says_it_is_a_profit_and")),
        (r"gross profit|net profit|net loss|profit before tax|profit after tax", 2, lt("finance.documents.classify.reports_profit_totals")),
        (r"total income|total revenue|total expenses|cost of (goods sold|sales)", 1, lt("finance.documents.classify.reports_income_and_expense_totals")),
    ),
    DocumentType.EXPENSE_REPORT: (
        (r"expense (report|claim|statement)|reimbursement", 4, lt("finance.documents.classify.says_it_is_an_expense_report")),
        (r"claimant|employee (name|id)|approved by", 1, lt("finance.documents.classify.has_claim_approval_details")),
    ),
    DocumentType.SALES_REPORT: (
        (r"sales (report|register|summary)", 4, lt("finance.documents.classify.says_it_is_a_sales_report")),
        (r"invoice (no|number)|bill no", 1, lt("finance.documents.classify.lists_invoice_numbers")),
        (r"\b(qty|quantity|units sold)\b", 1, lt("finance.documents.classify.lists_quantities")),
    ),
}

_HEADER_SIGNALS: dict[DocumentType, tuple[tuple[set[str], int, str], ...]] = {
    DocumentType.BANK_STATEMENT: (
        ({"withdrawal", "withdrawals", "debit", "dr", "withdrawal amt"}, 2, lt("finance.documents.classify.has_a_withdrawal_debit_column")),
        ({"deposit", "deposits", "credit", "cr", "deposit amt"}, 2, lt("finance.documents.classify.has_a_deposit_credit_column")),
        ({"balance", "closing balance", "running balance", "available balance"}, 2, lt("finance.documents.classify.has_a_running_balance_column")),
        ({"narration", "particulars"}, 1, lt("finance.documents.classify.has_a_narration_column")),
        ({"chq no", "cheque no", "ref no", "utr", "chq ref no"}, 1, lt("finance.documents.classify.has_cheque_reference_numbers")),
    ),
    DocumentType.TRANSACTION_EXPORT: (
        ({"transaction type", "type"}, 2, lt("finance.documents.classify.has_a_transaction_type_column")),
        ({"category"}, 2, lt("finance.documents.classify.has_a_category_column")),
        ({"amount"}, 1, lt("finance.documents.classify.has_a_single_amount_column")),
    ),
    DocumentType.SALES_REPORT: (
        ({"qty", "quantity", "units"}, 2, lt("finance.documents.classify.has_a_quantity_column")),
        ({"invoice no", "invoice number", "bill no"}, 2, lt("finance.documents.classify.has_an_invoice_number_column")),
        ({"rate", "unit price", "price"}, 1, lt("finance.documents.classify.has_a_price_column")),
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
