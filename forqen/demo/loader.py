"""Load or remove a business's synthetic DEMO DATA across modules (customers, products, Sales orders, Finance records).

Order of loading: customers and products, then orders (so their ids exist), then Finance transactions and invoices,
each invoice linked to the order it bills. Everything is stored with the DEMO DATA flag and audited.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from forqen.data.parties import CustomerRepository, ProductRepository
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.models.parties import CustomerDraft
from forqen.modules.sales.models import order_fingerprint
from forqen.modules.sales.repository import PlannedOrder, SalesRepository

from .profiles import DemoDataset, generate, profile_for

if TYPE_CHECKING:
    from forqen.app_factory import AppServices
    from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class DemoLoadResult:
    transactions: int
    invoices: int
    orders: int
    customers: int
    products: int


def demo_dataset(services: AppServices, ctx: BusinessContext, *, include_sentinels: bool = False, months: int = 12) -> DemoDataset:
    return generate(profile_for(ctx.business.business_type), services.finance.today(), include_sentinels=include_sentinels,
                    months=months)  # fmt: skip


def load_demo(services: AppServices, ctx: BusinessContext, *, include_sentinels: bool = False, months: int = 12) -> DemoLoadResult:
    """Fill an empty business with demo data suited to its type, ending today (by the finance clock).
    `months` (default 12) is lower only in tests that need a small dataset."""
    ctx.require(Permission.FINANCE_EDIT)
    ctx.require(Permission.SALES_EDIT)
    if not services.finance.data_state(ctx).is_empty or not services.sales.data_state(ctx).is_empty:
        raise ValidationError("Demo data can only be loaded into a business with no finance or sales records.")
    data = demo_dataset(services, ctx, include_sentinels=include_sentinels, months=months)

    customers = ctx.repository(CustomerRepository)
    products = ctx.repository(ProductRepository)
    with services.db.transaction() as conn:
        new_customers = 0
        for c in data.customers:
            if customers.find(c.name, conn) is None:
                customers.create(CustomerDraft(c.name, c.phone, c.city, c.customer_type).validated(), is_demo=True, conn=conn)
                new_customers += 1
        new_products = 0
        for p in data.products:
            if products.find(p.name, conn) is None:
                products.create(p.validated(), is_demo=True, conn=conn)
                new_products += 1

    seen: dict[str, int] = {}
    planned = []
    for order in data.orders:
        base = order.draft.fingerprint_base()
        seen[base] = seen.get(base, 0) + 1
        planned.append(PlannedOrder(order.draft, order_fingerprint(order.draft, seen[base]), invoice_number=order.invoice_number))
    result = services.sales.insert_demo_orders(ctx, planned) if planned else None
    order_ids = {p.invoice_number: result.order_ids[p.fingerprint] for p in planned if p.invoice_number and result}

    transactions = services.finance.load_demo_data(ctx, dataset=data, order_ids=order_ids)
    ctx.audit_log().record("demo.loaded", user_id=ctx.principal.user.id,
                           details=f"Loaded DEMO DATA ({data.profile.value}): {transactions} transactions, {len(data.invoices)} invoices, "
                                   f"{len(planned)} orders, {new_customers} customers, {new_products} products.")  # fmt: skip
    return DemoLoadResult(transactions, len(data.invoices), len(planned), new_customers, new_products)


def remove_demo(services: AppServices, ctx: BusinessContext) -> int:
    """Remove every DEMO DATA record of this business (finance, sales, demo customers and products)."""
    ctx.require(Permission.FINANCE_EDIT)
    ctx.require(Permission.SALES_EDIT)
    removed = services.finance.remove_demo_data(ctx)
    with services.db.transaction() as conn:
        removed += ctx.repository(SalesRepository).delete_demo_data(conn)
        ctx.repository(CustomerRepository).delete_all(conn, demo_only=True)
        ctx.repository(ProductRepository).delete_all(conn, demo_only=True)
    ctx.audit_log().record("demo.removed", user_id=ctx.principal.user.id, details="Removed all DEMO DATA (finance and sales).")
    return removed


__all__ = ["DemoLoadResult", "demo_dataset", "load_demo", "remove_demo"]
