"""The leak check covers every source of raw names: the shared suppliers table (Phase 4.1, before Inventory has any
assistant tools), shared customers, and Finance's free-text counterparties (which are never linked to suppliers)."""

from forqen.ai.providers import AIReply, ToolCall
from forqen.assistant.core import AnswerMode, Assistant, Redactor, ToolResult
from forqen.assistant.core.assistant import PRIVACY_BLOCK
from forqen.assistant.plugins import build_registry
from forqen.data.parties import SupplierRepository
from forqen.models.parties import SupplierDraft
from forqen.modules.finance.metrics.service import MetricsService

from .conftest import ScriptedProvider
from .fake_modules import leaky_manifest

SUPPLIER_ONLY = "Kaveri Packaging Works"  # in the suppliers table, never in a Finance record


def _add_supplier(ctx, name=SUPPLIER_ONLY):
    ctx.repository(SupplierRepository).create(SupplierDraft(name).validated())


def _leak(value: str) -> ToolResult:
    return ToolResult("finance.x", "Suppliers", rows=({"supplier": value},))


def test_a_name_from_the_shared_suppliers_table_is_caught_in_tool_results_and_history(registry, seeded):
    _add_supplier(seeded)
    assert registry.leaking_tools(seeded, [_leak(SUPPLIER_ONLY)]) == ["finance.x"]
    assert registry.leaking_tools(seeded, [_leak("kaveri packaging works")]) == ["finance.x"]  # any capitals
    assert registry.leaking_texts(seeded, [f"Did we pay {SUPPLIER_ONLY} last week?"])
    redacted = registry.redact_names(seeded, f"Did we pay {SUPPLIER_ONLY}?", Redactor(share=False))
    assert SUPPLIER_ONLY not in redacted and "Party" in redacted


def test_a_finance_free_text_counterparty_is_caught(registry, seeded):
    # "Landlord Co" is only a counterparty typed into Finance records (no supplier record exists for it).
    assert seeded.repository(SupplierRepository).find("Landlord Co") is None
    assert registry.leaking_tools(seeded, [_leak("Paid Landlord Co on the 6th")]) == ["finance.x"]


def test_a_tool_that_leaks_a_supplier_name_is_blocked_before_the_ai_is_called(registry, finance, seeded):
    _add_supplier(seeded)

    def leaky(ctx, args, names):
        return ToolResult("x", "Suppliers", rows=({"supplier": SUPPLIER_ONLY},))

    from dataclasses import replace

    manifest = leaky_manifest(party_names=lambda ctx: [])  # the plugin itself declares no names
    registry.register(replace(manifest, tools=(replace(manifest.tools[0], handler=leaky),)))
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("leaky__get_supplier_contacts", {}),))])
    answer = Assistant(provider, registry, clock=finance.today).answer(seeded, "Supplier contacts?")
    assert answer.error == PRIVACY_BLOCK and answer.mode is AnswerMode.AI_ERROR and len(provider.requests) == 1


def test_supplier_names_are_checked_even_for_a_user_without_any_module_tools(finance, seeded):
    registry = build_registry(finance, MetricsService(finance))
    _add_supplier(seeded)
    assert registry._party_names(seeded) >= {SUPPLIER_ONLY}


def test_the_check_fails_closed_if_the_shared_names_cannot_be_read(finance, seeded):
    def broken(ctx):
        raise RuntimeError("database unavailable")

    from forqen.assistant.core import ToolRegistry

    registry = ToolRegistry(broken)
    for manifest in build_registry(finance, MetricsService(finance)).modules():
        registry.register(manifest)
    assert registry.leaking_tools(seeded, [_leak("anything")]) == ["finance.x"]
    assert registry.leaking_texts(seeded, ["anything"]) is True
