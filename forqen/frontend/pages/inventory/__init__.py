"""Inventory pages, registered in forqen/frontend/pages/__init__.py under the "inventory" module key."""

from __future__ import annotations

from ..finance import SubPage
from . import adjustments, counts, expiry_page, overview, product, purchases, stock_list, supplier_prices

INVENTORY_PAGES: tuple[SubPage, ...] = (
    SubPage("Inventory Overview", "inventory_2", "inventory", overview.render),
    SubPage("Stock List", "inventory", "inventory-stock", stock_list.render),
    SubPage("Product Stock", "timeline", "inventory-product", product.render),
    SubPage("Purchases", "local_shipping", "inventory-purchases", purchases.render),
    SubPage("Supplier prices", "price_change", "inventory-prices", supplier_prices.render),
    SubPage("Expiry", "event_busy", "inventory-expiry", expiry_page.render),
    SubPage("Stock Counts", "fact_check", "inventory-counts", counts.render),
    SubPage("Adjustments", "tune", "inventory-adjustments", adjustments.render),
)
