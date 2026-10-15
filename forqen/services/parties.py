"""Use cases for the shared customer and product records. Every method checks permissions; every change is audited.

Viewing needs Sales, Finance or Inventory view access (all three use these records); changing customers and products
needs SALES_EDIT. A product's stock settings and suppliers are changed by the Inventory module (INVENTORY_EDIT).
"""

from __future__ import annotations

from dataclasses import dataclass

from forqen.data.parties import CustomerRepository, ProductRepository
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.identity import Permission
from forqen.models.parties import Customer, CustomerDraft, Product, ProductDraft
from forqen.services.auth import BusinessContext


def _require_view(ctx: BusinessContext) -> None:
    if not (ctx.can(Permission.SALES_VIEW) or ctx.can(Permission.FINANCE_VIEW) or ctx.can(Permission.INVENTORY_VIEW)):
        raise PermissionDeniedError(f"Your role ({ctx.role.label}) does not allow you to view customers and products.")


@dataclass(frozen=True)
class CustomerLinkReport:
    """Result of linking invoice customer names to shared customers (migration 8 and afterwards)."""

    unlinked_invoices: tuple[str, ...]  # invoice numbers with no customer record
    name_variants: tuple[tuple[str, ...], ...]  # customer names that differ only by case or spacing (not merged)

    @property
    def is_clean(self) -> bool:
        return not self.unlinked_invoices and not self.name_variants


def customer_link_report(ctx: BusinessContext) -> CustomerLinkReport:
    _require_view(ctx)
    repo = ctx.repository(CustomerRepository)
    unlinked = tuple(repo.unlinked_invoice_numbers())
    variants = tuple(tuple(c.name for c in group) for group in repo.name_variants())
    return CustomerLinkReport(unlinked, variants)


class PartiesService:
    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    def customers(self, ctx: BusinessContext) -> list[Customer]:
        _require_view(ctx)
        return ctx.repository(CustomerRepository).list()

    def products(self, ctx: BusinessContext) -> list[Product]:
        _require_view(ctx)
        return ctx.repository(ProductRepository).list()

    def create_customer(self, ctx: BusinessContext, draft: CustomerDraft) -> int:
        ctx.require(Permission.SALES_EDIT)
        clean = draft.validated()
        repo = ctx.repository(CustomerRepository)
        if repo.find(clean.name):
            raise ValidationError(f"A customer called {clean.name} already exists.")
        customer_id = repo.create(clean)
        self._audit(ctx, "customer.created", f"Added customer {clean.name} ({clean.customer_type.label}).")
        return customer_id

    def update_customer(self, ctx: BusinessContext, customer_id: int, draft: CustomerDraft) -> None:
        ctx.require(Permission.SALES_EDIT)
        clean = draft.validated()
        repo = ctx.repository(CustomerRepository)
        if repo.get(customer_id) is None:
            raise NotFoundError("Customer not found.")
        other = repo.find(clean.name)
        if other and other.id != customer_id:
            raise ValidationError(f"A customer called {clean.name} already exists.")
        repo.update(customer_id, clean)
        self._audit(ctx, "customer.updated", f"Updated customer {clean.name}.")

    def create_product(self, ctx: BusinessContext, draft: ProductDraft) -> int:
        ctx.require(Permission.SALES_EDIT)
        clean = draft.validated()
        repo = ctx.repository(ProductRepository)
        if repo.find(clean.name):
            raise ValidationError(f"A product called {clean.name} already exists.")
        product_id = repo.create(clean)
        self._audit(ctx, "product.created", f"Added product {clean.name} (per {clean.unit.label}).")
        return product_id

    def link_report(self, ctx: BusinessContext) -> CustomerLinkReport:
        return customer_link_report(ctx)


__all__ = ["CustomerLinkReport", "PartiesService", "customer_link_report"]
