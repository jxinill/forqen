"""Adding a purchase by hand uses the purchase import's checks, duplicate check, permissions and activity log."""

from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, PossibleDuplicate, ValidationError
from forqen.modules.inventory.service import InventoryService

from ..manual_entry_harness import click, isolated_app, run_page  # noqa: F401 - isolated_app is an autouse fixture

TODAY = date(2026, 10, 9)
LINES = [{"date": date(2026, 10, 1), "supplier": "Om Wholesale", "product": "Basmati rice", "quantity": "25", "unit_cost": "80"},
         {"date": date(2026, 10, 1), "supplier": "Om Wholesale", "product": "Sugar", "quantity": "10.5", "unit_cost": "42"}]


@pytest.fixture
def inventory():
    return InventoryService(clock=lambda: TODAY)


@pytest.fixture
def owner(auth, access):
    return access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")


def test_a_purchase_is_saved_with_new_products_and_supplier(inventory, owner):
    result = inventory.add_purchase(owner, LINES)
    assert result.purchases == 1 and "Om Wholesale" in result.new_suppliers and {"Basmati rice", "Sugar"} <= set(result.new_products)
    [purchase] = inventory.purchases(owner)
    assert purchase.total_paise == 2000_00 + 441_00 and purchase.reference == ""
    assert "inventory.purchases_imported" in [e.action for e in owner.audit_log().recent(10)]


def test_the_import_rules_apply(inventory, owner):
    with pytest.raises(ValidationError, match="future"):
        inventory.add_purchase(owner, [{**LINES[0], "date": date(2027, 1, 1)}])
    with pytest.raises(ValidationError, match="at least one"):
        inventory.add_purchase(owner, [])


def test_an_identical_purchase_is_refused_with_advice(inventory, owner):
    inventory.add_purchase(owner, LINES)
    with pytest.raises(PossibleDuplicate, match="bill number"):
        inventory.add_purchase(owner, LINES)
    assert inventory.add_purchase(owner, [{**r, "reference": "B-2"} for r in LINES]).purchases == 1


def test_viewers_cannot_add(inventory, auth, access):
    viewer = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        inventory.add_purchase(viewer, LINES)


def test_the_form_explains_an_empty_purchase():
    at = click(run_page("inventory.purchases"), "Save purchase")
    assert "at least one product line" in at.error[0].value


def test_the_form_is_hidden_from_viewers():
    at = run_page("inventory.purchases", user="usr_demo_meera", business="biz_demo_kitchen")
    assert not [b for b in at.button if b.label == "Save purchase"]
