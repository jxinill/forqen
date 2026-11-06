"""Derived figures: differences, percentage differences and ratios between figures from different tools.

Deterministic and module-agnostic. Two figures are compared only when they have the same unit, the same
explicit period (start and end dates) and the same business. Every derived figure names the two source
figures it came from. Comparisons that break a rule are refused, with the reason, never approximated.

Requests come from two places:
* the model, through the core tool ``core.compare_figures`` (pairs of "tool:label" references);
* automatically, for comparison questions ("than", "vs", "compare", ...), between the headline figures of
  tools from different modules.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from forqen.models.money import format_inr, format_number, format_percent, percent, ratio, shared_decimals

from .contracts import Fact, ToolResult

COMPARE_TOOL = "core.compare_figures"
DERIVED_TOOL = "core.derived_figures"
COMPARISON_WORDS = re.compile(
    r"\b(than|vs\.?|versus|compare[ds]?|comparison|difference|differ|gap|higher|lower|more|less|bigger|smaller|match)\b",
    re.IGNORECASE,
)

COMPARE_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "pairs": {
            "type": "array",
            "description": "Figures to compare, each as {\"a\": \"tool_name:Figure label\", \"b\": \"tool_name:Figure label\"}. "
            "Use the tools' own names and the figure labels they return. Only figures with the same unit and period are compared.",
            "items": {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a", "b"]},
        }
    },
    "required": ["pairs"],
}
COMPARE_DESCRIPTION = (
    "Compute the difference, percentage difference and ratio between figures returned by other tools in this answer "
    "(for example sales booked vs revenue received). Call it together with the tools that produce those figures."
)


@dataclass(frozen=True)
class FigureRef:
    tool: str
    label: str

    @classmethod
    def parse(cls, text: str) -> FigureRef:
        tool, _, label = str(text).partition(":")
        return cls(tool.strip().replace("__", ".", 1), label.strip())

    def __str__(self) -> str:
        return f"{self.tool}:{self.label}"


def _find(results: Sequence[ToolResult], ref: FigureRef) -> tuple[ToolResult, Fact] | None:
    for result in results:
        if result.tool == ref.tool and (fact := result.fact(ref.label)) is not None:
            return result, fact
    return None


def _display(amount: int | Decimal, unit: str, *, signed: bool = False, decimals: int = 0) -> str:
    if unit == "paise":
        text = format_inr(int(amount), decimals=decimals)
        return f"+{text}" if signed and amount > 0 else text
    if unit == "count":
        return f"{int(amount):+,}" if signed else f"{int(amount):,}"
    return f"{format_number(amount, 1, signed=True)} percentage points" if signed else format_percent(amount)


def _paise_decimals(fact: Fact) -> int:
    return 2 if fact.unit == "paise" and "." in fact.value else 0


def _refusal(a: FigureRef, b: FigureRef, found_a, found_b) -> str | None:
    if found_a is None or found_b is None:
        return f"Cannot compare {a} with {b}: {'the first' if found_a is None else 'the second'} figure was not returned."
    (ra, fa), (rb, fb) = found_a, found_b
    if not fa.unit or fa.unit != fb.unit:
        return f"Cannot compare {a} with {b}: different units ({fa.unit or 'not a figure'} vs {fb.unit or 'not a figure'})."
    if ra.period_start is None or ra.period_end is None or rb.period_start is None or rb.period_end is None:
        return f"Cannot compare {a} with {b}: one of them covers all recorded dates, which differ by module. Choose a specific period."
    if (ra.period_start, ra.period_end) != (rb.period_start, rb.period_end):
        return f"Cannot compare {a} with {b}: they cover different periods ({ra.period} vs {rb.period})."
    if ra.business_id != rb.business_id:
        return f"Cannot compare {a} with {b}: they belong to different businesses."
    return None


def derive(results: Sequence[ToolResult], pairs: Sequence[tuple[FigureRef, FigureRef]], *, minimum: int = 0) -> ToolResult | None:
    """A result holding the derived figures (and any refused comparisons), or None when nothing was asked. `minimum`
    is the answer's money precision (2 when other outputs in the answer show paise)."""
    facts: list[Fact] = []
    refused: list[str] = []
    period, seen = "", set()
    for a, b in pairs:
        if (a, b) in seen or a == b:
            continue
        seen.add((a, b))
        found_a, found_b = _find(results, a), _find(results, b)
        if reason := _refusal(a, b, found_a, found_b):
            refused.append(reason)
            continue
        (ra, fa), (_, fb) = found_a, found_b
        period = period or ra.period
        source = f"{a} and {b}"
        diff = fa.amount - fb.amount
        # Both sides are restated next to their difference, at one precision (with paise if either has paise), so the
        # three displayed figures add up exactly as displayed.
        decimals = max(shared_decimals((fa.amount, fb.amount)), minimum) if fa.unit == "paise" else 0
        label_a, label_b = (fa.label, fb.label) if fa.label != fb.label else (f"{fa.label} ({a.tool})", f"{fb.label} ({b.tool})")
        facts.append(Fact(label_a, _display(fa.amount, fa.unit, decimals=decimals), amount=fa.amount, unit=fa.unit, source=str(a)))
        facts.append(Fact(label_b, _display(fb.amount, fb.unit, decimals=decimals), amount=fb.amount, unit=fb.unit, source=str(b)))
        facts.append(Fact(f"{fa.label} minus {fb.label}", _display(diff, fa.unit, signed=True, decimals=decimals), amount=diff,
                          unit=fa.unit, source=source))  # fmt: skip
        if fa.unit in ("paise", "count") and fb.amount:
            pct = percent(diff, fb.amount)  # exact; shown rounded half up
            times = ratio(fa.amount, fb.amount)
            facts.append(Fact(f"{fa.label} vs {fb.label} (difference %)", format_percent(pct, signed=True), amount=pct,
                              unit="percent", source=source))  # fmt: skip
            facts.append(Fact(f"{fa.label} ÷ {fb.label}", f"{format_number(times, 2)}×", amount=times, source=source))
        elif fa.unit in ("paise", "count"):
            refused.append(f"No percentage or ratio for {a} vs {b}: the second figure is zero.")
    if not facts and not refused:
        return None
    return ToolResult(
        DERIVED_TOOL, "Figures compared by ForQen", period, "Computed by ForQen from the figures returned above",
        "Each comparison shows A, B and Difference = A − B at one precision (with paise when either has paise). "
        "Difference % = (A − B) ÷ B × 100. Ratio = A ÷ B. Only figures with the same unit, the same "
        "period dates and the same business are compared; each line names its two source figures.",
        tuple(facts), missing=tuple(refused), money_decimals=minimum or max((_paise_decimals(f) for f in facts), default=0),
    )  # fmt: skip


def requested_pairs(arguments: dict[str, Any]) -> list[tuple[FigureRef, FigureRef]]:
    pairs = []
    for item in (arguments or {}).get("pairs") or []:
        if isinstance(item, dict) and item.get("a") and item.get("b"):
            pairs.append((FigureRef.parse(item["a"]), FigureRef.parse(item["b"])))
    return pairs


def automatic_pairs(question: str, results: Sequence[ToolResult]) -> list[tuple[FigureRef, FigureRef]]:
    """For comparison questions: the headline figures of tools from different modules, compared pairwise."""
    if not COMPARISON_WORDS.search(question or ""):
        return []
    headlines: dict[str, FigureRef] = {}
    for result in results:
        namespace = result.tool.split(".", 1)[0]
        fact = next((f for f in result.facts if f.headline), None)
        if fact is not None and namespace not in headlines and not result.error:
            headlines[namespace] = FigureRef(result.tool, fact.label)
    refs = list(headlines.values())
    return [(refs[i], refs[j]) for i in range(len(refs)) for j in range(i + 1, len(refs))]


__all__ = ["COMPARE_TOOL", "DERIVED_TOOL", "FigureRef", "automatic_pairs", "derive", "requested_pairs"]
