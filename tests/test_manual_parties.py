"""Add forms for customers, products and suppliers: saved with an activity entry, duplicates refused, roles respected."""

import pytest

from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.parties import SupplierDraft
from forqen.services.parties import PartiesService

from .manual_entry_harness import click, isolated_app, run_page, toasts  # noqa: F401 - isolated_app is an autouse fixture


def test_suppliers_are_added_once_and_logged(auth, access):
    owner = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    parties = PartiesService()
    parties.create_supplier(owner, SupplierDraft("Om Wholesale"))
    assert owner.audit_log().recent(1)[0].action == "supplier.created"
    with pytest.raises(ValidationError, match="already exists"):
        parties.create_supplier(owner, SupplierDraft(" om  wholesale "))
    viewer = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        parties.create_supplier(viewer, SupplierDraft("Someone"))


@pytest.mark.parametrize(("page", "button", "message"), [
    ("sales.customers", "Save customer", "Customer Kiran Stores added."),
    ("sales.products", "Save product", "Product Kiran Stores added."),
    ("inventory.purchases", "Save supplier", "Supplier Kiran Stores added."),
])  # fmt: skip
def test_each_form_saves_and_shows_a_success_message(page, button, message):
    at = run_page(page)
    form = next(f for f in at.get("form") if any(b.label == button for b in f.button))
    form.text_input[0].set_value("Kiran Stores")
    click(at, button)
    assert not at.error and message in toasts(at)
    click(at.run(), button)  # the form clears; an empty name is refused
    assert at.error and "required" in at.error[0].value


@pytest.mark.parametrize(("page", "button"), [("sales.customers", "Save customer"), ("sales.products", "Save product"),
                                               ("inventory.purchases", "Save supplier")])  # fmt: skip
def test_forms_are_hidden_from_viewers(page, button):
    at = run_page(page, user="usr_demo_meera", business="biz_demo_kitchen")
    assert not [b for b in at.button if b.label == button]
