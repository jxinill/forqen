"""Business profile use cases."""

from __future__ import annotations

from dataclasses import fields

from forqen.data.database import Database
from forqen.data.repositories import BusinessRepository
from forqen.models.audit import AuditEntry
from forqen.models.business import BusinessProfile, BusinessProfileInput
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

_FIELD_LABELS = {
    "name": "name",
    "country_code": "country",
    "currency_code": "currency",
    "business_type": "business type",
    "state": "state",
    "city": "city",
}


class BusinessService:
    def __init__(self, db: Database) -> None:
        self._businesses = BusinessRepository(db)

    def get_profile(self, ctx: BusinessContext) -> BusinessProfile:
        ctx.require(Permission.BUSINESS_VIEW)
        return self._businesses.get(ctx.business.id)

    def update_profile(self, ctx: BusinessContext, data: BusinessProfileInput) -> BusinessProfile:
        ctx.require(Permission.BUSINESS_EDIT)
        clean = data.validated()
        before = self._businesses.get(ctx.business.id)
        after = self._businesses.update(ctx.business.id, clean)

        changed = [
            _FIELD_LABELS[f.name]
            for f in fields(BusinessProfileInput)
            if getattr(before, f.name) != getattr(after, f.name)
        ]
        if changed:
            ctx.audit_log().record(
                "business.profile_updated",
                user_id=ctx.principal.user.id,
                details="Changed " + ", ".join(changed) + ".",
            )
        return after

    def recent_activity(self, ctx: BusinessContext, limit: int = 8) -> list[AuditEntry]:
        ctx.require(Permission.AUDIT_VIEW)
        return ctx.audit_log().recent(limit)
