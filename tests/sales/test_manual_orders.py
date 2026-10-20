"""Adding an order by hand uses the sales import's checks, duplicate check, permissions and activity log."""

from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, PossibleDuplicate, ValidationError
from forqen.modules.sales.service import SalesService

from ..manual_entry_harness import click, isolated_app, run_page, toasts  # noqa: F401 - isolated_app is an autouse fixture

TODAY = date(2026, 10, 9)
LINES = [{"date": date(2026, 10, 1), "channel": "Counter", "customer": "Neha", "product": "Tea", "quantity": "2", "unit_price": "150"},
         {"date": date(2026, 10, 1), "channel": "Counter", "customer": "Neha", "product": "Sugar", "quantity": "1.5", "unit_price": "40"}]


@pytest.fixture
def sales():
    return SalesService(clock=lambda: TODAY)


@pytest.fixture
def owner(auth, access):
    return access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")


def test_an_order_with_lines_is_saved_with_new_customer_and_products(sales, owner):
    result = sales.add_order(owner, LINES)
    assert result.orders == 1 and "Neha" in result.new_customers and {"Tea", "Sugar"} <= set(result.new_products)
    [order] = sales.orders(owner, None, None)
    assert order.total_paise == 360_00 and len(order.lines) == 2 and order.reference == ""
    assert "sales.imported" in [e.action for e in owner.audit_log().recent(10)]


def test_a_single_total_and_the_import_rules(sales, owner):
    assert sales.add_order(owner, [{"date": date(2026, 10, 2), "channel": "Phone", "total": "999.50"}]).orders == 1
    with pytest.raises(ValidationError, match="future"):
        sales.add_order(owner, [{"date": date(2026, 12, 1), "total": "10"}])
    with pytest.raises(ValidationError, match="Product is missing|line"):
        sales.add_order(owner, [])


def test_an_identical_order_needs_confirmation(sales, owner):
    sales.add_order(owner, LINES)
    with pytest.raises(PossibleDuplicate):
        sales.add_order(owner, LINES)
    assert sales.add_order(owner, LINES, save_anyway=True).orders == 1


def test_viewers_cannot_add(sales, auth, access):
    viewer = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        sales.add_order(viewer, LINES)


def test_the_form_saves_a_total_and_shows_a_success_message():
    at = run_page("sales.orders")
    at.radio(key="sales_add_kind").set_value("A single total").run()
    at.number_input[0].set_value(1200.0)
    click(at, "Save order")
    assert not at.error and "Order saved" in toasts(at)


def test_the_form_is_hidden_from_viewers():
    at = run_page("sales.orders", user="usr_demo_meera", business="biz_demo_kitchen")
    assert not [b for b in at.button if b.label == "Save order"]
