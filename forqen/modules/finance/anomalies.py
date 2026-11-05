"""Deterministic unusual-transaction detection (no AI).

Rules, each explained to the user:
* Unusually large for its category: more than 3× the category's median and above its typical
  spread (median + 4 × median absolute deviation), with at least 5 transactions to compare.
* Large share of the period: one expense is more than 25% of all expenses (with 10+ expenses).
* Possible duplicate: same date, amount, type and counterparty recorded more than once.
"""

from __future__ import annotations

from forqen.i18n import tr

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median
from decimal import Decimal

from forqen.models.money import format_number, format_percent, percent, ratio
from .models import ProfitEffect, Transaction, normalise_key
from .money import format_money

MIN_CATEGORY_SAMPLES = 5
LARGE_SHARE = 0.25


@dataclass(frozen=True)
class Anomaly:
    transaction: Transaction
    rule: str
    reason: str


def find_unusual_transactions(transactions: Sequence[Transaction]) -> list[Anomaly]:
    found: dict[int, Anomaly] = {}

    by_group: dict[tuple, list[Transaction]] = defaultdict(list)
    for t in transactions:
        by_group[(t.txn_type, t.category)].append(t)
    for (txn_type, category), group in by_group.items():
        if len(group) < MIN_CATEGORY_SAMPLES:
            continue
        amounts = [t.amount_paise for t in group]
        mid = median(amounts)
        mad = median(abs(a - mid) for a in amounts) or mid * 0.1
        for t in group:
            if t.amount_paise > 3 * mid and t.amount_paise > mid + 4 * mad:
                found.setdefault(t.id, Anomaly(
                    t, "large_for_category",
                    tr("finance.anomalies.large_for_category", amount=format_money(t.amount_paise), times=format_number(ratio(t.amount_paise, Decimal(str(mid)))),
                       kind=txn_type.label.lower(), category=category, median=format_money(int(mid)), compared=len(group)),
                ))  # fmt: skip

    expenses = [t for t in transactions if t.txn_type.effect is ProfitEffect.EXPENSE]
    total = sum(t.amount_paise for t in expenses)
    if len(expenses) >= 10 and total > 0:
        for t in expenses:
            if t.amount_paise / total > LARGE_SHARE:
                found.setdefault(t.id, Anomaly(
                    t, "large_share",
                    f"This single expense is {format_percent(percent(t.amount_paise, total), 0)} of all {format_money(total)} "
                    "expenses in the period.",
                ))  # fmt: skip

    seen: dict[tuple, Transaction] = {}
    for t in sorted(transactions, key=lambda x: x.id):
        key = (t.date, t.amount_paise, t.txn_type, normalise_key(t.counterparty))
        if not t.counterparty.strip():
            continue
        if key in seen:
            found.setdefault(t.id, Anomaly(
                t, "possible_duplicate",
                f"Same date, amount, type and counterparty as another transaction ({seen[key].description or 'no description'}).",
            ))  # fmt: skip
        else:
            seen[key] = t

    return sorted(found.values(), key=lambda a: (a.transaction.date, a.transaction.id))
