"""Inventory's implementation of the stock import port (forqen/services/stock_import.py)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from forqen.services.auth import BusinessContext
from forqen.services.stock_import import StockLine

from .service import InventoryService


class InventoryStockImport:
    def __init__(self, inventory: InventoryService) -> None:
        self._inventory = inventory

    def record_purchase(self, ctx: BusinessContext, *, day: date, supplier: str, reference: str, lines: Sequence[StockLine], tax_paise: int, paid_in: str) -> int:
        share = [0] * len(lines)
        if not self._inventory.tax_claimable(ctx) and tax_paise:  # the tax is part of the cost: each line takes its share, to the paisa
            whole = sum(x.amount_paise for x in lines)
            share = [tax_paise * x.amount_paise // whole for x in lines]
            share[-1] += tax_paise - sum(share)
        rows = [{"date": day, "supplier": supplier, "reference": reference, "product": x.product, "quantity": format(x.quantity, "f"), "cost_total": x.amount_paise + s} for x, s in zip(lines, share, strict=True)]
        result = self._inventory.add_purchase(ctx, rows, source_name="Tally import", payment_method=paid_in)
        [purchase_id] = result.purchase_ids
        if not paid_in:
            self._inventory._repo(ctx).mark_on_credit(purchase_id)
        return purchase_id

    def settle(self, ctx: BusinessContext, purchase_id: int, transaction_id: int) -> None:
        self._inventory._repo(ctx).set_purchase_payment(purchase_id, transaction_id, created=False)

    def remove_purchase(self, ctx: BusinessContext, purchase_id: int) -> None:
        found = next((p for p in self._inventory.purchases(ctx) if p.id == purchase_id), None)
        if found is not None:
            self._inventory.delete_import(ctx, found.batch_id)


__all__ = ["InventoryStockImport"]
