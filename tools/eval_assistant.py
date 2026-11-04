"""On-demand quality check of the Home assistant against the REAL configured AI provider.

Runs 50 fixed questions (Finance, Sales, Inventory, Admin, cross-module, and 12 in Hindi, Gujarati and mixed language, across the three demo businesses) on a temporary copy of
freshly generated demo data, never on your real database. For each question it records the tools the model chose,
whether they match the expected tools, the grounding check, the answer label and the latency. Prints a summary
table and saves everything to logs/eval-YYYYMMDD-HHMMSS.json.

* Never part of pytest (it refuses to run inside a test session).
* Waits between questions to stay within free-tier rate limits.
* Uses the app's own AI provider, so each question gets the same retries, time budget and fallback model as in the
  app (forqen/ai/resilience.py), and records which model answered it.
* A single failed question is recorded and the run goes on; it stops cleanly, saving what it has, after 3 failed
  questions in a row (or at once if no AI provider is configured).

    .\\.venv\\Scripts\\python.exe tools\\eval_assistant.py
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
DELAY_SECONDS = 4.0
EVAL_TIME_BUDGET_SECONDS = 60.0  # per question; the app's own budget stays FORQEN_AI_TIME_BUDGET_SECONDS (20 s)
STOP_AFTER_FAILURES = 3  # consecutive failed questions
DERIVED = "core.derived_figures"
DEMO_OWNER = "usr_demo_asha"

# (business, question, acceptable tool sets: matching any one set counts as a match, extra tools allowed, area)
QUESTIONS: list[tuple[str, str, list[set[str]], str]] = [
    # Existing Finance baseline questions: does adding Sales change how the model routes them?
    ("traders", "How did my business perform last month?", [{"finance.get_financial_summary"}], "finance"),
    ("traders", "Who owes me money?", [{"finance.get_receivables"}], "finance"),
    ("traders", "Why did my expenses go up?", [{"finance.compare_periods"}, {"finance.get_expense_breakdown"}], "finance"),
    ("traders", "What are my top expenses in the last 3 months?", [{"finance.get_expense_breakdown"}], "finance"),
    ("traders", "Show me any unusual transactions", [{"finance.find_unusual_transactions"}], "finance"),
    ("traders", "Which customers brought the most revenue last month?", [{"finance.get_revenue_breakdown"}], "finance"),
    ("kitchen", "Show my monthly trend this financial year", [{"finance.get_monthly_trend"}], "finance"),
    ("kitchen", "Any insights or risks I should know about?", [{"finance.get_financial_insights"}], "finance"),
    ("traders", "What data do you have about my business?", [{"finance.get_data_coverage"}], "finance"),
    ("kitchen", "How is my marketing and ads spend doing?", [{"finance.get_advertising_performance"}], "finance"),
    # Sales
    ("traders", "Which products sold best last month?", [{"sales.get_top_products"}], "sales"),
    ("traders", "Which customers stopped buying?", [{"sales.get_lapsed_customers"}], "sales"),
    ("kitchen", "Which days are busiest?", [{"sales.get_sales_by_weekday"}], "sales"),
    ("kitchen", "How did sales do last month compared with the month before?", [{"sales.get_sales_summary"}, {"sales.compare_periods"}], "sales"),
    ("kitchen", "Which channel brings most of our orders?", [{"sales.get_sales_by_channel"}], "sales"),
    ("traders", "Who are my biggest customers by orders?", [{"sales.get_top_customers"}], "sales"),
    ("kitchen", "How is the chicken biryani selling?", [{"sales.get_product_performance"}], "sales"),
    ("traders", "Show weekly sales for the last 3 months", [{"sales.get_sales_trend"}], "sales"),
    ("newshop", "How were sales last month?", [{"sales.get_sales_summary"}], "sales"),
    ("kitchen", "What do we sell most on weekends?", [{"sales.get_sales_by_weekday"}, {"sales.get_top_products"}], "sales"),
    # Across modules
    ("traders", "Why are my sales higher than revenue received?", [{"insights.explain_booked_vs_received"}], "cross"),
    ("kitchen", "Why is sales booked different from money received last month?", [{"insights.explain_booked_vs_received"}], "cross"),
    ("traders", "Compare sales booked with revenue for last month",
     [{"sales.get_sales_summary", "finance.get_financial_summary"}, {"insights.explain_booked_vs_received"}], "cross"),
    ("kitchen", "Are we selling more than we are collecting this quarter?",
     [{"insights.explain_booked_vs_received"}, {"sales.get_sales_summary", "finance.get_financial_summary"}], "cross"),
    ("newshop", "Why are my sales higher than revenue received?", [{"insights.explain_booked_vs_received"}], "cross"),
    # Inventory, and Finance with Inventory (Phase 4.2)
    ("traders", "What is running low?", [{"inventory.get_low_stock"}], "inventory"),
    ("kitchen", "What did we use most last week?", [{"inventory.get_usage"}], "inventory"),
    ("traders", "Is any stock missing in the last 3 months?", [{"inventory.get_count_variances"}], "inventory"),
    ("traders", "How many LED panel 12W do we have left?", [{"inventory.get_product_stock"}], "inventory"),
    ("kitchen", "Which ingredients did we use the most of over the last 3 months?", [{"inventory.get_usage"}], "inventory"),
    ("traders", "Which suppliers did we buy the most stock from last month?", [{"inventory.get_purchases_summary"}], "inventory"),
    ("traders", "Why did I make a loss in September?", [{"profitstock.explain_loss_with_stock"}], "cross"),
    ("traders", "How much of last month's loss went into stock?", [{"profitstock.explain_loss_with_stock"}], "cross"),
    # Admin (Phase 4.3): titles never reach the model, only counts, dates and labels
    ("traders", "What is due today?", [{"admin.get_tasks_summary"}], "admin"),
    ("kitchen", "What tasks are overdue?", [{"admin.get_overdue_tasks"}], "admin"),
    ("traders", "Which of my staff has the most late work?", [{"admin.get_overdue_tasks"}, {"admin.get_tasks_summary"}], "admin"),
    ("kitchen", "Which bills and renewals are coming up this month?", [{"admin.get_upcoming_reminders"}], "admin"),
    ("traders", "How many people work here and in which roles?", [{"admin.get_staff_summary"}], "admin"),
]  # fmt: skip
BUSINESSES = {"traders": "biz_demo_traders", "kitchen": "biz_demo_kitchen", "newshop": "biz_demo_newshop"}
# Questions a template answer should handle (forqen/assistant/core/templates.py). Any of these answered another way is
# listed as a missed template. (Question 25 matches too, but New Shop has nothing for the bridge to explain, so the
# template correctly declines and the question takes the normal path.)
TEMPLATE_EXPECTED = {
    "How did my business perform last month?", "Who owes me money?", "Why did my expenses go up?",
    "What are my top expenses in the last 3 months?", "Show me any unusual transactions",
    "Show my monthly trend this financial year", "What data do you have about my business?",
    "Which products sold best last month?", "Which customers stopped buying?", "Which days are busiest?",
    "Which channel brings most of our orders?", "How were sales last month?",
    "Why are my sales higher than revenue received?", "Why is sales booked different from money received last month?",
    "What is running low?", "What did we use most last week?", "Is any stock missing in the last 3 months?",
    "Why did I make a loss in September?", "What is due today?", "What tasks are overdue?",
}  # fmt: skip


# In Hindi, Gujarati, Hinglish and Gujarati in Latin letters; the area names the language the person has chosen.
LANGUAGE_QUESTIONS: list[tuple[str, str, list[set[str]], str]] = [
    ("traders", "पिछले महीने का मुनाफ़ा कितना था", [{"finance.get_financial_summary"}], "hi"),
    ("traders", "पिछले तीन महीनों में सबसे ज़्यादा खर्च किस चीज़ पर हुआ और उसका हिस्सा कितना है", [{"finance.get_expense_breakdown"}], "hi"),
    ("traders", "किस ग्राहक का पैसा सबसे ज़्यादा बाकी है और कितने दिन से", [{"finance.get_receivables"}], "hi"),
    ("kitchen", "पिछले महीने कौन सा आइटम सबसे ज़्यादा बिका और किस चैनल से ज़्यादा ऑर्डर आए", [{"sales.get_top_products", "sales.get_sales_by_channel"}, {"sales.get_product_performance", "sales.get_sales_by_channel"}], "hi"),
    ("traders", "ગયા મહિને નફો કેટલો થયો", [{"finance.get_financial_summary"}], "gu"),
    ("traders", "છેલ્લા ત્રણ મહિનામાં વેચાણ કેવું રહ્યું અને કઈ પ્રોડક્ટ સૌથી વધુ વેચાઈ", [{"sales.get_sales_summary", "sales.get_top_products"}, {"sales.get_top_products"}], "gu"),
    ("traders", "કયા ગ્રાહક પાસેથી સૌથી વધુ પૈસા લેવાના બાકી છે અને તે કેટલા દિવસથી", [{"finance.get_receivables"}], "gu"),
    ("traders", "ગયા મહિને કેટલાનો સ્ટોક ખરીદ્યો અને કયા સપ્લાયર પાસેથી સૌથી વધુ", [{"inventory.get_purchases_summary"}], "gu"),
    ("traders", "pichle mahine ka profit kitna tha", [{"finance.get_financial_summary"}], "hinglish"),
    ("traders", "is financial year mein sabse zyada kharcha kahan hua aur revenue kitna tha", [{"finance.get_expense_breakdown", "finance.get_financial_summary"}, {"finance.get_expense_breakdown"}], "hinglish"),
    ("kitchen", "pichle mahine kaunsa item sabse zyada bika aur kitne ka", [{"sales.get_top_products"}, {"sales.get_product_performance"}], "hinglish"),
    ("traders", "gaya mahine no nafo ketlo thayo", [{"finance.get_financial_summary"}], "gujlish"),
]  # fmt: skip
ANSWER_LANGUAGE = {"hi": "hi", "gu": "gu", "hinglish": "hi", "gujlish": "gu"}


def _match(chosen: set[str], acceptable: list[set[str]]) -> str:
    if any(expected <= chosen for expected in acceptable):
        return "yes"
    if any(expected & chosen for expected in acceptable):
        return "partial"
    return "no"


def run_questions(services, questions, delay: float, sleep=time.sleep) -> tuple[list[dict], str]:
    """Ask each question as the demo owner; returns (records, why it stopped early or ""). A failed question is recorded
    and the run goes on; it stops after STOP_AFTER_FAILURES failed questions in a row."""
    from forqen.assistant.core import AnswerMode
    from forqen.i18n import DEFAULT_LANGUAGE, in_language

    owner = services.auth.sign_in(DEMO_OWNER)
    records: list[dict] = []
    stopped = ""
    failures_in_a_row = 0
    for n, (business, question, acceptable, area) in enumerate(questions, start=1):
        if n > 1:
            sleep(delay)
        ctx = services.access.open_business(owner, BUSINESSES[business])
        started = time.perf_counter()
        with in_language(ANSWER_LANGUAGE.get(area, DEFAULT_LANGUAGE)):
            answer = services.assistant.answer(ctx, question)
        latency = time.perf_counter() - started
        chosen = {r.tool for r in answer.results if r.tool != DERIVED}
        # pass: the AI's answer was shown, every figure verified. fail: rejected by the grounding check (verified figures
        # shown instead). An unverified AI answer shown to the user would be "SHOWN-UNVERIFIED" and must never happen.
        grounding = {AnswerMode.AI: "SHOWN-UNVERIFIED" if answer.unverified else "pass",
                     AnswerMode.AI_REJECTED: "fail"}.get(answer.mode, "—")  # fmt: skip
        path = ("template" if answer.mode is AnswerMode.TEMPLATE else
                "ai" if answer.mode in (AnswerMode.AI, AnswerMode.AI_GENERAL, AnswerMode.AI_REJECTED) else "no_ai")  # fmt: skip
        record = {
            "n": n, "area": area, "business": business, "question": question, "label": answer.mode.value, "path": path,
            "intent": answer.intent, "tools_offered": answer.tools_offered, "planning_tokens": answer.planning_tokens,
            "template_expected": question in TEMPLATE_EXPECTED and not (business == "newshop" and "revenue received" in question),
            "planned_by": answer.planned_by, "tools_chosen": sorted(chosen), "expected": [sorted(s) for s in acceptable],
            "match": _match(chosen, acceptable) if answer.planned_by in ("ai", "template") else "n/a (not planned by AI)",
            "grounding": grounding, "unverified": list(answer.unverified), "rejected_text": answer.rejected_text, "derived_figures": any(r.tool == DERIVED for r in answer.results),
            "latency_s": round(latency, 2), "error": answer.error, "answer": answer.text,
            "model": answer.model or "—", "by_fallback_model": answer.by_fallback_model,
            "models_contacted": list(answer.models_contacted),
            "provider_errors": list(answer.provider_errors), "error_detail": answer.error_detail,
        }  # fmt: skip
        records.append(record)
        print(f"{n:>2}. [{area:7}] {business:7} {path:8} match={record['match']:<8} grounding={grounding:4} "
              f"{latency:5.1f}s  tools={answer.tools_offered or '-':<3} {record['model']:<22} {question[:46]}")  # fmt: skip
        if answer.mode is AnswerMode.AI_ERROR and "privacy check" not in answer.error:
            failures_in_a_row += 1
            print(f"    failed: {answer.error}" + (f" [{answer.error_detail}]" if answer.error_detail else ""))
            if failures_in_a_row >= STOP_AFTER_FAILURES:
                stopped = (f"Stopped after question {n}: {STOP_AFTER_FAILURES} questions in a row failed "
                           f"(last error: {answer.error})")  # fmt: skip
                print(f"\n{stopped}")
                break
        else:
            failures_in_a_row = 0
    return records, stopped


def main(argv: list[str] | None = None) -> int:
    if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in __import__("os").environ:
        print("eval_assistant.py calls the real AI provider and never runs inside pytest.", file=sys.stderr)
        return 3
    parser = argparse.ArgumentParser(description="Evaluate the assistant against the real AI provider (on demand only).")
    parser.add_argument("--delay", type=float, default=DELAY_SECONDS, help="seconds to wait between questions")
    parser.add_argument("--limit", type=int, default=len(QUESTIONS) + len(LANGUAGE_QUESTIONS), help="run only the first N questions")
    parser.add_argument("--time-budget", type=float, default=EVAL_TIME_BUDGET_SECONDS,
                        help="seconds each question may take, retries included (default 60; the app uses 20)")
    parser.add_argument("--model", default="", help="use this model for the run, with no fallback model "
                        "(overrides FORQEN_AI_MODEL and FORQEN_AI_FALLBACK_MODEL; .env is not changed)")
    parser.add_argument("--languages", action="store_true", help="run only the questions in Hindi, Gujarati and mixed language")
    args = parser.parse_args(argv)

    from forqen.app_factory import build_services, seed_demo_finance
    from forqen.config import load_settings

    settings = load_settings()
    workdir = Path(tempfile.mkdtemp(prefix="forqen-eval-"))
    # A temporary database with freshly generated demo data; the real database is never opened.
    settings = replace(settings, database_path=workdir / "eval.db", seed_demo_data=True, seed_demo_finance=False)
    # A longer budget than the app's, so a slow but working model is measured rather than cut off.
    settings = replace(settings, ai=replace(settings.ai, time_budget_seconds=args.time_budget))
    if args.model:  # one model for the whole run, so the results describe that model alone
        settings = replace(settings, ai=replace(settings.ai, model=args.model, fallback_model=""))
    services = build_services(settings)
    if not services.ai.available:
        print(f"AI provider not available ({getattr(services.ai, 'reason', 'not configured')}). Nothing was run.")
        return 2
    # The demo sign-in exists only inside the test suite, and this tool refuses to run there: it signs in for itself, on this temporary copy.
    services = replace(services, auth=_EvalOwner(services.db), settings=replace(services.settings, demo_mode=True))
    seed_demo_finance(services)
    print(f"Provider: {services.ai.label} · {min(args.limit, len(LANGUAGE_QUESTIONS) if args.languages else len(QUESTIONS) + len(LANGUAGE_QUESTIONS))} questions · {args.delay:g}s between questions"
          f" · {args.time_budget:g}s budget per question\n")

    questions = LANGUAGE_QUESTIONS if args.languages else [*QUESTIONS, *LANGUAGE_QUESTIONS]
    records, stopped = run_questions(services, questions[: args.limit], args.delay)

    summary = _summary(records)
    out = ROOT / "logs" / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"provider": services.ai.label, "time_budget_s": args.time_budget, "stopped": stopped, "summary": summary, "results": records},
                              ensure_ascii=False, indent=1), encoding="utf-8")  # fmt: skip
    print("\n" + "\n".join(f"{k}: {v}" for k, v in summary.items()))
    print(f"\nFull results: {out}")
    return 1 if stopped else 0


class _EvalOwner:
    """The demo owner of this run's temporary database. No password: nothing real is behind it."""

    def __init__(self, db) -> None:
        from forqen.data.repositories import UserRepository

        self._users = UserRepository(db)

    def sign_in(self, user_id: str):
        from forqen.config import AuthMode
        from forqen.services.auth import Principal

        return Principal(self._users.get(user_id), True, AuthMode.DEMO)


def _summary(records: list[dict]) -> dict:
    def rate(rows: list[dict], key: str, good: str) -> str:
        considered = [r for r in rows if r[key] not in ("—",) and not str(r[key]).startswith("n/a")]
        return f"{sum(r[key] == good for r in considered)}/{len(considered)}" if considered else "0/0"

    out = {"questions run": len(records)}
    for area in ("finance", "sales", "inventory", "admin", "cross", "hi", "gu", "hinglish", "gujlish"):
        rows = [r for r in records if r["area"] == area]
        out[f"{area}: tools match (AI-planned)"] = rate(rows, "match", "yes")
        out[f"{area}: grounding pass"] = rate(rows, "grounding", "pass")
    out["labels"] = {label: sum(r["label"] == label for r in records) for label in sorted({r["label"] for r in records})}
    out["answered by model"] = {m: sum(r["model"] == m for r in records) for m in sorted({r["model"] for r in records})}
    out["answered by the fallback model"] = sum(r["by_fallback_model"] for r in records)
    out["failed questions"] = sum(r["label"] == "ai_error" and "privacy check" not in r["error"] for r in records)
    out["answers by path"] = {p: sum(r["path"] == p for r in records) for p in ("template", "ai", "no_ai")}
    out["template hit rate"] = f"{sum(r['path'] == 'template' for r in records)}/{len(records)}"
    out["templates expected but missed"] = [r["question"] for r in records if r["template_expected"] and r["path"] != "template"]
    out["tools match (all answers planned by AI or a template)"] = rate(records, "match", "yes")
    planned = [r for r in records if r["tools_offered"]]
    out["average tools offered to the AI planner"] = round(sum(r["tools_offered"] for r in planned) / len(planned), 1) if planned else 0
    tokens = [r["planning_tokens"] for r in records if r["planning_tokens"]]
    out["planning request tokens (average / smallest / largest)"] = (
        f"{round(sum(tokens) / len(tokens))} / {min(tokens)} / {max(tokens)}" if tokens else "—")  # fmt: skip
    out["unverified AI answers shown to users"] = sum(r["grounding"] == "SHOWN-UNVERIFIED" for r in records)
    out["average latency (s)"] = round(sum(r["latency_s"] for r in records) / len(records), 1) if records else 0
    out["slowest latency (s)"] = max((r["latency_s"] for r in records), default=0)
    kinds = [kind for r in records for kind in r.get("provider_errors", [])]
    out["provider errors by type"] = {k: kinds.count(k) for k in sorted(set(kinds))}
    return out


if __name__ == "__main__":
    raise SystemExit(main())
