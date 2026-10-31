"""Inventory's side of the stock valuation port (forqen/services/stock_valuation.py): the stock overview at the end of
a day, as products, quantities and values at weighted average purchase cost."""

from __future__ import annotations

from datetime import date

from forqen.services.auth import BusinessContext
from forqen.services.stock_valuation import StockLine, StockValuation

from .assistant_plugin import COSTING
from .service import InventoryService


class InventoryStockReader:
    def __init__(self, inventory: InventoryService) -> None:
        self._inventory = inventory

    def stock_at(self, ctx: BusinessContext, as_of: date) -> StockValuation | None:
        overview = self._inventory.overview(ctx, as_of)
        if not overview.stocks:
            return None
        lines = tuple(StockLine(s.product.name, s.product.unit.label, s.expected, s.average_cost_paise, s.value_paise)
                      for s in sorted(overview.stocks, key=lambda s: s.product.name.lower()))  # fmt: skip
        return StockValuation(as_of, lines, overview.summary.stock_value_paise, overview.summary.cost_unknown_products, COSTING)


__all__ = ["InventoryStockReader"]
