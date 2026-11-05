"""Rule-based financial insights.

Each insight states the comparison behind it, and appears only when the data supports it.
`InsightEngine` is the extension point: an AI-backed engine can later implement the same
interface (for example, to phrase observations in plain Hindi or English) while these
transparent rules remain the source of the numbers.
"""

from __future__ import annotations

from forqen.i18n import tr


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
                    tr("finance.insights.no_transactions_in_the_selected_period"),
                    tr("finance.insights.import_records_or_widen_the_date"),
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
                    tr("finance.insights.not_enough_history_for_month_on"),
                    tr("finance.insights.comparisons_need_at_least_two_complete", months=len(months)),
                    "month_on_month",
                )
            ]

        previous, latest = months[-2], months[-1]
        found: list[Insight] = []

        if previous.expenses_paise > 0:
            change = _pct_change(previous.expenses_paise, latest.expenses_paise)
            basis = (
                tr("finance.insights.vs", label=latest.label, expenses_paise=_money(latest.expenses_paise), label2=previous.label, expenses_paise2=_money(previous.expenses_paise), change=format_percent(change, signed=True))
            )
            if change >= CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.WARNING, tr("finance.insights.expenses_rose_in", change=format_percent(change, 0), label=latest.label), basis, "expenses_mom"))
            elif change <= -CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.POSITIVE, tr("finance.insights.expenses_fell_in", change=format_percent(abs(change), 0), label=latest.label), basis, "expenses_mom"))

        if previous.revenue_paise > 0:
            change = _pct_change(previous.revenue_paise, latest.revenue_paise)
            basis = (
                tr("finance.insights.vs_2", label=latest.label, revenue_paise=_money(latest.revenue_paise), label2=previous.label, revenue_paise2=_money(previous.revenue_paise), change=format_percent(change, signed=True))
            )
            if change <= -CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.WARNING, tr("finance.insights.revenue_declined_in", change=format_percent(abs(change), 0), label=latest.label), basis, "revenue_mom"))
            elif change >= CHANGE_THRESHOLD_PCT:
                found.append(Insight(InsightKind.POSITIVE, tr("finance.insights.revenue_grew_in", change=format_percent(change, 0), label=latest.label), basis, "revenue_mom"))

        if len(months) >= 3:
            last_three = months[-3:]
            if last_three[0].revenue_paise > last_three[1].revenue_paise > last_three[2].revenue_paise:
                found.append(
                    Insight(
                        InsightKind.WARNING,
                        tr("finance.insights.revenue_has_fallen_two_months_in"),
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
                tr("finance.insights.net_loss_in_of_complete_months", losses=len(losses), months=len(months)),
                tr("finance.insights.expenses_were_higher_than_revenue_in", detail=detail),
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
                    tr("finance.insights.of_expenses_have_no_category", share_pct=format_percent(uncategorised.share_pct, 0)),
                    tr("finance.insights.of_is_uncategorised_adding_categories_in", amount_paise=_money(uncategorised.amount_paise), total=_money(total)),
                    "uncategorised",
                )
            )

        named = [c for c in categories if c.category != DEFAULT_CATEGORY]
        if len(categories) >= 2 and named and named[0].share_pct >= CONCENTRATION_THRESHOLD_PCT:
            top = named[0]
            found.append(
                Insight(
                    InsightKind.INFO,
                    tr("finance.insights.is_of_your_expenses", category=top.category, share_pct=format_percent(top.share_pct, 0)),
                    tr("finance.insights.of_total_expenses_in_the_selected", amount_paise=_money(top.amount_paise), total=_money(total), CONCENTRATION_THRESHOLD_PCT=format_percent(CONCENTRATION_THRESHOLD_PCT, 0)),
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
            tr("finance.insights.the_oldest_is_days_past_its", invoice_number=oldest.invoice.invoice_number, customer_name=oldest.invoice.customer_name, days_overdue=oldest.days_overdue)
            if oldest
            else ""
        )
        title = tr("finance.insights.one_invoice_overdue") if r.overdue_count == 1 else tr("finance.insights.invoices_overdue", count=r.overdue_count)
        return [
            Insight(
                InsightKind.WARNING,
                title,
                tr("finance.insights.is_past_its_due_date_out", overdue_paise=_money(r.overdue_paise), outstanding_paise=_money(r.outstanding_paise), today=data.today, oldest_text=oldest_text),
                "overdue_invoices",
            )
        ]
