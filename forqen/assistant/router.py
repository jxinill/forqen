"""Deterministic question routing (no AI).

Used when no AI provider is available, and as a safety net when the model asks for no tools
for a question that clearly needs business data.
"""

from __future__ import annotations

import re

from forqen.ai.providers import ToolCall

from .periods import PeriodName

_PERIOD_PATTERNS = (
    (r"\bthis month\b|\bmonth to date\b", PeriodName.THIS_MONTH),
    (r"\blast month\b|\bprevious month\b", PeriodName.LAST_MONTH),
    (r"\b(last|past) (3|three) months\b|\bquarter\b", PeriodName.LAST_3_MONTHS),
    (r"\b(last|past) (6|six) months\b", PeriodName.LAST_6_MONTHS),
    (r"\blast (financial|fiscal) year\b", PeriodName.LAST_FINANCIAL_YEAR),
    (r"\bthis (financial|fiscal) year\b|\bthis year\b|\bytd\b", PeriodName.THIS_FINANCIAL_YEAR),
)

_INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"report|summar|overall|overview|performance|how (am i|are we|is my business) doing|health", (
        "get_financial_summary", "compare_periods", "get_expense_breakdown", "get_receivables", "get_financial_insights")),
    (r"unusual|anomal|suspicious|odd|strange|duplicate", ("find_unusual_transactions",)),
    (r"invoice|outstanding|receivable|owe|overdue|unpaid|collect", ("get_receivables",)),
    (r"\badvert|\bads?\b|roas|marketing|campaign|\bcpc\b|\bctr\b", ("get_advertising_performance",)),
    (r"compare|versus|\bvs\.?\b|previous month|month.on.month|increase|decrease|grew|fell|drop|why", ("compare_periods",)),
    (r"expense|spend|spent|cost|categor", ("get_expense_breakdown",)),
    (r"revenue|sales|income|earn|customer", ("get_financial_summary", "get_revenue_breakdown")),
    (r"profit|loss|margin", ("get_financial_summary",)),
    (r"trend|monthly|each month|by month", ("get_monthly_trend",)),
    (r"insight|observation|risk|warning", ("get_financial_insights",)),
    (r"what data|which data|coverage|how many transactions|date range", ("get_data_coverage",)),
)  # fmt: skip

_PERIODLESS = {"compare_periods", "get_receivables", "get_data_coverage", "calculate_metric"}


def detect_period(question: str) -> PeriodName:
    text = question.lower()
    for pattern, period in _PERIOD_PATTERNS:
        if re.search(pattern, text):
            return period
    return PeriodName.ALL


def route(question: str) -> list[ToolCall]:
    text = question.lower()
    period = detect_period(question)
    names: list[str] = []
    for pattern, tools in _INTENTS:
        if re.search(pattern, text):
            names.extend(t for t in tools if t not in names)
    if not names:
        names = ["get_financial_summary"]
    return [ToolCall(n, {} if n in _PERIODLESS else {"period": period.value}) for n in names[:6]]
