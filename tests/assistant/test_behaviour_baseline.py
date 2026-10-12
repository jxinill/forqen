"""Behaviour baseline for the Home assistant.

Runs representative questions through the public entry point (`services.assistant.answer`) and
compares everything observable with a saved snapshot: which tools ran with which arguments,
every figure and row, the grounding result, the answer label, and the exact prompts and tool
definitions sent to the AI provider.

The snapshot was recorded before the assistant was split into a module-agnostic core with plugins.
Only two differences are allowed since then; anything else that changes fails this test:
1. tool-name namespacing (`get_receivables` → `finance.get_receivables` internally /
   `finance__get_receivables` on the wire), which `_normalise` reverses;
2. a privacy fix (Phase 2.0): the overdue-invoice insight used to send the raw customer name to the AI
   with name sharing off. In exactly the cases listed in `PRIVACY_FIXES` that name is now the
   redactor's label.

To re-record deliberately: set FORQEN_UPDATE_BASELINE=1 and run this file.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

import pytest

from forqen.ai.providers import AIProvider, AIReply, ToolCall
from forqen.config import AIProviderName
from forqen.errors import AIProviderError

SNAPSHOT = Path(__file__).parent / "snapshots" / "assistant_baseline.json"
TODAY = date(2026, 10, 9)

# The tool names as they were before namespacing. The only rename the comparison tolerates.
BASE_TOOLS = (
    "get_financial_summary", "compare_periods", "get_expense_breakdown", "get_revenue_breakdown", "get_monthly_trend",
    "get_receivables", "find_unusual_transactions", "get_advertising_performance", "calculate_metric",
    "get_financial_insights", "get_data_coverage", "get_reported_statements",
)  # fmt: skip
# case id → (text in the recorded snapshot, text now). Applied to the expected snapshot before comparing.
PRIVACY_FIXES = {
    case: ("INV-7 (Beta Stores)", "INV-7 (Customer A)")
    for case in ("off-insights", "ai-trend-insights", "ai-duplicate-and-cap")
}
_RENAMED = re.compile(r"\bfinance(?:__|\.)(" + "|".join(BASE_TOOLS) + r")\b")


def _normalise(value):
    if isinstance(value, str):
        return _RENAMED.sub(r"\1", value)
    if isinstance(value, list | tuple):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        return {_normalise(k): _normalise(v) for k, v in value.items()}
    return value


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

    def __init__(self, plan, *, invent: bool = False, fail_at: str = "") -> None:
        self.plan = plan
        self.invent = invent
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
                return next((n for n in offered if n == base or n.endswith("__" + base)), base)

            return AIReply(tool_calls=tuple(ToolCall(wire(base), args) for base, args in self.plan))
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
    ("off-empty-performance", "kitchen", "asha", "How did my business perform last month?", "offline", None, {}),
    ("off-empty-receivables", "kitchen", "meera", "Who owes me money?", "offline", None, {}),
    ("off-empty-viewer-unusual", "kitchen", "meera", "Any unusual transactions this month?", "offline", None, {}),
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
    ("ai-empty-business", "kitchen", "meera", "How did we do last month?", "ai",
     [("get_financial_summary", LAST), ("get_receivables", {})], {}),
    # --- AI failures fall back to verified figures
    ("ai-plan-error", "traders", "asha", "How did my business perform last month?", "ai", [], {"fail_at": "plan"}),
    ("ai-answer-error", "traders", "asha", "Who owes me money?", "ai", [("get_receivables", {})], {"fail_at": "answer"}),
]

BUSINESSES = {"traders": "biz_demo_traders", "kitchen": "biz_demo_kitchen"}
USERS = {"asha": "usr_demo_asha", "meera": "usr_demo_meera"}


@pytest.fixture(scope="module")
def services(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("baseline") / "baseline.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services
        from forqen.modules.finance.documents import samples
        from forqen.modules.finance.documents.review import initial_rows
        from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
        from forqen.modules.finance.models import InvoiceDraft

        svc = build_services()
        svc.finance._clock = lambda: TODAY
        ctx = svc.access.open_business(svc.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
        rows = [
            ("05/07/2026", "Income", "90000", "Sales", "Alpha Retail"), ("06/07/2026", "Expense", "30000", "Rent", "Landlord Co"),
            ("10/07/2026", "Expense", "8000", "Marketing", "Meta"), ("12/07/2026", "Expense", "11000", "Stock", "Wholesaler"),
            ("05/08/2026", "Income", "100000", "Sales", "Alpha Retail"), ("06/08/2026", "Expense", "30000", "Rent", "Landlord Co"),
            ("07/08/2026", "Expense", "10000", "Marketing", "Meta"), ("08/08/2026", "Expense", "12000", "Stock", "Wholesaler"),
            ("20/08/2026", "Income", "45000", "Services", "Beta Stores"),
            ("05/09/2026", "Income", "80000", "Sales", "Alpha Retail"), ("06/09/2026", "Expense", "30000", "Rent", "Landlord Co"),
            ("07/09/2026", "Expense", "25000", "Marketing", "Meta"), ("08/09/2026", "Expense", "12000", "Stock", "Wholesaler"),
            ("09/09/2026", "Owner investment", "50000", "Capital", "Owner"),
            ("15/09/2026", "Expense", "95000", "Equipment repair", "Fixit Services"),
            ("18/09/2026", "Refund to customer", "5000", "Sales", "Beta Stores"),
            ("03/10/2026", "Income", "30000", "Sales", "Gamma Mart"), ("04/10/2026", "Expense", "3000", "Software", "Cloudsoft"),
        ]  # fmt: skip
        data = [{"row": i + 2, "date": d, "type": t, "amount": a, "category": c, "counterparty": cp, "description": f"r{i}"}
                for i, (d, t, a, c, cp) in enumerate(rows)]  # fmt: skip
        report = validate_rows(data, ParseOptions(today=TODAY), svc.finance.existing_records(ctx))
        svc.finance.import_transactions(ctx, build_plan(report, [r["row"] for r in data], source_name="baseline.csv"))
        svc.finance.create_invoice(ctx, InvoiceDraft("INV-7", "Beta Stores", date(2026, 8, 1), date(2026, 9, 1), 20_000_00),
                                   amount_paid_paise=5_000_00)  # fmt: skip
        svc.finance.create_invoice(ctx, InvoiceDraft("INV-8", "Gamma Mart", date(2026, 10, 1), date(2026, 10, 31), 12_500_00))
        statement = samples.bank_statement_csv()
        doc = svc.documents.analyse(ctx, "statement.csv", statement)
        svc.documents.import_approved(ctx, doc, statement, initial_rows(doc), confirmed=True)
        yield svc
    finally:
        mp.undo()


def _result(r) -> dict:
    return {"tool": r.tool, "title": r.title, "period": r.period, "source": r.source, "calculation": r.calculation,
            "facts": [[f.label, f.value, f.kind] for f in r.facts], "rows": [dict(row) for row in r.rows],
            "missing": list(r.missing), "error": r.error}  # fmt: skip


def _run_case(services, case) -> dict:
    from forqen.ai.providers import ChatMessage

    case_id, business, user, question, mode, plan, options = case
    ctx = services.access.open_business(services.auth.sign_in(USERS[user]), BUSINESSES[business])
    history = [ChatMessage(role, text) for role, text in options.get("history", [])]
    original = services.assistant.provider
    fake = None
    if mode == "ai":
        fake = BaselineProvider(plan, invent=options.get("invent", False), fail_at=options.get("fail_at", ""))
        services.assistant.provider = fake
    try:
        answer = services.assistant.answer(ctx, question, history, share_names=options.get("share", False))
    finally:
        services.assistant.provider = original
    return _normalise({
        "question": question, "mode": answer.mode.value, "planned_by": answer.planned_by,
        "provider_label": answer.provider_label, "error": answer.error, "text": answer.text,
        "unverified": list(answer.unverified), "results": [_result(r) for r in answer.results],
        "requests": fake.requests if fake else [],
    })  # fmt: skip


def _record(services) -> dict:
    return {case[0]: _run_case(services, case) for case in CASES}


def test_cases_cover_the_required_scenarios():
    assert len(CASES) >= 15
    modes = {c[4] for c in CASES}
    assert modes == {"offline", "ai"}


def test_assistant_behaviour_matches_the_baseline(services):
    current = _record(services)
    if os.environ.get("FORQEN_UPDATE_BASELINE") == "1":
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("Baseline re-recorded")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(current) == sorted(expected), "The set of baseline questions changed"
    for case_id in expected:
        got = json.loads(json.dumps(current[case_id], ensure_ascii=False))  # same JSON types as the snapshot
        want = expected[case_id]
        if case_id in PRIVACY_FIXES:
            old, new = PRIVACY_FIXES[case_id]
            recorded = json.dumps(want, ensure_ascii=False)
            assert old in recorded, f"{case_id}: the recorded leak is no longer in the snapshot"
            want = json.loads(recorded.replace(old, new))
        assert got == want, f"Assistant behaviour changed for case {case_id!r}"
