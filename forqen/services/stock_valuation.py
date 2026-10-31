"""Port: stock on hand and its value at the end of a day, for Finance's CA pack.

Inventory keeps stock; Finance only reads this summary through the port (the shared core defines the interface, the
Inventory module implements it and `app_factory` hands it to Finance), so Finance never imports Inventory code or
reads an Inventory table. Read only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class StockLine:
    product: str
    unit: str
    quantity: Decimal | None  # None: no stock records yet
    unit_cost_paise: Decimal | None  # weighted average purchase cost; None: no purchase cost known
    value_paise: int | None  # None: cost unknown with stock on hand (left out of the total)


@dataclass(frozen=True)
class StockValuation:
    as_of: date
    lines: tuple[StockLine, ...]
    total_value_paise: int  # products with a known cost only
    cost_unknown_products: int
    costing_method: str


class StockReader(Protocol):
    """Implemented by the Inventory module."""

    def stock_at(self, ctx: BusinessContext, as_of: date) -> StockValuation | None:
        """Stock of every tracked product at the end of `as_of`; None when the business tracks no stock."""
        ...


class NoStockReader:
    """Used when no module keeps stock."""

    def stock_at(self, ctx: BusinessContext, as_of: date) -> StockValuation | None:
        return None


__all__ = ["NoStockReader", "StockLine", "StockReader", "StockValuation"]
