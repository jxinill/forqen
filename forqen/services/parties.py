"""Use cases for the shared customer and product records. Every method checks permissions; every change is audited.

Viewing needs Sales, Finance or Inventory view access (all three use these records); changing customers and products
needs SALES_EDIT; adding a supplier needs INVENTORY_EDIT. A product's stock settings and suppliers are changed by the Inventory module (INVENTORY_EDIT).
"""

from __future__ import annotations

from forqen.i18n import tr

from dataclasses import dataclass

from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.models.gst import normalise_gstin, state_name
from forqen.models.payments import normalise_whatsapp
from forqen.models.parties import Customer, CustomerDraft, Product, ProductDraft, Supplier, SupplierDraft
from forqen.services.auth import BusinessContext


def _require_view(ctx: BusinessContext) -> None:
    ctx.require_any(Permission.SALES_VIEW, Permission.FINANCE_VIEW, Permission.INVENTORY_VIEW,
                    message=tr("services.parties.your_role_does_not_allow_you"))  # fmt: skip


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
            raise ValidationError(tr("services.parties.a_customer_called_already_exists", name=clean.name))
        customer_id = repo.create(clean)
        self._audit(ctx, "customer.created", f"Added customer {clean.name} ({clean.customer_type.label}).")
        return customer_id

    def update_customer(self, ctx: BusinessContext, customer_id: int, draft: CustomerDraft) -> None:
        ctx.require(Permission.SALES_EDIT)
        clean = draft.validated()
        repo = ctx.repository(CustomerRepository)
        if repo.get(customer_id) is None:
            raise NotFoundError(tr("services.parties.customer_not_found"))
        other = repo.find(clean.name)
        if other and other.id != customer_id:
            raise ValidationError(tr("services.parties.a_customer_called_already_exists", name=clean.name))
        repo.update(customer_id, clean)
        self._audit(ctx, "customer.updated", f"Updated customer {clean.name}.")

    def create_product(self, ctx: BusinessContext, draft: ProductDraft) -> int:
        ctx.require(Permission.SALES_EDIT)
        clean = draft.validated()
        repo = ctx.repository(ProductRepository)
        if repo.find(clean.name):
            raise ValidationError(tr("services.parties.a_product_called_already_exists", name=clean.name))
        product_id = repo.create(clean)
        self._audit(ctx, "product.created", f"Added product {clean.name} (per {clean.unit.label}).")
        return product_id

    def set_billing(self, ctx: BusinessContext, customer_id: int, *, address: str, state: str, gstin: str) -> None:
        """A customer's billing address, state and optional GSTIN (checked: format, check character, state code)."""
        ctx.require_any(Permission.SALES_EDIT, Permission.FINANCE_EDIT,
                        message=tr("services.parties.your_role_does_not_allow_you_2"))  # fmt: skip
        clean_state = state_name(state)
        clean_gstin = normalise_gstin(gstin, clean_state)
        clean_address = "\n".join(" ".join(line.split()) for line in (address or "").splitlines() if line.strip())
        if len(clean_address) > 300:
            raise ValidationError(tr("services.parties.the_address_can_be_at_most"))
        repo = ctx.repository(CustomerRepository)
        customer = repo.get(customer_id)
        if customer is None:
            raise NotFoundError(tr("services.parties.customer_not_found"))
        repo.set_billing(customer_id, address=clean_address, state=clean_state, gstin=clean_gstin)
        self._audit(ctx, "customer.billing", f"Updated the billing details of customer {customer.name}.")

    def set_whatsapp(self, ctx: BusinessContext, customer_id: int, number: str) -> str:
        """A customer's WhatsApp number for payment reminders (Sales or Finance edit rights). Returns it normalised."""
        ctx.require_any(Permission.SALES_EDIT, Permission.FINANCE_EDIT,
                        message=tr("services.parties.your_role_does_not_allow_you_2"))  # fmt: skip
        clean = normalise_whatsapp(number)
        repo = ctx.repository(CustomerRepository)
        customer = repo.get(customer_id)
        if customer is None:
            raise NotFoundError(tr("services.parties.customer_not_found"))
        repo.set_whatsapp(customer_id, clean)
        self._audit(ctx, "customer.whatsapp", f"{'Set' if clean else 'Removed'} the WhatsApp number of customer {customer.name}.")
        return clean

    def create_supplier(self, ctx: BusinessContext, draft: SupplierDraft) -> int:
        """Suppliers belong with purchases, so adding one needs INVENTORY_EDIT."""
        ctx.require(Permission.INVENTORY_EDIT)
        clean = draft.validated()
        repo = ctx.repository(SupplierRepository)
        if repo.find(clean.name):
            raise ValidationError(tr("services.parties.a_supplier_called_already_exists", name=clean.name))
        supplier_id = repo.create(clean)
        self._audit(ctx, "supplier.created", f"Added supplier {clean.name}.")
        return supplier_id

    def suppliers(self, ctx: BusinessContext) -> list[Supplier]:
        ctx.require_any(Permission.INVENTORY_VIEW, Permission.FINANCE_VIEW,
                        message=tr("services.parties.your_role_does_not_allow_you_3"))  # fmt: skip
        return ctx.repository(SupplierRepository).list()

    def set_credit_days(self, ctx: BusinessContext, supplier_id: int, days: int | None) -> None:
        """A supplier's default credit days (0 to 365, or none), used to suggest due dates for its bills."""
        ctx.require_any(Permission.INVENTORY_EDIT, Permission.FINANCE_EDIT,
                        message=tr("services.parties.your_role_does_not_allow_you_4"))  # fmt: skip
        if days is not None and not 0 <= days <= 365:
            raise ValidationError(tr("services.parties.credit_days_must_be_between_0"))
        repo = ctx.repository(SupplierRepository)
        supplier = repo.get(supplier_id)
        if supplier is None:
            raise NotFoundError(tr("services.parties.supplier_not_found"))
        repo.set_credit_days(supplier_id, days)
        self._audit(ctx, "supplier.credit_days", f"Credit days for supplier {supplier.name}: "
                    + ("none" if days is None else f"{days} days") + ".")  # fmt: skip

    def link_report(self, ctx: BusinessContext) -> CustomerLinkReport:
        return customer_link_report(ctx)


__all__ = ["CustomerLinkReport", "PartiesService", "customer_link_report"]
