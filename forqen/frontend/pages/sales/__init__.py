"""Sales pages, registered in forqen/frontend/pages/__init__.py under the "sales" module key."""

from __future__ import annotations

from ..finance import SubPage
from . import customers, import_page, orders, overview, products

SALES_PAGES: tuple[SubPage, ...] = (
    SubPage("Sales Overview", "trending_up", "sales", overview.render),
    SubPage("Orders", "shopping_cart", "sales-orders", orders.render),
    SubPage("Customers", "groups", "sales-customers", customers.render),
    SubPage("Products", "inventory", "sales-products", products.render),
    SubPage("Import Sales", "upload_file", "sales-import", import_page.render),
)
