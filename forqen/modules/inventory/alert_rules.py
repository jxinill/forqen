"""Inventory's alert rules (forqen/services/alerts.py), read only."""

from __future__ import annotations

from collections.abc import Mapping

from forqen.models.identity import Permission
from forqen.models.money import round_half_up
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity, Threshold
from forqen.services.auth import BusinessContext


def _qty(q) -> str:
    return format(q.normalize(), "f") if q is not None else "unknown"


def inventory_alerts(inventory) -> AlertManifest:
    """`inventory`: InventoryService."""

    def low_stock(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        return [Alert(f"inventory.low_stock:{s.product.id}", "inventory.low_stock", "inventory", Severity.IMPORTANT,
                      f"{s.product.name} is at or below its reorder level",
                      f"Expected stock {_qty(s.expected)}, reorder level {_qty(s.product.reorder_level)} ({s.product.unit.label}).",
                      ((f"Expected stock ({s.product.unit.label})", _qty(s.expected)), (f"Reorder level ({s.product.unit.label})", _qty(s.product.reorder_level))),
                      ("inventory-stock", "Open the stock list"), "low", 0)
                for s in inventory.overview(ctx).stocks if s.product.reorder_level is not None and s.low]  # fmt: skip

    def running_out(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        out = []
        for s in inventory.overview(ctx).stocks:
            if s.days_left is None or s.days_left >= t["days"] or (s.product.reorder_level is not None and s.low):
                continue  # already in the low stock alert when at its reorder level
            days = round_half_up(s.days_left) if s.days_left >= 1 else round_half_up(s.days_left, 1)
            out.append(Alert(f"inventory.running_out:{s.product.id}", "inventory.running_out", "inventory", Severity.INFO,
                             f"{s.product.name}: about {_qty(days)} days of stock left (estimate)",
                             f"Estimate: expected stock {_qty(s.expected)} ({s.product.unit.label}) at the last 30 days' rate of sale.",
                             ((f"Expected stock ({s.product.unit.label})", _qty(s.expected)), ("Days left (estimate)", _qty(days))),
                             ("inventory-stock", "Open the stock list"), "short", 0))  # fmt: skip
        return out

    view = Permission.INVENTORY_VIEW
    return AlertManifest("inventory", "Inventory", (
        AlertRule("inventory.low_stock", "Low stock", "When a product's expected stock is at or below the reorder level you set for it "
                  "(products without a reorder level are never flagged).", view, low_stock),
        AlertRule("inventory.running_out", "Running out (estimate)", "When a product's estimated days of stock left, at the last 30 "
                  "days' rate of sale, is under {days}.", view, running_out, (Threshold("days", "Days left under", 7, "days", 1, 90),)),
    ))  # fmt: skip


__all__ = ["inventory_alerts"]
