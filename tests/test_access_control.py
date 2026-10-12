"""Multi-business data separation and role-based permissions."""

import pytest

from forqen.config import Environment, Settings
from forqen.data.repositories import AuditLogRepository
from forqen.data.seed import DEMO_MEMBERSHIPS
from forqen.errors import ConfigurationError, PermissionDeniedError
from forqen.models.identity import Permission, Role
from forqen.services.auth import DemoAuthProvider


def test_users_only_see_their_own_businesses(auth, access):
    asha = auth.sign_in("usr_demo_asha")
    neha = auth.sign_in("usr_demo_neha")
    expected = {business for user, business, _ in DEMO_MEMBERSHIPS if user == "usr_demo_asha"}
    assert expected == {"biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"}
    assert {b.id for b, _ in access.accessible_businesses(asha)} == expected
    assert {b.id for b, _ in access.accessible_businesses(neha)} == {"biz_demo_textiles"}


def test_opening_another_businesss_data_is_denied(auth, access):
    asha = auth.sign_in("usr_demo_asha")
    with pytest.raises(PermissionDeniedError):
        access.open_business(asha, "biz_demo_textiles")


def test_missing_and_forbidden_businesses_give_the_same_error(auth, access):
    asha = auth.sign_in("usr_demo_asha")
    with pytest.raises(PermissionDeniedError) as forbidden:
        access.open_business(asha, "biz_demo_textiles")
    with pytest.raises(PermissionDeniedError) as missing:
        access.open_business(asha, "biz_does_not_exist")
    assert forbidden.value.user_message == missing.value.user_message


def test_role_is_per_business(auth, access):
    ravi = auth.sign_in("usr_demo_ravi")
    ctx = access.open_business(ravi, "biz_demo_traders")
    assert ctx.role is Role.ACCOUNTANT
    assert ctx.can(Permission.FINANCE_EDIT)
    assert not ctx.can(Permission.BUSINESS_EDIT)
    with pytest.raises(PermissionDeniedError, match="Accountant"):
        ctx.require(Permission.BUSINESS_EDIT)


def test_audit_log_is_scoped_to_one_business(auth, access, seeded_db):
    asha = auth.sign_in("usr_demo_asha")
    traders = access.open_business(asha, "biz_demo_traders")
    traders.audit_log().record("test.event", user_id=asha.user.id, details="traders only")

    textiles_entries = AuditLogRepository(seeded_db, "biz_demo_textiles").recent(50)
    assert all(entry.business_id == "biz_demo_textiles" for entry in textiles_entries)
    assert not any(entry.action == "test.event" for entry in textiles_entries)
    assert traders.audit_log().recent(1)[0].action == "test.event"


def test_tenant_repository_requires_business_id(seeded_db):
    with pytest.raises(ValueError):
        AuditLogRepository(seeded_db, "")


def test_demo_principal_is_never_marked_authenticated(auth):
    principal = auth.sign_in("usr_demo_asha")
    assert principal.authenticated is False
    assert principal.is_demo is True


def test_demo_auth_refuses_production(seeded_db, tmp_path):
    production = Settings(env=Environment.PRODUCTION, database_path=tmp_path / "x.db")
    with pytest.raises(ConfigurationError):
        DemoAuthProvider(production, seeded_db)
