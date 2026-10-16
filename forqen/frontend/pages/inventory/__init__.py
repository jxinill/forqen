"""Inventory pages, registered in forqen/frontend/pages/__init__.py under the "inventory" module key."""

from __future__ import annotations

from ..finance import SubPage
from . import adjustments, counts, overview, product, purchases, stock_list

INVENTORY_PAGES: tuple[SubPage, ...] = (
    SubPage("Inventory Overview", "inventory_2", "inventory", overview.render),
    SubPage("Stock List", "inventory", "inventory-stock", stock_list.render),
    SubPage("Product Stock", "timeline", "inventory-product", product.render),
    SubPage("Purchases", "local_shipping", "inventory-purchases", purchases.render),
    SubPage("Stock Counts", "fact_check", "inventory-counts", counts.render),
    SubPage("Adjustments", "tune", "inventory-adjustments", adjustments.render),
)
