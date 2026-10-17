"""Every assistant tool, called with every period value the planner can produce, either uses exactly that period or
refuses with a clear error. No tool may quietly use all dates or another period instead (as sales.compare_periods once
did with period=last_3_months: it compared all recorded dates with themselves)."""

from datetime import date

import pytest

from forqen.assistant.core.periods import PREVIOUS_PERIOD, PeriodName, period_before, resolve_comparison, resolve_period
from forqen.assistant.core.registry import PERIOD_ARGUMENTS
from forqen.services.read_cache import read_cache

TODAY = date(2026, 10, 9)
CUSTOM_DATES = {"start_date": "2026-06-15", "end_date": "2026-08-14"}
# Every value the planner can put in a period argument: the schema's values, the comparison value, and the kinds of
# wrong value a model produces.
VALID = [p.value for p in PeriodName]
INVALID = ["", "last_week", "yesterday", "Q2", "2026", "last 3 months"]


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


@pytest.fixture(scope="module")
def tools(app):
    c = ctx(app)
    return [t for t in app.assistant.registry.tools_for(c)]


_CONTEXTS: dict = {}


def ctx(app, business="biz_demo_traders"):
    """The owner's context for a business, opened once (signing in for each of ~2,000 calls only repeats the same reads)."""
    if business not in _CONTEXTS:
        _CONTEXTS[business] = app.access.open_business(app.auth.sign_in("usr_demo_asha"), business)
    return _CONTEXTS[business]


def run(app, tool, args, business="biz_demo_traders"):
    return app.assistant.registry.run(ctx(app, business), tool.name, args, share_names=False)


def declared(tool) -> set[str]:
    return set(tool.parameters.get("properties", {}))


def args_for(key: str, value: str) -> dict:
    args = {key: value}
    if value == PeriodName.CUSTOM.value:
        args.update(CUSTOM_DATES if key in ("period", "period_a") else
                    {"compare_start_date": CUSTOM_DATES["start_date"], "compare_end_date": CUSTOM_DATES["end_date"]})  # fmt: skip
    return args


def expected_dates(key: str, value: str) -> tuple[date | None, date | None]:
    """The dates a tool must report for this argument (compare tools report period_a's dates)."""
    if key == "period_b":
        a, _ = resolve_comparison({"period_b": value, **({} if value != "custom" else args_for("period_b", value))}, TODAY)
        return a.start, a.end
    period = resolve_period(value, TODAY, *(CUSTOM_DATES.values() if value == "custom" else ()))
    return period.start, period.end


def is_bridge(tool) -> bool:
    return tool.name.startswith("insights.")


@pytest.mark.parametrize("business", ["biz_demo_traders", "biz_demo_kitchen"])
@pytest.mark.slow
def test_every_tool_with_every_period_value_uses_exactly_that_period_or_refuses(app, tools, business):
    checked = refused = 0
    with read_cache():  # the demo data is read-only: load each business's records once for these ~1,000 calls
        for tool in tools:
            for key in ("period", "period_a", "period_b"):
                for value in VALID + INVALID + ([PREVIOUS_PERIOD] if key == "period_b" else []):
                    result = run(app, tool, args_for(key, value), business)
                    what = f"{tool.name} {key}={value!r}"
                    if key not in declared(tool):
                        assert result.error and key in result.error and not result.facts and not result.rows, what
                        refused += 1
                        continue
                    if value in INVALID:
                        assert result.error or "Can't explain" in result.error, what
                        assert not result.facts and not result.rows, what
                        refused += 1
                        continue
                    if result.error:  # an honest refusal, e.g. all dates cannot be compared with another period
                        assert not result.facts and not result.rows, what
                        if value == "all" and key in ("period_a", "period_b"):
                            assert "All recorded dates cannot be compared" in result.error, what
                        refused += 1
                        continue
                    start, end = expected_dates(key, value)
                    if is_bridge(tool) and (result.period_start, result.period_end) != (start, end):
                        # the bridge may only narrow to the dates the sales records cover, and must say so
                        assert result.missing and "sales records cover" in result.missing[0], what
                        assert (start is None or result.period_start >= start) and (end is None or result.period_end <= end), what
                    else:
                        assert (result.period_start, result.period_end) == (start, end), (what, result.period)
                    checked += 1
    assert checked > 100 and refused > 100


@pytest.mark.parametrize("key", ["period", "period_a"])
def test_custom_needs_both_dates_and_named_periods_take_no_dates(app, tools, key):
    for tool in [t for t in tools if key in declared(t)]:
        for args in ({key: "custom"}, {key: "custom", "start_date": "2026-06-15"}, {key: "custom", **CUSTOM_DATES, "end_date": "2026-01-01"},
                     {key: "last_month", **CUSTOM_DATES}):  # fmt: skip
            result = run(app, tool, args)
            assert result.error and not result.facts and not result.rows, (tool.name, args)


def test_a_missing_period_is_refused_where_the_tool_requires_one(app, tools):
    for tool in tools:
        required = tool.parameters.get("required", [])
        if "period" in required:
            result = run(app, tool, {})
            assert result.error and "No period was given" in result.error and not result.facts, tool.name


def test_tools_that_take_no_period_say_so_instead_of_reporting_another_one(app, tools):
    as_of_today = [t for t in tools if not declared(t) & set(PERIOD_ARGUMENTS)]
    assert {"finance.get_receivables", "finance.get_data_coverage", "finance.get_reported_statements"} <= {t.name for t in as_of_today}
    for tool in as_of_today:
        result = run(app, tool, {"period": "last_month"})
        assert result.error == (f"{tool.name} cannot use period='last_month': it does not take a period. It was not run, "
                                "so no figures for another period are shown in its place.")  # fmt: skip


def test_lapsed_customers_refuses_a_bad_as_of_date(app, tools):
    tool = next(t for t in tools if t.name == "sales.get_lapsed_customers")
    assert "as_of must be a date" in run(app, tool, {"as_of": "last month"}).error


# ------------------------------------------------------------------ the comparison that used to fall back to all dates


@pytest.mark.parametrize("tool_name", ["sales.compare_periods", "finance.compare_periods"])
def test_compare_the_last_3_months_with_the_3_months_before(app, tools, tool_name):
    tool = next(t for t in tools if t.name == tool_name)
    result = run(app, tool, {"period_a": "last_3_months"})
    assert not result.error
    assert (result.period_start, result.period_end) == (date(2026, 7, 1), date(2026, 9, 30))
    assert "Last 3 complete months (01 Jul 2026 – 30 Sep 2026)" in result.period  # the wording asked for, with its dates
    assert "Apr 2026 – Jun 2026 (01 Apr 2026 – 30 Jun 2026)" in result.period
    assert "All recorded dates" not in result.period
    explicit = run(app, tool, {"period_a": "last_3_months", "period_b": PREVIOUS_PERIOD})
    assert explicit.facts == result.facts


def test_the_period_before_is_whole_calendar_months_or_the_same_number_of_days():
    jul_sep = resolve_period("last_3_months", TODAY)
    assert (period_before(jul_sep).start, period_before(jul_sep).end) == (date(2026, 4, 1), date(2026, 6, 30))
    sep = resolve_period("last_month", TODAY)
    assert (period_before(sep).start, period_before(sep).end) == (date(2026, 8, 1), date(2026, 8, 31))
    month_to_date = resolve_period("this_month", TODAY)  # 1–9 Oct: the 9 days before
    assert (period_before(month_to_date).start, period_before(month_to_date).end) == (date(2026, 9, 22), date(2026, 9, 30))


def test_without_arguments_finance_still_compares_the_last_complete_month_with_the_one_before(app, tools):
    tool = next(t for t in tools if t.name == "finance.compare_periods")
    result = run(app, tool, {})
    assert result.title == "Month-on-month comparison" and result.period == "August 2026 vs September 2026 (complete months)"


def test_a_named_period_keeps_its_relative_wording_and_dates_label_the_rest():
    a, b = resolve_comparison({"period_a": "last_month", "period_b": "last_3_months"}, TODAY)
    assert (a.label, b.label) == ("Last month, September 2026", "Last 3 complete months")
    a, b = resolve_comparison({"period_a": "last_month"}, TODAY)
    assert (a.label, b.label) == ("Last month, September 2026", "August 2026")  # the period before: by its dates
    a, b = resolve_comparison({}, TODAY)
    assert (a.label, b.label) == ("September 2026", "August 2026")  # nothing asked for: Finance's month-on-month labels
    a, b = resolve_comparison({"period_a": "custom", **CUSTOM_DATES, "period_b": "custom",
                               "compare_start_date": "2026-01-01", "compare_end_date": "2026-01-31"}, TODAY)  # fmt: skip
    assert (a.label, b.label) == ("15 Jun 2026 – 14 Aug 2026", "January 2026")


# ------------------------------------------------------------------ a named period with explicit dates (Phase 4.2)

LAST_3 = {"start_date": "2026-07-01", "end_date": "2026-09-30"}  # exactly what last_3_months resolves to on 9 Oct 2026


@pytest.mark.parametrize(("name", "dates"), [
    ("last_3_months", LAST_3),
    ("last_month", {"start_date": "2026-09-01", "end_date": "2026-09-30"}),
    ("this_month", {"start_date": "2026-10-01", "end_date": "2026-10-09"}),  # to date
    ("this_financial_year", {"start_date": "2026-04-01", "end_date": "2026-10-09"}),
    ("last_financial_year", {"start_date": "2025-04-01", "end_date": "2026-03-31"}),
    ("last_3_months", {"start_date": "2026-07-01"}),  # one date given, and it is the period's own
    ("last_3_months", {"end_date": "2026-09-30"}),
])  # fmt: skip
def test_a_named_period_with_exactly_its_own_dates_is_accepted(name, dates):
    assert resolve_period(name, TODAY, dates.get("start_date"), dates.get("end_date")) == resolve_period(name, TODAY)


@pytest.mark.parametrize(("name", "dates", "why"), [
    ("last_3_months", {"start_date": "2026-06-01", "end_date": "2026-08-31"}, "start_date 2026-06-01"),  # conflicting
    ("last_3_months", {"start_date": "2026-07-01", "end_date": "2026-09-29"}, "end_date 2026-09-29"),  # start matches only
    ("last_3_months", {"start_date": "2026-07-02", "end_date": "2026-09-30"}, "start_date 2026-07-02"),  # end matches only
    ("last_month", {"end_date": "2026-10-09"}, "end_date 2026-10-09"),  # one date, not the period's
    ("this_month", {"start_date": "2026-10-01", "end_date": "2026-10-31"}, "end_date 2026-10-31"),  # the month's end, not today
    ("all", {"start_date": "2025-01-01", "end_date": "2026-10-09"}, "all has no dates"),
    ("last_month", {"start_date": "1 Sep 2026", "end_date": "2026-09-30"}, "is not a date as YYYY-MM-DD"),
])  # fmt: skip
def test_a_named_period_with_any_other_dates_is_refused(name, dates, why):
    with pytest.raises(Exception) as raised:
        resolve_period(name, TODAY, dates.get("start_date"), dates.get("end_date"))
    message = str(raised.value)
    assert f"only used with period=custom, not with period={name}" in message and why in message, message


def test_comparisons_accept_a_named_period_with_its_own_dates_and_refuse_others():
    a, b = resolve_comparison({"period_a": "last_month", "start_date": "2026-09-01", "end_date": "2026-09-30"}, TODAY)
    assert (a.start, a.end, b.start, b.end) == (date(2026, 9, 1), date(2026, 9, 30), date(2026, 8, 1), date(2026, 8, 31))
    a, b = resolve_comparison({"period_a": "last_month", "period_b": "last_3_months", "compare_start_date": "2026-07-01",
                               "compare_end_date": "2026-09-30"}, TODAY)  # fmt: skip
    assert (b.start, b.end) == (date(2026, 7, 1), date(2026, 9, 30))
    with pytest.raises(Exception, match="end_date 2026-09-29"):
        resolve_comparison({"period_a": "last_month", "start_date": "2026-09-01", "end_date": "2026-09-29"}, TODAY)


def test_every_tool_gives_the_same_result_with_or_without_the_period_s_own_dates(app, tools):
    checked = 0
    for tool in [t for t in tools if "period" in declared(t) and "start_date" in declared(t)
                 and set(t.parameters.get("required", [])) <= {"period"}]:  # tools needing nothing else  # fmt: skip
        plain = run(app, tool, {"period": "last_3_months"})
        same = run(app, tool, {"period": "last_3_months", **LAST_3})
        other = run(app, tool, {"period": "last_3_months", "start_date": "2026-06-01", "end_date": "2026-09-30"})
        assert same.as_text() == plain.as_text(), tool.name
        assert other.error and not other.facts and "start_date 2026-06-01" in other.error, tool.name
        checked += 1
    assert checked >= 15
