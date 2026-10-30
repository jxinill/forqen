"""Invoice details for the demo and sample businesses: fictional addresses for the business and its customers, and
nothing that could belong to a real person or business. No GSTIN (a valid-looking GSTIN could be a real business's),
no bank account or IFSC (could be a real account or branch) and no phone numbers. Addresses use "Sample" street names.
"""

from __future__ import annotations

from forqen.data.parties import CustomerRepository
from forqen.data.repositories import BusinessRepository
from forqen.models.business import InvoiceProfile
from forqen.services.auth import BusinessContext

from .profiles import DemoProfile

CITY_STATE = {"Pune": "Maharashtra", "Pimpri-Chinchwad": "Maharashtra", "Hinjawadi": "Maharashtra", "Chakan": "Maharashtra",
              "Talegaon": "Maharashtra", "Wagholi": "Maharashtra", "Bengaluru": "Karnataka"}  # fmt: skip
OTHER_STATE = {"Om Sai Contractors": ("Vapi", "Gujarat")}  # one customer across a state border, so IGST can be seen
BUSINESS = {
    DemoProfile.TRADERS: ("Unit 7, Sample Trade Centre\nExample Industrial Road, Bhosari\nPune", "Maharashtra", "DT"),
    DemoProfile.KITCHEN: ("12 Sample Lane, 100 Feet Road\nIndiranagar\nBengaluru", "Karnataka", "SK"),
}


def apply_demo_billing(ctx: BusinessContext, db, profile: DemoProfile) -> None:
    address, state, prefix = BUSINESS[profile]
    BusinessRepository(db).set_invoice_profile(ctx.business.id, InvoiceProfile(
        "", address, state, "", "", "", "", "", 15, "Thank you for your business. (Sample business: fictional details.)",
        prefix, f"{prefix}Q").validated())  # fmt: skip
    customers = CustomerRepository(db, ctx.business.id)
    for n, c in enumerate(customers.list(), start=1):
        if not c.is_demo:
            continue
        city, cstate = OTHER_STATE.get(c.name, (c.city, CITY_STATE.get(c.city, state)))
        customers.set_billing(c.id, address=f"{n * 3 + 1} Sample Street\n{city or 'Example Town'}", state=cstate, gstin="")


__all__ = ["apply_demo_billing"]
