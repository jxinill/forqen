"""Sales never writes a Finance table: when a sales import is deleted, Finance clears the invoice links to its orders
through the shared order-links port (forqen/services/order_links.py)."""

from datetime import date

import pytest

from forqen.app_factory import build_services, seed_demo_finance
from forqen.config import Environment, Settings
from forqen.modules.finance.order_links import FinanceOrderLinks
from forqen.modules.sales.service import SalesService


@pytest.fixture
def app(tmp_path):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "links.db", demo_mode=True))
    services.finance._clock = lambda: date(2026, 10, 9)
    seed_demo_finance(services, months=2)
    return services


def _traders(app):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), "biz_demo_traders")


def _linked(app, ctx) -> int:
    return sum(1 for v in app.finance.invoices(ctx) if v.invoice.order_id is not None)


def test_deleting_a_sales_import_clears_invoice_links_through_finance(app):
    ctx = _traders(app)
    assert isinstance(app.sales._order_links, FinanceOrderLinks)
    linked = _linked(app, ctx)
    assert linked > 0
    app.sales.delete_import(ctx, app.sales.import_batches(ctx)[0].id)
    assert _linked(app, ctx) == 0 and app.sales.orders(ctx) == []
    details = [e.details for e in app.businesses.recent_activity(ctx, limit=20) if e.action == "sales.import_deleted"]
    assert details and f"{linked} invoice(s) no longer point at them" in details[0]


def test_without_a_finance_module_the_database_still_clears_the_links(app):
    ctx = _traders(app)
    SalesService(clock=app.finance.today).delete_import(ctx, app.sales.import_batches(ctx)[0].id)  # no port supplied
    assert _linked(app, ctx) == 0  # the foreign key (ON DELETE SET NULL) is the backstop
