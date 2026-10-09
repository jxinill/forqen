"""Synthetic dashboard figures — DEMO PLACEHOLDER.

These numbers are generated, not calculated from any records. They are deterministic per
business so the dashboard is stable between reloads. Finance AI (Phase 1) replaces this
with figures computed from real ledger data.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import date

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class DemoOverview:
    months: tuple[str, ...]
    revenue_lakh: tuple[float, ...]
    expenses_lakh: tuple[float, ...]
    receivables_lakh: float
    receivables_change_lakh: float
    low_stock_items: int
    low_stock_change: int
    is_synthetic: bool = True

    @property
    def latest_revenue(self) -> float:
        return self.revenue_lakh[-1]

    @property
    def revenue_change_pct(self) -> float:
        previous = self.revenue_lakh[-2]
        return (self.revenue_lakh[-1] - previous) / previous * 100

    def margin_pct(self, index: int = -1) -> float:
        revenue = self.revenue_lakh[index]
        return (revenue - self.expenses_lakh[index]) / revenue * 100

    @property
    def margin_change_pts(self) -> float:
        return self.margin_pct(-1) - self.margin_pct(-2)


def _last_months(end: date, count: int) -> tuple[str, ...]:
    labels = []
    year, month = end.year, end.month
    for _ in range(count):
        labels.append(f"{_MONTHS[month - 1]} {str(year)[-2:]}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return tuple(reversed(labels))


def demo_overview(business_id: str, *, end: date | None = None, months: int = 6) -> DemoOverview:
    seed = int(hashlib.sha256(business_id.encode("utf-8")).hexdigest()[:12], 16)
    rng = random.Random(seed)

    base_revenue = rng.uniform(8, 40)
    revenue, expenses = [], []
    for i in range(months):
        r = base_revenue * (1 + 0.035 * i) * rng.uniform(0.94, 1.06)
        revenue.append(round(r, 1))
        expenses.append(round(r * rng.uniform(0.62, 0.78), 1))

    return DemoOverview(
        months=_last_months(end or date.today(), months),
        revenue_lakh=tuple(revenue),
        expenses_lakh=tuple(expenses),
        receivables_lakh=round(revenue[-1] * rng.uniform(0.10, 0.22), 1),
        receivables_change_lakh=round(rng.uniform(-1.5, 0.8), 1),
        low_stock_items=rng.randint(2, 14),
        low_stock_change=rng.randint(-3, 3),
    )
