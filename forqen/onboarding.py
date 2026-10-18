"""The "Getting started" checklist on Home for a new business.

Every item ticks itself from real records (demo or sample data never counts), never from a click. The business type
only changes the order of the items (a restaurant sees stock and staff earlier); it never hides a module. The Owner can
dismiss the list; it is not shown for sample or seeded demo businesses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from forqen.data.accounts import AccountRepository, iso
from forqen.data.parties import ProductRepository
from forqen.models.business import BusinessType
from forqen.models.identity import Permission

if TYPE_CHECKING:
    from forqen.app_factory import AppServices
    from forqen.services.auth import BusinessContext


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    hint: str
    page: str  # url path of the page that does it
    done: bool


def steps(services: AppServices, ctx: BusinessContext) -> list[Step]:
    """The checklist, in the order that suits the business type."""
    finance = services.finance.data_state(ctx)
    sales = services.sales.data_state(ctx)
    inventory = services.inventory.data_state(ctx)
    admin = services.admin.data_state(ctx)
    real_products = [p for p in ctx.repository(ProductRepository).list() if not p.is_demo]
    team = AccountRepository(services.db)
    members = len(team.members(ctx.business.id))
    invited = bool(team.pending_invites(ctx.business.id, iso(datetime.now(UTC))))
    items = {
        "money": Step("money", "Import a bank statement or transactions", "Upload a statement (PDF) or a CSV or Excel file of "
                      "income and expenses.", "finance-import", finance.real_transactions > 0),
        "sales": Step("sales", "Import your sales", "A file of orders, one row per item or per order total.", "sales-import",
                      sales.real_orders > 0),
        "stock": Step("stock", "Add products and stock", "Import your purchases or count your stock.", "inventory-purchases",
                      inventory.real_records > 0 or any(p.tracks_stock for p in real_products)),
        "admin": Step("admin", "Add staff or tasks", "List the people who work with you, or tasks and reminders.", "admin-staff",
                      admin.real_records > 0),
        "team": Step("team", "Invite your team", "Give an accountant or a manager their own sign-in.", "members",
                     members > 1 or invited),
    }  # fmt: skip
    order = {
        BusinessType.FOOD_AND_HOSPITALITY: ("money", "stock", "admin", "sales", "team"),
        BusinessType.WHOLESALE_TRADING: ("money", "sales", "stock", "admin", "team"),
        BusinessType.RETAIL: ("money", "sales", "stock", "admin", "team"),
        BusinessType.MANUFACTURING: ("money", "stock", "sales", "admin", "team"),
    }.get(ctx.business.business_type, ("money", "sales", "stock", "admin", "team"))
    return [items[k] for k in order]


def show_checklist(services: AppServices, ctx: BusinessContext) -> bool:
    """For the Owner of a real business that has not dismissed it and has not finished it yet."""
    business = ctx.business
    if business.is_demo or business.is_sample or business.checklist_dismissed or not ctx.can(Permission.DATA_CONTROL):
        return False
    return not all(step.done for step in steps(services, ctx))


__all__ = ["Step", "show_checklist", "steps"]
