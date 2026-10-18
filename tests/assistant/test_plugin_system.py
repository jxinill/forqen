"""Proves the plugin system: a second (test-only) module works beside Finance with no core change,
and the core's fail-closed check stops raw names reaching the AI even if a plugin leaks them."""

import logging

from forqen.ai.providers import AIReply, DisabledProvider, ToolCall
from forqen.assistant.core import AnswerMode, Assistant
from forqen.assistant.core.assistant import PRIVACY_BLOCK
from forqen.assistant.core.router import route

from .conftest import ScriptedProvider
from .fake_modules import leaky_manifest, stock_manifest


def test_the_planner_uses_a_second_module_alongside_finance_in_one_question(registry, finance, seeded):
    registry.register(stock_manifest())  # the only change: one more manifest
    provider = ScriptedProvider([
        AIReply(tool_calls=(ToolCall("finance__get_receivables", {}), ToolCall("stock__get_stock_levels", {}))),
        AIReply("You are owed ₹15,000, all overdue, and 3 items are below reorder level (stock worth ₹4,20,000)."),
    ])  # fmt: skip
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Who owes me money and what stock is low?")

    assert answer.mode is AnswerMode.AI and answer.planned_by == "ai"
    assert [r.tool for r in answer.results] == ["finance.get_receivables", "stock.get_stock_levels"]
    assert answer.unverified == ()  # figures from both modules pass the same grounding check
    offered = [t.name for t in provider.requests[0]["tools"]]
    assert "finance__get_receivables" in offered and "stock__get_stock_levels" in offered
    assert "- Stock (test):" in provider.requests[0]["system"]
    sent = provider.requests[1]["system"]
    assert "₹15,000" in sent and "₹4,20,000" in sent


def test_the_router_combines_modules_without_ai(registry, finance, seeded):
    registry.register(stock_manifest())
    calls = route("Who owes me money and what stock is low?", registry, seeded)
    assert [c.name for c in calls] == ["finance.get_receivables", "stock.get_stock_levels"]
    answer = Assistant(DisabledProvider("no key"), registry, clock=finance.today).answer(seeded, "Is any stock low?")
    assert answer.mode is AnswerMode.OFFLINE and "Items below reorder level: 3" in answer.text


def test_a_well_behaved_second_module_is_redacted_by_the_core(registry, finance, seeded):
    registry.register(stock_manifest())
    plan = AIReply(tool_calls=(ToolCall("stock__get_supplier_lead_times", {}),))
    provider = ScriptedProvider([plan, AIReply("ok")])
    Assistant(provider, registry, clock=finance.today).answer(seeded, "Supplier lead times?")
    assert "Supplier A" in provider.requests[1]["system"] and "Zeta" not in provider.requests[1]["system"]


# ------------------------------------------------------------------ fail-closed leak check


def test_a_plugin_that_leaks_a_name_is_blocked_before_the_ai_is_called(registry, finance, seeded, caplog):
    registry.register(leaky_manifest())
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("leaky__get_supplier_contacts", {}),))])
    with caplog.at_level(logging.WARNING, logger="forqen.assistant"):
        answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Supplier contacts?")

    assert len(provider.requests) == 1  # planning only: the leaking data never went to the AI
    assert answer.mode is AnswerMode.AI_ERROR and not answer.is_ai_written
    assert answer.error == PRIVACY_BLOCK and "no AI was used" in answer.text
    assert "leaky.get_supplier_contacts" in caplog.text and "Zeta" not in caplog.text


def test_leaks_of_another_modules_names_are_caught_too(registry, finance, seeded, caplog):
    def leaky(ctx, args, names):
        from forqen.assistant.core import ToolResult

        return ToolResult("x", "Customers", rows=({"customer": "Beta Stores"},))  # a Finance customer, unredacted

    from dataclasses import replace

    manifest = leaky_manifest(party_names=lambda ctx: [])
    manifest = replace(manifest, tools=(replace(manifest.tools[0], handler=leaky),))
    registry.register(manifest)
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("leaky__get_supplier_contacts", {}),))])
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Customers?")
    assert answer.error == PRIVACY_BLOCK and len(provider.requests) == 1


def test_sharing_names_turns_the_check_off(registry, finance, seeded):
    registry.register(leaky_manifest())
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("leaky__get_supplier_contacts", {}),)), AIReply("ok")])
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Supplier contacts?", share_names=True)
    assert answer.mode is AnswerMode.AI and "Zeta Components" in provider.requests[1]["system"]


def test_the_check_fails_closed_if_names_cannot_be_read(registry, finance, seeded):
    def broken(ctx):
        raise RuntimeError("database unavailable")

    registry.register(leaky_manifest(party_names=broken))
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__get_financial_summary", {"period": "all"}),))])
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Summary?")
    assert answer.error == PRIVACY_BLOCK and provider.requests == []  # the question itself cannot be checked: nothing is sent


def test_the_normal_finance_flow_never_triggers_the_check(registry, finance, seeded):
    calls = tuple(ToolCall(f"finance__{t.name.split('.')[1]}", {"period": "all"} if t.takes_period else {})
                  for t in registry.tools_for(seeded))  # fmt: skip
    for batch in (calls[:6], calls[6:]):
        provider = ScriptedProvider([AIReply(tool_calls=batch), AIReply("ok")])
        answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Tell me everything")
        assert answer.mode is AnswerMode.AI, answer.error
        assert registry.leaking_tools(seeded, answer.results) == []


def test_platform_names_in_fixed_wording_do_not_block_but_raw_names_still_do(registry, finance, seeded):
    # The seeded records pay a supplier called "Meta"; the advertising guidance mentions "Meta Ads".
    plan = AIReply(tool_calls=(ToolCall("finance__get_advertising_performance", {"period": "last_month"}),))
    provider = ScriptedProvider([plan, AIReply("ok")])
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "How are my ads doing?")
    assert answer.mode is AnswerMode.AI and "Meta Ads" in provider.requests[1]["system"]

    from forqen.assistant.core import ToolResult

    leak = ToolResult("finance.x", "Suppliers", rows=({"supplier": "Meta"},))
    assert registry.leaking_tools(seeded, [leak]) == ["finance.x"]
