"""Tenant isolation with realistic, distinct demo data.

Demo Traders and Demo Spice Kitchen are seeded with their own generated data plus unique sentinel
records (SENTINEL-TRADERS / SENTINEL-KITCHEN) in Finance, Sales and Inventory. In each business's context,
nothing that the assistant, the Finance, Sales and Inventory pages or the Metrics Center data sources
return may contain the other business's sentinel. Demo New Shop has no records and must show honest
empty states everywhere. Companion tests plant a cross-business read and confirm the probes catch it.
"""

from __future__ import annotations

from datetime import date

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.ai.providers import AIProvider, AIReply, ToolCall
from forqen.assistant.core import AnswerMode
from forqen.config import AIProviderName
from forqen.modules.finance.calculations import TransactionFilter
from forqen.demo.profiles import DemoProfile

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"
SENTINEL = {TRADERS: DemoProfile.TRADERS.sentinel, KITCHEN: DemoProfile.KITCHEN.sentinel}
OTHER = {TRADERS: KITCHEN, KITCHEN: TRADERS}
PAIRS = [pytest.param(TRADERS, id="traders-context"), pytest.param(KITCHEN, id="kitchen-context")]
METRIC_ARGS = {"metric_key": "gross_margin", "inputs": [{"name": "revenue", "value": 100}, {"name": "cogs", "value": 40}]}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    """A database with the demo businesses, finance demo data and sentinels, shared by this module."""
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("isolation") / "isolation.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    from forqen.app_factory import build_services, seed_demo_finance

    services = build_services()
    services.finance._clock = lambda: TODAY
    # Three months is enough to probe isolation (the sentinels sit in the latest month) and keeps page renders quick.
    assert seed_demo_finance(services, include_sentinels=True, months=3) == ["biz_demo_kitchen", "biz_demo_traders"]
    st.cache_resource.clear()  # the pages below build their services once, against this module's database
    yield services
    mp.undo()
    st.cache_resource.clear()


def ctx_for(services, business_id):
    return services.access.open_business(services.auth.sign_in("usr_demo_asha"), business_id)


def tool_args(spec, business=TRADERS):
    if spec.name.endswith(".calculate_metric"):
        return METRIC_ARGS
    if spec.name == "sales.compare_periods":
        return {"period_a": "this_month", "period_b": "all"}
    if spec.name == "sales.get_product_performance":
        return {"product": "Isolation probe", "period": "all"}  # neutral: the answer echoes the name asked for
    return {"period": "all"} if spec.takes_period else {}


# ------------------------------------------------------------------ data layer: services and Metrics Center sources


def everything_readable(services, ctx) -> str:
    """repr of every read the Finance pages and the Metrics Center make for this business."""
    finance, metrics, documents = services.finance, services.metrics, services.documents
    invoices = finance.invoices(ctx)
    reads = [
        finance.transactions(ctx), invoices, finance.data_state(ctx), finance.import_batches(ctx),
        finance.filter_options(ctx), finance.existing_records(ctx), finance.overview(ctx),
        finance.overview(ctx, TransactionFilter(date(2026, 1, 1), TODAY)),
        [finance.payments(ctx, v.invoice.id) for v in invoices],
        documents.documents(ctx), documents.existing(ctx), documents.latest_bank_balance(ctx),
        metrics.imported_figures(ctx, date(2025, 11, 1), TODAY),
        metrics.imported_figures(ctx, date(2026, 9, 1), date(2026, 9, 30), cogs_categories=["Stock purchases", "Ingredients"],
                                 ad_categories=["Marketing"]),
        metrics.saved(ctx),
        # Sales and the shared customer and product records
        services.sales.orders(ctx), services.sales.import_batches(ctx), services.sales.overview(ctx),
        services.sales.overview(ctx, date(2026, 1, 1), TODAY), services.sales.customer_summary(ctx),
        services.sales.product_summary(ctx), services.sales.existing_fingerprints(ctx), services.sales.data_state(ctx),
        services.parties.customers(ctx), services.parties.products(ctx), services.parties.link_report(ctx),
        # Inventory
        services.inventory.overview(ctx), services.inventory.purchases(ctx), services.inventory.counts(ctx),
        services.inventory.adjustments(ctx), services.inventory.import_batches(ctx), services.inventory.known_products(ctx),
        services.inventory.supplier_names(ctx), services.inventory.data_state(ctx),
        [services.inventory.product_detail(ctx, p.id) for p in services.inventory.products(ctx)],
    ]  # fmt: skip
    return repr(reads)


def other_sentinel_in(text: str, business: str) -> bool:
    """The isolation check used by every probe below: does the text contain the other business's marker?"""
    return SENTINEL[OTHER[business]] in text


@pytest.mark.parametrize("business", PAIRS)
@pytest.mark.slow
def test_finance_reads_and_metric_sources_never_contain_the_other_business(env, business):
    text = everything_readable(env, ctx_for(env, business))
    assert SENTINEL[business] in text  # the probe can see a sentinel when it is there
    assert not other_sentinel_in(text, business)


def test_the_data_probe_catches_a_planted_cross_business_read(env, monkeypatch):
    """Companion: a repository that forgets the business filter must make the isolation check fail."""
    from forqen.modules.inventory.repository import InventoryRepository

    scoped = InventoryRepository.purchases

    def unscoped(self, start=None, end=None):  # the planted bug: also returns another business's purchases
        return scoped(self, start, end) + scoped(InventoryRepository(self._db, OTHER[self.business_id]), start, end)

    monkeypatch.setattr(InventoryRepository, "purchases", unscoped)
    assert other_sentinel_in(everything_readable(env, ctx_for(env, TRADERS)), TRADERS)


def test_the_page_probe_catches_a_planted_cross_business_read(env, monkeypatch):
    from forqen.modules.inventory.repository import InventoryRepository

    scoped = InventoryRepository.purchases
    monkeypatch.setattr(InventoryRepository, "purchases", lambda self, start=None, end=None: scoped(self, start, end)
                        + scoped(InventoryRepository(self._db, OTHER[self.business_id]), start, end))  # fmt: skip
    _, text = _render("inventory-purchases", KITCHEN)
    assert other_sentinel_in(text, KITCHEN)


# ------------------------------------------------------------------ assistant tools


@pytest.mark.parametrize("business", PAIRS)
def test_every_assistant_tool_stays_inside_its_business(env, business):
    ctx = ctx_for(env, business)
    registry = env.assistant.registry
    specs = registry.tools_for(ctx)
    assert specs and {s.namespace for s in specs} >= {"finance"}  # every tool this role may use, whatever the number
    outputs = {}
    for spec in specs:
        # share_names=True so counterparty and customer names are visible to this check too
        outputs[spec.name] = registry.run(ctx, spec.name, tool_args(spec, business), share_names=True).as_text()
        assert not other_sentinel_in(outputs[spec.name], business), f"{spec.name} leaked the other business's data"
    # Probe sanity check: the business's own marker shows up where records are listed by category.
    assert SENTINEL[business] in outputs["finance.get_expense_breakdown"]


# ------------------------------------------------------------------ Finance pages and Home, rendered


def _page(page_name: str, business_id: str) -> None:
    from datetime import date

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import help as help_page  # noqa: F401 - navigation imports it
    from forqen.frontend.pages import home
    from forqen.frontend.pages.finance import documents, import_page, insights, invoices, metrics_center, overview, transactions
    from forqen.frontend.pages.inventory import adjustments, counts, product, purchases, stock_list
    from forqen.frontend.pages.inventory import overview as inventory_overview
    from forqen.frontend.pages.sales import customers, orders, products
    from forqen.frontend.pages.sales import import_page as sales_import
    from forqen.frontend.pages.sales import overview as sales_overview
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), business_id)
    pages = {"home": home, "overview": overview, "transactions": transactions, "invoices": invoices, "insights": insights,
             "metrics": metrics_center, "documents": documents, "import": import_page, "sales": sales_overview,
             "sales-orders": orders, "sales-customers": customers, "sales-products": products, "sales-import": sales_import,
             "inventory": inventory_overview, "inventory-stock": stock_list, "inventory-product": product,
             "inventory-purchases": purchases, "inventory-counts": counts, "inventory-adjustments": adjustments}  # fmt: skip
    pages[page_name].render(services, ctx)


PAGES = ["home", "overview", "transactions", "invoices", "insights", "metrics", "documents", "import",
         "sales", "sales-orders", "sales-customers", "sales-products", "sales-import",
         "inventory", "inventory-stock", "inventory-product", "inventory-purchases", "inventory-counts", "inventory-adjustments"]


_RENDERED: dict[tuple[str, str], tuple[AppTest, str]] = {}


def render(page: str, business: str) -> tuple[AppTest, str]:
    """The page as rendered for the business, and its visible text. Each (page, business) is rendered once per module
    and reused by the tests that read it (the module's data is not changed by any page test)."""
    if (page, business) not in _RENDERED:
        _RENDERED[(page, business)] = _render(page, business)
    return _RENDERED[(page, business)]


def _render(page: str, business: str) -> tuple[AppTest, str]:
    at = AppTest.from_function(_page, args=(page, business), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    parts = [str(getattr(h, "proto", "")) for h in at.get("html")]
    parts += [m.value for m in at.markdown] + [c.value for c in at.caption] + [f"{m.label}={m.value}" for m in at.metric]
    parts += [df.value.to_csv() for df in at.dataframe]
    parts += [str(getattr(s, "options", "")) for s in at.selectbox] + [str(getattr(s, "options", "")) for s in at.multiselect]
    return at, "\n".join(parts)


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("business", PAIRS)
@pytest.mark.slow
def test_rendered_pages_never_show_the_other_business(env, page, business):
    _, text = render(page, business)
    assert not other_sentinel_in(text, business)


def test_rendered_pages_can_show_their_own_sentinel(env):
    # Sanity check for the page probe: the transactions table and categories do show the business's own marker.
    for business in (TRADERS, KITCHEN):
        for page in ("transactions", "sales-customers", "sales-products", "inventory-purchases", "inventory-stock"):
            assert SENTINEL[business] in render(page, business)[1], page


# ------------------------------------------------------------------ the businesses are genuinely different


def test_the_two_businesses_have_different_totals_in_the_overview_and_the_assistant(env):
    totals = {b: env.finance.overview(ctx_for(env, b)).totals for b in (TRADERS, KITCHEN)}
    assert totals[TRADERS].revenue_paise != totals[KITCHEN].revenue_paise
    assert totals[TRADERS].expenses_paise != totals[KITCHEN].expenses_paise
    assert totals[TRADERS].net_profit_paise != totals[KITCHEN].net_profit_paise
    facts = {}
    for b in (TRADERS, KITCHEN):
        result = env.assistant.registry.run(ctx_for(env, b), "finance.get_financial_summary", {"period": "all"}, share_names=False)
        facts[b] = {f.label: f.amount for f in result.facts}
        assert facts[b]["Revenue"] == totals[b].revenue_paise  # the assistant and the overview agree
    assert facts[TRADERS]["Revenue"] != facts[KITCHEN]["Revenue"]
    expense_mix = {b: [c.category for c in env.finance.overview(ctx_for(env, b)).categories[:3]] for b in (TRADERS, KITCHEN)}
    assert expense_mix[TRADERS] != expense_mix[KITCHEN]


# ------------------------------------------------------------------ the empty business


class EveryToolProvider(AIProvider):
    """Fake model that asks for every tool, then answers using only the figures it was given."""

    name = AIProviderName.GEMINI
    model = "isolation-test"

    def __init__(self):
        self.requests = []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.requests.append(system)
        if tools:
            calls = [ToolCall(t.name, METRIC_ARGS if t.name.endswith("calculate_metric") else {"period": "all"}
                              if "period" in t.parameters.get("properties", {}) else {}) for t in tools]  # fmt: skip
            return AIReply(tool_calls=tuple(calls[:6]))
        return AIReply("Your records do not have enough data to answer this yet.")


def test_the_empty_business_has_no_figures_in_any_assistant_tool(env):
    ctx = ctx_for(env, NEW_SHOP)
    assert env.finance.data_state(ctx).is_empty
    for spec in env.assistant.registry.tools_for(ctx):
        if spec.name.endswith(".calculate_metric"):
            continue  # uses only numbers the user typed, not records
        result = env.assistant.registry.run(ctx, spec.name, tool_args(spec), share_names=False)
        money = [f for f in result.facts if f.value.startswith(("₹", "−₹"))]
        assert not money, f"{spec.name} produced figures for an empty business: {money}"
        assert not result.rows or spec.name.endswith("get_financial_insights")
    summary = env.assistant.registry.run(ctx, "finance.get_financial_summary", {"period": "all"}, share_names=False)
    assert "No transactions are recorded" in summary.missing[0]


def test_the_assistant_answers_honestly_for_the_empty_business(env):
    ctx = ctx_for(env, NEW_SHOP)
    template = env.assistant.answer(ctx, "How did my business perform last month?")
    assert template.mode is AnswerMode.TEMPLATE and "₹" not in template.text
    assert template.text == "In September 2026, your records have no transactions, so there is nothing to show yet."
    offline = env.assistant.answer(ctx, "Give me everything about my business")  # no template: the router, without AI
    assert offline.mode is AnswerMode.OFFLINE and "₹" not in offline.text and "No transactions are recorded" in offline.text

    original = env.assistant.provider
    env.assistant.provider = provider = EveryToolProvider()
    try:
        answer = env.assistant.answer(ctx, "Give me a full report of my business")
    finally:
        env.assistant.provider = original
    assert answer.mode is AnswerMode.AI and answer.unverified == ()
    assert all(r.missing or r.error or not r.facts for r in answer.results)
    sent_data = provider.requests[-1].split("VERIFIED DATA (JSON", 1)[1]
    assert "₹" not in sent_data  # no figures existed, so none were sent and none could be written
    assert len(answer.results) == 6


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("home", "No financial records yet"),
        ("overview", "No financial records yet"),
        ("transactions", "No transactions yet"),
        ("invoices", "No invoices in Demo New Shop"),
        ("insights", "No financial records yet"),
        ("sales", "No sales recorded yet"),
        ("sales-orders", "No orders yet"),
        ("sales-customers", "No customers yet"),
        ("sales-products", "No products yet"),
        ("inventory", "No stock records yet"),
        ("inventory-stock", "No products track stock yet"),
        ("inventory-product", "No products yet"),
        ("inventory-purchases", "No purchases yet"),
        ("inventory-counts", "No counts yet"),
        ("inventory-adjustments", "No adjustments yet"),
    ],
)
@pytest.mark.slow
def test_the_empty_business_shows_empty_states_on_every_page(env, page, expected):
    at, text = render(page, NEW_SHOP)
    assert expected in text
    assert not [m for m in at.metric if "₹" in str(m.value) and m.value not in ("₹0",)]
    assert not any("₹" in df.value.to_csv() for df in at.dataframe)  # only fixed reference tables, no amounts


# ------------------------------------------------------------------ Sales: different businesses, honest labels, viewers


def test_the_two_businesses_have_different_sales(env):
    booked = {b: env.sales.overview(ctx_for(env, b)).totals for b in (TRADERS, KITCHEN)}
    assert booked[TRADERS].booked_paise != booked[KITCHEN].booked_paise
    assert booked[KITCHEN].orders > 10 * booked[TRADERS].orders  # many small orders vs fewer large B2B orders
    traders_top = {c.name for c in env.sales.overview(ctx_for(env, TRADERS)).top_customers}
    kitchen_customers = {c.name for c in env.parties.customers(ctx_for(env, KITCHEN))}
    assert traders_top and not traders_top & kitchen_customers


def test_sales_pages_label_figures_as_sales_booked_and_explain_the_difference(env):
    _, text = render("sales", TRADERS)
    assert "Sales booked" in text and "Finance counts the money actually received" in text
    assert "Sales booked by month" in text and "Top products" in text


def _viewer_page(page_name: str) -> None:
    from datetime import date

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages.sales import customers, import_page, orders, overview, products
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")  # Viewer
    {"sales": overview, "sales-orders": orders, "sales-customers": customers, "sales-products": products,
     "sales-import": import_page}[page_name].render(services, ctx)  # fmt: skip


@pytest.mark.parametrize("page", ["sales", "sales-orders", "sales-customers", "sales-products", "sales-import"])
@pytest.mark.slow
def test_a_viewer_can_see_sales_but_not_import_or_change_it(env, page):
    at = AppTest.from_function(_viewer_page, args=(page,), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [b.label for b in at.button]
    assert not any(label.startswith(("Import", "Delete", "Yes, remove", "Load DEMO")) for label in labels)
    assert not at.get("file_uploader")
    if page == "sales-import":
        assert any("view-only access to sales" in i.value for i in at.info)


@pytest.mark.parametrize("business", PAIRS)
def test_another_business_product_cannot_be_looked_up(env, business):
    other_product = f"{SENTINEL[OTHER[business]]} Product"
    result = env.assistant.registry.run(ctx_for(env, business), "sales.get_product_performance", {"product": other_product},
                                        share_names=True)  # fmt: skip
    assert result.facts == () and result.rows == () and "No product called" in result.missing[0]
    suggestions = result.missing[0].split("similar name:")[-1]
    assert SENTINEL[OTHER[business]] not in suggestions  # suggestions come only from this business's products


@pytest.mark.parametrize("business", PAIRS)
def test_inventory_tools_see_their_own_sentinel_and_never_the_other(env, business):
    c = ctx_for(env, business)
    registry = env.assistant.registry
    purchases = registry.run(c, "inventory.get_purchases_summary", {"period": "all"}, share_names=True).as_text()
    assert f"{SENTINEL[business]} Supplies" in purchases  # the probe works (the sentinel product is too small to be listed)
    assert SENTINEL[OTHER[business]] not in purchases
    own = registry.run(c, "inventory.get_product_stock", {"product": f"{SENTINEL[business]} Product"}, share_names=True)
    assert own.title == f"Product stock: {SENTINEL[business]} Product"
    other = registry.run(c, "inventory.get_product_stock", {"product": f"{SENTINEL[OTHER[business]]} Product"}, share_names=True)
    assert other.facts == () and other.missing[0] == f"No tracked product called “{SENTINEL[OTHER[business]]} Product”."  # echoes the
    # name asked for, and suggests nothing from the other business
    for tool, args in (("inventory.get_stock_summary", {}), ("inventory.get_low_stock", {}), ("inventory.get_slow_moving", {}),
                       ("inventory.get_count_variances", {"period": "all"}), ("inventory.get_usage", {"period": "all"})):
        assert SENTINEL[OTHER[business]] not in registry.run(c, tool, args, share_names=True).as_text(), tool


@pytest.mark.parametrize("business", PAIRS)
def test_admin_records_and_tools_stay_inside_their_business(env, business):
    c = ctx_for(env, business)
    own, other = SENTINEL[business], SENTINEL[OTHER[business]]
    records = repr((env.admin.staff(c), env.admin.tasks(c), env.admin.reminders(c), env.admin.due_today(c)))
    assert f"{own} Staff" in records and f"{own} task" in records and f"{own} reminder" in records  # the probe works
    assert other not in records
    registry = env.assistant.registry
    for tool, args in (("admin.get_tasks_summary", {}), ("admin.get_overdue_tasks", {}), ("admin.get_upcoming_reminders", {"days": 90}),
                       ("admin.get_staff_summary", {})):  # fmt: skip
        result = registry.run(c, tool, args, share_names=True)
        assert other not in result.as_text() and other not in repr(result.local_rows), tool
    local = registry.run(c, "admin.get_tasks_summary", {}, share_names=True).local_rows
    assert any(row["title"] == f"{own} task" for row in local)  # its own sentinel task, due tomorrow
