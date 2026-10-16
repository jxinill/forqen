"""Rule-based financial insights.

Each insight states the comparison behind it, and appears only when the data supports it.
`InsightEngine` is the extension point: an AI-backed engine can later implement the same
interface (for example, to phrase observations in plain Hindi or English) while these
transparent rules remain the source of the numbers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol
from decimal import Decimal

from forqen.models.money import change_percent, format_percent, one_view

from .calculations import CategoryRow, MonthlyRow, ReceivablesSummary, Totals
from .models import DEFAULT_CATEGORY
from .money import format_money

CHANGE_THRESHOLD_PCT = 10.0  # Month-on-month change worth mentioning
CONCENTRATION_THRESHOLD_PCT = 35.0  # One category's share of expenses worth mentioning
UNCATEGORISED_THRESHOLD_PCT = 10.0


class InsightKind(StrEnum):
    WARNING = "warning"
    POSITIVE = "positive"
    INFO = "info"


@dataclass(frozen=True)
class Insight:
    kind: InsightKind
    title: str
    explanation: str
    rule: str


@dataclass(frozen=True)
class InsightInput:
    totals: Totals
    monthly: Sequence[MonthlyRow]
    categories: Sequence[CategoryRow]
    receivables: ReceivablesSummary
    today: date


class InsightEngine(Protocol):
    def generate(self, data: InsightInput) -> list[Insight]: ...


def _pct_change(previous: int, current: int) -> Decimal:
    return change_percent(current, previous)  # exact; callers only use it when previous > 0


def _money(paise: int) -> str:
    return format_money(paise)


class RuleBasedInsightEngine:
    """Transparent Python rules. No AI service, no API key."""

    def generate(self, data: InsightInput) -> list[Insight]:
        """The insights are shown together, so they are one money view (one precision for every amount in them)."""
        return one_view(lambda: self._generate(data))[0]

    def _generate(self, data: InsightInput) -> list[Insight]:
        insights: list[Insight] = []
        if data.totals.transaction_count == 0:
            insights.append(
                Insight(
                    InsightKind.INFO,
                    "No transactions in the selected period",
                    "Import records or widen the date range to see profit and spending insights.",
                    "data_available",
                )
            )
        else:
            insights += self._month_on_month(data)
            insights += self._loss_months(data)
            insights += self._category_concentration(data)
        insights += self._overdue_invoices(data)

        order = {InsightKind.WARNING: 0, InsightKind.POSITIVE: 1, InsightKind.INFO: 2}
        return sorted(insights, key=lambda i: order[i.kind])

    @staticmethod
    def complete_months(data: InsightInput) -> list[MonthlyRow]:
        """Months with data, excluding the current month (still in progress)."""
        current = data.today.replace(day=1)
        return [m for m in data.monthly if m.month < current]

    def _month_on_month(self, data: InsightInput) -> list[Insight]:
        months = self.complete_months(data)
        if len(months) < 2:
            return [
                Insight(
                    InsightKind.INFO,
                    "Not enough history for month-on-month comparisons",
                    f"Comparisons need at least two complete months in the selected period; found {len(months)}. "
                    "The current month is left out because it is still in progress.",
                    "month_on_month",
                )
            ]

        previous, latest = months[-2], months[-1]
        found: list[Insight] = []

        if previous.expenses_paise > 0:
            change = _pct_change(previous.expenses_paise, latest.expenses_paise)
            basis = (
                f"{latest.label}: {_money(latest.expenses_paise)} vs {previous.label}: "
                f"{_money(previous.expenses_paise)} ({format_percent(change, signed=True)})."
            )
            if change >= CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.WARNING, f"Expenses rose {format_percent(change, 0)} in {latest.label}", basis, "expenses_mom"))
            elif change <= -CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.POSITIVE, f"Expenses fell {format_percent(abs(change), 0)} in {latest.label}", basis, "expenses_mom"))

        if previous.revenue_paise > 0:
            change = _pct_change(previous.revenue_paise, latest.revenue_paise)
            basis = (
                f"{latest.label}: {_money(latest.revenue_paise)} vs {previous.label}: "
                f"{_money(previous.revenue_paise)} ({format_percent(change, signed=True)})."
            )
            if change <= -CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.WARNING, f"Revenue declined {format_percent(abs(change), 0)} in {latest.label}", basis, "revenue_mom"))
            elif change >= CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.POSITIVE, f"Revenue grew {format_percent(change, 0)} in {latest.label}", basis, "revenue_mom"))

        if len(months) >= 3:
            last_three = months[-3:]
            if last_three[0].revenue_paise > last_three[1].revenue_paise > last_three[2].revenue_paise:
                found.append(
                    Insight(
                        InsightKind.WARNING,
                        "Revenue has fallen two months in a row",
                        " → ".join(f"{m.label}: {_money(m.revenue_paise)}" for m in last_three) + ".",
                        "revenue_streak",
                    )
                )
        return found

    def _loss_months(self, data: InsightInput) -> list[Insight]:
        months = self.complete_months(data)
        losses = [m for m in months if m.net_profit_paise < 0]
        if not losses:
            return []
        detail = ", ".join(f"{m.label} ({_money(m.net_profit_paise)})" for m in losses)
        return [
            Insight(
                InsightKind.WARNING,
                f"Net loss in {len(losses)} of {len(months)} complete months",
                f"Expenses were higher than revenue in: {detail}.",
                "loss_months",
            )
        ]

    def _category_concentration(self, data: InsightInput) -> list[Insight]:
        found: list[Insight] = []
        categories = list(data.categories)
        total = sum(c.amount_paise for c in categories)
        if total <= 0:
            return found

        uncategorised = next((c for c in categories if c.category == DEFAULT_CATEGORY), None)
        if uncategorised and uncategorised.share_pct >= UNCATEGORISED_THRESHOLD_PCT:
            found.append(
                Insight(
                    InsightKind.INFO,
                    f"{format_percent(uncategorised.share_pct, 0)} of expenses have no category",
                    f"{_money(uncategorised.amount_paise)} of {_money(total)} is uncategorised. "
                    "Adding categories in your file makes the spending breakdown more useful.",
                    "uncategorised",
                )
            )

        named = [c for c in categories if c.category != DEFAULT_CATEGORY]
        if len(categories) >= 2 and named and named[0].share_pct >= CONCENTRATION_THRESHOLD_PCT:
            top = named[0]
            found.append(
                Insight(
                    InsightKind.INFO,
                    f"{top.category} is {format_percent(top.share_pct, 0)} of your expenses",
                    f"{_money(top.amount_paise)} of {_money(total)} total expenses in the selected period. "
                    f"Categories above {format_percent(CONCENTRATION_THRESHOLD_PCT, 0)} are worth reviewing.",
                    "category_concentration",
                )
            )
        return found

    @staticmethod
    def _overdue_invoices(data: InsightInput) -> list[Insight]:
        r = data.receivables
        if r.overdue_count == 0:
            return []
        oldest = r.oldest_overdue
        oldest_text = (
            f" The oldest is {oldest.invoice.invoice_number} ({oldest.invoice.customer_name}), "
            f"{oldest.days_overdue} days past its due date."
            if oldest
            else ""
        )
        noun = "invoice is" if r.overdue_count == 1 else "invoices are"
        return [
            Insight(
                InsightKind.WARNING,
                f"{r.overdue_count} {noun} overdue",
                f"{_money(r.overdue_paise)} is past its due date, out of {_money(r.outstanding_paise)} outstanding "
                f"in total (as of {data.today:%d %b %Y}).{oldest_text}",
                "overdue_invoices",
            )
        ]
