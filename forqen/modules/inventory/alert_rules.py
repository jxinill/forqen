"""Inventory's alert rules (forqen/services/alerts.py), read only."""

from __future__ import annotations

from collections.abc import Mapping

from forqen.data.parties import ProductRepository
from forqen.models.identity import Permission
from forqen.models.money import format_inr, format_percent, round_half_up
from forqen.models.wording import quantity_noun
from forqen.services.alerts import Alert, AlertManifest, AlertRule, Severity, Threshold
from forqen.services.auth import BusinessContext

from .expiry import ESTIMATE_LABEL
from .prices import DEFAULT_RISE_PERCENT, MARGIN_ASSUMPTION

EXPIRED_URGENT_RUPEES = 1_000


def _rupees(paise) -> str:
    amount = int(round_half_up(paise))
    return format_inr(amount, decimals=2 if amount % 100 else 0)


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

    def price_up(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        rises = inventory.price_rises(ctx, t["percent"])
        effects = inventory.margin_effects(ctx, rises)
        seen = {p.id for p in ctx.repository(ProductRepository).list() if p.price_alerts_muted}
        out = []
        for r in rises:  # largest first: one alert per product
            if r.product_id in seen:
                continue
            seen.add(r.product_id)
            effect = effects.get((r.product_id, r.supplier))
            figures = [("Old cost", f"{_rupees(r.old_cost_paise)} ({r.old_basis})"), ("New cost", f"{_rupees(r.new_cost_paise)} per {r.unit.label}"),
                       ("Rise", format_percent(r.rise_percent)), ("Rose on", f"{r.risen_on:%d %b %Y}")]  # fmt: skip
            detail = f"{r.supplier} now charges {_rupees(r.new_cost_paise)} per {r.unit.label}, {format_percent(r.rise_percent)} above {_rupees(r.old_cost_paise)}."
            if effect is not None:
                figures.append(("Gross margin", f"{format_percent(effect.old_margin_percent)} → {format_percent(effect.new_margin_percent)}"))
                detail += f" {MARGIN_ASSUMPTION}"
            out.append(Alert(f"inventory.price_up:{r.product_id}", "inventory.price_up", "inventory", Severity.IMPORTANT,
                             f"{r.product_name}: {r.supplier} price up {format_percent(r.rise_percent)}", detail, tuple(figures),
                             ("inventory-prices", "Open Supplier prices"), f"{r.supplier}:{r.risen_on.isoformat()}", r.new_cost_paise,
                             parties=((r.supplier, "Supplier"),)))  # fmt: skip
        return out

    def expired(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        out = []
        for p in inventory.expiry_overview(ctx):
            if not p.expired:
                continue
            value = p.expired_value
            quantity = sum((b.remaining for b in p.expired), start=0)
            out.append(Alert(f"inventory.expired:{p.product_id}", "inventory.expired", "inventory",
                             Severity.URGENT if value >= t["urgent_rupees"] * 100 else Severity.IMPORTANT,
                             f"{p.product_name}: stock has expired",
                             f"{quantity_noun(_qty(quantity), p.unit)} past the expiry date ({ESTIMATE_LABEL}).",
                             (("Value at cost", _rupees(value)), (f"Quantity ({p.unit})", _qty(quantity)),
                              ("Batches", ", ".join(b.label for b in p.expired)),
                              ("Expired on", f"{p.expired[0].expiry_date:%d %b %Y}")),
                             ("inventory-expiry", "Open Expiry"), ",".join(sorted(b.label for b in p.expired)), value))  # fmt: skip
        return out

    def expiring(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        out = []
        for p in inventory.expiry_overview(ctx):
            if not p.expiring:
                continue
            value = p.expiring_value
            quantity = sum((b.remaining for b in p.expiring), start=0)
            first = p.expiring[0]
            out.append(Alert(f"inventory.expiring:{p.product_id}", "inventory.expiring", "inventory", Severity.IMPORTANT,
                             f"{p.product_name}: stock expiring by {first.expiry_date:%d %b}",
                             f"{quantity_noun(_qty(quantity), p.unit)} expiring within {p.window_days} days ({ESTIMATE_LABEL}).",
                             (("Value at cost", _rupees(value)), (f"Quantity ({p.unit})", _qty(quantity)),
                              ("Batches", ", ".join(b.label for b in p.expiring)), ("First expiry", f"{first.expiry_date:%d %b %Y}")),
                             ("inventory-expiry", "Open Expiry"), ",".join(sorted(b.label for b in p.expiring)), value))  # fmt: skip
        return out

    view = Permission.INVENTORY_VIEW
    return AlertManifest("inventory", "Inventory", (
        AlertRule("inventory.low_stock", "Low stock", "When a product's expected stock is at or below the reorder level you set for it "
                  "(products without a reorder level are never flagged).", view, low_stock),
        AlertRule("inventory.running_out", "Running out (estimate)", "When a product's estimated days of stock left, at the last 30 "
                  "days' rate of sale, is under {days}.", view, running_out, (Threshold("days", "Days left under", 7, "days", 1, 90),)),
        AlertRule("inventory.price_up", "Supplier price up", "When a supplier's price for a product rises at least {percent}% above the "
                  "last purchase from them, or their 90 day average for a product that tracks expiry or chooses it, in the same unit (one alert per "
                  "product; a product can set its own comparison and threshold, or mute it).", view, price_up,
                  (Threshold("percent", "Price rise of at least (%)", DEFAULT_RISE_PERCENT, "percent", 1, 1000),)),
        AlertRule("inventory.expired", "Stock expired", "When a batch of a product that tracks expiry is past its expiry date, by the "
                  "first expiry first out estimate. Urgent when it is worth at least ₹{urgent_rupees} at cost.", view, expired,
                  (Threshold("urgent_rupees", "Urgent from a value of (₹)", EXPIRED_URGENT_RUPEES, "rupees", 0, 1_00_00_000),)),
        AlertRule("inventory.expiring", "Stock expiring soon", "When a batch of a product that tracks expiry expires within that product's "
                  "window (the default is 30 days), by the first expiry first out estimate.", view, expiring),
    ))  # fmt: skip


__all__ = ["inventory_alerts"]
