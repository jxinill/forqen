"""Money received and paid that is not yet linked to an invoice or a bill: everyday sales, and suggested links.

Everyday sales are takings a business never invoices: counter, dine-in, cash, UPI and card sales and delivery platform
payouts. They are recognised by the transaction's category (or, without a category, its description), never by its
amount. In the CA pack they are summed per month instead of being listed one by one as "not linked to an invoice".

A suggested link: a transaction whose description contains the number of an invoice (money in) or a bill (money out)
of this business, for no more than what is still due on it. Forqen only suggests: the owner links it with one tap or
says "Not this one" (remembered). The usual rules apply when linking: a transaction pays one invoice once, never more
than is due, and a transaction never covers bills for more than its own amount.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from forqen.models.parties import name_key

from .bills import BillView
from .calculations import InvoiceView
from .models import ProfitEffect, Transaction

EVERYDAY_SALES = re.compile(
    r"\b(?:counter|dine[- ]?in|take ?away|walk[- ]?in|retail|shop|daily|cash|upi|card|pos|delivery platform|platform payout|"
    r"swiggy|zomato|payout)s?\b", re.IGNORECASE)  # fmt: skip
MIN_NUMBER_LENGTH = 3  # shorter invoice or bill numbers ("12") would match too much text


def is_everyday_sales(txn: Transaction) -> bool:
    """Income categorised as everyday takings (counter, dine-in, cash, UPI, card, delivery platform payouts)."""
    if txn.txn_type.effect is not ProfitEffect.REVENUE:
        return False
    category = (txn.category or "").strip()
    text = category if category and category.lower() != "uncategorised" else txn.description
    return bool(EVERYDAY_SALES.search(text or ""))


@dataclass(frozen=True)
class LinkSuggestion:
    kind: str  # "invoice" or "bill"
    transaction: Transaction
    target_id: int  # the invoice or bill id
    number: str  # the invoice or bill number found in the description
    party: str  # customer or supplier
    amount_paise: int  # what the link would record: the transaction's (unlinked) amount
    outstanding_paise: int  # still due on the invoice or bill

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.transaction.id}:{self.target_id}"


def _number_pattern(number: str) -> re.Pattern[str] | None:
    text = number.strip()
    if len(text) < MIN_NUMBER_LENGTH or not any(c.isdigit() for c in text):
        return None
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(text)}(?![A-Za-z0-9])", re.IGNORECASE)


def _pick(found: list[tuple[str, int, str, int]], counterparty: str) -> tuple[str, int, str, int] | None:
    """One clear target: the only match, or the only one whose party is the transaction's counterparty."""
    if len(found) == 1:
        return found[0]
    same_party = [f for f in found if counterparty and name_key(f[2]) == name_key(counterparty)]
    return same_party[0] if len(same_party) == 1 else None


def suggest_links(transactions: Iterable[Transaction], invoices: Sequence[InvoiceView], bills: Sequence[BillView], *,
                  invoice_linked: set[int], bill_linked: dict[int, int],
                  dismissed: set[tuple[str, int, int]] = frozenset()) -> list[LinkSuggestion]:  # fmt: skip
    """Suggested links, newest transaction first. `invoice_linked`: transactions already paying an invoice; `bill_linked`:
    transaction id → paise already linked to bills; `dismissed`: (kind, transaction id, target id) the owner rejected."""
    open_invoices = [(v.invoice.invoice_number, v.invoice.id, v.invoice.customer_name, v.outstanding_paise, p)
                     for v in invoices if v.outstanding_paise > 0 and (p := _number_pattern(v.invoice.invoice_number))]  # fmt: skip
    open_bills = [(v.bill.bill_number, v.bill.id, v.bill.supplier_name, v.outstanding_paise, p)
                  for v in bills if v.outstanding_paise > 0 and (p := _number_pattern(v.bill.bill_number))]  # fmt: skip
    out: list[LinkSuggestion] = []
    for t in transactions:
        direction = t.txn_type.cash_direction
        if direction == "in" and t.invoice_id is None and t.id not in invoice_linked:
            found = [(n, i, party, left) for n, i, party, left, p in open_invoices if p.search(t.description) and t.amount_paise <= left]
            if (pick := _pick(found, t.counterparty)) and ("invoice", t.id, pick[1]) not in dismissed:
                out.append(LinkSuggestion("invoice", t, pick[1], pick[0], pick[2], t.amount_paise, pick[3]))
        elif direction == "out":
            free = t.amount_paise - bill_linked.get(t.id, 0)
            if free <= 0:
                continue
            found = [(n, i, party, left) for n, i, party, left, p in open_bills if p.search(t.description) and free <= left]
            if (pick := _pick(found, t.counterparty)) and ("bill", t.id, pick[1]) not in dismissed:
                out.append(LinkSuggestion("bill", t, pick[1], pick[0], pick[2], free, pick[3]))
    return sorted(out, key=lambda s: (s.transaction.date, s.transaction.id), reverse=True)


__all__ = ["EVERYDAY_SALES", "LinkSuggestion", "is_everyday_sales", "suggest_links"]
