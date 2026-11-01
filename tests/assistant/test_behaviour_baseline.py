"""Behaviour baseline for the Home assistant.

Runs representative questions through the public entry point (`services.assistant.answer`) and
compares everything observable with a saved snapshot: which tools ran with which arguments,
every figure and row, the grounding result, the answer label, and the exact prompts and tool
definitions sent to the AI provider.

Data: the generated demo data (Phase 2.1) for Demo Traders and Demo Spice Kitchen as of 9 Oct 2026,
and Demo New Shop with no records. Re-recorded in Phase 2.1; the Phase 2.0 recording (hand-written
rows) proved the plugin refactor changed nothing but the tool names and one privacy fix.

To re-record deliberately: set FORQEN_UPDATE_BASELINE=1 and run this file.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from forqen.ai.providers import AIProvider, AIReply, ToolCall
from forqen.config import AIProviderName
from forqen.errors import AIProviderError

SNAPSHOT = Path(__file__).parent / "snapshots" / "assistant_baseline.json"
TODAY = date(2026, 10, 9)

# ----------------------------------------------------------------- fake AI provider

_DATA_MARKER = "VERIFIED DATA (JSON from Forqen's calculations):\n"


class BaselineProvider(AIProvider):
    """Deterministic stand-in for Gemini. Never touches the network.

    `plan` is a list of (tool, arguments) using the original tool names; they are resolved against
    whatever tool definitions the assistant offers, so the same script works before and after
    namespacing. A string plan is returned as text with no tool calls.
    """

    name = AIProviderName.GEMINI
    model = "baseline-model"

    def __init__(self, plan, *, invent: bool = False, fail_at: str = "", answer: str = "") -> None:
        self.plan = plan
        self.invent = invent
        self.answer = answer  # a fixed answer-step text (for cases about how figures are written)
        self.fail_at = fail_at
        self.requests: list[dict] = []

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.requests.append({
            "system": system,
            "tools": [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools],
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        })  # fmt: skip
        step = "plan" if tools else "answer"
        if self.fail_at == step:
            raise AIProviderError(f"Gemini failed during the {step} step (baseline).")
        if step == "plan":
            if isinstance(self.plan, str):
                return AIReply(self.plan)
            offered = [t.name for t in tools]

            def wire(base: str) -> str:
                if "." in base:  # a full name, e.g. "sales.compare_periods" (several modules have compare_periods)
                    return base.replace(".", "__", 1)
                return next((n for n in offered if n == base or n.endswith("__" + base)), base)

            return AIReply(tool_calls=tuple(ToolCall(wire(base), args) for base, args in self.plan))
        if self.answer:
            return AIReply(self.answer)
        data = json.loads(system.split(_DATA_MARKER, 1)[1]) if _DATA_MARKER in system else []
        values = [f["value"] for r in data for f in r.get("facts", [])][:3]
        text = "**What your records show**\n" + "; ".join(values or ["nothing recorded"])
        if self.invent:
            text += "\nAlso, your profit could reach ₹9,87,654 next month."
        return AIReply(text)


# ----------------------------------------------------------------- scenarios

ALL = {"period": "all"}
LAST = {"period": "last_month"}

# id, business, user, question, mode, plan, options
CASES = [
    # --- without AI: the deterministic router chooses the tools
    ("off-performance-last-month", "traders", "asha", "How did my business perform last month?", "offline", None, {}),
    ("off-who-owes", "traders", "asha", "Who owes me money?", "offline", None, {}),
    ("off-why-expenses-up", "traders", "asha", "Why did my expenses go up?", "offline", None, {}),
    ("off-top-expenses-3m", "traders", "asha", "What are my top expenses in the last 3 months?", "offline", None, {}),
    ("off-unusual", "traders", "asha", "Show me any unusual transactions", "offline", None, {}),
    ("off-revenue-customers", "traders", "asha", "Which customers brought the most revenue last month?", "offline", None, {}),
    ("off-revenue-customers-shared", "traders", "asha", "Which customers brought the most revenue last month?", "offline",
     None, {"share": True}),
    ("off-trend", "traders", "asha", "Show my monthly trend this financial year", "offline", None, {}),
    ("off-advertising", "traders", "asha", "How is my marketing and ads spend doing?", "offline", None, {}),
    ("off-coverage", "traders", "asha", "What data do you have about my business?", "offline", None, {}),
    ("off-insights", "traders", "asha", "Any insights or risks I should know about?", "offline", None, {}),
    ("off-no-matching-tool", "traders", "asha", "What is the weather in Mumbai?", "offline", None, {}),
    ("off-empty-performance", "newshop", "asha", "How did my business perform last month?", "offline", None, {}),
    ("off-empty-receivables", "newshop", "asha", "Who owes me money?", "offline", None, {}),
    ("off-kitchen-viewer-unusual", "kitchen", "meera", "Any unusual transactions this month?", "offline", None, {}),
    ("off-kitchen-performance", "kitchen", "asha", "How did my business perform last month?", "offline", None, {}),
    ("off-kitchen-expenses", "kitchen", "meera", "What are my top expenses in the last 3 months?", "offline", None, {}),
    # --- with a (fake) AI model choosing the tools
    ("ai-last-month", "traders", "asha", "How did I do last month?", "ai",
     [("get_financial_summary", LAST), ("compare_periods", {})], {}),
    ("ai-receivables", "traders", "asha", "Who owes me money?", "ai", [("get_receivables", {})], {}),
    ("ai-receivables-shared", "traders", "asha", "Who owes me money?", "ai", [("get_receivables", {})], {"share": True}),
    ("ai-top-expenses", "traders", "asha", "What are my top expenses?", "ai", [("get_expense_breakdown", ALL)], {}),
    ("ai-unusual", "traders", "asha", "Anything unusual in my transactions?", "ai",
     [("find_unusual_transactions", ALL)], {}),
    ("ai-revenue", "traders", "asha", "Break down my revenue", "ai", [("get_revenue_breakdown", ALL)], {}),
    ("ai-advertising-provided", "traders", "asha", "Ads got 2,00,000 attributed revenue from 4000 clicks and 100000 impressions",
     "ai", [("get_advertising_performance", {"period": "all", "attributed_revenue": 200000, "clicks": 4000,
                                              "impressions": 100000})], {}),
    ("ai-metric", "traders", "asha", "Calculate ROAS for 50000 revenue on 10000 ad spend", "ai",
     [("calculate_metric", {"metric_key": "roas", "inputs": [{"name": "attributed_revenue", "value": 50000},
                                                              {"name": "ad_spend", "value": 10000}]})], {}),
    ("ai-coverage-reported", "traders", "asha", "What data and reported statements do you have?", "ai",
     [("get_data_coverage", {}), ("get_reported_statements", {})], {}),
    ("ai-trend-insights", "traders", "asha", "Show the monthly trend and insights", "ai",
     [("get_monthly_trend", ALL), ("get_financial_insights", ALL)], {}),
    ("ai-custom-period", "traders", "asha", "Summary for 1 to 15 September 2026", "ai",
     [("get_financial_summary", {"period": "custom", "start_date": "2026-09-01", "end_date": "2026-09-15"})], {}),
    ("ai-bad-period", "traders", "asha", "Summary for a strange period", "ai", [("get_financial_summary", {"period": "decade"})], {}),
    ("ai-invented-figure", "traders", "asha", "How did I do last month?", "ai", [("get_financial_summary", LAST)],
     {"invent": True}),
    ("ai-unknown-tool", "traders", "asha", "What's the weather for my shop?", "ai", [("get_weather", {})], {}),
    ("ai-duplicate-and-cap", "traders", "asha", "Tell me everything", "ai",
     [("get_financial_summary", ALL)] * 2 + [(t, ALL) for t in ("get_expense_breakdown", "get_revenue_breakdown",
                                                                "get_monthly_trend", "find_unusual_transactions",
                                                                "get_financial_insights", "get_advertising_performance")], {}),
    ("ai-general-question", "traders", "asha", "What is ROAS?", "ai",
     "ROAS means return on ad spend: attributed revenue divided by ad spend.", {}),
    ("ai-data-question-no-tools", "traders", "asha", "How is my revenue?", "ai", "Your revenue looks fine.", {}),
    ("ai-history", "traders", "asha", "And the month before?", "ai", [("get_financial_summary", ALL)],
     {"history": [("user", f"Question {i}") if i % 2 == 0 else ("assistant", f"Answer {i}") for i in range(16)]}),
    ("ai-empty-business", "newshop", "asha", "How did we do last month?", "ai",
     [("get_financial_summary", LAST), ("get_receivables", {})], {}),
    ("ai-kitchen-last-month", "kitchen", "meera", "How did we do last month?", "ai",
     [("get_financial_summary", LAST), ("compare_periods", {})], {}),
    ("ai-kitchen-receivables-unusual", "kitchen", "asha", "Who owes us and is anything unusual?", "ai",
     [("get_receivables", {}), ("find_unusual_transactions", ALL)], {}),
    # --- AI failures fall back to verified figures
    ("ai-plan-error", "traders", "asha", "How did my business perform last month?", "ai", [], {"fail_at": "plan"}),
    ("ai-answer-error", "traders", "asha", "Who owes me money?", "ai", [("get_receivables", {})], {"fail_at": "answer"}),
]

BUSINESSES = {"traders": "biz_demo_traders", "kitchen": "biz_demo_kitchen", "newshop": "biz_demo_newshop"}
USERS = {"asha": "usr_demo_asha", "meera": "usr_demo_meera"}


@pytest.fixture(scope="module")
def services(demo_services):
    return demo_services  # generated demo data, no sentinels; shared and read-only (tests/conftest.py)


def _result(r) -> dict:
    return {"tool": r.tool, "title": r.title, "period": r.period, "source": r.source, "calculation": r.calculation,
            "facts": [[f.label, f.value, f.kind] for f in r.facts], "rows": [dict(row) for row in r.rows],
            "missing": list(r.missing), "error": r.error}  # fmt: skip


def _run_case(services, case) -> dict:
    from forqen.ai.providers import ChatMessage

    case_id, business, user, question, mode, plan, options = case
    ctx = services.access.open_business(services.auth.sign_in(USERS[user]), BUSINESSES[business])
    history = [ChatMessage(role, text) for role, text in options.get("history", [])]
    original, templates = services.assistant.provider, services.assistant.templates
    # Existing cases record the AI path and the no-AI router underneath template answers; template cases opt in.
    services.assistant.templates = options.get("templates", False)
    fake = None
    if mode == "ai":
        fake = BaselineProvider(plan, invent=options.get("invent", False), fail_at=options.get("fail_at", ""),
                                answer=options.get("answer", ""))  # fmt: skip
        services.assistant.provider = fake
    try:
        answer = services.assistant.answer(ctx, question, history, share_names=options.get("share", False),
                                           default_period=options.get("default_period"))  # fmt: skip
    finally:
        services.assistant.provider, services.assistant.templates = original, templates
    return ({
        "question": question, "mode": answer.mode.value, "planned_by": answer.planned_by,
        "provider_label": answer.provider_label, "error": answer.error, "text": answer.text,
        "unverified": list(answer.unverified), "results": [_result(r) for r in answer.results],
        "requests": fake.requests if fake else [],
        **({"rejected_text": answer.rejected_text} if answer.rejected_text else {}),  # only for rejected AI answers
        **({"intent": answer.intent} if answer.intent else {}),  # only for template answers
    })  # fmt: skip


def _record(services, cases=None) -> dict:
    return {case[0]: _run_case(services, case) for case in (CASES if cases is None else cases)}


@contextmanager
def finance_only(services):
    """The app's assistant with only the Finance plugin registered (as when this snapshot was recorded)."""
    from forqen.assistant.core import ToolRegistry
    from forqen.modules.finance.assistant_plugin import finance_manifest

    registry = ToolRegistry()
    registry.register(finance_manifest(services.finance, services.metrics, services.documents))
    original, services.assistant.registry = services.assistant.registry, registry
    try:
        yield
    finally:
        services.assistant.registry = original


NEW_FINANCE_TOOLS = {"finance__get_billing_status", "finance__get_cash_position", "finance__get_followup_list", "finance__get_payables",
                     "finance__get_bills_due", "finance__get_payment_behaviour", "finance__get_cash_forecast",
                     "finance__get_projected_balance", "finance__get_invoices_issued",
                     "finance__get_open_quotations", "finance__get_ca_pack_link",
                     "alerts__get_active_alerts", "inventory__get_price_changes", "inventory__get_supplier_comparison",
                     "inventory__get_expiring_stock", "admin__get_salary_bill", "admin__get_advances_total", "admin__get_attendance_rate",
                     "admin__get_absences"}  # added after this snapshot (Phases 3.1, 4.5, 5.2, 5.3, 5.4, 6.0, 6.1, 6.2, 6.3, 6.4)


def _without_new_finance_tools(case: dict) -> dict:
    case = json.loads(json.dumps(case, ensure_ascii=False))
    for request in case["requests"]:
        request["tools"] = [t for t in request["tools"] if t["name"] not in NEW_FINANCE_TOOLS]
    return case


def _without_prompts(case: dict) -> dict:
    """Everything except what the model is told about the available modules and tools."""
    case = json.loads(json.dumps(case, ensure_ascii=False))
    for request in case["requests"]:
        request.pop("system")
        request.pop("tools")
    return case


def test_cases_cover_the_required_scenarios():
    assert len(CASES) >= 15
    modes = {c[4] for c in CASES}
    assert modes == {"offline", "ai"}


@pytest.mark.slow
def test_finance_only_behaviour_and_prompts_are_byte_identical(services):
    """With only Finance registered, every case is identical to the snapshot, system prompts included. The only
    difference allowed is that the newer Finance tool(s) are also offered to the model."""
    with finance_only(services):
        current = _record(services)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps({k: _without_new_finance_tools(v) for k, v in current.items()}, ensure_ascii=False,
                                       indent=1, sort_keys=True) + "\n", encoding="utf-8")  # fmt: skip
        pytest.skip("Baseline re-recorded")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of baseline questions changed"
    for case_id in expected:
        got = _without_new_finance_tools(current[case_id])
        assert got == expected[case_id], f"Assistant behaviour changed for case {case_id!r}"
        for request in current[case_id]["requests"]:
            if request["tools"]:  # the planning request offers exactly the old tools plus the new ones
                assert {t["name"] for t in request["tools"]} - NEW_FINANCE_TOOLS == {t["name"] for t in expected[case_id]["requests"][0]["tools"]}


@pytest.mark.slow
def test_with_every_module_registered_existing_answers_are_unchanged(services):
    """With Sales and the bridge registered as well, every existing case keeps its label, planner route, tools,
    arguments, figures, rows, answer text and grounding. Only the system prompts and offered tool lists differ."""
    current = _record(services)
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for case_id in expected:
        assert _without_prompts(current[case_id]) == _without_prompts(expected[case_id]), f"Case {case_id!r} changed"


def _whole_rupees(text: str) -> str:
    """'₹26,649.50' -> '₹26,650': money as shown before the display rule (one precision per view), rounded half up."""
    from decimal import ROUND_HALF_UP, Decimal

    from forqen.models.money import group_indian

    def whole(m: re.Match) -> str:
        rupees = Decimal(m.group(1).replace(",", "") + m.group(2)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return "₹" + group_indian(str(rupees))

    return re.sub(r"₹(\d{1,3}(?:,\d{2,3})*)(\.\d{2})", whole, text)


def _without_compare_tool(case: dict) -> dict:
    """Undo later, deliberate changes for the historical comparison: the finance__compare_periods tool definition
    (period_a/period_b) and the answer prompt's figure rule (copy every figure exactly; 14 Oct 2026)."""
    from forqen.assistant.core.assistant import ANSWER_PROMPT

    old_rule = "   Copy amounts exactly as written (₹ with Indian digit grouping).\n"
    start = ANSWER_PROMPT.index("   Copy every figure exactly")
    new_rule = ANSWER_PROMPT[start:ANSWER_PROMPT.index("2. Always say", start)]
    requests = [{**r, "tools": [t for t in r.get("tools", []) if t["name"] != "finance__compare_periods"],
                 "system": r.get("system", "").replace(new_rule, old_rule)} for r in case.get("requests", [])]  # fmt: skip
    return {**case, "requests": requests}


_FIGURE = re.compile(r"[−+-]?₹?\d[\d,]*(?:\.\d+)?%?×?")
# Phase 4.1 regenerated Traders' demo Finance figures (stock purchases from the inventory simulation). The figures
# changed, and the September pre-Diwali stock build-up adds one rule-based insight; nothing else in the wording did.
_PHASE41_INSIGHT = "Expenses rose # in Sep #"
_LOSS_MONTHS = re.compile(r"(Expenses were higher than revenue in: )[^.\\\"]*")


def _phase41_neutral(text: str) -> list[str]:
    """Lines with every figure masked, in any order, without the one insight added by Phase 4.1's figures (its
    observation, and one basis and one kind line for each time it appears, in the results and inside the prompt), and
    with the list of loss months masked (which months made a loss follows from the regenerated figures)."""
    lines = Counter()
    for line in text.replace("\\n", "\n").splitlines():
        masked = _LOSS_MONTHS.sub(r"\1<months>", _FIGURE.sub("#", line)).strip()
        if masked and masked not in ("{", "},", "}"):
            lines[masked] += 1
    for observation in [line for line in lines if _PHASE41_INSIGHT in line]:
        escaped = observation.startswith("\\")
        q = '\\"' if escaped else '"'
        for part in (f"{q}basis{q}: {q}Sep #: # vs Aug #: # (#).{q}" + ("" if escaped else ","), f"{q}kind{q}: {q}warning{q},"):
            lines[part] -= lines[observation]
        del lines[observation]
    return sorted((+lines).elements())


def test_shared_redactor_changed_only_label_letters_in_two_cases():
    """Phase 3.1: one redactor per answer (instead of one per tool) re-lettered customer labels in exactly two
    recorded cases. Everything else in those cases is unchanged, apart from later, deliberate changes that are
    undone here: money shown with paise under the display rule (rounded back to whole rupees), the
    finance__compare_periods tool definition, which gained period_a/period_b (left out of both sides), and Phase 4.1's
    regenerated Traders figures with the one insight they add (figures and loss months masked, that insight left out)."""
    before = json.loads((SNAPSHOT.parent / "labels_before_shared_redactor.json").read_text(encoding="utf-8"))
    current = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(before) == ["ai-duplicate-and-cap", "ai-kitchen-receivables-unusual"]
    label = re.compile(r"\b(Customer|Party|Supplier) [A-Z]\d*\b")
    for case_id, old in before.items():
        new = current[case_id]
        assert old != new
        old_text = label.sub(r"\1 ?", json.dumps(_without_compare_tool(old), ensure_ascii=False, sort_keys=True, indent=1))
        new_text = label.sub(r"\1 ?", _whole_rupees(json.dumps(_without_compare_tool(new), ensure_ascii=False, sort_keys=True, indent=1)))
        if case_id == "ai-kitchen-receivables-unusual":  # Kitchen's figures did not change: still compared exactly
            assert old_text == new_text
        else:
            assert _phase41_neutral(old_text) == _phase41_neutral(new_text)
        letters = {m.group(0).split()[-1] for m in label.finditer(json.dumps(new, ensure_ascii=False))}
        names = {m.group(0) for m in label.finditer(json.dumps(new, ensure_ascii=False))}
        assert len(letters) == len(names)  # no two different labels share a letter any more (e.g. "Customer A" / "Party A")


# ----------------------------------------------------------------- Sales and cross-module cases (Phase 3.1)

SALES_SNAPSHOT = SNAPSHOT.parent / "assistant_baseline_sales.json"
M = {"period": "last_month"}
SALES_CASES = [
    # --- Sales without AI: the deterministic router chooses the tools
    ("off-s-top-products-traders", "traders", "asha", "Which products sold best last month?", "offline", None, {}),
    ("off-s-lapsed-traders", "traders", "asha", "Which customers stopped buying?", "offline", None, {}),
    ("off-s-busiest-kitchen", "kitchen", "asha", "Which days are busiest?", "offline", None, {}),
    ("off-s-channels-kitchen", "kitchen", "asha", "Show sales by channel last month", "offline", None, {}),
    ("off-s-orders-kitchen", "kitchen", "asha", "How many orders did we get last month?", "offline", None, {}),
    ("off-s-top-customers-kitchen", "kitchen", "asha", "Who are my top customers?", "offline", None, {}),
    ("off-s-empty-newshop", "newshop", "asha", "Which products sold best last month?", "offline", None, {}),
    ("off-s-viewer-weekends", "kitchen", "meera", "What do we sell on weekends?", "offline", None, {}),
    # --- Sales with the (fake) AI choosing the tools
    ("ai-s-summary-traders", "traders", "asha", "How were sales last month?", "ai", [("get_sales_summary", M)], {}),
    ("ai-s-trend-daily-kitchen", "kitchen", "asha", "Daily sales last month?", "ai",
     [("get_sales_trend", {"period": "last_month", "granularity": "day"})], {}),
    ("ai-s-top-products-qty-kitchen", "kitchen", "asha", "What did we sell most of last month?", "ai",
     [("get_top_products", {"period": "last_month", "rank_by": "quantity", "limit": 5})], {}),
    ("ai-s-top-customers-traders", "traders", "asha", "Who are my best customers?", "ai",
     [("get_top_customers", {"period": "all", "limit": 5})], {}),
    ("ai-s-top-customers-shared", "traders", "asha", "Who are my best customers?", "ai",
     [("get_top_customers", {"period": "all", "limit": 5})], {"share": True}),
    ("ai-s-lapsed-traders", "traders", "asha", "Which customers stopped buying?", "ai", [("get_lapsed_customers", {})], {}),
    ("ai-s-compare-traders", "traders", "asha", "Compare sales last month with the last 3 months", "ai",
     [("sales.compare_periods", {"period_a": "last_month", "period_b": "last_3_months"})], {}),
    # "compare the last 3 months with the 3 months before": Jul–Sep 2026 against Apr–Jun 2026, never all dates
    ("off-compare-3-months-traders", "traders", "asha", "Compare the last 3 months with the 3 months before", "offline", None, {}),
    ("ai-compare-3-months-kitchen", "kitchen", "asha", "Compare the last 3 months with the 3 months before", "ai",
     [("sales.compare_periods", {"period_a": "last_3_months", "period_b": "previous_period"}),
      ("finance.compare_periods", {"period_a": "last_3_months"})], {}),
    ("ai-compare-3-months-wrong-argument", "traders", "asha", "Compare the last 3 months with the 3 months before", "ai",
     [("sales.compare_periods", {"period": "last_3_months"})], {}),
    ("ai-s-product-kitchen", "kitchen", "asha", "How is the veg thali doing?", "ai",
     [("get_product_performance", {"product": "veg thali", "period": "all"})], {}),
    ("ai-s-product-missing-traders", "traders", "asha", "How are 1400 mm fans selling?", "ai",
     [("get_product_performance", {"product": "Ceiling fan 1400 mm"})], {}),
    ("ai-s-weekday-kitchen", "kitchen", "meera", "What sells on weekends?", "ai", [("get_sales_by_weekday", M)], {}),
    ("ai-s-channel-traders", "traders", "asha", "Which channels bring orders?", "ai", [("get_sales_by_channel", {"period": "all"})], {}),
    ("ai-s-empty-newshop", "newshop", "asha", "How are sales?", "ai", [("get_sales_summary", M), ("get_top_products", M)], {}),
    # --- across modules
    ("x-bridge-traders-offline", "traders", "asha", "Why are my sales higher than revenue received?", "offline", None, {}),
    ("x-bridge-kitchen-ai", "kitchen", "asha", "Why is sales booked different from money received last month?", "ai",
     [("insights.explain_booked_vs_received", M)], {}),
    ("x-derived-auto-traders", "traders", "asha", "Are my sales higher than revenue last month?", "ai",
     [("get_sales_summary", M), ("get_financial_summary", M)], {}),
    ("x-derived-explicit-kitchen", "kitchen", "asha", "Put sales booked next to revenue for last month", "ai",
     [("get_sales_summary", M), ("get_financial_summary", M),
      ("core.compare_figures", {"pairs": [{"a": "sales.get_sales_summary:Sales booked", "b": "finance.get_financial_summary:Revenue"}]})], {}),
    ("x-derived-refused-all-dates", "traders", "asha", "Is sales booked higher than revenue overall?", "ai",
     [("get_sales_summary", {"period": "all"}), ("get_financial_summary", {"period": "all"})], {}),
    ("x-labels-across-modules", "traders", "asha", "Who owes me and who stopped buying?", "ai",
     [("get_receivables", {}), ("get_lapsed_customers", {})], {}),
    ("x-bridge-newshop-offline", "newshop", "asha", "Why are my sales higher than revenue received?", "offline", None, {}),
    ("x-bridge-invented", "traders", "asha", "Why are sales and revenue different last month?", "ai",
     [("insights.explain_booked_vs_received", M)], {"invent": True}),
    # The answer prompt tells the model to copy every figure exactly, never rounding or converting to lakh/crore. A
    # model that rounds anyway is checked at the precision it wrote: Traders' September revenue ₹7,34,793 written as
    # "₹7.3 lakh" is true to a tenth of a lakh and accepted; "₹7.4 lakh" is wrong at that precision and rejected (the
    # user sees the verified figures, and the rejected text only in the answer details).
    ("ai-rounded-to-lakh-accepted", "traders", "asha", "How much revenue did I make last month?", "ai",
     [("finance.get_financial_summary", M)], {"answer": "Revenue last month was about ₹7.3 lakh."}),
    ("ai-wrong-lakh-rejected", "traders", "asha", "How much revenue did I make last month?", "ai",
     [("finance.get_financial_summary", M)], {"answer": "Revenue last month was about ₹7.4 lakh."}),
    ("ai-exact-figures-shown", "traders", "asha", "How much revenue did I make last month?", "ai",
     [("finance.get_financial_summary", M)], {"answer": "Revenue last month was ₹7,34,793.00."}),
]


def test_sales_and_cross_module_cases_cover_what_was_asked():
    sales = [c for c in SALES_CASES if not c[0].startswith("x-")]
    cross = [c for c in SALES_CASES if c[0].startswith("x-")]
    assert len(sales) >= 15 and len(cross) >= 5
    assert {c[1] for c in SALES_CASES} == {"traders", "kitchen", "newshop"} and {c[4] for c in SALES_CASES} == {"offline", "ai"}


@pytest.mark.slow
def test_sales_and_cross_module_behaviour_matches_its_baseline(services):
    current = _record(services, SALES_CASES)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        SALES_SNAPSHOT.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("Sales baseline re-recorded")
    expected = json.loads(SALES_SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of Sales baseline questions changed"
    for case_id in expected:
        assert json.loads(json.dumps(current[case_id], ensure_ascii=False)) == expected[case_id], f"Case {case_id!r} changed"


# ----------------------------------------------------------------- template answers (Phase 3.2)

TEMPLATE_SNAPSHOT = SNAPSHOT.parent / "assistant_baseline_templates.json"
T = {"templates": True}
OWED = ("As of 9 October 2026, customers owe you ₹15,37,166.50 on 20 open invoices. 12 of them are past the due date, "
        "together ₹6,43,699.00. The longest overdue:\n- INV-DT-403 from Sai Builders & Developers: ₹56,864.00 still due, "
        "339 days overdue")  # a template answer, with a real customer name  # fmt: skip
TEMPLATE_CASES = [
    ("t-performance-default", "traders", "asha", "Analyse my financial performance.", "offline", None, T),
    ("t-performance-home-period", "traders", "asha", "Analyse my financial performance.", "offline", None,
     {**T, "default_period": "last_3_months"}),
    ("t-performance-fy-kitchen", "kitchen", "asha", "How is my business doing this financial year?", "offline", None, T),
    ("t-revenue-expenses", "traders", "asha", "Explain my revenue and expenses.", "offline", None, T),
    ("t-profit-this-month-kitchen", "kitchen", "asha", "What was my profit this month?", "offline", None, T),
    ("t-top-expenses-3m", "traders", "asha", "What are my top expenses in the last 3 months?", "offline", None, T),
    ("t-expense-increase", "traders", "asha", "Why did my expenses go up?", "offline", None, T),
    ("t-expense-increase-kitchen-3m", "kitchen", "asha", "Why did expenses increase in the last 3 months?", "offline", None, T),
    ("t-receivables", "traders", "asha", "Review my outstanding invoices.", "offline", None, T),
    ("t-who-owes-kitchen", "kitchen", "asha", "Who owes me money?", "offline", None, T),
    ("t-unusual", "traders", "asha", "Identify unusual transactions.", "offline", None, T),
    ("t-unusual-all-time", "traders", "asha", "Any unusual transactions of all time?", "offline", None, T),
    ("t-trend-fy", "traders", "asha", "Show my monthly trend this financial year", "offline", None, T),
    ("t-coverage", "traders", "asha", "What data do you have about my business?", "offline", None, T),
    ("t-best-products", "traders", "asha", "Which products sold best last month?", "offline", None, T),
    ("t-best-products-kitchen", "kitchen", "asha", "What are my top selling products this month?", "offline", None, T),
    ("t-lapsed", "traders", "asha", "Which customers stopped buying?", "offline", None, T),
    ("t-busiest-kitchen", "kitchen", "asha", "Which days are busiest?", "offline", None, T),
    ("t-sales-summary", "traders", "asha", "How were sales last month?", "offline", None, T),
    ("t-top-customers-too-few-kitchen", "kitchen", "asha", "Who are my top customers?", "offline", None, T),
    ("t-channels-kitchen", "kitchen", "asha", "Which channel brings most of our orders?", "offline", None, T),
    ("t-booked-vs-received", "traders", "asha", "Why are my sales higher than revenue received?", "offline", None, T),
    ("t-newshop-sales", "newshop", "asha", "How were sales last month?", "offline", None, T),
    ("t-newshop-performance", "newshop", "asha", "Analyse my financial performance.", "offline", None, T),
    ("t-near-miss-to-ai", "traders", "asha", "Which products sold best on weekends last month?", "ai",
     [("get_top_products", {"period": "last_month"})], T),
    # An AI follow-up after a template answer that showed a real customer name: the name is replaced in the history
    # with the same label the tool results of that request use, and nothing raw is sent.
    ("t-history-redacted-follow-up", "traders", "asha", "Why is that customer so late?", "ai", [("get_receivables", {})],
     {**T, "history": [("user", "Review my outstanding invoices."), ("assistant", OWED)]}),
]


@pytest.mark.slow
def test_template_answers_match_their_baseline(services):
    current = _record(services, TEMPLATE_CASES)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        TEMPLATE_SNAPSHOT.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("Template baseline re-recorded")
    expected = json.loads(TEMPLATE_SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of template baseline questions changed"
    for case_id in expected:
        assert json.loads(json.dumps(current[case_id], ensure_ascii=False)) == expected[case_id], f"Case {case_id!r} changed"


def test_the_recorded_template_answers_are_labelled_as_forqens_and_the_follow_up_sends_no_raw_name(services):
    recorded = json.loads(TEMPLATE_SNAPSHOT.read_text(encoding="utf-8"))
    templates = {k: v for k, v in recorded.items() if v["mode"] == "template"}
    assert len(templates) >= 23 and all(v["requests"] == [] for v in templates.values())  # no AI request at all
    assert recorded["t-near-miss-to-ai"]["mode"] == "ai"
    sent = json.dumps(recorded["t-history-redacted-follow-up"]["requests"], ensure_ascii=False)
    assert "Sai Builders" not in sent and "INV-DT-403 from Party A" in sent


# ----------------------------------------------------------------- Inventory and Finance + Inventory cases (Phase 4.2)

INVENTORY_SNAPSHOT = SNAPSHOT.parent / "assistant_baseline_inventory.json"
INVENTORY_CASES = [
    # --- template answers (no AI)
    ("t-i-low-traders", "traders", "asha", "What is running low?", "offline", None, T),
    ("t-i-reorder-kitchen", "kitchen", "asha", "What should I reorder?", "offline", None, T),
    ("t-i-dead-stock-traders", "traders", "asha", "Do I have dead stock?", "offline", None, T),
    ("t-i-not-selling-kitchen", "kitchen", "asha", "What isn't selling?", "offline", None, T),
    ("t-i-stock-value-traders", "traders", "asha", "What is my stock worth?", "offline", None, T),
    ("t-i-stock-value-newshop", "newshop", "asha", "How much stock do I have?", "offline", None, T),
    ("t-i-bought-kitchen", "kitchen", "asha", "How much did I buy last month?", "offline", None, T),
    ("t-i-usage-last-week-kitchen", "kitchen", "asha", "What did we use most last week?", "offline", None, T),
    ("t-i-missing-3m-traders", "traders", "asha", "Is any stock missing in the last 3 months?", "offline", None, T),
    # --- without AI: the deterministic router
    ("off-i-stock-traders", "traders", "asha", "Tell me about my inventory", "offline", None, {}),
    ("off-i-viewer-low-kitchen", "kitchen", "meera", "Anything running low on stock?", "offline", None, {}),
    # --- with the (fake) AI choosing the tools
    ("ai-i-product-traders", "traders", "asha", "How many LED panels are left?", "ai",
     [("get_product_stock", {"product": "LED panel 12W"})], {}),
    ("ai-i-usage-kitchen", "kitchen", "asha", "Which ingredients did we use most in the last 3 months?", "ai",
     [("get_usage", {"period": "last_3_months"})], {}),
    ("ai-i-suppliers-traders", "traders", "asha", "Who did we buy stock from last month?", "ai", [("get_purchases_summary", M)], {}),
    ("ai-i-suppliers-shared-traders", "traders", "asha", "Who did we buy stock from last month?", "ai",
     [("get_purchases_summary", M)], {"share": True}),
    ("ai-i-variances-traders", "traders", "asha", "Any stock count differences this financial year?", "ai",
     [("get_count_variances", {"period": "this_financial_year"})], {}),
    ("ai-i-stock-at-a-past-date-traders", "traders", "asha", "What was my stock worth at the end of August?", "ai",
     [("get_stock_summary", {"as_of": "2026-08-31"})], {}),
    ("ai-i-invented-traders", "traders", "asha", "What is my stock worth?", "ai", [("get_stock_summary", {})], {"invent": True}),
    ("ai-i-empty-newshop", "newshop", "asha", "What is running low on stock?", "ai", [("get_low_stock", {})], {}),
    # --- Finance and Inventory together
    ("x-i-loss-template-traders", "traders", "asha", "Why did I make a loss in September?", "offline", None, T),
    ("x-i-loss-template-declined-kitchen", "kitchen", "asha", "Why did I make a loss in August?", "offline", None, T),
    ("x-i-loss-ai-traders", "traders", "asha", "How much of last month's loss is stock?", "ai",
     [("profitstock.explain_loss_with_stock", M)], {}),
    ("x-i-loss-refused-kitchen", "kitchen", "asha", "Why did I make a loss last month?", "ai",
     [("profitstock.explain_loss_with_stock", M)], {}),
    ("x-i-spend-on-stock-traders", "traders", "asha", "How much did I spend on stock purchases last month?", "ai",
     [("finance.get_expense_breakdown", M), ("inventory.get_purchases_summary", M)], {}),
    ("x-i-loss-offline-traders", "traders", "asha", "Did the stock build-up cause my loss last month?", "offline", None, {}),
]


def test_inventory_and_cross_module_cases_cover_what_was_asked():
    inventory = [c for c in INVENTORY_CASES if not c[0].startswith("x-")]
    cross = [c for c in INVENTORY_CASES if c[0].startswith("x-")]
    assert len(inventory) >= 15 and len(cross) >= 5
    assert {c[1] for c in INVENTORY_CASES} == {"traders", "kitchen", "newshop"}


@pytest.mark.slow
def test_inventory_and_cross_module_behaviour_matches_its_baseline(services):
    current = _record(services, INVENTORY_CASES)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        INVENTORY_SNAPSHOT.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("Inventory baseline re-recorded")
    expected = json.loads(INVENTORY_SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of Inventory baseline questions changed"
    for case_id in expected:
        assert json.loads(json.dumps(current[case_id], ensure_ascii=False)) == expected[case_id], f"Case {case_id!r} changed"


def test_the_recorded_inventory_answers_behave_as_intended(services):
    recorded = json.loads(INVENTORY_SNAPSHOT.read_text(encoding="utf-8"))
    templates = [k for k in recorded if k.startswith(("t-i-", "x-i-loss-template-traders"))]
    assert all(recorded[k]["mode"] == "template" and recorded[k]["requests"] == [] for k in templates)
    assert recorded["x-i-loss-template-declined-kitchen"]["mode"] == "offline"  # declined: the normal path answered
    assert recorded["ai-i-invented-traders"]["mode"] == "ai_rejected"
    assert "Supplier A" in json.dumps(recorded["ai-i-suppliers-traders"]["requests"], ensure_ascii=False)
    sent = json.dumps(recorded["ai-i-suppliers-traders"]["requests"], ensure_ascii=False)
    assert "Rajhans Lighting" not in sent  # supplier names are redacted unless the user shares them
    assert "Rajhans Lighting" in json.dumps(recorded["ai-i-suppliers-shared-traders"]["requests"], ensure_ascii=False)
    refused = recorded["x-i-loss-refused-kitchen"]["results"][0]
    assert refused["facts"] == [] and "no loss" in refused["error"]


# ----------------------------------------------------------------- Admin cases (Phase 4.3)

ADMIN_SNAPSHOT = SNAPSHOT.parent / "assistant_baseline_admin.json"
OVERDUE_TEXT = ("As of 9 October 2026, 3 tasks are overdue, the oldest by 6 days:\n- Follow up overdue invoices with Patil "
                "Construction (Ramesh Kulkarni): due Sat 03 Oct, 6 days overdue · high priority · Customer: Patil Construction Co.")  # fmt: skip
ADMIN_CASES = [
    # --- template answers (no AI): full titles and real names, shown locally
    ("t-a-due-today-traders", "traders", "asha", "What is due today?", "offline", None, T),
    ("t-a-overdue-kitchen", "kitchen", "asha", "What tasks are overdue?", "offline", None, T),
    ("t-a-this-week-traders", "traders", "asha", "What do I need to do this week?", "offline", None, T),
    ("t-a-reminders-kitchen", "kitchen", "asha", "Which reminders are coming up?", "offline", None, T),
    ("t-a-most-open-traders", "traders", "asha", "Who has the most open tasks?", "offline", None, T),
    ("t-a-viewer-due-today-kitchen", "kitchen", "meera", "What is due today?", "offline", None, T),
    ("t-a-newshop-overdue", "newshop", "asha", "What tasks are overdue?", "offline", None, T),
    # --- without AI: the deterministic router
    ("off-a-staff-traders", "traders", "asha", "Tell me about my staff", "offline", None, {}),
    ("off-a-renewals-kitchen", "kitchen", "asha", "When is the licence renewal?", "offline", None, {}),
    # --- with the (fake) AI: counts, dates and labels only, never a title or a note
    ("ai-a-overdue-traders", "traders", "asha", "Which tasks are late and who owns them?", "ai", [("get_overdue_tasks", {})], {}),
    ("ai-a-overdue-shared-traders", "traders", "asha", "Which tasks are late and who owns them?", "ai", [("get_overdue_tasks", {})],
     {"share": True}),
    ("ai-a-reminders-kitchen", "kitchen", "asha", "What reminders are due this month?", "ai", [("get_upcoming_reminders", {"days": 30})], {}),
    ("ai-a-staff-kitchen", "kitchen", "asha", "How big is my team?", "ai", [("get_staff_summary", {})], {}),
    ("ai-a-invented-traders", "traders", "asha", "How many tasks are open?", "ai", [("get_tasks_summary", {})], {"invent": True}),
    # An AI follow-up after a template answer that showed task titles: they are replaced in the history.
    ("ai-a-history-titles-hidden", "traders", "asha", "Who should chase the oldest one?", "ai", [("get_overdue_tasks", {})],
     {"history": [("user", "What tasks are overdue?"), ("assistant", OVERDUE_TEXT)]}),
]


def test_admin_cases_cover_what_was_asked():
    assert len(ADMIN_CASES) >= 12 and {c[1] for c in ADMIN_CASES} == {"traders", "kitchen", "newshop"}


@pytest.mark.slow
def test_admin_behaviour_matches_its_baseline(services):
    current = _record(services, ADMIN_CASES)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        ADMIN_SNAPSHOT.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("Admin baseline re-recorded")
    expected = json.loads(ADMIN_SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of Admin baseline questions changed"
    for case_id in expected:
        assert json.loads(json.dumps(current[case_id], ensure_ascii=False)) == expected[case_id], f"Case {case_id!r} changed"


def test_the_recorded_admin_ai_requests_never_contain_a_title_or_a_note(services):
    recorded = json.loads(ADMIN_SNAPSHOT.read_text(encoding="utf-8"))
    sent = json.dumps([case["requests"] for case in recorded.values()], ensure_ascii=False)
    owner = services.auth.sign_in("usr_demo_asha")
    for business in ("biz_demo_traders", "biz_demo_kitchen"):
        ctx = services.access.open_business(owner, business)
        texts = [x for t in services.admin.tasks(ctx) for x in (t.title, t.notes) if x]
        texts += [x for r in services.admin.reminders(ctx) for x in (r.title, r.notes) if x]
        assert texts and not [t for t in texts if t in sent]
    assert "[private text not shared]" in json.dumps(recorded["ai-a-history-titles-hidden"]["requests"], ensure_ascii=False)
    assert "Ramesh Kulkarni" not in json.dumps(recorded["ai-a-overdue-traders"]["requests"], ensure_ascii=False)  # redacted
    assert recorded["ai-a-invented-traders"]["mode"] == "ai_rejected"
    assert all(recorded[k]["mode"] == "template" for k in recorded if k.startswith("t-a-"))
