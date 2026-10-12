"""Tenant isolation with realistic, distinct demo data.

Demo Traders and Demo Spice Kitchen are seeded with their own generated data plus a unique sentinel
record (SENTINEL-TRADERS / SENTINEL-KITCHEN). In each business's context, nothing that the
assistant, the Finance pages or the Metrics Center data sources return may contain the other
business's sentinel. Demo New Shop has no records and must show honest empty states everywhere.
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
from forqen.modules.finance.demo_profiles import DemoProfile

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
    assert seed_demo_finance(services, include_sentinels=True) == ["biz_demo_kitchen", "biz_demo_traders"]
    yield services
    mp.undo()
    st.cache_resource.clear()


def ctx_for(services, business_id):
    return services.access.open_business(services.auth.sign_in("usr_demo_asha"), business_id)


def tool_args(spec):
    if spec.name.endswith(".calculate_metric"):
        return METRIC_ARGS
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
    ]  # fmt: skip
    return repr(reads)


@pytest.mark.parametrize("business", PAIRS)
def test_finance_reads_and_metric_sources_never_contain_the_other_business(env, business):
    text = everything_readable(env, ctx_for(env, business))
    assert SENTINEL[business] in text  # the probe can see a sentinel when it is there
    assert SENTINEL[OTHER[business]] not in text


# ------------------------------------------------------------------ assistant tools


@pytest.mark.parametrize("business", PAIRS)
def test_every_assistant_tool_stays_inside_its_business(env, business):
    ctx = ctx_for(env, business)
    registry = env.assistant.registry
    specs = registry.tools_for(ctx)
    assert len(specs) == 12
    outputs = {}
    for spec in specs:
        # share_names=True so counterparty and customer names are visible to this check too
        outputs[spec.name] = registry.run(ctx, spec.name, tool_args(spec), share_names=True).as_text()
        assert SENTINEL[OTHER[business]] not in outputs[spec.name], f"{spec.name} leaked the other business's data"
    # Probe sanity check: the business's own marker shows up where records are listed by category.
    assert SENTINEL[business] in outputs["finance.get_expense_breakdown"]


# ------------------------------------------------------------------ Finance pages and Home, rendered


def _page(page_name: str, business_id: str) -> None:
    from datetime import date

    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.pages import help as help_page  # noqa: F401 - navigation imports it
    from forqen.frontend.pages import home
    from forqen.frontend.pages.finance import documents, import_page, insights, invoices, metrics_center, overview, transactions
    from forqen.frontend.state import get_services

    apply_theme()
    services = get_services()
    services.finance._clock = lambda: date(2026, 10, 9)
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), business_id)
    pages = {"home": home, "overview": overview, "transactions": transactions, "invoices": invoices, "insights": insights,
             "metrics": metrics_center, "documents": documents, "import": import_page}  # fmt: skip
    pages[page_name].render(services, ctx)


PAGES = ["home", "overview", "transactions", "invoices", "insights", "metrics", "documents", "import"]


def render(page: str, business: str) -> tuple[AppTest, str]:
    st.cache_resource.clear()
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
def test_rendered_pages_never_show_the_other_business(env, page, business):
    _, text = render(page, business)
    assert SENTINEL[OTHER[business]] not in text


def test_rendered_pages_can_show_their_own_sentinel(env):
    # Sanity check for the page probe: the transactions table and categories do show the business's own marker.
    for business in (TRADERS, KITCHEN):
        assert SENTINEL[business] in render("transactions", business)[1]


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
    offline = env.assistant.answer(ctx, "How did my business perform last month?")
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
    ],
)
def test_the_empty_business_shows_empty_states_on_every_page(env, page, expected):
    at, text = render(page, NEW_SHOP)
    assert expected in text
    assert not [m for m in at.metric if "₹" in str(m.value) and m.value not in ("₹0",)]
    assert not any("₹" in df.value.to_csv() for df in at.dataframe)  # only fixed reference tables, no amounts
