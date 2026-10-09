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
)  # fmt: skip

DEMO_MEMBERSHIPS: tuple[tuple[str, str, Role], ...] = (
    ("usr_demo_asha", "biz_demo_traders", Role.OWNER),
    ("usr_demo_asha", "biz_demo_kitchen", Role.OWNER),
    ("usr_demo_ravi", "biz_demo_traders", Role.ACCOUNTANT),
    ("usr_demo_meera", "biz_demo_kitchen", Role.VIEWER),
    ("usr_demo_neha", "biz_demo_textiles", Role.OWNER),
)


def seed_demo_data(db: Database) -> bool:
    """Insert demo data into an empty database. Returns False if data already exists."""
    businesses = BusinessRepository(db)
    if businesses.count() > 0:
        return False

    users = UserRepository(db)
    for user in DEMO_USERS:
        users.create(user)
    for business_id, profile in DEMO_BUSINESSES:
        businesses.create(business_id, profile, is_demo=True)
        AuditLogRepository(db, business_id).record(
            "business.created", details="Synthetic demo business created by the seed script."
        )
    memberships = MembershipRepository(db)
    for user_id, business_id, role in DEMO_MEMBERSHIPS:
        memberships.add(user_id, business_id, role)

    logger.info("Seeded %d demo businesses and %d demo users", len(DEMO_BUSINESSES), len(DEMO_USERS))
    return True
