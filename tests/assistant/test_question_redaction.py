"""The typed question is redacted like everything else sent to an AI provider: a customer, supplier or staff name in it is
replaced with the label the tool results of the same request use, the leak check covers it, and the answer the user
sees has the real names back."""

from __future__ import annotations

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import AnswerMode, Redactor, ToolResult
from forqen.assistant.core.assistant import PRIVACY_BLOCK, Assistant

from .conftest import ScriptedProvider

QUESTION = "How much revenue did Alpha Retail bring last month?"


def everything_sent(provider: ScriptedProvider) -> str:
    return "\n".join(m.content for r in provider.requests for m in r["messages"]) + "\n".join(r["system"] for r in provider.requests)


def test_a_name_in_the_question_is_sent_as_the_same_label_the_tool_results_use(assistant, seeded):
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "last_month"}),)),
        AIReply(text="Party A brought ₹80,000 of revenue last month."),
    ])  # fmt: skip
    answer = assistant(provider).answer(seeded, QUESTION)
    sent = everything_sent(provider)
    assert "Alpha Retail" not in sent  # not in the question, the tool results or anything else
    assert provider.requests[0]["messages"][-1].content == "How much revenue did Party A bring last month?"
    results_sent = provider.requests[1]["system"]  # the verified tool results go to the AI in the answer prompt
    assert "Party A" in results_sent and "Customer A" not in results_sent  # the same label as in the question
    assert answer.mode is AnswerMode.AI
    assert answer.text == "Alpha Retail brought ₹80,000 of revenue last month."  # the user sees the real name


def test_with_names_shared_the_question_is_sent_as_typed(assistant, seeded):
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_revenue_breakdown", {"period": "last_month"}),)),
                                 AIReply(text="Alpha Retail brought ₹80,000 of revenue last month.")])  # fmt: skip
    assistant(provider).answer(seeded, QUESTION, share_names=True)
    assert provider.requests[0]["messages"][-1].content == QUESTION


def test_a_general_answer_also_gets_the_real_names_back(assistant, seeded):
    provider = ScriptedProvider([AIReply(text="Party A is one of your customers; I can look at their figures if you like.")])
    answer = assistant(provider).answer(seeded, "Tell me a fun fact about Alpha Retail")
    assert "Alpha Retail" not in everything_sent(provider)
    assert answer.text.startswith("Alpha Retail is one of your customers")


def test_the_question_is_withheld_when_names_cannot_be_read(assistant, seeded, monkeypatch):
    provider = ScriptedProvider([AIReply(text="never used")])
    helper = assistant(provider)

    def broken(*args, **kwargs):
        raise RuntimeError("names unavailable")

    monkeypatch.setattr(helper.registry, "_party_names", broken)
    answer = helper.answer(seeded, QUESTION)
    assert provider.requests == [] and answer.mode is AnswerMode.AI_ERROR and answer.error == PRIVACY_BLOCK


def test_the_leak_check_covers_the_question(registry, seeded):
    assert registry.leaking_texts(seeded, [QUESTION])  # the raw question would be caught
    assert not registry.leaking_texts(seeded, [registry.redact_names(seeded, QUESTION, Redactor(share=False))])


def test_labels_the_ai_writes_in_tool_arguments_are_put_back_before_the_tool_runs(seeded):
    seen = []

    class Recording:
        def run(self, ctx, name, arguments, *, redactor, money_minimum=0):
            seen.append(arguments)
            return ToolResult(name, "x")

    names = Redactor(share=False)
    assert names("Alpha Retail", "Customer") == "Customer A"
    helper = Assistant.__new__(Assistant)
    helper.registry = Recording()
    helper._run(seeded, [ToolCall("sales.get_customer", {"customer": "Customer A", "period": "last_month"})], False, "", names)
    assert seen == [{"customer": "Alpha Retail", "period": "last_month"}]


def test_restore_replaces_whole_labels_only():
    names = Redactor(share=False)
    labels = [names(f"Name {i}", "Party") for i in range(28)]
    assert labels[0] == "Party A" and labels[26] == "Party A1"
    assert names.restore("Party A1 and Party A, not Party Alpha") == "Name 26 and Name 0, not Party Alpha"
    assert Redactor(share=True).restore("Party A") == "Party A"
