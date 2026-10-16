from datetime import date
from decimal import Decimal

import pytest

from forqen.assistant.core.contracts import Fact, ToolResult
from forqen.assistant.core.grounding import unverified_figures
from forqen.assistant.core.periods import comparison_pair, resolve_period
from forqen.assistant.core.router import detect_period, route
from forqen.errors import ValidationError

from .conftest import TODAY


def run(registry, ctx, name, *, share_names=False, **args):
    return registry.run(ctx, f"finance.{name}", args, share_names=share_names)


def facts(result):
    return {f.label: f.value for f in result.facts}


# ------------------------------------------------------------------ periods


@pytest.mark.parametrize(
    ("name", "start", "end"),
    [
        ("last_month", date(2026, 9, 1), date(2026, 9, 30)),
        ("this_month", date(2026, 10, 1), TODAY),
        ("last_3_months", date(2026, 7, 1), date(2026, 9, 30)),
        ("this_financial_year", date(2026, 4, 1), TODAY),
        ("last_financial_year", date(2025, 4, 1), date(2026, 3, 31)),
        ("all", None, None),
    ],
)
def test_period_resolution(name, start, end):
    period = resolve_period(name, TODAY)
    assert (period.start, period.end) == (start, end)


def test_financial_year_in_january_and_custom_periods():
    assert resolve_period("this_financial_year", date(2027, 1, 15)).start == date(2026, 4, 1)
    custom = resolve_period("custom", TODAY, "2026-08-01", "2026-08-31")
    assert (custom.start, custom.end) == (date(2026, 8, 1), date(2026, 8, 31))
    with pytest.raises(ValidationError):
        resolve_period("custom", TODAY, "2026-09-01", "2026-08-01")
    with pytest.raises(ValidationError):
        resolve_period("next_decade", TODAY)
    latest, before = comparison_pair(date(2026, 1, 15))
    assert (latest.label, before.label) == ("December 2025", "November 2025")


# ------------------------------------------------------------------ tools


def test_compare_periods_finds_the_category_that_increased_most(registry, seeded):
    result = run(registry, seeded, "compare_periods")
    f = facts(result)
    assert f["Revenue change"] == "−₹20,000 (-20.0%)"
    assert f["Expenses change"] == "+₹15,000 (+28.8%)"
    assert result.rows[0]["category"] == "Marketing" and result.rows[0]["change"] == "+₹15,000 (+150.0%)"
    assert "complete months" in result.period


def test_receivables_and_redaction(registry, seeded):
    result = run(registry, seeded, "get_receivables")
    assert facts(result) == {"Outstanding": "₹15,000", "Overdue": "₹15,000", "Open invoices": "1", "Overdue invoices": "1"}
    assert result.rows[0]["customer"] == "Customer A"
    shared = run(registry, seeded, "get_receivables", share_names=True)
    assert shared.rows[0]["customer"] == "Beta Stores"


def test_advertising_uses_records_and_never_invents_attributed_revenue(registry, seeded):
    result = run(registry, seeded, "get_advertising_performance", period="last_month")
    f = facts(result)
    assert f["Ad spend"] == "₹25,000" and f["Ad spend as % of revenue"] == "31.3%"  # 31.25%, rounded half up
    assert "ROAS" not in " ".join(f) and "attributed revenue" in result.missing[0]
    with_platform = run(registry, seeded, "get_advertising_performance", period="last_month", attributed_revenue=75000, clicks=5000)
    f = facts(with_platform)
    assert f["Return on ad spend (ROAS)"] == "3.00x" and f["Cost per click (CPC)"] == "₹5"
    assert all(fact.kind == "provided" for fact in with_platform.facts if "ROAS" in fact.label)


def test_calculate_metric_uses_the_metrics_center_engine(registry, seeded):
    result = run(registry, seeded, "calculate_metric", metric_key="cash_runway",
                 inputs=[{"name": "available_cash", "value": 240000}, {"name": "monthly_net_burn", "value": 20000}])  # fmt: skip
    assert facts(result)["Cash runway"] == "12.0 months"
    no_burn = run(registry, seeded, "calculate_metric", metric_key="cash_runway",
                  inputs=[{"name": "available_cash", "value": 1}, {"name": "monthly_net_burn", "value": 0}])  # fmt: skip
    assert "not available" in facts(no_burn)["Cash runway"] and no_burn.missing
    assert run(registry, seeded, "calculate_metric", metric_key="nope", inputs=[]).error


def test_missing_data_is_reported_not_zero(registry, ctx):
    result = run(registry, ctx, "get_financial_summary", period="last_month")
    assert result.facts == () and "No transactions are recorded" in result.missing[0]
    assert "No invoices" in run(registry, ctx, "get_receivables").missing[0]
    assert run(registry, ctx, "compare_periods").missing


def test_unusual_transactions_tool(registry, seeded, finance):
    result = run(registry, seeded, "find_unusual_transactions", period="all")
    assert facts(result)["Transactions checked"] == "9"


def test_bad_arguments_and_unknown_tools_are_errors_not_crashes(registry, seeded):
    assert registry.run(seeded, "drop_tables", {}, share_names=False).error
    assert "Unknown period" in run(registry, seeded, "get_financial_summary", period="forever").error


def test_coverage(registry, seeded):
    f = facts(run(registry, seeded, "get_data_coverage"))
    assert f["Transactions"] == "9" and f["Invoices"] == "1" and f["Date range"] == "05 Aug 2026 – 09 Sep 2026"


# ------------------------------------------------------------------ router


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What was my revenue last month?", ["get_financial_summary", "get_revenue_breakdown"]),
        ("Which expense category increased the most?", ["compare_periods", "get_expense_breakdown"]),
        ("What is my current outstanding invoice amount?", ["get_receivables"]),
        ("How much did I spend on advertising?", ["get_advertising_performance", "get_expense_breakdown"]),
        ("Identify unusual transactions", ["find_unusual_transactions"]),
        ("Generate a monthly financial report", ["get_financial_summary", "compare_periods", "get_expense_breakdown",
                                                 "get_receivables", "get_financial_insights", "get_monthly_trend"]),
    ],
)
def test_router(question, expected, registry, ctx):
    assert [c.name for c in route(question, registry, ctx)] == [f"finance.{name}" for name in expected]


def test_router_periods(registry, ctx):
    assert detect_period("revenue last month").value == "last_month"
    assert detect_period("profit this financial year").value == "this_financial_year"
    assert route("revenue last month", registry, ctx)[0].arguments == {"period": "last_month"}


# ------------------------------------------------------------------ grounding


def test_grounding_accepts_formatting_and_rounding_variants():
    verified = ['{"value": "₹1,23,456.78"}', '{"value": "16.3%"}']
    answer = "Revenue was ₹1,23,457 (about ₹1.23 lakh, or 123456.78) with a 16.3% margin over 6 months in 2026."
    assert unverified_figures(answer, verified) == []


def test_grounding_flags_unsupported_numbers():
    assert unverified_figures("Expenses were ₹99,000 and margin 40%.", ['{"v": "₹98,000"}']) == ["₹99,000", "40%"]
    assert unverified_figures("Losses of −₹5,000.", ['{"v": "−₹5,000"}']) == []


# ------------------------------------------------------------------ grounding: precision rule on exact values


def _result(*facts, exact=()):
    return ToolResult("finance.x", "X", facts=tuple(facts), exact=exact)


REAL = _result(Fact("Revenue", "₹9,85,875", amount=9_85_875_00, unit="paise"))
PAISE = _result(Fact("Gap", "₹3,64,445.50", amount=3_64_445_50, unit="paise"))


@pytest.mark.parametrize("answer", ["Revenue was ₹9,85,875.", "Revenue was about ₹9.86 lakh.", "Revenue was about ₹9.9 lakh.",
                                    "Revenue was about ₹10 lakh."])  # fmt: skip
def test_a_figure_true_at_its_written_precision_is_accepted(answer):
    assert unverified_figures(answer, [REAL]) == []


@pytest.mark.parametrize("answer, flagged", [
    ("Revenue was ₹9,87,654.", "₹9,87,654"),  # within 0.2% of the real figure, but wrong to the rupee
    ("Revenue was about ₹9.8 lakh.", "₹9.8 lakh"),  # ₹9.86 lakh rounds to ₹9.9 lakh, not ₹9.8 lakh
    ("Revenue was about ₹9.85 lakh.", "₹9.85 lakh"),
    ("Revenue was ₹9,85,876.", "₹9,85,876"),
])  # fmt: skip
def test_a_figure_wrong_at_its_written_precision_is_rejected(answer, flagged):
    assert unverified_figures(answer, [REAL]) == [flagged]


def test_whole_rupees_round_half_up_and_paise_must_be_exact():
    assert unverified_figures("The gap is ₹3,64,446.", [PAISE]) == []  # ₹3,64,445.50 rounded half up
    assert unverified_figures("The gap is ₹3,64,445.50.", [PAISE]) == []
    assert unverified_figures("The gap is ₹3,64,445.", [PAISE]) == ["₹3,64,445"]
    assert unverified_figures("The gap is ₹3,64,445.49.", [PAISE]) == ["₹3,64,445.49"]


def test_percentages_are_compared_with_the_exact_value_not_the_rounded_display():
    margin = _result(Fact("Margin", "16.5%", amount=Decimal("16.45"), unit="percent"),
                     exact=(("percent", Decimal("16.45"), "16.5%"),))  # fmt: skip
    assert unverified_figures("A 16.5% margin.", [margin]) == []
    assert unverified_figures("A 16.45% margin.", [margin]) == []
    assert unverified_figures("A 16% margin.", [margin]) == []  # 16.45 to a whole percent is 16
    assert unverified_figures("A 17% margin.", [margin]) == ["17%"]  # "16.5%" rounded again would wrongly allow 17%
    assert unverified_figures("A 16.4% margin.", [margin]) == ["16.4%"]


def test_a_value_recorded_but_not_shown_does_not_support_a_figure():
    """Building a result can format figures it does not show (a page's insights); only the shown ones count."""
    from forqen.assistant.core.registry import shown_exact_values

    shown = _result(Fact("Margin", "16.3%", amount=Decimal("16.25"), unit="percent"))
    kept = shown_exact_values(shown, [("percent", Decimal("16.25"), "16.3%"), ("percent", Decimal(35), "35%")])
    assert kept == (("percent", Decimal("16.25"), "16.3%"),)


def test_near_misses_at_every_precision_are_rejected():
    """Companion: the precision rule is not a tolerance. One unit off at the written precision is always rejected."""
    real = [REAL, PAISE, _result(Fact("M", "16.3%"), exact=(("percent", Decimal("16.25"), "16.3%"),))]
    for near_miss in ("₹9,85,874", "₹9,85,876", "₹9.87 lakh", "₹9.85 lakh", "₹9.7 lakh", "₹3,64,447", "₹3,64,445.51",
                      "16.2%", "16.4%", "16.26%", "15%", "17%"):  # fmt: skip
        assert unverified_figures(f"It was {near_miss}.", real) == [near_miss], near_miss
    for exact in ("₹9,85,875", "₹9.86 lakh", "₹9.9 lakh", "₹3,64,446", "₹3,64,445.50", "16.3%", "16.25%", "16%"):
        assert unverified_figures(f"It was {exact}.", real) == [], exact
