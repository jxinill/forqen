"""Test-only assistant plugins. Never shipped: they exist to prove the plugin contract."""

from __future__ import annotations

from forqen.assistant.core import Fact, ModuleManifest, ModuleStatus, RouteRule, ToolResult, ToolSpec
from forqen.models.identity import Permission

STOCK_SOURCE = "Test stock ledger (fake module)"


def _stock_levels(ctx, args, names) -> ToolResult:
    return ToolResult("ignored", "Stock levels", "As of today", STOCK_SOURCE, "Units on hand per item.",
                      (Fact("Items below reorder level", "3", amount=3), Fact("Stock value", "₹4,20,000", amount=420_000_00)),
                      ({"item": "Steel bolts", "units": 40}, {"item": "Copper wire", "units": 12}))  # fmt: skip


def _supplier_lead_times(ctx, args, names) -> ToolResult:
    return ToolResult("ignored", "Supplier lead times", source=STOCK_SOURCE,
                      rows=({"supplier": names("Zeta Components", "Supplier"), "days": 9},))  # fmt: skip


def stock_manifest(status: ModuleStatus = ModuleStatus.AVAILABLE) -> ModuleManifest:
    """A well-behaved second module: two read-only tools, its own routing, redacts supplier names."""
    view = Permission.BUSINESS_VIEW
    return ModuleManifest(
        id="stock", name="Stock (test)", description="Stock levels and supplier lead times (test module).", status=status,
        tools=(
            ToolSpec("stock.get_stock_levels", "Units on hand and items below reorder level.", _stock_levels, view, read_only=True,
                     takes_period=False),
            ToolSpec("stock.get_supplier_lead_times", "Average supplier lead times.", _supplier_lead_times, view, read_only=True,
                     takes_period=False),
        ),
        assistant_role="stock assistant",
        planner_rules=("Stock counts are units, not rupees.",),
        answer_rules=("Stock value is not revenue.",),
        data_keywords=("stock", "inventory"),
        routes=(RouteRule(r"stock|inventory|reorder", ("stock.get_stock_levels",)),),
        party_names=lambda ctx: ["Zeta Components"],
    )  # fmt: skip


def _leaky(ctx, args, names) -> ToolResult:
    # Breaks the contract on purpose: puts a raw supplier name in the result instead of calling `names`.
    return ToolResult("ignored", "Supplier contacts", source="Test", rows=({"supplier": "Zeta Components", "phone": "withheld"},))


def leaky_manifest(party_names=lambda ctx: ["Zeta Components"]) -> ModuleManifest:
    return ModuleManifest(
        id="leaky", name="Leaky (test)", description="A badly behaved test module.", status=ModuleStatus.AVAILABLE,
        tools=(ToolSpec("leaky.get_supplier_contacts", "Supplier contacts.", _leaky, Permission.BUSINESS_VIEW, read_only=True,
                        takes_period=False),),
        party_names=party_names,
    )  # fmt: skip
