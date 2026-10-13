"""Figures shown together add up exactly as displayed (not only in exact paise), for every bridge and derived-figure
output on the demo data. Rounding each figure to rupees separately once showed ₹1,02,48,900 − ₹1,06,13,345 as a gap
of −₹3,64,446 (Traders, 12 months); sets with paise are now shown with paise."""

from datetime import date
from decimal import Decimal
from itertools import combinations

import pytest

from forqen.assistant.bridges.sales_finance import TOOL as BRIDGE
from forqen.assistant.core import DERIVED_TOOL, FigureRef, derive
from forqen.assistant.core.grounding import unverified_figures
from forqen.models.money import format_inr, shared_decimals

TODAY = date(2026, 10, 9)
BUSINESSES = ("biz_demo_traders", "biz_demo_kitchen")
TWELVE_MONTHS = {"period": "custom", "start_date": "2025-10-01", "end_date": "2026-09-30"}
PERIODS = [{"period": "last_month"}, {"period": "last_3_months"}, {"period": "this_financial_year"}, TWELVE_MONTHS, {"period": "all"}]
PERIOD_IDS = ["last-month", "last-3-months", "this-fy", "last-12-months", "all"]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("addup") / "a.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    from forqen.app_factory import build_services, seed_demo_finance

    services = build_services()
    services.finance._clock = lambda: TODAY
    seed_demo_finance(services)
    yield services
    mp.undo()


def ctx(app, business):
    return app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)


def shown(value: str) -> Decimal:
    """The rupee amount exactly as displayed: '−₹3,64,445.50' -> Decimal('-364445.50')."""
    text = value.replace("₹", "").replace(",", "").replace("+", "").replace("−", "-").strip()
    return Decimal(text)


# ------------------------------------------------------------------ the shared precision rule


def test_a_set_with_paise_is_shown_with_paise_and_a_whole_rupee_set_without():
    assert shared_decimals([1_00, 2_50]) == 2 and shared_decimals([1_00, -3_00, 0]) == 0
    assert format_inr(-36_444_550, decimals=2) == "−₹3,64,445.50"


# ------------------------------------------------------------------ the bridge


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", PERIODS, ids=PERIOD_IDS)
def test_the_bridge_explanation_adds_up_as_displayed(app, business, period_args):
    result = app.assistant.registry.run(ctx(app, business), BRIDGE, period_args, share_names=False)
    v = {f.label: f.value for f in result.facts}
    booked, received = shown(v["Sales booked"]), shown(v["Revenue received"])
    gap = shown(v["Gap (Sales booked minus revenue received)"])
    parts = [shown(v[label]) for label in ("Booked but still unpaid on invoices issued in the period",
                                           "Refunds to customers (reduce revenue, not orders)",
                                           "Received for invoices issued earlier (received now, booked before)")]  # fmt: skip
    explained, remainder = shown(v["Explained by these"]), shown(v["Not explained by these"])
    assert gap == booked - received
    assert explained == sum(parts)
    assert remainder == gap - explained
    for f in result.facts:  # displayed value is exact: no figure in the set is rounded
        assert shown(f.value) * 100 == f.amount, (f.label, f.value, f.amount)


def test_traders_twelve_months_is_shown_with_paise(app):
    result = app.assistant.registry.run(ctx(app, "biz_demo_traders"), BRIDGE, TWELVE_MONTHS, share_names=False)
    gap = result.fact("Gap (Sales booked minus revenue received)")
    assert gap.value == format_inr(gap.amount, decimals=2) and "." in gap.value
    assert all("." in f.value for f in result.facts)  # the whole set, not just the figures that have paise


# ------------------------------------------------------------------ derived figures


def _paise_figures(app, business, period_args):
    """Every paise figure every Finance and Sales tool returns for the period (tools that need other arguments skip)."""
    registry, c = app.assistant.registry, ctx(app, business)
    results = []
    for tool in registry.tools_for(c):
        if tool.name.split(".", 1)[0] not in ("finance", "sales"):
            continue
        result = registry.run(c, tool.name, dict(period_args), share_names=False)
        if not result.error and result.period_start is not None:
            results.append(result)
    refs = [(r, FigureRef(r.tool, f.label)) for r in results for f in r.facts if f.unit == "paise" and isinstance(f.amount, int)]
    return results, refs


@pytest.mark.parametrize("business", BUSINESSES)
@pytest.mark.parametrize("period_args", PERIODS[:4], ids=PERIOD_IDS[:4])
def test_every_derived_difference_adds_up_as_displayed(app, business, period_args):
    results, refs = _paise_figures(app, business, period_args)
    pairs = [(a, b) for (ra, a), (rb, b) in combinations(refs, 2) if ra.tool.split(".")[0] != rb.tool.split(".")[0]]
    assert len(pairs) > 20  # Sales and Finance both returned figures for this period
    out = derive(results, pairs)
    assert out.tool == DERIVED_TOOL and not [m for m in out.missing if m.startswith("Cannot compare")]
    facts = list(out.facts)
    checked = 0
    for i, f in enumerate(facts):
        if f.unit == "paise" and " minus " in f.label:
            a, b = facts[i - 2], facts[i - 1]  # each difference follows its two sides
            assert f.source == f"{a.source} and {b.source}"
            assert shown(f.value) == shown(a.value) - shown(b.value), (a.value, b.value, f.value)
            for x in (a, b, f):
                assert shown(x.value) * 100 == x.amount, (x.label, x.value)
            checked += 1
    assert checked == len(pairs)


def test_some_demo_comparisons_need_paise(app):
    """Guards the tests above: the demo data really has figures with paise, so the rule is exercised."""
    results, refs = _paise_figures(app, "biz_demo_traders", TWELVE_MONTHS)
    assert any(r.fact(ref.label).amount % 100 for r, ref in refs)


# ------------------------------------------------------------------ grounding accepts the displayed form


def test_grounding_accepts_figures_as_displayed_with_paise_and_their_usual_roundings(app):
    result = app.assistant.registry.run(ctx(app, "biz_demo_traders"), BRIDGE, TWELVE_MONTHS, share_names=False)
    verified = [result.as_text()]
    gap = result.fact("Gap (Sales booked minus revenue received)").value
    assert gap == "−₹3,64,445.50"
    for answer in (f"The gap is {gap}.", "The gap is −₹3,64,445.50.", "The gap is ₹3,64,445.50.",
                   "The gap is about ₹3,64,446.", "About ₹3.64 lakh more was received than booked.",
                   "Sales booked was ₹1,02,48,899.50 and revenue received ₹1,06,13,345.00."):  # fmt: skip
        assert unverified_figures(answer, verified) == [], answer
    assert unverified_figures("The gap is ₹4,10,000.", verified) == ["₹4,10,000"]
