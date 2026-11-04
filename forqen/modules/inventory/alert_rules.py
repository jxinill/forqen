"""Inventory's alert rules (forqen/services/alerts.py), read only."""

from __future__ import annotations

from forqen.i18n import lt, tr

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
                      tr("inventory.alert_rules.is_at_or_below_its_reorder", name=s.product.name),
                      tr("inventory.alert_rules.expected_stock_reorder_level", expected=_qty(s.expected), reorder_level=_qty(s.product.reorder_level), label=s.product.unit.label),
                      ((tr("inventory.alert_rules.expected_stock", label=s.product.unit.label), _qty(s.expected)), (tr("inventory.alert_rules.reorder_level", label=s.product.unit.label), _qty(s.product.reorder_level))),
                      ("inventory-stock", tr("inventory.alert_rules.open_the_stock_list")), "low", 0)
                for s in inventory.overview(ctx).stocks if s.product.reorder_level is not None and s.low]  # fmt: skip

    def running_out(ctx: BusinessContext, t: Mapping[str, int]) -> list[Alert]:
        out = []
        for s in inventory.overview(ctx).stocks:
            if s.days_left is None or s.days_left >= t["days"] or (s.product.reorder_level is not None and s.low):
                continue  # already in the low stock alert when at its reorder level
            days = round_half_up(s.days_left) if s.days_left >= 1 else round_half_up(s.days_left, 1)
            out.append(Alert(f"inventory.running_out:{s.product.id}", "inventory.running_out", "inventory", Severity.INFO,
                             tr("inventory.alert_rules.about_days_of_stock_left_estimate", name=s.product.name, days=_qty(days)),
                             tr("inventory.alert_rules.estimate_expected_stock_at_the_last", expected=_qty(s.expected), label=s.product.unit.label),
                             ((tr("inventory.alert_rules.expected_stock", label=s.product.unit.label), _qty(s.expected)), (tr("inventory.alert_rules.days_left_estimate"), _qty(days))),
                             ("inventory-stock", tr("inventory.alert_rules.open_the_stock_list")), "short", 0))  # fmt: skip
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
            figures = [(tr("inventory.alert_rules.old_cost"), f"{_rupees(r.old_cost_paise)} ({r.old_basis})"), (tr("inventory.alert_rules.new_cost"), f"{_rupees(r.new_cost_paise)} per {r.unit.label}"),
                       (tr("inventory.alert_rules.rise"), format_percent(r.rise_percent)), (tr("inventory.alert_rules.rose_on"), f"{r.risen_on:%d %b %Y}")]  # fmt: skip
            detail = tr("inventory.alert_rules.now_charges_per_above", supplier=r.supplier, new_cost_paise=_rupees(r.new_cost_paise), label=r.unit.label, rise_percent=format_percent(r.rise_percent), old_cost_paise=_rupees(r.old_cost_paise))
            if effect is not None:
                figures.append((tr("inventory.alert_rules.gross_margin"), f"{format_percent(effect.old_margin_percent)} → {format_percent(effect.new_margin_percent)}"))
                detail += f" {MARGIN_ASSUMPTION}"
            out.append(Alert(f"inventory.price_up:{r.product_id}", "inventory.price_up", "inventory", Severity.IMPORTANT,
                             tr("inventory.alert_rules.price_up", product_name=r.product_name, supplier=r.supplier, rise_percent=format_percent(r.rise_percent)), detail, tuple(figures),
                             ("inventory-prices", tr("inventory.alert_rules.open_supplier_prices")), f"{r.supplier}:{r.risen_on.isoformat()}", r.new_cost_paise,
                             parties=((r.supplier, tr("inventory.alert_rules.supplier")),)))  # fmt: skip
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
                             tr("inventory.alert_rules.stock_has_expired", product_name=p.product_name),
                             tr("inventory.alert_rules.past_the_expiry_date", quantity=quantity_noun(_qty(quantity), p.unit), ESTIMATE_LABEL=ESTIMATE_LABEL),
                             ((tr("inventory.alert_rules.value_at_cost"), _rupees(value)), (tr("inventory.alert_rules.quantity", unit=p.unit), _qty(quantity)),
                              (tr("inventory.alert_rules.batches"), ", ".join(b.label for b in p.expired)),
                              (tr("inventory.alert_rules.expired_on"), f"{p.expired[0].expiry_date:%d %b %Y}")),
                             ("inventory-expiry", tr("inventory.alert_rules.open_expiry")), ",".join(sorted(b.label for b in p.expired)), value))  # fmt: skip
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
                             tr("inventory.alert_rules.stock_expiring_by", product_name=p.product_name, expiry_date=first.expiry_date),
                             tr("inventory.alert_rules.expiring_within_days", quantity=quantity_noun(_qty(quantity), p.unit), window_days=p.window_days, ESTIMATE_LABEL=ESTIMATE_LABEL),
                             ((tr("inventory.alert_rules.value_at_cost"), _rupees(value)), (tr("inventory.alert_rules.quantity", unit=p.unit), _qty(quantity)),
                              (tr("inventory.alert_rules.batches"), ", ".join(b.label for b in p.expiring)), (tr("inventory.alert_rules.first_expiry"), f"{first.expiry_date:%d %b %Y}")),
                             ("inventory-expiry", tr("inventory.alert_rules.open_expiry")), ",".join(sorted(b.label for b in p.expiring)), value))  # fmt: skip
        return out

    view = Permission.INVENTORY_VIEW
    return AlertManifest("inventory", lt("inventory.alert_rules.inventory"), (
        AlertRule("inventory.low_stock", lt("inventory.alert_rules.low_stock"), lt("inventory.alert_rules.when_a_product_s_expected_stock"), view, low_stock),
        AlertRule("inventory.running_out", lt("inventory.alert_rules.running_out_estimate"), lt("inventory.alert_rules.when_a_product_s_estimated_days"), view, running_out, (Threshold("days", lt("inventory.alert_rules.days_left_under"), 7, "days", 1, 90),)),
        AlertRule("inventory.price_up", lt("inventory.alert_rules.supplier_price_up"), lt("inventory.alert_rules.when_a_supplier_s_price_for"), view, price_up,
                  (Threshold("percent", lt("inventory.alert_rules.price_rise_of_at_least"), DEFAULT_RISE_PERCENT, "percent", 1, 1000),)),
        AlertRule("inventory.expired", lt("inventory.alert_rules.stock_expired"), lt("inventory.alert_rules.when_a_batch_of_a_product"), view, expired,
                  (Threshold("urgent_rupees", lt("inventory.alert_rules.urgent_from_a_value_of"), EXPIRED_URGENT_RUPEES, "rupees", 0, 1_00_00_000),)),
        AlertRule("inventory.expiring", lt("inventory.alert_rules.stock_expiring_soon"), lt("inventory.alert_rules.when_a_batch_of_a_product_2"), view, expiring),
    ))  # fmt: skip


__all__ = ["inventory_alerts"]
