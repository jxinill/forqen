"""Inventory pages, registered in forqen/frontend/pages/__init__.py under the "inventory" module key."""

from __future__ import annotations

from forqen.i18n import lt

from ..finance import SubPage
from . import adjustments, counts, expiry_page, overview, product, purchases, stock_list, supplier_prices

INVENTORY_PAGES: tuple[SubPage, ...] = (
    SubPage(lt("inventory.inventory_overview"), "inventory_2", "inventory", overview.render),
    SubPage(lt("inventory.stock_list"), "inventory", "inventory-stock", stock_list.render),
    SubPage(lt("inventory.product_stock"), "timeline", "inventory-product", product.render),
    SubPage(lt("inventory.purchases"), "local_shipping", "inventory-purchases", purchases.render),
    SubPage(lt("inventory.supplier_prices"), "price_change", "inventory-prices", supplier_prices.render),
    SubPage(lt("inventory.expiry"), "event_busy", "inventory-expiry", expiry_page.render),
    SubPage(lt("inventory.stock_counts"), "fact_check", "inventory-counts", counts.render),
    SubPage(lt("inventory.adjustments"), "tune", "inventory-adjustments", adjustments.render),
)
