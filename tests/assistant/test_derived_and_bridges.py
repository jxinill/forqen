"""Core: derived figures (generic, any module) and bridge plugins (invoker, no chains, honest failure).

Uses test-only modules ("alpha", "beta", "stock", a "duo" bridge) so the core is proven without Finance or Sales.
"""

from datetime import date
from decimal import Decimal

import pytest

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import (
    COMPARE_TOOL,
    DERIVED_TOOL,
    AnswerMode,
    Assistant,
    DependencyUnavailable,
    Fact,
    FigureRef,
    ModuleKind,
    ModuleManifest,
    ModuleStatus,
    RegistryError,
    ToolRegistry,
    ToolResult,
    ToolSpec,
    derive,
    wire_name,
)
from forqen.assistant.core.periods import resolve_period
from forqen.models.identity import Permission

from .conftest import ScriptedProvider

TODAY = date(2026, 10, 9)
VIEW = Permission.BUSINESS_VIEW


def _total_tool(module: str, label: str, paise: int, unit: str = "paise", permission=VIEW, names_seen=None):
    def handler(ctx, args, names):
        if names_seen is not None:
            names_seen.append(names("Zeta Components", "Customer"))
        period = resolve_period(args.get("period", "last_month"), TODAY)
        return ToolResult("x", f"{module} total", period.describe(), f"{module} records", "", (
            Fact(label, f"₹{paise // 100:,}" if unit == "paise" else str(paise), amount=paise, unit=unit, headline=True),
            Fact("Note", "text only")), period_start=period.start, period_end=period.end)  # fmt: skip

    return ToolSpec(f"{module}.get_total", f"{module} total for a period.", handler, permission, read_only=True,
                    parameters={"type": "object", "properties": {"period": {"type": "string"}}})  # fmt: skip


def module(name, label, paise, unit="paise", permission=VIEW, names_seen=None):
    return ModuleManifest(name, name.title(), f"{name} figures.", ModuleStatus.AVAILABLE,
                          (_total_tool(name, label, paise, unit, permission, names_seen),))  # fmt: skip


@pytest.fixture
def two_modules():
    registry = ToolRegistry()
    registry.register(module("alpha", "Alpha booked", 1_20_000_00))
    registry.register(module("beta", "Beta received", 1_00_000_00))
    return registry


def run(registry, ctx, *calls):
    return [registry.run(ctx, name, args, share_names=False) for name, args in calls]


# ------------------------------------------------------------------ derived figures


def test_difference_percentage_and_ratio_with_their_sources(two_modules, ctx):
    results = run(two_modules, ctx, ("alpha.get_total", {"period": "last_month"}), ("beta.get_total", {"period": "last_month"}))
    out = derive(results, [(FigureRef("alpha.get_total", "Alpha booked"), FigureRef("beta.get_total", "Beta received"))])
    facts = {f.label: f for f in out.facts}
    diff = facts["Alpha booked minus Beta received"]
    assert diff.amount == 20_000_00 and diff.unit == "paise" and diff.value == "+₹20,000"
    assert facts["Alpha booked vs Beta received (difference %)"].amount == Decimal("20.0")
    assert facts["Alpha booked ÷ Beta received"].amount == Decimal("1.20")
    assert [(f.label, f.value) for f in out.facts[:2]] == [("Alpha booked", "₹1,20,000"), ("Beta received", "₹1,00,000")]  # both sides restated
    assert all(f.source == "alpha.get_total:Alpha booked and beta.get_total:Beta received" for f in out.facts[2:])
    assert out.tool == DERIVED_TOOL and out.missing == ()


def test_unit_period_business_and_all_dates_mismatches_are_refused(ctx, auth, access):
    registry = ToolRegistry()
    registry.register(module("alpha", "Alpha booked", 1_20_000_00))
    registry.register(module("beta", "Beta orders", 40, unit="count"))
    a = registry.run(ctx, "alpha.get_total", {"period": "last_month"}, share_names=False)
    b = registry.run(ctx, "beta.get_total", {"period": "last_month"}, share_names=False)
    a_other_period = registry.run(ctx, "alpha.get_total", {"period": "this_month"}, share_names=False)
    a_all = registry.run(ctx, "alpha.get_total", {"period": "all"}, share_names=False)
    kitchen = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_kitchen")
    a_kitchen = registry.run(kitchen, "alpha.get_total", {"period": "last_month"}, share_names=False)
    ref_a, ref_b = FigureRef("alpha.get_total", "Alpha booked"), FigureRef("beta.get_total", "Beta orders")
    assert "different units" in derive([a, b], [(ref_a, ref_b)]).missing[0]
    assert "different periods" in derive([a_other_period, replace_tool(a, "alpha.copy")],
                                         [(ref_a, FigureRef("alpha.copy", "Alpha booked"))]).missing[0]
    assert "all recorded dates" in derive([a_all, replace_tool(a, "alpha.copy")], [(ref_a, FigureRef("alpha.copy", "Alpha booked"))]).missing[0]
    assert "different businesses" in derive([a, replace_tool(a_kitchen, "alpha.copy")],
                                            [(ref_a, FigureRef("alpha.copy", "Alpha booked"))]).missing[0]
    assert "not returned" in derive([a], [(ref_a, FigureRef("nope.get", "X"))]).missing[0]
    assert "not a figure" in derive([a], [(ref_a, FigureRef("alpha.get_total", "Note"))]).missing[0]
    for out in (derive([a, b], [(ref_a, ref_b)]),):
        assert out.facts == ()  # nothing approximated


def replace_tool(result, tool):
    from dataclasses import replace

    return replace(result, tool=tool)


def test_the_model_can_ask_for_a_comparison_and_grounding_accepts_only_real_and_derived_figures(two_modules, ctx):
    assistant = Assistant(ScriptedProvider([]), two_modules, clock=lambda: TODAY)
    offered = [t.name for t in assistant.provider_tools(ctx)]
    assert wire_name(COMPARE_TOOL) in offered  # offered because two modules are registered
    plan = AIReply(tool_calls=(ToolCall("alpha__get_total", {"period": "last_month"}), ToolCall("beta__get_total", {"period": "last_month"}),
                               ToolCall("core__compare_figures", {"pairs": [{"a": "alpha__get_total:Alpha booked",
                                                                             "b": "beta.get_total:Beta received"}]})))  # fmt: skip
    provider = ScriptedProvider([plan, AIReply("Alpha was ₹1,20,000 against ₹1,00,000: ₹20,000 (20.0%) more. Next year ₹5,00,000.")])
    answer = Assistant(provider, two_modules, clock=lambda: TODAY).answer(ctx, "How do they relate?")
    assert [r.tool for r in answer.results] == ["alpha.get_total", "beta.get_total", DERIVED_TOOL]
    assert answer.unverified == ("₹5,00,000",)  # the derived ₹20,000 and 20.0% pass; the invented figure does not
    assert "Figures compared by Forqen" in provider.requests[1]["system"]


def test_comparison_questions_compare_headlines_across_modules_automatically(two_modules, ctx):
    calls = [ToolCall("alpha.get_total", {"period": "last_month"}), ToolCall("beta.get_total", {"period": "last_month"})]
    assistant = Assistant(ScriptedProvider([AIReply(tool_calls=tuple(calls)), AIReply("ok")]), two_modules, clock=lambda: TODAY)
    answer = assistant.answer(ctx, "Why is alpha higher than beta?")
    assert answer.results[-1].tool == DERIVED_TOOL and answer.results[-1].fact("Alpha booked minus Beta received").amount == 20_000_00
    plain = Assistant(ScriptedProvider([AIReply(tool_calls=tuple(calls)), AIReply("ok")]), two_modules, clock=lambda: TODAY)
    assert DERIVED_TOOL not in [r.tool for r in plain.answer(ctx, "Show alpha and beta").results]  # not a comparison question


def test_single_module_registries_do_not_offer_the_comparison_tool(ctx):
    registry = ToolRegistry()
    registry.register(module("alpha", "Alpha booked", 1))
    assert wire_name(COMPARE_TOOL) not in [t.name for t in Assistant(ScriptedProvider([]), registry, clock=lambda: TODAY).provider_tools(ctx)]


def test_core_id_is_reserved():
    with pytest.raises(RegistryError, match="reserved"):
        ToolRegistry().register(module("core", "x", 1))


# ------------------------------------------------------------------ bridges


def bridge(depends_on=("alpha.get_total", "beta.get_total"), permissions=(VIEW,), *, calls=("alpha.get_total", "beta.get_total")):
    def handler(ctx, args, names, invoke):
        try:
            figures = [invoke(name, {"period": "last_month"}) for name in calls]
        except DependencyUnavailable as exc:
            return ToolResult("x", "Combined", error=f"Cannot explain this: {exc}")
        total = sum(r.facts[0].amount for r in figures)
        return ToolResult("x", "Combined", facts=(Fact("Combined", f"₹{total // 100:,}", amount=total, unit="paise"),))

    tool = ToolSpec("duo.combine", "Combine alpha and beta.", handler, permissions[0], read_only=True, extra_permissions=tuple(permissions[1:]))
    return ModuleManifest("duo", "Duo", "Combines alpha and beta.", ModuleStatus.AVAILABLE, (tool,), kind=ModuleKind.BRIDGE,
                          depends_on=tuple(depends_on))  # fmt: skip


def test_a_bridge_uses_module_tools_only_through_the_core(two_modules, ctx):
    two_modules.register(bridge())
    result = two_modules.run(ctx, "duo.combine", {}, share_names=False)
    assert result.facts[0].amount == 2_20_000_00 and result.business_id == ctx.business.id


def test_bridges_cannot_call_bridges(two_modules):
    two_modules.register(bridge())
    with pytest.raises(RegistryError, match="bridge"):
        two_modules.register(ModuleManifest("trio", "Trio", "x", ModuleStatus.AVAILABLE, (bridge().tools[0].__class__(
            "trio.go", "x", lambda *a: None, VIEW, read_only=True),), kind=ModuleKind.BRIDGE, depends_on=("duo.combine",)))  # fmt: skip
    with pytest.raises(RegistryError, match="only bridges"):
        two_modules.register(ModuleManifest("gamma", "Gamma", "x", ModuleStatus.AVAILABLE, module("gamma", "g", 1).tools,
                                            depends_on=("alpha.get_total",)))  # fmt: skip


def test_missing_undeclared_or_forbidden_dependencies_give_an_honest_failure(two_modules, ctx, auth, access):
    two_modules.register(bridge(depends_on=("alpha.get_total", "beta.get_total", "omega.get_total"),
                                calls=("alpha.get_total", "omega.get_total")))  # fmt: skip
    missing = two_modules.run(ctx, "duo.combine", {}, share_names=False)
    assert missing.facts == () and "Cannot explain this" in missing.error and "omega.get_total is not available" in missing.error

    undeclared = ToolRegistry()
    undeclared.register(module("alpha", "a", 1))
    undeclared.register(module("beta", "b", 1))
    undeclared.register(bridge(depends_on=("alpha.get_total",)))
    assert "not a declared dependency" in undeclared.run(ctx, "duo.combine", {}, share_names=False).error

    locked = ToolRegistry()
    locked.register(module("alpha", "a", 1))
    locked.register(module("beta", "b", 1, permission=Permission.MEMBERS_MANAGE))  # viewers lack this
    locked.register(bridge())
    viewer = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    result = locked.run(viewer, "duo.combine", {}, share_names=False)
    assert result.facts == () and "does not allow" in result.error


def test_a_bridge_needs_all_its_permissions(two_modules, auth, access):
    two_modules.register(bridge(permissions=(VIEW, Permission.MEMBERS_MANAGE)))
    viewer = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    assert "duo.combine" not in [t.name for t in two_modules.tools_for(viewer)]
    assert "does not allow" in two_modules.run(viewer, "duo.combine", {}, share_names=False).error


def test_invoked_tools_share_the_answers_redactor(ctx):
    seen: list[str] = []
    registry = ToolRegistry()
    registry.register(module("alpha", "a", 1, names_seen=seen))
    registry.register(module("beta", "b", 1, names_seen=seen))
    registry.register(bridge())
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("alpha__get_total", {}), ToolCall("duo__combine", {}))), AIReply("ok")])
    Assistant(provider, registry, clock=lambda: TODAY).answer(ctx, "Combine")
    assert seen == ["Customer A"] * 3  # alpha directly, then alpha and beta through the bridge: one label
