"""Metrics Center page in a real Streamlit runtime (AppTest)."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _page(user_id: str, business_id: str, seed: bool) -> None:
    from datetime import date

    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.finance import metrics_center
    from forqen.frontend.state import get_services
    from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in(user_id), business_id)
    if seed and not st.session_state.get("seeded") and services.finance.data_state(ctx).is_empty:
        st.session_state["seeded"] = True
        rows = [
            {"row": 2, "date": "05/08/2026", "type": "Income", "amount": "100000", "category": "Sales", "counterparty": "Alpha"},
            {"row": 3, "date": "06/08/2026", "type": "Expense", "amount": "40000", "category": "Stock purchases"},
            {"row": 4, "date": "07/08/2026", "type": "Expense", "amount": "10000", "category": "Marketing"},
            {"row": 5, "date": "05/09/2026", "type": "Income", "amount": "120000", "category": "Sales", "counterparty": "Beta"},
            {"row": 6, "date": "06/09/2026", "type": "Expense", "amount": "50000", "category": "Stock purchases"},
            {"row": 7, "date": "07/09/2026", "type": "Expense", "amount": "20000", "category": "Marketing"},
        ]
        report = validate_rows(rows, ParseOptions(today=date(2026, 10, 9)), services.finance.existing_records(ctx))
        services.finance.import_transactions(ctx, build_plan(report, range(2, 8), source_name="t.csv"))
    metrics_center.render(services, ctx)


def run(user="usr_demo_asha", business="biz_demo_traders", seed=False):
    at = AppTest.from_function(_page, args=(user, business, seed), default_timeout=30)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def number_input(at, label_start):
    return next(n for n in at.number_input if n.label.startswith(label_start))


def html_text(at):
    return "\n".join(str(getattr(h, "proto", "")) for h in at.get("html"))


def test_every_category_tab_renders_with_its_first_metric():
    at = run()
    labels = [t.label for t in at.tabs]
    assert labels == ["Advertising & Marketing", "Finance & Profitability", "Sales & Growth",
                      "Customer Acquisition & Retention", "Cash Flow & Liquidity", "Inventory & Operations",
                      "Saved calculations"]  # fmt: skip
    assert "Missing information" in html_text(at)  # empty inputs are "missing", not zero


def test_manual_roas_calculation_and_zero_spend():
    at = run()
    number_input(at, "Attributed ad revenue").set_value(35000.0)
    number_input(at, "Ad spend").set_value(10000.0).run()
    assert "3.50x" in html_text(at)
    assert "Manual input" in html_text(at)

    number_input(at, "Ad spend").set_value(0.0).run()
    text = html_text(at)
    assert "Cannot be calculated" in text and "division by zero" in text
    assert "3.50x" not in text


def test_currency_choice_changes_labels_and_results():
    at = run()
    at.selectbox(key="mc_currency").set_value("USD").run()
    assert number_input(at, "Ad spend").label == "Ad spend ($)"


def test_save_and_reload_a_calculation():
    at = run()
    number_input(at, "Attributed ad revenue").set_value(35000.0)
    number_input(at, "Ad spend").set_value(10000.0).run()
    at.text_input(key="mc_name_roas").set_value("Meta ROAS September").run()
    next(b for b in at.button if b.label == "Save").click().run()
    assert not at.exception

    saved_table = at.dataframe[0].value
    assert saved_table["Name"].tolist() == ["Meta ROAS September"]
    assert saved_table["Result"].tolist() == ["3.50x"]
    assert saved_table["Channel"].tolist() == ["Meta Ads"]

    # A second save with the same name is refused, not overwritten.
    at.text_input(key="mc_name_roas").set_value("meta roas september").run()
    next(b for b in at.button if b.label == "Save").click().run()
    assert at.error and "already exists" in at.error[0].value


def test_viewer_cannot_save():
    at = run(user="usr_demo_meera", business="biz_demo_kitchen")
    number_input(at, "Attributed ad revenue").set_value(35000.0)
    number_input(at, "Ad spend").set_value(10000.0).run()
    assert "3.50x" in html_text(at)
    assert not any(b.label == "Save" for b in at.button)


def test_imported_records_fill_inputs_with_their_source():
    at = run(seed=True)
    at.radio(key="mc_mode").set_value("Use my imported records").run()
    assert not at.exception
    # Advertising categories are suggested automatically ("Marketing").
    assert at.multiselect(key="mc_ads").value == ["Marketing"]
    assert number_input(at, "Ad spend").value == 30000.0
    # Attributed revenue is never taken from records: it comes from the ad platform.
    assert number_input(at, "Attributed ad revenue").value is None

    at.selectbox(key="mc_pick_profitability").set_value("revenue_growth").run()
    current = number_input(at, "Current-period revenue")
    assert current.value == 220000.0  # whole range 05 Aug – 07 Sep
    previous = number_input(at, "Previous-period revenue")
    assert previous.value is None  # no records in the previous period of equal length → not zero


def test_imported_records_refused_in_another_currency():
    at = run(seed=True)
    at.radio(key="mc_mode").set_value("Use my imported records").run()
    at.selectbox(key="mc_currency").set_value("EUR").run()
    assert any("does not convert currencies" in w.value for w in at.warning)
    assert number_input(at, "Ad spend").value is None
