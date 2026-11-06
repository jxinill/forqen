"""The Inventory pages, rendered with the demo data: stock value with its costing method, low and dead stock, count
variances for products that are sold and tracked, "Used between counts" for stock items such as ingredients (and the
plain explanation that ForQen does not know recipes), the stock list, product movements, and view-only access."""

from __future__ import annotations

from datetime import date

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DEMO_MODE", "true")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("inventory_ui") / "ui.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    from forqen.app_factory import build_services, seed_demo_finance

    st.cache_resource.clear()
    services = build_services()
    services.finance._clock = lambda: TODAY
    seed_demo_finance(services, months=4)
    st.cache_resource.clear()
    yield services
    mp.undo()
    st.cache_resource.clear()


def _page(page_name: str, business_id: str, user: str, product_name: str = "") -> None:
    from datetime import date

    import streamlit as st

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.inventory import adjustments, counts, overview, product, purchases, stock_list
    from forqen.frontend.pages.inventory.common import PRODUCT_KEY
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    services.inventory._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in(user), business_id)
    if product_name:
        st.session_state[PRODUCT_KEY] = next(p.id for p in services.inventory.products(ctx) if p.name == product_name)
    pages = {"inventory": overview, "inventory-stock": stock_list, "inventory-product": product, "inventory-purchases": purchases,
             "inventory-counts": counts, "inventory-adjustments": adjustments}  # fmt: skip
    pages[page_name].render(services, ctx)


def render(page: str, business: str, user: str = "usr_demo_asha", product: str = "") -> tuple[AppTest, str]:
    at = AppTest.from_function(_page, args=(page, business, user, product), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    parts = [str(getattr(h, "proto", "")) for h in at.get("html")]
    parts += [m.value for m in at.markdown] + [c.value for c in at.caption] + [f"{m.label}={m.value}" for m in at.metric]
    parts += [i.value for i in at.info] + [df.value.to_csv() for df in at.dataframe]
    return at, "\n".join(parts)


@pytest.mark.slow
def test_traders_overview_shows_value_with_its_costing_method_low_dead_stock_and_variances(env):
    at, text = render("inventory", TRADERS)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Stock value (weighted average cost)"].startswith("₹")
    assert {"Low stock items", "Dead stock value", "Not counted yet"} <= set(metrics)
    assert "Costing method: Weighted average cost" in text and "cost unknown" in text  # the never-bought dead stock item
    assert "Largest recent count variances" in text and "Variance" in text
    assert "Used between counts" not in text and "does not know your recipes" not in text  # Traders sells what it stocks


def test_kitchen_overview_shows_used_between_counts_and_explains_recipes(env):
    _, text = render("inventory", KITCHEN)
    assert "ForQen does not know your recipes" in text and "Used between counts" in text
    assert "No count differences in this period." in text  # ingredients never appear as "variances"
    overview = env.inventory.overview(env.access.open_business(env.auth.sign_in("usr_demo_asha"), KITCHEN))
    assert overview.summary.largest_variances == () and overview.summary.recent_usage


def test_an_ingredient_shows_used_between_counts_and_a_trader_product_shows_its_variance(env):
    _, kitchen = render("inventory-product", KITCHEN, product="Chicken")
    assert "Used between counts = expected − counted" in kitchen and "Count variance" not in kitchen
    assert "does not know your recipes" in kitchen
    _, traders = render("inventory-product", TRADERS, product="LED panel 12W")
    assert "Variance = counted − expected" in traders and "Used between counts" not in traders
    assert "Purchase" in traders and "Sale" in traders and "Count" in traders  # every kind of movement, with a running balance


def test_the_stock_list_shows_expected_stock_counts_estimates_and_statuses(env):
    at, text = render("inventory-stock", TRADERS)
    table = at.dataframe[0].value
    assert {"Expected stock", "Last counted", "Counted on", "Days of stock left (estimate)", "Reorder level", "Status"} <= set(table.columns)
    assert "none set" in set(table["Reorder level"])  # products without a reorder level are never "low"
    assert any("Slow moving" in s for s in table["Status"]) and any(v.startswith("about ") for v in table["Days of stock left (estimate)"])
    at.text_input(key="inv_stock_search").set_value("copper").run()
    assert all("Copper" in name for name in at.dataframe[0].value["Product"])


@pytest.mark.slow
def test_a_viewer_sees_inventory_but_no_import_count_or_adjustment_forms(env):
    for page in ("inventory-purchases", "inventory-counts", "inventory-adjustments"):
        at, text = render(page, KITCHEN, user="usr_demo_meera")
        assert "view-only access to inventory as **Viewer**" in text, page
        assert not at.get("file_uploader"), page  # no import
        assert not [b for b in at.button if b.label.startswith(("Save", "Import"))], page  # no count or adjustment forms
    _, text = render("inventory", KITCHEN, user="usr_demo_meera")
    assert "Stock value (weighted average cost)" in text
