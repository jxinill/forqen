"""Deterministic document-type detection with human-readable reasons.

A document is not treated as a bank statement just because it has dates and amounts:
each type needs its own evidence, and weak evidence produces "Other financial document"
with low confidence so the user decides.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import normalise_key
from .models import DocumentType

_TEXT_SIGNALS: dict[DocumentType, tuple[tuple[str, int, str], ...]] = {
    DocumentType.BANK_STATEMENT: (
        (r"statement of account|account statement|bank statement", 3, "says it is a bank/account statement"),
        (r"opening balance|closing balance|balance b/?f|brought forward", 2, "has opening/closing balances"),
        (r"\bifsc\b|account (no|number)|a/c no", 2, "mentions an account number or IFSC"),
        (r"\b(neft|rtgs|imps|upi)\b", 1, "has bank transfer references (NEFT/RTGS/IMPS/UPI)"),
    ),
    DocumentType.PROFIT_AND_LOSS: (
        (r"profit (and|&) loss|income statement|statement of profit", 4, "says it is a profit and loss statement"),
        (r"gross profit|net profit|net loss|profit before tax|profit after tax", 2, "reports profit totals"),
        (r"total income|total revenue|total expenses|cost of (goods sold|sales)", 1, "reports income and expense totals"),
    ),
    DocumentType.EXPENSE_REPORT: (
        (r"expense (report|claim|statement)|reimbursement", 4, "says it is an expense report or claim"),
        (r"claimant|employee (name|id)|approved by", 1, "has claim approval details"),
    ),
    DocumentType.SALES_REPORT: (
        (r"sales (report|register|summary)", 4, "says it is a sales report"),
        (r"invoice (no|number)|bill no", 1, "lists invoice numbers"),
        (r"\b(qty|quantity|units sold)\b", 1, "lists quantities"),
    ),
}

_HEADER_SIGNALS: dict[DocumentType, tuple[tuple[set[str], int, str], ...]] = {
    DocumentType.BANK_STATEMENT: (
        ({"withdrawal", "withdrawals", "debit", "dr", "withdrawal amt"}, 2, "has a withdrawal/debit column"),
        ({"deposit", "deposits", "credit", "cr", "deposit amt"}, 2, "has a deposit/credit column"),
        ({"balance", "closing balance", "running balance", "available balance"}, 2, "has a running balance column"),
        ({"narration", "particulars"}, 1, "has a narration column"),
        ({"chq no", "cheque no", "ref no", "utr", "chq ref no"}, 1, "has cheque/reference numbers"),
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
        ({"claimant", "employee", "reimbursable", "receipt"}, 2, "has expense-claim columns"),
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
        return DocumentType.OTHER, "low", ["Not enough clear signs of a statement, report or transaction list."]
    confidence = "high" if top >= 4 and top - second >= 2 else "medium" if top - second >= 1 else "low"
    return best, confidence, reasons[best]
