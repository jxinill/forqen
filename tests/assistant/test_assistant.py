"""The assistant workflow: plan → verified tools → grounded explanation, plus every fallback."""

from forqen.ai.providers import AIReply, DisabledProvider, ToolCall
from forqen.assistant.core import AnswerMode
from forqen.modules.finance.calculations import TransactionFilter

from .conftest import ScriptedProvider, provider_error


def test_answer_uses_tools_and_is_grounded(assistant, seeded, finance):
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),)),
        AIReply("**What your records show** In September 2026 revenue was ₹80,000 and expenses ₹67,000, "
                "leaving a net profit of ₹13,000 (16.3% margin)."),
    ])  # fmt: skip
    answer = assistant(provider).answer(seeded, "What was my profit last month?")

    assert answer.mode is AnswerMode.AI and answer.planned_by == "ai"
    assert answer.unverified == ()
    [result] = answer.results
    facts = {f.label: f.value for f in result.facts}
    # Same figures and definitions as the Finance overview:
    overview = finance.overview(seeded, TransactionFilter(*_sept())).totals
    assert facts["Revenue"] == "₹80,000" and overview.revenue_paise == 80_000_00
    assert facts["Net profit"] == "₹13,000" and overview.net_profit_paise == 13_000_00
    assert "Owner investment" in " ".join(facts)  # excluded from profit, shown separately
    assert "01 Sep 2026 – 30 Sep 2026" in result.period
    # The verified data, not the database, is what the answer step receives:
    assert "VERIFIED DATA" in provider.requests[1]["system"] and "₹80,000" in provider.requests[1]["system"]


def _sept():
    from datetime import date

    return date(2026, 9, 1), date(2026, 9, 30)


def test_invented_figures_are_flagged(assistant, seeded):
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),)),
        AIReply("Revenue was ₹80,000 and you will likely reach ₹2,50,000 next quarter with 35% growth."),
    ])  # fmt: skip
    answer = assistant(provider).answer(seeded, "How is revenue?")
    assert "₹2,50,000" in answer.unverified and "35%" in answer.unverified
    assert "₹80,000" not in answer.unverified


def test_without_ai_the_verified_figures_are_shown_and_labelled(assistant, seeded):
    answer = assistant(DisabledProvider("GEMINI_API_KEY is not set.")).answer(seeded, "Review my outstanding invoices")
    assert answer.mode is AnswerMode.OFFLINE and not answer.is_ai_written
    assert "no AI was used" in answer.text and "GEMINI_API_KEY is not set" in answer.text
    assert "Outstanding: ₹15,000" in answer.text
    assert [r.tool for r in answer.results] == ["finance.get_receivables"]


def test_provider_errors_fall_back_to_verified_figures(assistant, seeded):
    provider = ScriptedProvider([provider_error()])
    answer = assistant(provider).answer(seeded, "What was my revenue last month?")
    assert answer.mode is AnswerMode.AI_ERROR
    assert "rate limit" in answer.error
    assert "Revenue: ₹80,000" in answer.text and "no AI was used" in answer.text


def test_error_while_writing_the_answer_also_falls_back(assistant, seeded):
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_receivables", {}),)), provider_error("Gemini did not answer")])
    answer = assistant(provider).answer(seeded, "Who owes me money?")
    assert answer.mode is AnswerMode.AI_ERROR and "Outstanding" in answer.text


def test_general_questions_need_no_business_data(assistant, seeded):
    provider = ScriptedProvider([AIReply("ROAS means return on ad spend: attributed revenue divided by ad spend.")])
    answer = assistant(provider).answer(seeded, "What is ROAS?")
    assert answer.mode is AnswerMode.AI_GENERAL and answer.results == ()


def test_data_questions_without_tool_calls_use_the_router(assistant, seeded):
    provider = ScriptedProvider([AIReply("I think your revenue was fine."), AIReply("Revenue last month was ₹80,000.")])
    answer = assistant(provider).answer(seeded, "What was my revenue last month?")
    assert answer.planned_by == "rules"
    assert answer.results[0].tool == "finance.get_financial_summary"
    assert answer.unverified == ()


def test_names_are_not_sent_to_the_provider_by_default(assistant, seeded):
    plan = AIReply(tool_calls=(ToolCall("finance__get_receivables", {}), ToolCall("finance__get_revenue_breakdown", {"period": "all"})))
    provider = ScriptedProvider([plan, AIReply("ok")])
    assistant(provider).answer(seeded, "Who are my customers and who owes me?")
    sent = provider.requests[1]["system"]
    assert "Beta Stores" not in sent and "Alpha Retail" not in sent
    assert "Customer A" in sent

    provider = ScriptedProvider([plan, AIReply("ok")])
    assistant(provider).answer(seeded, "Who are my customers and who owes me?", share_names=True)
    assert "Beta Stores" in provider.requests[1]["system"]


def test_only_aggregates_are_sent_not_raw_records(assistant, seeded):
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "all"}),)), AIReply("ok")])
    assistant(provider).answer(seeded, "Summarise my business")
    sent = provider.requests[1]["system"]
    assert "Landlord Co" not in sent and "r1" not in sent  # descriptions and counterparties stay local


def test_tool_calls_are_capped_and_deduplicated(assistant, seeded):
    calls = tuple(ToolCall("finance__get_receivables", {}) for _ in range(10)) + tuple(
        ToolCall("finance__get_financial_summary", {"period": p}) for p in ("all", "last_month", "this_month", "last_3_months",
                                                                   "last_6_months", "this_financial_year", "last_financial_year"))  # fmt: skip
    provider = ScriptedProvider([AIReply(tool_calls=calls), AIReply("ok")])
    answer = assistant(provider).answer(seeded, "Everything")
    assert len(answer.results) == 6
    assert sum(r.tool == "finance.get_receivables" for r in answer.results) == 1


def test_history_is_passed_but_limited(assistant, seeded):
    from forqen.ai.providers import ChatMessage

    history = [ChatMessage("user" if i % 2 == 0 else "assistant", f"m{i}") for i in range(30)]
    provider = ScriptedProvider([AIReply("A general answer.")])
    assistant(provider).answer(seeded, "What is a margin?", history)
    assert len(provider.requests[0]["messages"]) == 13  # 12 history messages + the question


# ------------------------------------------------------------------ an answer that fails the grounding check is not shown


def test_an_answer_with_unverified_figures_is_rejected_and_the_verified_figures_are_shown(assistant, seeded):
    ai_text = "Revenue was ₹80,000 and you will likely reach ₹2,50,000 next quarter with 35% growth."
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),)),
        AIReply(ai_text),
    ])  # fmt: skip
    answer = assistant(provider).answer(seeded, "How is revenue?")
    assert answer.mode is AnswerMode.AI_REJECTED and not answer.is_ai_written
    assert ai_text not in answer.text and "₹2,50,000" in answer.text  # named as the reason, not shown as a claim
    assert answer.text.startswith("**The AI's answer could not be verified**")
    assert "Revenue: ₹80,000" in answer.text  # the verified figures
    assert answer.rejected_text == ai_text and answer.unverified == ("₹2,50,000", "35%")


def test_rounding_to_lakh_is_still_rejected_the_check_is_not_loosened(assistant, seeded):
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "last_month"}),)),
        AIReply("Revenue was about ₹0.85 lakh."),  # ₹80,000 rounded and converted
    ])  # fmt: skip
    answer = assistant(provider).answer(seeded, "How is revenue?")
    assert answer.mode is AnswerMode.AI_REJECTED and answer.unverified == ("₹0.85 lakh",)


def test_the_answer_prompt_asks_for_every_figure_exactly_as_written(assistant, seeded):
    prompt = " ".join(assistant(ScriptedProvider([])).answer_prompt(()).split())  # the rule spans several lines
    for words in ("Copy every figure exactly as it appears in VERIFIED DATA", "Never round a figure",
                  "never convert to lakh or crore yourself", "is rejected and not shown"):  # fmt: skip
        assert words in prompt
