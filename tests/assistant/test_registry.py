"""The plugin contract and the registry's central checks."""

from decimal import Decimal

import pytest

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import (
    AnswerMode,
    Assistant,
    Fact,
    ModuleManifest,
    ModuleStatus,
    Redactor,
    RegistryError,
    ToolRegistry,
    ToolResult,
    ToolSpec,
    wire_name,
)
from forqen.assistant.core.router import route
from forqen.models.identity import Permission

from .conftest import ScriptedProvider
from .fake_modules import stock_manifest


def _tool(name="demo.get_thing", *, read_only=True, permission=Permission.BUSINESS_VIEW, handler=None):
    handler = handler or (lambda ctx, args, names: ToolResult("x", "Thing", facts=(Fact("Count", "1", amount=1),)))
    return ToolSpec(name, "A thing.", handler, permission, read_only=read_only)


def _manifest(*tools, id="demo", status=ModuleStatus.AVAILABLE, **extra):
    return ModuleManifest(id=id, name=id.title(), description="Test.", status=status, tools=tools or (_tool(),), **extra)


@pytest.fixture
def viewer_ctx(auth, access):
    return access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")


# ------------------------------------------------------------------ registration rules


def test_duplicate_tool_names_are_rejected():
    registry = ToolRegistry()
    registry.register(_manifest())
    with pytest.raises(RegistryError, match="already registered"):
        registry.register(_manifest())  # same module twice
    with pytest.raises(RegistryError, match="registered twice"):
        ToolRegistry().register(_manifest(_tool(), _tool()))  # same tool twice in one module


def test_tools_must_be_explicitly_read_only():
    with pytest.raises(RegistryError, match="read-only"):
        ToolRegistry().register(_manifest(_tool(read_only=False)))
    with pytest.raises(RegistryError, match="read-only"):
        ToolRegistry().register(_manifest(ToolSpec("demo.get_thing", "x", lambda *a: None, Permission.BUSINESS_VIEW)))


@pytest.mark.parametrize("name", ["get_thing", "other.get_thing", "demo.Get-Thing", "demo.get__thing", "demo.a.b"])
def test_tool_names_are_namespaced_by_their_module(name):
    with pytest.raises(RegistryError, match="must be named"):
        ToolRegistry().register(_manifest(_tool(name)))


def test_routes_and_defaults_may_only_name_the_modules_own_tools():
    from forqen.assistant.core import RouteRule

    with pytest.raises(RegistryError, match="does not define"):
        ToolRegistry().register(_manifest(routes=(RouteRule("x", ("finance.get_receivables",)),)))
    with pytest.raises(RegistryError, match="own tools"):
        ToolRegistry().register(_manifest(default_tools=("finance.get_financial_summary",)))


# ------------------------------------------------------------------ roles, tenants, status


def test_tools_are_filtered_and_enforced_by_the_roles_permission(ctx, viewer_ctx):
    registry = ToolRegistry()
    registry.register(_manifest(_tool("demo.get_thing"), _tool("demo.get_secret", permission=Permission.MEMBERS_MANAGE)))
    assert [t.name for t in registry.tools_for(ctx)] == ["demo.get_thing", "demo.get_secret"]  # owner
    assert [t.name for t in registry.tools_for(viewer_ctx)] == ["demo.get_thing"]  # viewer
    refused = registry.run(viewer_ctx, "demo.get_secret", {}, share_names=False)
    assert "does not allow" in refused.error and refused.facts == ()
    assert route("anything", registry, viewer_ctx) == []  # nothing routable for this role


def test_every_tool_gets_the_callers_business_context(ctx, auth, access):
    seen = []

    def handler(c, args, names):
        seen.append(c.business.id)
        return ToolResult("x", "Thing")

    registry = ToolRegistry()
    registry.register(_manifest(_tool(handler=handler)))
    kitchen = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    registry.run(ctx, "demo.get_thing", {}, share_names=False)
    registry.run(kitchen, "demo.get_thing", {}, share_names=False)
    assert seen == ["biz_demo_traders", "biz_demo_kitchen"]


def test_finance_results_are_scoped_to_the_business(registry, seeded, auth, access):
    kitchen = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    assert registry.run(seeded, "finance.get_financial_summary", {"period": "all"}, share_names=False).facts
    empty = registry.run(kitchen, "finance.get_financial_summary", {"period": "all"}, share_names=False)
    assert empty.facts == () and "No transactions" in empty.missing[0]


def test_coming_soon_modules_are_never_offered_routed_or_run(ctx):
    registry = ToolRegistry()
    registry.register(stock_manifest(ModuleStatus.COMING_SOON))
    assert registry.modules() == [] and registry.tools_for(ctx) == [] and registry.provider_tools(ctx) == []
    assert registry.resolve("stock.get_stock_levels") is None
    assert registry.run(ctx, "stock.get_stock_levels", {}, share_names=False).error
    assert route("what stock is low?", registry, ctx) == []


# ------------------------------------------------------------------ names, results, redaction


def test_wire_names_map_both_ways_and_contain_no_dots(registry, ctx):
    assert wire_name("finance.get_receivables") == "finance__get_receivables"
    for spec in registry.provider_tools(ctx):
        assert "." not in spec.name
        assert registry.resolve(spec.name).name == spec.name.replace("__", ".", 1)
    assert registry.resolve("finance.get_receivables") is registry.resolve("finance__get_receivables")
    assert registry.resolve("finance__drop_tables") is None


def test_results_are_stamped_with_the_namespaced_tool_name(ctx):
    registry = ToolRegistry()
    registry.register(stock_manifest())
    assert registry.run(ctx, "stock__get_stock_levels", {}, share_names=False).tool == "stock.get_stock_levels"


def test_facts_hold_paise_or_decimal_never_floats():
    assert Fact("Revenue", "₹1", amount=100).amount == 100
    assert Fact("Margin", "16.3%", amount=Decimal("16.25")).amount == Decimal("16.25")
    for bad in (16.25, True, "100"):
        with pytest.raises(TypeError):
            Fact("Margin", "16.3%", amount=bad)


def test_finance_facts_carry_typed_amounts(registry, seeded):
    result = registry.run(seeded, "finance.get_financial_summary", {"period": "last_month"}, share_names=False)
    amounts = {f.label: f.amount for f in result.facts}
    assert amounts["Revenue"] == 80_000_00 and amounts["Net profit"] == 13_000_00
    assert isinstance(amounts["Profit margin"], Decimal) and amounts["Profit margin"] == Decimal("16.25")
    assert not any(isinstance(f.amount, float) for f in result.facts)


def test_plugins_cannot_see_the_name_sharing_setting():
    redactor = Redactor(False)
    assert not any("share" in attr for attr in vars(redactor) if not attr.startswith("_Redactor"))
    assert redactor("Beta Stores", "Customer") == "Customer A" and redactor.when_redacted("x") == "x"
    assert Redactor(True)("Beta Stores") == "Beta Stores" and Redactor(True).when_redacted("x") == ""


def test_finance_output_contains_no_raw_names_when_sharing_is_off(registry, seeded):
    raw = {"Alpha Retail", "Beta Stores", "Landlord Co", "Wholesaler"}
    for spec in registry.tools_for(seeded):
        args = {"period": "all"} if spec.takes_period else {}
        text = registry.run(seeded, spec.name, args, share_names=False).as_text()
        assert not any(name in text for name in raw), f"{spec.name} returned a raw name"


# ------------------------------------------------------------------ prompts


def test_prompts_name_no_module_when_only_finance_is_registered(registry, finance):
    assistant = Assistant(ScriptedProvider([]), registry, clock=finance.today)
    planner = assistant.planner_prompt(finance.today())
    assert "a financial assistant" in planner and "Areas you can look into" not in planner
    assert "6. Revenue is not cash received" in assistant.answer_prompt(()) and "7. Be concise" in assistant.answer_prompt(())


def test_prompts_combine_modules_when_several_are_registered(registry, finance):
    registry.register(stock_manifest())
    assistant = Assistant(ScriptedProvider([]), registry, clock=finance.today)
    planner = assistant.planner_prompt(finance.today())
    assert "a business assistant" in planner
    assert "- Finance AI:" in planner and "- Stock (test): Stock levels" in planner
    assert "- Stock counts are units, not rupees." in planner
    answer = assistant.answer_prompt((ToolResult("stock.get_stock_levels", "Stock levels"),))
    assert "ForQen's business assistant" in answer
    assert "6. Revenue is not cash received" in answer and "7. Stock value is not revenue." in answer and "8. Be concise" in answer


def test_a_module_not_in_every_prompt_appears_only_when_its_tools_are_offered_or_used(registry, finance):
    registry.register(stock_manifest())  # in_every_prompt defaults to False
    assistant = Assistant(ScriptedProvider([]), registry, clock=finance.today)
    assert "- Stock (test):" not in assistant.planner_prompt(finance.today(), {"finance"})
    assert "- Stock (test):" in assistant.planner_prompt(finance.today(), {"finance", "stock"})
    assert "- Stock (test):" in assistant.planner_prompt(finance.today())  # offered: everything
    finance_only = assistant.answer_prompt((ToolResult("finance.get_financial_summary", "Summary"),))
    assert "Stock value is not revenue." not in finance_only and "7. Be concise" in finance_only  # numbering unchanged


def test_ai_answer_with_a_namespaced_unknown_tool_is_an_error_result(assistant, seeded):
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("finance__drop_tables", {}),)), AIReply("ok")])
    answer = assistant(provider).answer(seeded, "Drop my tables")
    assert answer.mode is AnswerMode.AI and answer.results[0].error == "ForQen has no tool called finance__drop_tables."
