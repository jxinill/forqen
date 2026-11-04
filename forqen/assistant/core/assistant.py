"""The assistant orchestrator: plan → retrieve verified data → explain → check grounding.

Module-agnostic: tools, routing rules and module-specific prompt wording all come from the
`ToolRegistry`. With a single module registered the prompts are exactly that module's assistant.
"""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, current_language, from_english, in_language, lt, tr

from .phrasings import answer_language

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum

from forqen.ai.providers import AIProvider, ChatMessage, ToolCall
from forqen.ai.providers import ToolSpec as ProviderTool
from forqen.errors import AIProviderError
from forqen.services.auth import BusinessContext
from forqen.services.read_cache import read_cache

from .contracts import Redactor, TemplateInput, ToolResult
from .grounding import unverified_figures
from .derived import COMPARE_DESCRIPTION, COMPARE_PARAMETERS, COMPARE_TOOL, automatic_pairs, derive, requested_pairs
from .registry import ToolRegistry, wire_name
from .router import route
from .scoring import select_modules
from .periods import financial_year
from .templates import match_intent, match_opening

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 6
HISTORY_TURNS = 6
GENERAL_ROLE = "business assistant"  # when several modules are available
GENERAL_EXAMPLE = "what is a profit margin?"
PRIVACY_BLOCK = (lt("assistant.assistant.a_privacy_check_found_a_customer"))  # fmt: skip

PLANNER_PROMPT = """You are the planning step of Forqen, {role} for small and medium-sized businesses in India.
Decide which read-only Forqen tools are needed to answer the user's latest question from their own verified records.
{modules}- Call every tool needed (at most {max_calls}). Prefer specific periods: "last month" = previous complete calendar month.
{module_rules}- If the question is general knowledge (e.g. "{example}") and needs no business data, answer briefly in text instead.
Today's date is {today}. Amounts are in Indian rupees (INR)."""

_LANGUAGE_RULE = ("\n\nWrite the whole answer in {name}, in {script} script, in the plain everyday words a shop owner uses, keeping common business words such as {examples} as people say them. "
                  "Everything in the rules above still holds, and these do too: write every figure exactly as in VERIFIED DATA, with Latin digits, the ₹ sign and Indian digit grouping, never in {name} digits and never in words. "
                  "Copy any label such as Party A exactly as written, in Latin letters, and do not translate or transliterate it. "
                  "Write the section headings (such as What your records show) and the names of periods in {name} too.")  # fmt: skip
_LANGUAGE_RULES = {"hi": _LANGUAGE_RULE.format(name="Hindi", script="Devanagari", examples="पेमेंट, बिल, स्टॉक, कस्टमर"), "gu": _LANGUAGE_RULE.format(name="Gujarati", script="Gujarati", examples="પેમેન્ટ, બિલ, સ્ટોક, ગ્રાહક")}
ANSWER_PROMPT = """You are Forqen's {role} for a small business owner in India. Write the answer to the user's question.
Rules — these are strict:
1. Use ONLY the figures in VERIFIED DATA below or figures the user wrote. Never invent, estimate or adjust a number.
   Copy every figure exactly as it appears in VERIFIED DATA, character for character: the ₹ sign, Indian digit
   grouping, paise and the decimals of percentages. Never round a figure, never write "about" or "roughly", never
   convert to lakh or crore yourself (write ₹5,23,730, not ₹5.2 lakh), and never add up or work out a figure that is
   not in VERIFIED DATA. An answer with any figure that does not match VERIFIED DATA is rejected and not shown.
2. Always say which period and data source the figures cover.
3. If VERIFIED DATA lists something as missing or an error, say clearly what is missing and what the user can provide. Do not guess.
4. Structure the reply with these short sections when relevant:
   **What your records show** (verified facts) · **What this suggests** (your interpretation, labelled as such) ·
   **Suggested next steps** (recommendations, labelled as suggestions) · **What's missing** (only if something is missing).
5. Values marked "provided" came from the user; values marked "estimate" are estimates — say so.
{module_rules}{last}. Be concise and plain-English. No tables wider than 4 columns. You cannot change records or make payments.

VERIFIED DATA (JSON from Forqen's calculations):
{data}"""

_CORE_DATA_WORDS = ("my ", "our ", "last month", "this month", "report")


class AnswerMode(StrEnum):
    AI = "ai"  # model-written explanation grounded in tool results
    AI_GENERAL = "ai_general"  # model answered a general question without business data
    OFFLINE = "offline"  # no AI available: verified figures only
    AI_ERROR = "ai_error"  # AI failed or was withheld: verified figures only, with the reason
    AI_REJECTED = "ai_rejected"  # the AI's answer failed the grounding check: not shown; verified figures instead
    TEMPLATE = "template"  # a common question answered by Forqen itself from fixed tools, without AI


@dataclass(frozen=True)
class AssistantAnswer:
    question: str
    text: str
    mode: AnswerMode
    results: tuple[ToolResult, ...] = ()
    unverified: tuple[str, ...] = ()
    provider_label: str = ""  # the provider and model that wrote the answer
    error: str = ""
    planned_by: str = ""  # "ai" | "rules"
    model: str = ""  # the model that wrote the answer ("" when no AI wrote it)
    models_contacted: tuple[str, ...] = ()  # every model this question's data was sent to, in order
    main_model: str = ""  # the configured model; a different `model` means the fallback model wrote the answer
    error_detail: str = ""  # the provider's own code and message for the failure (made safe: no key, no request data)
    rejected_text: str = ""  # AI_REJECTED: the AI's answer that failed the grounding check (for the answer details only)
    intent: str = ""  # TEMPLATE: the intent that answered
    tools_offered: int = 0  # how many tools the AI planner was offered
    planning_tokens: int | None = None  # the planning request's size in tokens, when the provider reports it
    provider_errors: tuple[str, ...] = ()  # the kind of each failed request in this question ("503", "timeout", ...)

    @property
    def by_fallback_model(self) -> bool:
        return bool(self.model and self.main_model and self.model != self.main_model)

    @property
    def is_ai_written(self) -> bool:
        return self.mode in (AnswerMode.AI, AnswerMode.AI_GENERAL)


def results_payload(results: Sequence[ToolResult]) -> str:
    return json.dumps([r.payload() for r in results], ensure_ascii=False, indent=1)


AI_OFF = (lt("assistant.assistant.ai_is_switched_off_for_this"))  # fmt: skip

@dataclass
class Assistant:
    provider: AIProvider
    registry: ToolRegistry
    clock: Callable[[], date]  # the same clock as the modules' calculations
    templates: bool = True  # answer common questions from the modules' templates, without AI

    # ------------------------------------------------------------------ prompts

    def _role(self) -> str:
        modules = self.registry.modules()
        return modules[0].assistant_role if len(modules) == 1 and modules[0].assistant_role else GENERAL_ROLE

    def planner_prompt(self, today: date, offered: set[str] | None = None) -> str:
        """`offered`: the ids of the modules whose tools are offered (None: all). Every module is described only when its
        tools are offered; modules marked `in_every_prompt` still contribute their rules to every prompt."""
        modules = [m for m in self.registry.modules() if m.in_every_prompt or offered is None or m.id in offered]
        described = [m for m in self.registry.modules() if offered is None or m.id in offered]
        role = self._role()
        listing = ""
        if len(modules) > 1:  # the listing appears when it always has; only which modules it describes changed
            listing = "Areas you can look into:\n" + "".join(f"- {m.name}: {m.description}\n" for m in described)
        example = next((m.general_example for m in modules if m.general_example), GENERAL_EXAMPLE)
        return PLANNER_PROMPT.format(
            role=f"{'an' if role[:1] in 'aeiou' else 'a'} {role}", modules=listing, max_calls=MAX_TOOL_CALLS,
            module_rules="".join(f"- {rule}\n" for m in modules for rule in m.planner_rules),
            example=example, today=today.isoformat(),
        )  # fmt: skip

    def answer_prompt(self, results: Sequence[ToolResult]) -> str:
        used = {r.tool.split(".", 1)[0] for r in results}
        rules = [rule for m in self.registry.modules() if m.in_every_prompt or m.id in used for rule in m.answer_rules]
        return ANSWER_PROMPT.format(
            role=self._role(), module_rules="".join(f"{i}. {rule}\n" for i, rule in enumerate(rules, start=6)),
            last=6 + len(rules), data=results_payload(results),
        ) + _LANGUAGE_RULES.get(current_language(), "")  # fmt: skip

    def needs_data(self, question: str) -> bool:
        text = f" {question.lower()} "
        words = _CORE_DATA_WORDS + tuple(w for m in self.registry.modules() for w in m.data_keywords)
        return any(word in text for word in words)

    # ------------------------------------------------------------------ answering

    def _history(self, history: Sequence[ChatMessage]) -> list[ChatMessage]:
        return [m for m in history if m.role in ("user", "assistant")][-HISTORY_TURNS * 2 :]

    def provider_tools(self, ctx: BusinessContext, question: str = "") -> list[ProviderTool]:
        """The tools offered to the planner: only the modules the question is about when that is clear
        (forqen/assistant/core/scoring.py), otherwise every module's."""
        modules = self.registry.modules()
        selected = select_modules(question, modules) if question else None
        tools = self.registry.provider_tools(ctx)
        if selected is not None:
            tools = [t for t in tools if t.name.split("__", 1)[0] in selected]
        if len(modules if selected is None else selected) > 1:  # comparing figures only makes sense across modules
            tools.append(ProviderTool(wire_name(COMPARE_TOOL), COMPARE_DESCRIPTION, COMPARE_PARAMETERS))
        return tools

    def _run(self, *args, **kwargs):
        """Tools always speak English: their labels are how templates find a figure, and what the AI is given. Only the answer is written in the person's language."""
        with in_language(DEFAULT_LANGUAGE):
            return self._run_tools(*args, **kwargs)

    def _run_tools(self, ctx: BusinessContext, calls: Sequence[ToolCall], share_names: bool, question: str = "",
             names: Redactor | None = None) -> tuple[ToolResult, ...]:  # fmt: skip
        compare = [c for c in calls if c.name in (COMPARE_TOOL, wire_name(COMPARE_TOOL))]
        unique: list[ToolCall] = []
        for call in calls:
            if call not in compare and not any(c.name == call.name and c.arguments == call.arguments for c in unique):
                unique.append(call)
        names = names or Redactor(share_names)  # one per answer: a customer keeps one label in every tool and module
        calls = [ToolCall(c.name, {k: names.restore(v) if isinstance(v, str) else v for k, v in c.arguments.items()})
                 for c in unique[:MAX_TOOL_CALLS]]  # the AI writes names as the labels it was given  # fmt: skip
        with read_cache():  # the tools of one answer read each set of records once
            results = tuple(self.registry.run(ctx, c.name, c.arguments, redactor=names) for c in calls)
            # One answer is one money view: if any output shows paise, every output in the answer shows paise.
            decimals = max((r.money_decimals for r in results), default=0)
            if decimals:
                results = tuple(r if r.money_decimals == decimals else
                                self.registry.run(ctx, c.name, c.arguments, redactor=names, money_minimum=decimals)
                                for r, c in zip(results, calls, strict=True))  # fmt: skip
        pairs = [p for c in compare for p in requested_pairs(c.arguments)] + automatic_pairs(question, results)
        derived = derive(results, pairs, minimum=decimals) if pairs else None
        return results + ((derived,) if derived is not None else ())

    def answer(
        self,
        ctx: BusinessContext,
        question: str,
        history: Sequence[ChatMessage] = (),
        *,
        share_names: bool = False,
        default_period: str | None = None,
    ) -> AssistantAnswer:
        """`default_period` (a PeriodName value) is the period a template answer covers when the question names none:
        Home passes its selected reporting period; otherwise the last complete month."""
        question = question.strip()
        if not question:
            raise ValueError(tr("assistant.assistant.empty_question"))
        with financial_year(ctx.business.fy_start_month), in_language(answer_language(question, current_language())):
            return self._answer(ctx, question, history, share_names=share_names, default_period=default_period)

    def _answer(self, ctx: BusinessContext, question: str, history: Sequence[ChatMessage], *, share_names: bool,
                default_period: str | None) -> AssistantAnswer:  # fmt: skip
        today = self.clock()

        if self.templates and (answer := self._template_answer(ctx, question, default_period, today)) is not None:
            return answer

        if not ctx.business.ai_enabled or not self.provider.available:  # AI off: no request to any AI provider
            reason = getattr(self.provider, "reason", "") if ctx.business.ai_enabled else AI_OFF
            results = self._run(ctx, route(question, self.registry, ctx), share_names, question)
            return AssistantAnswer(question, offline_text(results, reason), AnswerMode.OFFLINE, results, planned_by="rules")

        stats: dict = {}
        with self.provider.question() as scope:  # one time budget and one circuit-breaker outcome per question
            answer = self._answer_with_ai(ctx, question, history, share_names, today, stats)
        models = tuple(scope.models) or ((self.provider.model,) if answer.mode in (AnswerMode.AI, AnswerMode.AI_GENERAL) else ())
        detail = (answer.error_detail or scope.error_detail) if answer.mode is AnswerMode.AI_ERROR else ""
        return replace(answer, models_contacted=models, main_model=self.provider.model, error_detail=detail,
                       provider_errors=tuple(scope.errors), tools_offered=stats.get("tools", 0),
                       planning_tokens=stats.get("tokens"))  # fmt: skip

    # ------------------------------------------------------------------ template answers

    def _template_answer(self, ctx: BusinessContext, question: str, default_period: str | None,
                         today: date) -> AssistantAnswer | None:  # fmt: skip
        """A common question answered by its module's template, or None (the question then takes the normal path).

        The template's tools run like any other tool (same permissions, money display, records), with real names: the
        answer is shown to the user and nothing is sent to an AI provider. Its text still goes through the grounding
        check; a template answer that fails it, or whose tools fail, is not shown."""
        usable = [replace(m, intents=tuple(i for i in m.intents if all(self.registry.is_permitted(ctx, t) for t in i.tools)))
                  for m in self.registry.modules()]  # fmt: skip
        found = match_intent(question, usable, default_period, today)
        if found is None:
            return None
        intent = found.intent
        dates = {} if found.dates is None else {"start_date": found.dates.start.isoformat(), "end_date": found.dates.end.isoformat()}
        calls = [ToolCall(tool, self._template_args(tool, found.period_name, {**intent.tool_args.get(tool, {}), **({"subject": found.subject} if found.subject else {})}, dates))
                 for tool in intent.tools]  # fmt: skip
        results = self._run(ctx, calls, share_names=True)
        by_tool = {r.tool: r for r in results}
        if any(r.error for r in results) or set(by_tool) != set(intent.tools):
            logger.info("Template %s not used: a tool did not run (%s).", intent.id, "; ".join(r.error for r in results if r.error))
            return None
        with in_language("en"):
            when_english = match_opening(found, today)
        text = intent.render(TemplateInput(by_tool, match_opening(found, today), when_english))
        if text is not None:
            for note in sorted({n for r in results for n in r.missing}, key=len, reverse=True):
                text = text.replace(note, from_english(note))
        if text is None:
            logger.info("Template %s declined: its results do not fit the question; the normal path answers it.", intent.id)
            return None
        # Figures in the user's own task and reminder titles (local rows) count as written, like the question itself.
        local = [str(v) for r in results for row in r.local_rows for v in row.values()]
        if unverified := unverified_figures(text, results, user_texts=local):
            logger.warning("Template %s not used: %d figure(s) did not match its tool results.", intent.id, len(unverified))
            return None
        return AssistantAnswer(question, text, AnswerMode.TEMPLATE, results, planned_by="template", intent=intent.id)

    def _template_args(self, tool: str, period_name: str | None, fixed: dict, dates: dict | None = None) -> dict:
        """The period (and a week's or month's dates) only for tools that take one; as-of-today tools get neither."""
        spec = self.registry.resolve(tool)
        declared = (spec.parameters or {}).get("properties", {}) if spec else {}
        args: dict = {}
        if period_name is not None and "period" in declared:
            args["period"] = period_name
        elif period_name is not None and "period_a" in declared:
            args["period_a"] = period_name
        if args and dates:
            args |= dates
        return {**args, **fixed}

    def _answer_with_ai(self, ctx: BusinessContext, question: str, history: Sequence[ChatMessage], share_names: bool,
                        today, stats: dict) -> AssistantAnswer:  # fmt: skip
        names = Redactor(share_names)  # one per request: history and tool results use the same labels
        earlier = self._history(history)
        sent = question  # the question as the AI provider receives it
        if not share_names:
            try:  # earlier answers can hold real names (template answers show them), and the user may type a name:
                # replace them before sending, with the labels the tool results of this request use
                earlier = [ChatMessage(m.role, self.registry.redact_names(ctx, m.content, names)) for m in earlier]
                sent = self.registry.redact_names(ctx, question, names)
            except Exception:  # noqa: BLE001 - fail closed: the leak check below withholds the history and question
                logger.warning("Could not read customer, supplier and staff names to redact the question and history.")
            if self.registry.leaking_texts(ctx, [m.content for m in earlier] + [sent]):
                logger.warning("Withheld data from the AI: the question or conversation history contained a name.")
                results = self._run(ctx, route(question, self.registry, ctx), share_names, question)
                return AssistantAnswer(question, offline_text(results, PRIVACY_BLOCK), AnswerMode.AI_ERROR, results,
                                       provider_label=self.provider.label, error=PRIVACY_BLOCK, planned_by="rules")  # fmt: skip
        # Task and reminder titles and notes are never sent, even when names are shared: earlier answers (template
        # answers show them) have them replaced, and anything that would still contain one is withheld.
        try:
            earlier = [m if m.role == "user" else ChatMessage(m.role, self.registry.scrub_private(ctx, m.content)) for m in earlier]
        except Exception:  # noqa: BLE001 - fail closed: the check below withholds the history
            logger.warning("Could not read task and reminder texts to remove them from the conversation history.")
        if self.registry.private_leaks(ctx, [m.content for m in earlier if m.role != "user"]):
            logger.warning("Withheld data from the AI: the conversation history contained a task or reminder text.")
            results = self._run(ctx, route(question, self.registry, ctx), share_names, question)
            return AssistantAnswer(question, offline_text(results, PRIVACY_BLOCK), AnswerMode.AI_ERROR, results,
                                   provider_label=self.provider.label, error=PRIVACY_BLOCK, planned_by="rules")  # fmt: skip
        messages = [*earlier, ChatMessage("user", sent)]
        tools = self.provider_tools(ctx, question)
        stats["tools"] = len(tools)
        tokens: int | None = None
        try:
            offered = {t.name.split("__", 1)[0] for t in tools}
            plan = self.provider.chat(messages, system=self.planner_prompt(today, offered), tools=tools)
            tokens = stats["tokens"] = plan.prompt_tokens
            planned_by = "ai"
            calls = list(plan.tool_calls)
            if not calls:
                if plan.text and not self.needs_data(question):
                    return AssistantAnswer(question, names.restore(plan.text), AnswerMode.AI_GENERAL,
                                           provider_label=self.provider.label_for(plan.model),
                                           planned_by="ai", model=plan.model or self.provider.model,
                                           tools_offered=len(tools), planning_tokens=tokens)  # fmt: skip
                calls, planned_by = route(question, self.registry, ctx), "rules"
            results = self._run(ctx, calls, share_names, question, names)
            if private := self.registry.private_leaking_tools(ctx, results):
                logger.warning("Withheld data from the AI: result of %s contained a task or reminder text.", ", ".join(sorted(set(private))))
                return AssistantAnswer(question, offline_text(results, PRIVACY_BLOCK), AnswerMode.AI_ERROR, results,
                                       provider_label=self.provider.label, error=PRIVACY_BLOCK, planned_by=planned_by)  # fmt: skip
            if not share_names and (leaks := self.registry.leaking_tools(ctx, results)):
                logger.warning("Withheld data from the AI: result of %s contained a customer or supplier name while "
                               "name sharing is off.", ", ".join(sorted(set(leaks))))  # fmt: skip
                return AssistantAnswer(question, offline_text(results, PRIVACY_BLOCK), AnswerMode.AI_ERROR, results,
                                       provider_label=self.provider.label, error=PRIVACY_BLOCK, planned_by=planned_by)  # fmt: skip
            reply = self.provider.chat(messages, system=self.answer_prompt(results))
        except AIProviderError as exc:
            logger.info("Assistant fell back to verified figures: %s%s", exc.user_message,
                        f" [{exc.detail}]" if exc.detail else "")  # fmt: skip
            results = self._run(ctx, route(question, self.registry, ctx), share_names, question)
            return AssistantAnswer(question, offline_text(results, exc.user_message), AnswerMode.AI_ERROR, results,
                                   provider_label=self.provider.label, error=exc.user_message, planned_by="rules",
                                   error_detail=exc.detail)  # fmt: skip

        unverified = tuple(unverified_figures(reply.text, results, user_texts=[question]))
        label, model = self.provider.label_for(reply.model), reply.model or self.provider.model
        if unverified:
            # Core principle: an AI answer is shown only if every figure in it is verified. Otherwise the user sees the
            # verified figures, labelled; the AI's text is kept only for the answer details, marked as rejected.
            reason = (tr("assistant.assistant.the_ai_s_answer_contained_that", value='a figure' if len(unverified) == 1 else 'figures', unverified=', '.join(unverified)))  # fmt: skip
            logger.warning("AI answer rejected by the grounding check: %d unverified figure(s).", len(unverified))
            return AssistantAnswer(
                question, offline_text(results, reason, heading=tr("assistant.assistant.the_ai_s_answer_could_not")), AnswerMode.AI_REJECTED,
                results, unverified, provider_label=label, error=reason, planned_by=planned_by, model=model,
                rejected_text=reply.text,
            )  # fmt: skip
        # The figures were checked on the text as written; the user sees it with the real names put back.
        return AssistantAnswer(question, names.restore(reply.text), AnswerMode.AI, results, provider_label=label,
                               planned_by=planned_by, model=model)  # fmt: skip


def offline_text(results: Sequence[ToolResult], reason: str = "", *, heading: str = lt("assistant.assistant.ai_explanation_is_not_available")) -> str:
    """A plain, non-AI rendering of verified results."""
    lines = [f"**{heading}**" + (f": {reason}" if reason else "."),
             tr("assistant.assistant.these_are_the_verified_figures_from")]  # fmt: skip
    for r in results:
        lines.append(f"\n**{r.title}**" + (f" · {r.period}" if r.period else ""))
        if r.error:
            lines.append(tr("assistant.assistant.could_not_calculate", error=r.error))
        lines.extend(f"- {f.label}: {f.value}" for f in r.facts)
        for row in r.rows[:8]:
            if "observation" in row:
                lines.append(f"- {row['observation']} ({row.get('basis', '')})")
            else:
                lines.append("- " + " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in row.items()))
        if len(r.rows) > 8:
            lines.append(tr("assistant.assistant.more_in_verified_data_used", value=len(r.rows) - 8))
        lines.extend(tr("assistant.assistant.missing", m=m) for m in r.missing)
    return "\n".join(lines)
