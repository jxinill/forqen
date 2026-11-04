"""Sample businesses: a separate business, owned by the user, filled with synthetic demo data to explore Forqen.

A sample business is created on its own (never inside a real business), named "Sample: …", flagged as a sample, and
shown as one on every page. Sample data can never be added to a real business (forqen/demo/loader.py refuses), and a
sample business is deleted in one step with everything in it (forqen/data_control.py). Demo mode for development is
separate and unchanged.
"""

from __future__ import annotations

from forqen.i18n import tr

import uuid
from typing import TYPE_CHECKING

from forqen.data.repositories import BusinessRepository, MembershipRepository
from forqen.errors import ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role

if TYPE_CHECKING:
    from forqen.app_factory import AppServices
    from forqen.services.auth import Principal

SAMPLES: dict[str, tuple[str, BusinessType, str]] = {
    "traders": ("Sample: Traders", BusinessType.WHOLESALE_TRADING, "An electrical goods wholesaler in Pune"),
    "restaurant": ("Sample: Restaurant", BusinessType.FOOD_AND_HOSPITALITY, "A restaurant with delivery in Bengaluru"),
}
SAMPLE_PREFIX = "Sample: "


def sample_for(business_type: BusinessType | str) -> str:
    """The sample that suits a business type: the restaurant for food businesses, the trader otherwise."""
    return "restaurant" if str(business_type) == BusinessType.FOOD_AND_HOSPITALITY.value else "traders"


def existing_sample(services: AppServices, principal: Principal, kind: str) -> str | None:
    name = SAMPLES[kind][0]
    return next((b.id for b, role in services.access.accessible_businesses(principal) if b.is_sample and b.name == name), None)


def create_sample(services: AppServices, principal: Principal, kind: str) -> str:
    """Create the sample business (or return the user's existing one of this kind) and fill it. Returns its id."""
    from forqen.demo.loader import load_demo

    if kind not in SAMPLES:
        raise ValidationError(tr("samples.choose_a_sample_business_traders_or"))
    if (found := existing_sample(services, principal, kind)) is not None:
        return found
    name, business_type, _ = SAMPLES[kind]
    business_id = f"biz_sample_{uuid.uuid4().hex[:12]}"
    city, state = ("Pune", "Maharashtra") if kind == "traders" else ("Bengaluru", "Karnataka")
    BusinessRepository(services.db).create(business_id, BusinessProfileInput(name, "IN", "INR", business_type, state, city),
                                           is_sample=True)  # fmt: skip
    MembershipRepository(services.db).add(principal.user.id, business_id, Role.OWNER)
    ctx = services.access.open_business(principal, business_id)
    result = load_demo(services, ctx)
    ctx.audit_log().record("sample.created", user_id=principal.user.id,
                           details=f"Created this sample business with synthetic data: {result.transactions} transactions, "
                                   f"{result.orders} orders, {result.inventory_records} inventory records.")  # fmt: skip
    return business_id


__all__ = ["SAMPLES", "SAMPLE_PREFIX", "create_sample", "existing_sample", "sample_for"]
