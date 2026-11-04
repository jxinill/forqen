"""Identity and access control.

* `Principal`      — who is making the request.
* `AccessControl`  — the only way to obtain a `BusinessContext`; it verifies membership.
* `BusinessContext`— proof that the principal may act within one business, with their role.
                     Services take a context and call `require()` before acting.
* `DemoAuthProvider` — picks a seeded demo user. It is NOT authentication: there is no
                     password or identity verification. It exists only with FORQEN_DEMO_MODE=true,
                     which refuses to run in production.

Real accounts (email and password, server-side sessions) live in forqen/services/accounts.py and produce
the same `Principal` with authenticated=True, so access control and services are the same in both modes.
"""

from __future__ import annotations

from forqen.i18n import tr

from dataclasses import dataclass, field

from forqen.config import AuthMode, Settings, running_tests
from forqen.data.database import Database
from forqen.data.repositories import (
    AuditLogRepository,
    BusinessRepository,
    MembershipRepository,
    TenantScopedRepository,
    UserPreferenceRepository,
    UserRepository,
)
from forqen.errors import ConfigurationError, NotFoundError, PermissionDeniedError
from forqen.models.business import BusinessProfile
from forqen.models.identity import Permission, Role, User, role_has_permission


LAST_BUSINESS_PREF = "last_business_id"


@dataclass(frozen=True)
class Principal:
    user: User
    authenticated: bool
    auth_mode: AuthMode

    @property
    def is_demo(self) -> bool:
        return self.auth_mode is AuthMode.DEMO


@dataclass(frozen=True)
class BusinessContext:
    principal: Principal
    business: BusinessProfile
    role: Role
    _db: Database = field(repr=False, compare=False)

    def can(self, permission: Permission) -> bool:
        return role_has_permission(self.role, permission)

    def require(self, permission: Permission) -> None:
        """A change (any permission that is not a view permission) is checked at the moment of the action, against the
        database, not against the role the page was drawn with: a member whose role was lowered, or who was removed from
        the business, after the page loaded is refused. Reading is checked against the role this request started with
        (every page run and every question opens a fresh context), which avoids a database lookup on every read."""
        if permission.is_view:
            if not role_has_permission(self.role, permission):
                raise PermissionDeniedError(tr("services.auth.your_role_does_not_allow_you", label=self.role.label, label2=permission.label))
            return
        role = self.current_role()
        if role is None:
            raise PermissionDeniedError(tr("services.auth.you_no_longer_have_access_to"))
        if not role_has_permission(role, permission):
            raise PermissionDeniedError(tr("services.auth.your_role_does_not_allow_you", label=role.label, label2=permission.label))

    def require_any(self, *permissions: Permission, message: str = "") -> Role:
        """Like require(), for actions allowed by any one of several permissions. Returns the role checked: the role now
        when any of them is a change, the request's role when all are view permissions."""
        role = self.role if all(p.is_view for p in permissions) else self.current_role()
        if role is None:
            raise PermissionDeniedError(tr("services.auth.you_no_longer_have_access_to"))
        if not any(role_has_permission(role, p) for p in permissions):
            raise PermissionDeniedError(message.format(role=role.label) if message else
                                        tr("services.auth.your_role_does_not_allow_you", label=role.label, label2=permissions[0].label))  # fmt: skip
        return role

    def current_role(self) -> Role | None:
        """The principal's role in this business right now (None: no longer a member)."""
        return MembershipRepository(self._db).get_role(self.principal.user.id, self.business.id)

    def audit_log(self) -> AuditLogRepository:
        return AuditLogRepository(self._db, self.business.id)

    def repository[R: TenantScopedRepository](self, repo_cls: type[R]) -> R:
        """A tenant-scoped repository bound to this business (the only way modules get one)."""
        return repo_cls(self._db, self.business.id)


class AccessControl:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._memberships = MembershipRepository(db)
        self._businesses = BusinessRepository(db)
        self._preferences = UserPreferenceRepository(db)

    def accessible_businesses(self, principal: Principal) -> list[tuple[BusinessProfile, Role]]:
        return self._memberships.businesses_for_user(principal.user.id)

    def preferred_business(self, principal: Principal) -> str | None:
        """The business to open for a new session: the one the user last selected, else the one
        they were last active in. Only returned while the user is still a member of it."""
        user_id = principal.user.id
        for candidate in (
            self._preferences.get(user_id, LAST_BUSINESS_PREF),
            self._memberships.most_recently_active_business(user_id),
        ):
            if candidate and self._memberships.get_role(user_id, candidate) is not None:
                return candidate
        return None

    def remember_business(self, principal: Principal, business_id: str) -> None:
        if self._memberships.get_role(principal.user.id, business_id) is None:
            raise PermissionDeniedError(tr("services.auth.you_do_not_have_access_to"))
        self._preferences.set(principal.user.id, LAST_BUSINESS_PREF, business_id)

    def open_business(self, principal: Principal, business_id: str) -> BusinessContext:
        """Return a context for `business_id`, or raise PermissionDeniedError.

        A missing business and a business the user cannot access produce the same error,
        so the response does not reveal which business ids exist.
        """
        role = self._memberships.get_role(principal.user.id, business_id)
        if role is None:
            raise PermissionDeniedError(tr("services.auth.you_do_not_have_access_to"))
        try:
            business = self._businesses.get(business_id)
        except NotFoundError:
            raise PermissionDeniedError(tr("services.auth.you_do_not_have_access_to")) from None
        return BusinessContext(principal=principal, business=business, role=role, _db=self._db)


class DemoAuthProvider:
    """Development-only identity picker. Provides no security whatsoever."""

    mode = AuthMode.DEMO

    def __init__(self, settings: Settings, db: Database) -> None:
        if settings.is_production or not running_tests():
            raise ConfigurationError(tr("services.auth.the_demo_user_switcher_exists_only"))
        self._users = UserRepository(db)

    def available_users(self) -> list[User]:
        return self._users.list_all()

    def sign_in(self, user_id: str) -> Principal:
        user = self._users.get(user_id)
        return Principal(user=user, authenticated=False, auth_mode=AuthMode.DEMO)


def create_auth_provider(settings: Settings, db: Database) -> DemoAuthProvider | None:
    """The demo user switcher, only with FORQEN_DEMO_MODE=true; None otherwise (users sign in with an account)."""
    return DemoAuthProvider(settings, db) if settings.demo_mode else None
