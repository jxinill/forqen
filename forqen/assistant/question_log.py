"""Turns a finished assistant answer into a question log entry (forqen/data/question_log.py).

Runs after the answer, outside the assistant core, so answering is unchanged. Nothing here contacts an AI provider.
What is stored:
* the question with customer, supplier and staff names replaced by the shared redactor's labels and task and reminder
  text removed; if that cannot be checked, a placeholder instead of the question (fail closed);
* each tool with its arguments (string arguments redacted the same way), the period it showed and its exact dates;
* the answer path, the template intent, the modules offered to the AI planner, the grounding and leak-check results,
  the latency, the model and whether the fallback model answered, and the provider's error kinds.
The AI's answer text is never stored.
"""

from __future__ import annotations

import logging
from typing import Any

from forqen.data.question_log import LoggedTool, QuestionEntry
from forqen.services.auth import BusinessContext

from .core.assistant import PRIVACY_BLOCK, AnswerMode, Assistant, AssistantAnswer
from .core.contracts import Redactor

logger = logging.getLogger(__name__)

NOT_STORED = "(question not stored: it could not be checked for names)"

PATHS = {AnswerMode.TEMPLATE: "template", AnswerMode.OFFLINE: "verified_figures", AnswerMode.AI: "ai",
         AnswerMode.AI_REJECTED: "ai_rejected", AnswerMode.AI_ERROR: "ai_error", AnswerMode.AI_GENERAL: "ai_general"}  # fmt: skip


def _redacted(assistant: Assistant, ctx: BusinessContext, text: str, names: Redactor) -> str | None:
    """`text` with names replaced and private text removed, or None if that cannot be guaranteed."""
    registry = assistant.registry
    try:
        clean = registry.scrub_private(ctx, registry.redact_names(ctx, text, names))
    except Exception:  # noqa: BLE001 - fail closed: store nothing rather than a name
        logger.warning("Could not read names or task texts to redact a logged question; the question is not stored.")
        return None
    if registry.leaking_texts(ctx, [clean]) or registry.private_leaks(ctx, [clean]):
        return None
    return clean


def _arguments(assistant: Assistant, ctx: BusinessContext, arguments: dict[str, Any], names: Redactor) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in arguments.items():
        if isinstance(value, str):
            value = _redacted(assistant, ctx, value, names)
            if value is None:
                value = "(not stored)"
        out[key] = value
    return out


def _modules(assistant: Assistant, ctx: BusinessContext, answer: AssistantAnswer) -> tuple[str, ...]:
    """The modules whose tools the AI planner was offered (none when no plan was asked of the AI)."""
    if not answer.tools_offered:
        return ()
    try:
        tools = assistant.provider_tools(ctx, answer.question)  # the same selection the answer used; no AI request
    except Exception:  # noqa: BLE001 - the log must never break answering
        return ()
    return tuple(sorted({t.name.split("__", 1)[0] for t in tools if "__" in t.name}))


def build_entry(assistant: Assistant, ctx: BusinessContext, answer: AssistantAnswer, latency_ms: int) -> QuestionEntry:
    names = Redactor(False)  # one per entry: a name keeps one label in the question and the tools' arguments
    question = _redacted(assistant, ctx, answer.question, names) or NOT_STORED
    tools = tuple(
        LoggedTool(r.tool, _arguments(assistant, ctx, r.arguments, names), r.period,
                   r.period_start.isoformat() if r.period_start else "", r.period_end.isoformat() if r.period_end else "")
        for r in answer.results
    )  # fmt: skip
    mode = answer.mode
    if mode is AnswerMode.AI_REJECTED:
        grounding = "rejected"
    elif mode in (AnswerMode.AI, AnswerMode.TEMPLATE):
        grounding = "passed"
    else:
        grounding = "not_checked"  # verified figures shown as calculated, or a general answer without business data
    if answer.error == PRIVACY_BLOCK:
        leak = "blocked"
    elif mode in (AnswerMode.TEMPLATE, AnswerMode.OFFLINE):
        leak = "not_needed"  # nothing was to be sent to an AI provider
    else:
        leak = "passed"
    return QuestionEntry(
        question=question, answer_path=PATHS.get(mode, str(mode)), grounding=grounding, leak_check=leak,
        latency_ms=max(0, int(latency_ms)), intent=answer.intent, modules=_modules(assistant, ctx, answer), tools=tools,
        failed_figures=tuple(answer.unverified), model=answer.model, fallback_used=answer.by_fallback_model,
        provider_error=",".join(answer.provider_errors),
    )  # fmt: skip


__all__ = ["NOT_STORED", "PATHS", "build_entry"]
