"""Load or remove a business's synthetic DEMO DATA across modules (customers, products, Sales orders, Finance records,
Inventory purchases, counts and adjustments).

Order of loading: customers and products (with their stock settings), then orders (so their ids exist), then Finance
transactions and invoices, each invoice linked to the order it bills, then Inventory (its counts are compared with
expected stock, which needs the orders). Everything is stored with the DEMO DATA flag and audited.
"""

from __future__ import annotations

from datetime import date
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.models.parties import CustomerDraft
from forqen.modules.admin.payroll_repository import PayrollRepository
from forqen.modules.admin.repository import AdminRepository
from forqen.modules.inventory.models import AdjustmentDraft
from forqen.modules.inventory.repository import InventoryRepository, PlannedPurchase
from .payroll import payroll_demo
from .story import FAMILY_STAFF, sample_story
from forqen.modules.sales.models import order_fingerprint
from forqen.modules.sales.repository import PlannedOrder, SalesRepository

from .billing import apply_demo_billing
from .bills import demo_bills
from .forecast import demo_forecast
from .admin import admin_demo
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
    inventory_records: int = 0
    admin_records: int = 0


def demo_dataset(services: AppServices, ctx: BusinessContext, *, include_sentinels: bool = False, months: int = 12) -> DemoDataset:
    return generate(profile_for(ctx.business.business_type), services.finance.today(), include_sentinels=include_sentinels,
                    months=months)  # fmt: skip


def load_demo(services: AppServices, ctx: BusinessContext, *, include_sentinels: bool = False, months: int = 12) -> DemoLoadResult:
    """Fill an empty business with demo data suited to its type, ending today (by the finance clock).
    `months` (default 12) is lower only in tests that need a small dataset."""
    ctx.require(Permission.FINANCE_EDIT)
    ctx.require(Permission.SALES_EDIT)
    ctx.require(Permission.INVENTORY_EDIT)
    if not services.settings.demo_mode and not ctx.business.is_sample:
        # Real businesses never receive synthetic data: outside demo mode it goes only into a sample business.
        raise ValidationError("Sample data can only be added to a sample business. Use “Explore a sample business” instead.")
    if (not services.finance.data_state(ctx).is_empty or not services.sales.data_state(ctx).is_empty
            or not services.inventory.data_state(ctx).is_empty):  # fmt: skip
        raise ValidationError("Demo data can only be loaded into a business with no finance, sales or inventory records.")
    data = demo_dataset(services, ctx, include_sentinels=include_sentinels, months=months)
    if ctx.business.is_sample:
        data = sample_story(data)  # supplier price rises and expiry dates, without changing a headline figure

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
    bills, credit_days = demo_bills(data.profile, services.finance.transactions(ctx), services.finance.today())
    services.finance.insert_demo_bills(ctx, bills, credit_days)  # each paid bill linked to its existing expense: no figure changes
    apply_demo_billing(ctx, services.db, data.profile)  # fictional addresses; no GSTIN, bank details or phone numbers
    balance, planned, buffer = demo_forecast(data.profile, services.finance.transactions(ctx), services.finance.today())
    services.forecast.insert_demo(ctx, balance_paise=balance, as_of=services.finance.today(), planned=planned, safety_buffer_paise=buffer)
    inventory = services.inventory.insert_demo(
        ctx,
        [PlannedPurchase(x.draft, x.draft.fingerprint()) for x in data.purchases],
        [(c.product_name, c.count_date, c.counted) for c in data.counts],
        [(a.product_name, AdjustmentDraft(0, a.adjustment_date, a.change, a.reason, a.note)) for a in data.adjustments],
    ) if (data.purchases or data.counts or data.adjustments) else 0  # fmt: skip
    # Admin: staff, tasks and reminders, for members who may edit them and only into an empty Admin section.
    admin = 0
    if ctx.can(Permission.ADMIN_EDIT) and services.admin.data_state(ctx).is_empty:
        extra = admin_demo(data.profile, services.finance.today(), include_sentinels=include_sentinels)
        staff = extra.staff
        if ctx.business.is_sample:  # samples carry no phone numbers, and the trader's owner has a family member doing the accounts
            staff = tuple(replace(s, phone="", not_on_payroll=s.name in FAMILY_STAFF) for s in extra.staff)
        admin = services.admin.insert_demo(ctx, staff, extra.tasks, extra.reminders)
        if ctx.business.is_sample and (pay := payroll_demo(data.profile, services.admin.staff(ctx), services.payroll.salaries.candidates(
                ctx, date.min, services.finance.today()), services.finance.today())):  # fmt: skip
            services.payroll.insert_demo(ctx, pay.setups, pay.attendance, pay.advances, pay.months, pay.pay_day)
    ctx.audit_log().record("demo.loaded", user_id=ctx.principal.user.id,
                           details=f"Loaded DEMO DATA ({data.profile.value}): {transactions} transactions, {len(data.invoices)} invoices, "
                                   f"{len(planned)} orders, {new_customers} customers, {new_products} products, "
                                   f"{inventory} inventory records, {admin} staff, task and reminder records.")  # fmt: skip
    return DemoLoadResult(transactions, len(data.invoices), len(planned), new_customers, new_products, inventory, admin)


def remove_demo(services: AppServices, ctx: BusinessContext) -> int:
    """Remove every DEMO DATA record of this business (finance, sales, inventory, demo customers, products and suppliers)."""
    ctx.require(Permission.FINANCE_EDIT)
    ctx.require(Permission.SALES_EDIT)
    ctx.require(Permission.INVENTORY_EDIT)
    removed = services.finance.remove_demo_data(ctx)
    with services.db.transaction() as conn:
        removed += ctx.repository(InventoryRepository).delete_demo_data(conn)  # before products: lines and counts point at them
        removed += ctx.repository(PayrollRepository).delete_demo_data(conn)  # payroll points at staff
        removed += ctx.repository(AdminRepository).delete_demo_data(conn)  # tasks link to customers, suppliers and products
        removed += ctx.repository(SalesRepository).delete_demo_data(conn)
        ctx.repository(CustomerRepository).delete_all(conn, demo_only=True)
        ctx.repository(ProductRepository).delete_all(conn, demo_only=True)
        ctx.repository(SupplierRepository).delete_all(conn, demo_only=True)
    ctx.audit_log().record("demo.removed", user_id=ctx.principal.user.id,
                           details="Removed all DEMO DATA (finance, sales, inventory and admin).")  # fmt: skip
    return removed


__all__ = ["DemoLoadResult", "demo_dataset", "load_demo", "remove_demo"]
