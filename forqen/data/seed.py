"""Synthetic demo data. Every business, person and email address here is fictional.

Emails use the reserved `example.com` domain. The memberships are deliberately uneven so
data separation can be seen in the UI: e.g. Asha cannot see Demo Textiles LLP.
"""

from __future__ import annotations

import logging

from forqen.data.database import Database
from forqen.data.repositories import (
    AuditLogRepository,
    BusinessRepository,
    MembershipRepository,
    UserRepository,
)
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role, User

logger = logging.getLogger(__name__)

DEMO_USERS: tuple[User, ...] = (
    User("usr_demo_asha", "asha.owner@example.com", "Asha Rao"),
    User("usr_demo_ravi", "ravi.accountant@example.com", "Ravi Menon"),
    User("usr_demo_meera", "meera.viewer@example.com", "Meera Shah"),
    User("usr_demo_neha", "neha.owner@example.com", "Neha Gupta"),
)

DEMO_BUSINESSES: tuple[tuple[str, BusinessProfileInput], ...] = (
    (
        "biz_demo_traders",
        BusinessProfileInput("Demo Traders Pvt. Ltd.", "IN", "INR", BusinessType.WHOLESALE_TRADING, "Maharashtra", "Pune"),
    ),
    (
        "biz_demo_kitchen",
        BusinessProfileInput("Demo Spice Kitchen", "IN", "INR", BusinessType.FOOD_AND_HOSPITALITY, "Karnataka", "Bengaluru"),
    ),
    (
        "biz_demo_textiles",
        BusinessProfileInput("Demo Textiles LLP", "IN", "INR", BusinessType.MANUFACTURING, "Gujarat", "Surat"),
    ),
    (  # deliberately left with no records, to show empty states
        "biz_demo_newshop",
        BusinessProfileInput("Demo New Shop", "IN", "INR", BusinessType.RETAIL, "Maharashtra", "Nashik"),
    ),
)  # fmt: skip

# Demo businesses that get 12 months of synthetic finance data when the app starts (see seed_demo_finance).
# Traders is loaded last so a fresh install opens on it (the most recent activity).
DEMO_FINANCE_BUSINESSES: tuple[str, ...] = ("biz_demo_kitchen", "biz_demo_traders")
EMPTY_DEMO_BUSINESS = "biz_demo_newshop"
DEMO_OWNER = "usr_demo_asha"

DEMO_MEMBERSHIPS: tuple[tuple[str, str, Role], ...] = (
    ("usr_demo_asha", "biz_demo_traders", Role.OWNER),
    ("usr_demo_asha", "biz_demo_kitchen", Role.OWNER),
    ("usr_demo_ravi", "biz_demo_traders", Role.ACCOUNTANT),
    ("usr_demo_meera", "biz_demo_kitchen", Role.VIEWER),
    ("usr_demo_neha", "biz_demo_textiles", Role.OWNER),
    ("usr_demo_asha", "biz_demo_newshop", Role.OWNER),
)


def seed_demo_data(db: Database) -> bool:
    """Add any missing demo users, businesses and memberships. Returns True if anything was added.

    Idempotent: existing rows are never changed, so a database created by an older version gains
    newly added demo businesses (e.g. Demo New Shop) without touching anything already there.
    """
    added = 0
    users = UserRepository(db)
    known_users = {u.id for u in users.list_all()}
    for user in DEMO_USERS:
        if user.id not in known_users:
            users.create(user)
            added += 1
    businesses = BusinessRepository(db)
    for business_id, profile in DEMO_BUSINESSES:
        if not businesses.exists(business_id):
            businesses.create(business_id, profile, is_demo=True)
            AuditLogRepository(db, business_id).record(
                "business.created", details="Synthetic demo business created by the seed script."
            )
            added += 1
    memberships = MembershipRepository(db)
    for user_id, business_id, role in DEMO_MEMBERSHIPS:
        if memberships.get_role(user_id, business_id) is None:
            memberships.add(user_id, business_id, role)
            added += 1
    if added:
        logger.info("Seeded %d missing demo users, businesses or memberships", added)
    return added > 0
