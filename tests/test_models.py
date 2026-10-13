import pytest

from forqen.errors import ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role, User, role_has_permission


def _input(**overrides):
    fields = dict(
        name="  Demo   Traders  ",
        country_code="in",
        currency_code="inr",
        business_type="retail",
        state="Maharashtra",
        city=" Pune ",
    )
    fields.update(overrides)
    return BusinessProfileInput(**fields)


def test_profile_input_is_normalised():
    clean = _input().validated()
    assert clean.name == "Demo Traders"
    assert clean.country_code == "IN"
    assert clean.currency_code == "INR"
    assert clean.business_type is BusinessType.RETAIL
    assert clean.city == "Pune"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": "A"}, "Business name"),
        ({"name": "x" * 121}, "Business name"),
        ({"country_code": "US"}, "Country"),
        ({"currency_code": "USD"}, "Currency"),
        ({"business_type": "space_mining"}, "business type"),
        ({"state": "Atlantis"}, "state"),
        ({"city": "y" * 81}, "City"),
    ],
)
def test_profile_input_rejects_invalid_values(overrides, message):
    with pytest.raises(ValidationError, match=message):
        _input(**overrides).validated()


def test_profile_input_reports_all_errors_at_once():
    with pytest.raises(ValidationError) as excinfo:
        _input(name="", country_code="XX").validated()
    assert "Business name" in excinfo.value.user_message
    assert "Country" in excinfo.value.user_message


def test_every_role_has_permissions_and_owner_has_all():
    assert set(ROLE_PERMISSIONS) == set(Role)
    assert ROLE_PERMISSIONS[Role.OWNER] == frozenset(Permission)


def test_viewer_is_read_only():
    assert role_has_permission(Role.VIEWER, Permission.BUSINESS_VIEW)
    assert not role_has_permission(Role.VIEWER, Permission.BUSINESS_EDIT)
    assert not role_has_permission(Role.VIEWER, Permission.FINANCE_EDIT)


def test_user_first_name():
    assert User("u1", "a@example.com", "Asha Rao").first_name == "Asha"
    assert User("u2", "b@example.com", "  ").first_name == "b@example.com"


@pytest.mark.parametrize(
    ("role", "view", "edit"),
    [(Role.OWNER, True, True), (Role.ACCOUNTANT, True, True), (Role.ADMIN, True, False), (Role.VIEWER, True, False)],
)
def test_sales_permissions_follow_the_finance_pattern(role, view, edit):
    assert role_has_permission(role, Permission.SALES_VIEW) is view
    assert role_has_permission(role, Permission.SALES_EDIT) is edit
    # Same shape as Finance: whoever may edit finance may edit sales, everyone who may view finance may view sales.
    assert role_has_permission(role, Permission.SALES_EDIT) == role_has_permission(role, Permission.FINANCE_EDIT)
    assert role_has_permission(role, Permission.SALES_VIEW) == role_has_permission(role, Permission.FINANCE_VIEW)
