"""The Financial Assistant orchestrator: plan → retrieve verified data → explain → check grounding."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from forqen.ai.providers import AIProvider, ChatMessage, ToolCall
from forqen.errors import AIProviderError
from forqen.services.auth import BusinessContext

from .grounding import unverified_figures
from .router import route
from .tools import AssistantTools, ToolResult, results_payload

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 6
HISTORY_TURNS = 6

PLANNER_PROMPT = """You are the planning step of Forqen, a financial assistant for small and medium-sized businesses in India.
Decide which read-only Forqen tools are needed to answer the user's latest question from their own verified records.
- Call every tool needed (at most {max_calls}). Prefer specific periods: "last month" = previous complete calendar month.
- Only pass platform figures (attributed revenue, clicks, impressions, conversions) or metric inputs the user actually stated.
- If the question is general knowledge (e.g. "what is ROAS?") and needs no business data, answer briefly in text instead.
Today's date is {today}. Amounts are in Indian rupees (INR)."""

ANSWER_PROMPT = """You are Forqen's financial assistant for a small business owner in India. Write the answer to the user's question.
Rules — these are strict:
1. Use ONLY the figures in VERIFIED DATA below or figures the user wrote. Never invent, estimate or adjust a number.
   Copy amounts exactly as written (₹ with Indian digit grouping).
2. Always say which period and data source the figures cover.
3. If VERIFIED DATA lists something as missing or an error, say clearly what is missing and what the user can provide. Do not guess.
4. Structure the reply with these short sections when relevant:
   **What your records show** (verified facts) · **What this suggests** (your interpretation, labelled as such) ·
   **Suggested next steps** (recommendations, labelled as suggestions) · **What's missing** (only if something is missing).
5. Values marked "provided" came from the user; values marked "estimate" are estimates — say so.
6. Revenue is not cash received; profit is not cash flow; invoices are not revenue; ROAS is not ROI or profit.
7. Be concise and plain-English. No tables wider than 4 columns. You cannot change records or make payments.

VERIFIED DATA (JSON from Forqen's calculations):
{data}"""


class AnswerMode(StrEnum):
    AI = "ai"  # model-written explanation grounded in tool results
    AI_GENERAL = "ai_general"  # model answered a general question without business data
    OFFLINE = "offline"  # no AI available: verified figures only
    AI_ERROR = "ai_error"  # AI failed: verified figures only, with the error


@dataclass(frozen=True)
class AssistantAnswer:
    question: str
    text: str
    mode: AnswerMode
    results: tuple[ToolResult, ...] = ()
    unverified: tuple[str, ...] = ()
    provider_label: str = ""
    error: str = ""
    planned_by: str = ""  # "ai" | "rules"

    @property
    def is_ai_written(self) -> bool:
        return self.mode in (AnswerMode.AI, AnswerMode.AI_GENERAL)


@dataclass
class FinancialAssistant:
    provider: AIProvider
    tools: AssistantTools

    def _history(self, history: Sequence[ChatMessage]) -> list[ChatMessage]:
        return [m for m in history if m.role in ("user", "assistant")][-HISTORY_TURNS * 2 :]

    def _run(self, ctx: BusinessContext, calls: Sequence[ToolCall], share_names: bool) -> tuple[ToolResult, ...]:
        unique: list[ToolCall] = []
        for call in calls:
            if not any(c.name == call.name and c.arguments == call.arguments for c in unique):
                unique.append(call)
        return tuple(self.tools.run(ctx, call, share_names=share_names) for call in unique[:MAX_TOOL_CALLS])

    def answer(
        self,
        ctx: BusinessContext,
        question: str,
        history: Sequence[ChatMessage] = (),
        *,
        share_names: bool = False,
    ) -> AssistantAnswer:
        question = question.strip()
        if not question:
            raise ValueError("Empty question")
        today = self.tools.today()  # same clock as every calculation

        if not self.provider.available:
            results = self._run(ctx, route(question), share_names)
            return AssistantAnswer(question, offline_text(results, getattr(self.provider, "reason", "")),
                                   AnswerMode.OFFLINE, results, planned_by="rules")  # fmt: skip

        messages = [*self._history(history), ChatMessage("user", question)]
        try:
            plan = self.provider.chat(
                messages,
                system=PLANNER_PROMPT.format(max_calls=MAX_TOOL_CALLS, today=today.isoformat()),
                tools=self.tools.specs,
            )
            planned_by = "ai"
            calls = list(plan.tool_calls)
            if not calls:
                if plan.text and not _needs_data(question):
                    return AssistantAnswer(question, plan.text, AnswerMode.AI_GENERAL, provider_label=self.provider.label,
                                           planned_by="ai")  # fmt: skip
                calls, planned_by = route(question), "rules"
            results = self._run(ctx, calls, share_names)
            reply = self.provider.chat(messages, system=ANSWER_PROMPT.format(data=results_payload(results)))
        except AIProviderError as exc:
            logger.info("Assistant fell back to verified figures: %s", exc.user_message)
            results = self._run(ctx, route(question), share_names)
            return AssistantAnswer(question, offline_text(results, exc.user_message), AnswerMode.AI_ERROR, results,
                                   provider_label=self.provider.label, error=exc.user_message, planned_by="rules")  # fmt: skip

        verified_texts = [r.as_text() for r in results] + [question]
        return AssistantAnswer(
            question, reply.text, AnswerMode.AI, results,
            unverified=tuple(unverified_figures(reply.text, verified_texts)),
            provider_label=self.provider.label, planned_by=planned_by,
        )  # fmt: skip


_DATA_WORDS = ("my ", "our ", "revenue", "expense", "profit", "invoice", "sales", "spend", "spent", "cash", "last month",
               "this month", "transactions", "customers", "report")  # fmt: skip


def _needs_data(question: str) -> bool:
    text = f" {question.lower()} "
    return any(word in text for word in _DATA_WORDS)


def offline_text(results: Sequence[ToolResult], reason: str = "") -> str:
    """A plain, non-AI rendering of verified results."""
    lines = ["**AI explanation is not available**" + (f": {reason}" if reason else "."),
             "These are the verified figures from your records that relate to your question — no AI was used to write this."]  # fmt: skip
    for r in results:
        lines.append(f"\n**{r.title}**" + (f" · {r.period}" if r.period else ""))
        if r.error:
            lines.append(f"- Could not calculate: {r.error}")
        lines.extend(f"- {f.label}: {f.value}" for f in r.facts)
        for row in r.rows[:8]:
            if "observation" in row:
                lines.append(f"- {row['observation']} ({row.get('basis', '')})")
            else:
                lines.append("- " + " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in row.items()))
        if len(r.rows) > 8:
            lines.append(f"- … {len(r.rows) - 8} more in “Verified data used”")
        lines.extend(f"- Missing: {m}" for m in r.missing)
    return "\n".join(lines)
