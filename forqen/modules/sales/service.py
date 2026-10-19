"""Sales use cases. Every method takes a BusinessContext and checks permissions first; every change is audited."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from forqen.data.parties import CustomerRepository, ProductRepository
from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.order_links import NoOrderLinks, OrderLinks
from forqen.services.read_cache import cached

from . import calculations as calc
from .models import Order, SalesDataState, SalesImportBatch
from .repository import InsertResult, PlannedOrder, SalesRepository


@dataclass(frozen=True)
class SalesOverview:
    start: date | None
    end: date | None
    totals: calc.SalesTotals
    previous: calc.SalesTotals | None  # same-length period before, only when it has orders to compare with
    monthly: list[calc.MonthlySales]
    channels: list[calc.ChannelSales]
    top_products: list[calc.ProductSales]
    top_customers: list[calc.CustomerSales]
    state: SalesDataState

    @property
    def booked_change_pct(self) -> Decimal | None:
        return None if self.previous is None else calc.change_pct(self.totals.booked_paise, self.previous.booked_paise)

    @property
    def orders_change_pct(self) -> Decimal | None:
        return None if self.previous is None else calc.change_pct(self.totals.orders, self.previous.orders)


class SalesService:
    def __init__(self, clock: Callable[[], date] = date.today, *, order_links: OrderLinks | None = None) -> None:
        self._clock = clock
        # Invoices belong to Finance: links to deleted orders are cleared through this port, never by Sales' own SQL.
        self._order_links = order_links or NoOrderLinks()

    def today(self) -> date:
        return self._clock()

    @staticmethod
    def _repo(ctx: BusinessContext) -> SalesRepository:
        return ctx.repository(SalesRepository)

    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    # ------------------------------------------------------------------ reads

    def data_state(self, ctx: BusinessContext) -> SalesDataState:
        ctx.require(Permission.SALES_VIEW)
        return self._repo(ctx).data_state()

    def orders(self, ctx: BusinessContext, start: date | None = None, end: date | None = None) -> list[Order]:
        ctx.require(Permission.SALES_VIEW)
        # Reused inside one assistant tool run or answer (forqen.services.read_cache); a fresh read everywhere else.
        # Orders are frozen; the list is copied so a caller cannot change what the next caller gets.
        return list(cached(("sales.orders", ctx.business.id, start, end), lambda: self._repo(ctx).orders(start, end)))

    def import_batches(self, ctx: BusinessContext) -> list[SalesImportBatch]:
        ctx.require(Permission.SALES_VIEW)
        return self._repo(ctx).import_batches()

    def existing_fingerprints(self, ctx: BusinessContext) -> set[str]:
        ctx.require(Permission.SALES_VIEW)
        return self._repo(ctx).fingerprints()

    def date_bounds(self, ctx: BusinessContext) -> tuple[date, date] | None:
        ctx.require(Permission.SALES_VIEW)
        return self._repo(ctx).date_bounds()

    def overview(self, ctx: BusinessContext, start: date | None = None, end: date | None = None, *, top: int = 5) -> SalesOverview:
        ctx.require(Permission.SALES_VIEW)
        everything = self.orders(ctx)  # all orders: kept between page runs, and shared with the rest of the page run
        current = calc.in_period(everything, start, end)
        previous = None
        if start and end:
            p_start, p_end = calc.previous_period(start, end)
            before = calc.in_period(everything, p_start, p_end)
            previous = calc.totals(before) if calc.booked(before) else None
        customers = ctx.repository(CustomerRepository).list()
        products = ctx.repository(ProductRepository).list()
        return SalesOverview(
            start, end, calc.totals(current), previous, calc.monthly(current), calc.by_channel(current),
            [p for p in calc.product_sales(current, products) if p.orders][:top],
            [c for c in calc.customer_sales(current, customers) if c.orders and c.customer_id is not None][:top],
            self._repo(ctx).data_state(),
        )  # fmt: skip

    def customer_summary(self, ctx: BusinessContext) -> list[calc.CustomerSales]:
        ctx.require(Permission.SALES_VIEW)
        return calc.customer_sales(self._repo(ctx).orders(), ctx.repository(CustomerRepository).list())

    def product_summary(self, ctx: BusinessContext) -> list[calc.ProductSales]:
        ctx.require(Permission.SALES_VIEW)
        return calc.product_sales(self._repo(ctx).orders(), ctx.repository(ProductRepository).list())

    # ------------------------------------------------------------------ writes

    def import_orders(self, ctx: BusinessContext, planned: Sequence[PlannedOrder], *, source_name: str, shape: str,
                      rows_in_file: int, file_sha256: str = "", confirmed_new: bool = False) -> InsertResult:  # fmt: skip
        """Saves reviewed orders. New customers and products are only created with `confirmed_new` (after the
        review step has shown them)."""
        ctx.require(Permission.SALES_EDIT)
        if not planned:
            raise ValidationError("There are no orders to import.")
        repo = self._repo(ctx)
        if repo.data_state().has_demo:
            raise ValidationError("This business has DEMO DATA. Remove it before importing real sales.")
        if max(p.draft.order_date for p in planned) > self.today():
            raise ValidationError("Order dates cannot be in the future.")
        result = repo.insert_orders(planned, source_name=source_name, shape=shape, rows_in_file=rows_in_file,
                                    user_id=ctx.principal.user.id, file_sha256=file_sha256, create_missing=confirmed_new)  # fmt: skip
        self._audit(ctx, "sales.imported", f"Imported {result.orders} orders from {source_name} ({shape}).")
        for name in result.new_customers:
            self._audit(ctx, "customer.created", f"Added customer {name} from sales import {source_name}.")
        for name in result.new_products:
            self._audit(ctx, "product.created", f"Added product {name} from sales import {source_name}.")
        return result

    def delete_import(self, ctx: BusinessContext, batch_id: int) -> int:
        ctx.require(Permission.SALES_EDIT)
        repo = self._repo(ctx)
        unlinked = self._order_links.unlink_orders(ctx, repo.batch_order_ids(batch_id))
        removed = repo.delete_batch(batch_id)
        self._audit(ctx, "sales.import_deleted", f"Deleted a sales import ({removed} orders"
                    + (f"; {unlinked} invoice(s) no longer point at them" if unlinked else "") + ").")  # fmt: skip
        return removed

    def insert_demo_orders(self, ctx: BusinessContext, planned: Sequence[PlannedOrder]) -> InsertResult:
        """Used by the demo data loader only (labelled DEMO DATA)."""
        ctx.require(Permission.SALES_EDIT)
        result = self._repo(ctx).insert_orders(planned, source_name="DEMO DATA (synthetic)", shape="lines", rows_in_file=len(planned),
                                               user_id=ctx.principal.user.id, is_demo=True, create_missing=True)  # fmt: skip
        self._audit(ctx, "sales.demo_loaded", f"Loaded DEMO DATA: {result.orders} orders.")
        return result


__all__ = ["SalesOverview", "SalesService"]
