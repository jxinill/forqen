"""Headless UI tests for the Finance AI pages (Streamlit AppTest).

AppTest cannot drive file uploads, so the import itself is exercised through the service in
test_service.py; these tests check that saved data actually drives what the pages show.
"""

from datetime import date

from decimal import Decimal

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "app.py")


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _page(page_name: str, user_id: str, business_id: str, setup: str = "") -> None:
    """Runs inside AppTest: optionally seeds data via the service, then renders one finance page."""
    from datetime import date

    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.finance import import_page, invoices, overview, transactions
    from forqen.frontend.state import get_services
    from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
    from forqen.modules.finance.models import InvoiceDraft

    apply_theme()
    services = get_services()
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    if setup and not st.session_state.get("seeded") and services.finance.data_state(ctx).is_empty:
        st.session_state["seeded"] = True
        if setup == "demo":
            services.finance.load_demo_data(ctx, months=3)  # labels and blocking only need a little data
        elif setup == "paise":
            rows = [
                {"row": 2, "date": "10/08/2026", "type": "Income", "amount": "50000.50", "category": "Sales", "description": "a"},
                {"row": 3, "date": "12/08/2026", "type": "Expense", "amount": "20000.25", "category": "Rent", "description": "b"},
                {"row": 4, "date": "14/08/2026", "type": "Refund to customer", "amount": "100.10", "category": "Sales", "description": "c"},
            ]
            report = validate_rows(rows, ParseOptions(today=date(2026, 10, 9)), services.finance.existing_records(ctx))
            services.finance.import_transactions(ctx, build_plan(report, [2, 3, 4], source_name="paise.csv"))
        elif setup == "real":
            rows = [
                {"row": 2, "date": "10/08/2026", "type": "Income", "amount": "50000", "category": "Sales", "description": "a"},
                {"row": 3, "date": "12/08/2026", "type": "Expense", "amount": "20000", "category": "Rent", "description": "b"},
                {"row": 4, "date": "10/09/2026", "type": "Income", "amount": "40000", "category": "Sales", "description": "c"},
                {"row": 5, "date": "12/09/2026", "type": "Expense", "amount": "30000", "category": "Rent", "description": "d"},
            ]
            report = validate_rows(rows, ParseOptions(today=date(2026, 10, 9)), services.finance.existing_records(ctx))
            services.finance.import_transactions(ctx, build_plan(report, [2, 3, 4, 5], source_name="test.csv"))
            services.finance.create_invoice(
                ctx, InvoiceDraft("INV-9", "Alpha", date(2026, 8, 1), date(2026, 9, 1), 12_000_00), amount_paid_paise=2_000_00
            )
    pages = {"overview": overview, "import": import_page, "transactions": transactions, "invoices": invoices}
    pages[page_name].render(services, ctx)


def _run(page, user="usr_demo_asha", business="biz_demo_traders", setup=""):
    at = AppTest.from_function(_page, args=(page, user, business, setup), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _text(at) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [str(getattr(h, "proto", "")) for h in at.get("html")]
    return "\n".join(parts)


def test_overview_empty_state_offers_import_and_demo():
    at = _run("overview")
    assert "No financial records yet" in _text(at)
    assert any(b.label == "Load DEMO DATA" for b in at.button)
    assert len(at.metric) == 0


def test_viewer_cannot_load_demo_data():
    at = _run("overview", user="usr_demo_meera", business="biz_demo_kitchen")
    assert not any(b.label == "Load DEMO DATA" for b in at.button)


def test_real_records_drive_metrics_and_insights():
    at = _run("overview", setup="real")
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Revenue"] == "₹90,000"
    assert metrics["Expenses"] == "₹50,000"
    assert metrics["Net profit"] == "₹40,000"
    assert metrics["Profit margin"] == "44.4%"
    assert metrics["Outstanding customer payments"] == "₹10,000"
    assert metrics["Overdue invoices"] == "₹10,000"
    text = _text(at)
    assert "Revenue declined 20% in Sep 2026" in text
    assert "Expenses rose 50% in Sep 2026" in text
    assert "DEMO DATA" not in text


def test_date_filter_changes_the_metrics():
    at = _run("overview", setup="real")
    date_input = at.date_input[0]
    assert date_input.value == (date(2026, 8, 10), date(2026, 9, 12))  # defaults to the data's range
    date_input.set_value((date(2026, 9, 1), date(2026, 9, 12))).run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Revenue"] == "₹40,000"
    assert metrics["Net profit"] == "₹10,000"


@pytest.mark.slow
def test_demo_data_is_labelled_everywhere():
    at = _run("overview", setup="demo")
    assert "DEMO DATA" in _text(at)
    assert len(at.metric) >= 6
    for page in ("transactions", "invoices"):
        assert "DEMO DATA" in _text(_run(page, setup="demo"))


def test_import_page_is_blocked_while_demo_data_is_loaded():
    at = _run("import", setup="demo")
    assert "Remove the demo data first" in _text(at)
    assert len(at.get("file_uploader")) == 0


def test_import_page_offers_template_and_uploader():
    at = _run("import")
    assert len(at.get("file_uploader")) == 1
    assert len(at.get("download_button")) == 2


def test_transactions_page_lists_saved_records():
    at = _run("transactions", setup="real")
    table = at.dataframe[0].value
    assert len(table) == 4
    assert set(table["Effect on profit"]) == {"+ Revenue", "+ Expenses"}


def test_add_invoice_through_the_form():
    at = _run("invoices")
    at.text_input[0].set_value("INV-100")
    at.text_input[1].set_value("Beta Traders")
    at.number_input[0].set_value(15000.0)
    next(b for b in at.button if b.label == "Add invoice").click().run()
    assert not at.error
    assert at.dataframe[0].value["Invoice no."].tolist() == ["INV-100"]
    assert {m.label: m.value for m in at.metric}["Outstanding"] == "₹15,000"


def test_invalid_invoice_shows_validation_error():
    at = _run("invoices")
    next(b for b in at.button if b.label == "Add invoice").click().run()
    assert at.error and "Invoice number is required" in at.error[0].value


# ------------------------------------------------------------------ money display rule on the overview


def _shown(value: str) -> Decimal:
    return Decimal(value.replace("₹", "").replace(",", "").replace("−", "-"))


def _cards(at) -> dict[str, tuple[str, str]]:
    return {m.label: (m.value, m.proto.help) for m in at.metric}


@pytest.mark.parametrize("setup, paise", [("paise", True), ("real", False), ("demo", None)])
@pytest.mark.slow
def test_overview_cards_add_up_exactly_as_displayed(setup, paise):
    """Revenue − Expenses = Net profit, Income − refunds = Revenue, Expenses − supplier refunds = Expenses, exactly as
    displayed; one precision for the card group (with paise only when a figure has paise)."""
    import re

    at = _run("overview", setup=setup)
    cards = _cards(at)
    revenue, expenses = _shown(cards["Revenue"][0]), _shown(cards["Expenses"][0])
    profit = _shown((cards.get("Net profit") or cards["Net loss"])[0])
    assert revenue - expenses == profit
    money = re.compile(r"[−-]?₹[\d,]+(?:\.\d{2})?")
    income, refunds = (_shown(t) for t in money.findall(cards["Revenue"][1]))
    assert income - refunds == revenue
    spent, supplier_refunds = (_shown(t) for t in money.findall(cards["Expenses"][1]))
    assert spent - supplier_refunds == expenses
    group = [cards["Revenue"][0], cards["Expenses"][0], *money.findall(cards["Revenue"][1] + cards["Expenses"][1])]
    with_paise = {"." in v for v in group}
    assert len(with_paise) == 1  # one precision for the whole card group
    if paise is not None:
        assert with_paise == {paise}
    if setup == "paise":
        assert cards["Revenue"][0] == "₹49,900.40" and cards["Expenses"][0] == "₹20,000.25" and profit == Decimal("29900.15")
