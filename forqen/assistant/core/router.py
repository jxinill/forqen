"""Deterministic question routing (no AI).

Used when no AI provider is available, and as a safety net when the model asks for no tools for a
question that clearly needs business data. The routing rules come from the registered modules.
"""

from __future__ import annotations

import re

from forqen.ai.providers import ToolCall
from forqen.services.auth import BusinessContext

from .periods import PeriodName
from .registry import ToolRegistry
from .scoring import select_modules

MAX_ROUTED_TOOLS = 6

_PERIOD_PATTERNS = (
    (r"\bthis month\b|\bmonth to date\b", PeriodName.THIS_MONTH),
    (r"\blast month\b|\bprevious month\b", PeriodName.LAST_MONTH),
    (r"\b(last|past) (3|three) months\b|\bquarter\b", PeriodName.LAST_3_MONTHS),
    (r"\b(last|past) (6|six) months\b", PeriodName.LAST_6_MONTHS),
    (r"\blast (financial|fiscal) year\b", PeriodName.LAST_FINANCIAL_YEAR),
    (r"\bthis (financial|fiscal) year\b|\bthis year\b|\bytd\b", PeriodName.THIS_FINANCIAL_YEAR),
)


def detect_period(question: str) -> PeriodName:
    text = question.lower()
    for pattern, period in _PERIOD_PATTERNS:
        if re.search(pattern, text):
            return period
    return PeriodName.ALL


def route(question: str, registry: ToolRegistry, ctx: BusinessContext) -> list[ToolCall]:
    """Tools for a question without AI. Only the modules the question is about are consulted (the same module scoring
    the planner uses), so a question about one module no longer pulls in another's tools through a shared word like
    "customers"; when the scoring is unsure, every module is."""
    text = question.lower()
    period = detect_period(question)
    selected = select_modules(question, registry.modules())
    modules = [m for m in registry.modules() if selected is None or m.id in selected]
    names: list[str] = []
    for module in modules:
        for rule in module.routes:
            if re.search(rule.pattern, text):
                names.extend(t for t in rule.tools if t not in names)
    names = [n for n in names if registry.is_permitted(ctx, n)]
    if not names:  # nothing matched: the first relevant module's default tools
        for module in modules:
            names = [t for t in module.default_tools if registry.is_permitted(ctx, t)]
            if names:
                break
    calls = []
    for name in names[:MAX_ROUTED_TOOLS]:
        tool = registry.resolve(name)
        declared = (tool.parameters or {}).get("properties", {}) if tool else {}
        if tool and tool.takes_period:
            args = {"period": period.value}
        elif "period_a" in declared and period is not PeriodName.ALL:  # compare tools: the period asked about
            args = {"period_a": period.value}
        else:
            args = {}
        calls.append(ToolCall(name, args))
    return calls
