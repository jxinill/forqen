"""Port: a purchase from Tally reaches Inventory without Finance importing it. Implemented by Inventory, wired in forqen/app_factory.py."""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class StockLine:
    product: str
    quantity: Decimal
    amount_paise: int  # before GST


class StockImport(Protocol):
    def record_purchase(self, ctx: BusinessContext, *, day: date, supplier: str, reference: str, lines: Sequence[StockLine], tax_paise: int, paid_in: str) -> int:
        """A purchase with its stock, valued by Inventory's GSTIN rule; returns its id. `paid_in` is "cash", "bank" or "" (on credit: Finance holds its bill)."""
        ...

    def settle(self, ctx: BusinessContext, purchase_id: int, transaction_id: int) -> None:
        """The Finance transaction that paid it, so it is never offered as a match or counted again."""
        ...

    def remove_purchase(self, ctx: BusinessContext, purchase_id: int) -> None:
        """Removes a purchase record_purchase made, with its stock."""
        ...


class NoStockImport:
    def record_purchase(self, ctx: BusinessContext, *, day: date, supplier: str, reference: str, lines: Sequence[StockLine], tax_paise: int, paid_in: str) -> int:
        raise ValidationError(tr("services.stock_import.inventory_is_not_available_in_this"))

    def settle(self, ctx: BusinessContext, purchase_id: int, transaction_id: int) -> None:
        return None

    def remove_purchase(self, ctx: BusinessContext, purchase_id: int) -> None:
        return None


__all__ = ["NoStockImport", "StockImport", "StockLine"]
