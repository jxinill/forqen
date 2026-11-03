"""Sales pages, registered in forqen/frontend/pages/__init__.py under the "sales" module key."""

from __future__ import annotations

from forqen.i18n import lt

from ..finance import SubPage
from . import customers, import_page, orders, overview, products

SALES_PAGES: tuple[SubPage, ...] = (
    SubPage(lt("sales.sales_overview"), "trending_up", "sales", overview.render),
    SubPage(lt("sales.orders"), "shopping_cart", "sales-orders", orders.render),
    SubPage(lt("sales.customers"), "groups", "sales-customers", customers.render),
    SubPage(lt("sales.products"), "inventory", "sales-products", products.render),
    SubPage(lt("sales.import_sales"), "upload_file", "sales-import", import_page.render),
)
