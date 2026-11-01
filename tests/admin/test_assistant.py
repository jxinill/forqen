"""Admin in the assistant: every tool on Traders, Kitchen and New Shop, the free-text privacy rule (no task or reminder
title or note in any AI request: tool results, conversation history, fail closed), staff names redacted and known to the
leak check, templates and near misses, module scoring and permissions."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest

from forqen.ai.providers import AIReply, ChatMessage, ToolCall
from forqen.assistant.core import AnswerMode, Assistant
from forqen.assistant.core.scoring import select_modules
from forqen.assistant.core.templates import match_intent
from forqen.models.identity import ROLE_PERMISSIONS, Permission, Role

from ..assistant.conftest import ScriptedProvider

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN, NEW_SHOP = "biz_demo_traders", "biz_demo_kitchen", "biz_demo_newshop"
TOOLS = ("get_tasks_summary", "get_overdue_tasks", "get_upcoming_reminders", "get_staff_summary")


@pytest.fixture(scope="module")
def app(demo_services):
    return demo_services  # shared, read-only (tests/conftest.py)


def ctx(app, business=TRADERS, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def run(app, business, tool, args=None, *, share_names=False, user="usr_demo_asha"):
    return app.assistant.registry.run(ctx(app, business, user), f"admin.{tool}", args or {}, share_names=share_names)


def private_texts(app, business):
    c = ctx(app, business)
    texts = [x for t in app.admin.tasks(c) for x in (t.title, t.notes) if x]
    return texts + [x for r in app.admin.reminders(c) for x in (r.title, r.notes) if x]


# ------------------------------------------------------------------ the tools


@pytest.mark.parametrize("business", [TRADERS, KITCHEN])
@pytest.mark.parametrize("tool", TOOLS)
def test_every_tool_runs_with_counts_dates_and_labels_only(app, business, tool):
    result = run(app, business, tool)
    assert not result.error and result.facts and result.source
    sent = result.as_text()
    for text in private_texts(app, business):
        assert text not in sent, (tool, text)  # titles and notes never in what a model receives
    for name in [s.name for s in app.admin.staff(ctx(app, business))]:
        assert name not in sent, (tool, name)  # staff names are redacted
    assert "Records include DEMO DATA, not real figures." in result.missing


@pytest.mark.parametrize("tool", TOOLS)
def test_the_new_shop_has_no_admin_records_and_every_tool_says_so(app, tool):
    result = run(app, NEW_SHOP, tool)
    assert result.facts == () and result.missing == ("No staff, tasks or reminders have been added yet.",)


def test_the_tasks_summary_counts_match_the_service(app):
    from forqen.modules.admin import calculations as calc

    c = ctx(app)
    counts = calc.task_counts(app.admin.tasks(c), TODAY)
    result = run(app, TRADERS, "get_tasks_summary")
    assert result.fact("Open tasks").amount == counts.open and result.fact("Overdue tasks").amount == counts.overdue == 3
    assert result.fact("Tasks due today").amount == counts.due_today == 2
    assert result.fact("Open tasks assigned to you").amount == 1  # the demo task assigned to the member who loaded it
    assert {r["assignee"] for r in result.rows} >= {"Not assigned"} or all(r["assignee"].startswith(("Staff ", "Member ")) for r in result.rows)
    assert all(row["title"] for row in result.local_rows)  # titles exist, for template answers only


def test_overdue_tasks_are_oldest_first_and_reminders_take_a_number_of_days(app):
    late = run(app, TRADERS, "get_overdue_tasks")
    assert [r["days_overdue"] for r in late.rows] == sorted((r["days_overdue"] for r in late.rows), reverse=True)
    assert late.fact("Days overdue (oldest)").amount == 6
    week = run(app, KITCHEN, "get_upcoming_reminders", {"days": 7})
    assert week.period_end == date(2026, 10, 16) and week.rows
    assert "nothing is sent by message or email" in week.calculation
    refused = run(app, KITCHEN, "get_upcoming_reminders", {"days": 400})
    assert refused.facts == () and "0 (today only) to 90" in refused.error


def test_staff_names_are_redacted_and_known_to_the_leak_check(app):
    c = ctx(app)
    redacted = run(app, TRADERS, "get_staff_summary")
    shared = run(app, TRADERS, "get_staff_summary", share_names=True)
    assert all(r["staff"].startswith("Staff ") for r in redacted.rows)
    assert "Ramesh Kulkarni" in shared.as_text()
    assert app.assistant.registry.leaking_tools(c, [redacted]) == []
    assert app.assistant.registry.leaking_tools(c, [shared]) == ["admin.get_staff_summary"]  # the check knows staff names


def test_admin_tools_need_admin_view(app, monkeypatch):
    monkeypatch.setitem(ROLE_PERMISSIONS, Role.VIEWER, ROLE_PERMISSIONS[Role.VIEWER] - {Permission.ADMIN_VIEW})
    viewer = ctx(app, KITCHEN, "usr_demo_meera")
    assert not [t for t in app.assistant.registry.tools_for(viewer) if t.namespace == "admin"]
    result = run(app, KITCHEN, "get_tasks_summary", user="usr_demo_meera")
    assert result.facts == () and "view staff, tasks and reminders" in result.error


# ------------------------------------------------------------------ privacy: titles and notes never reach an AI provider


def _all_tools_plan():
    return [AIReply(tool_calls=tuple(ToolCall(f"admin__{t}", {}) for t in TOOLS)), AIReply("You have some tasks.")]


def test_no_title_or_note_is_in_any_ai_request(app):
    for business in (TRADERS, KITCHEN):
        provider = ScriptedProvider(_all_tools_plan())
        assistant = Assistant(provider, app.assistant.registry, clock=app.finance.today, templates=False)
        answer = assistant.answer(ctx(app, business), "How are we doing on tasks and reminders?", share_names=True)
        assert answer.mode is AnswerMode.AI and len(provider.requests) == 2
        sent = json.dumps([{"system": r["system"], "messages": [m.content for m in r["messages"]]} for r in provider.requests],
                          ensure_ascii=False)  # fmt: skip
        texts = private_texts(app, business)
        assert texts and not [t for t in texts if t in sent], business  # names shared, titles still never sent


def test_titles_in_the_conversation_history_are_replaced_before_sending(app):
    c = ctx(app)
    template = app.assistant.answer(c, "What tasks are overdue?")  # a template answer: real titles, shown locally
    title = "Follow up overdue invoices with Patil Construction"
    assert template.mode is AnswerMode.TEMPLATE and title in template.text
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("admin__get_overdue_tasks", {}),)), AIReply("Ramesh has the oldest.")])
    assistant = Assistant(provider, app.assistant.registry, clock=app.finance.today)
    history = [ChatMessage("user", "What tasks are overdue?"), ChatMessage("assistant", template.text)]
    answer = assistant.answer(c, "Who should I chase first?", history)
    assert answer.mode is AnswerMode.AI
    sent = json.dumps([[m.content for m in r["messages"]] for r in provider.requests], ensure_ascii=False)
    assert title not in sent and "Send September GST invoices to the CA" not in sent
    assert "[private text not shared]" in sent


def test_when_the_private_texts_cannot_be_read_the_history_is_withheld(app, monkeypatch):
    c = ctx(app)
    template = app.assistant.answer(c, "What tasks are overdue?")
    admin = next(m for m in app.assistant.registry.modules() if m.id == "admin")

    def broken(ctx):
        raise RuntimeError("database locked")

    monkeypatch.setattr(app.assistant.registry, "_modules", [replace(admin, private_texts=broken) if m.id == "admin" else m
                                                             for m in app.assistant.registry.modules()])  # fmt: skip
    provider = ScriptedProvider([AIReply("never sent")])
    assistant = Assistant(provider, app.assistant.registry, clock=app.finance.today)
    answer = assistant.answer(c, "Who should I chase first?", [ChatMessage("assistant", template.text)])
    assert provider.requests == [] and answer.mode is AnswerMode.AI_ERROR  # fail closed: nothing was sent


def test_a_title_that_reached_a_tool_payload_would_be_withheld(app, monkeypatch):
    """Companion: the payload check really catches a title, so the privacy rule is not only true by construction."""
    from forqen.modules.admin.assistant_plugin import AdminTools

    original = AdminTools.overdue_tasks

    def leaky(self, ctx, args, names):
        result = original(self, ctx, args, names)
        return replace(result, rows=tuple({**r, "title": l["title"]} for r, l in zip(result.rows, result.local_rows, strict=False)))

    monkeypatch.setattr(AdminTools, "overdue_tasks", leaky)
    from forqen.modules.admin.assistant_plugin import admin_manifest

    registry = app.assistant.registry
    admin = admin_manifest(app.admin, app.payroll)
    monkeypatch.setattr(registry, "_tools", {**registry._tools, **{t.name: (admin, t) for t in admin.tools}})
    provider = ScriptedProvider([AIReply(tool_calls=(ToolCall("admin__get_overdue_tasks", {}),)), AIReply("never sent")])
    answer = Assistant(provider, registry, clock=app.finance.today, templates=False).answer(ctx(app), "Which tasks are late?",
                                                                                            share_names=True)  # fmt: skip
    assert answer.mode is AnswerMode.AI_ERROR and len(provider.requests) == 1  # the planning request only


# ------------------------------------------------------------------ templates


MATCHES = {
    "What is due today?": "admin.due_today",
    "Anything due today?": "admin.due_today",
    "Show me my tasks for today": "admin.due_today",
    "What tasks are overdue?": "admin.overdue_tasks",
    "Which tasks are overdue?": "admin.overdue_tasks",
    "Show our overdue tasks": "admin.overdue_tasks",
    "What do I need to do this week?": "admin.this_week",
    "What is due this week?": "admin.this_week",
    "Show my tasks this week": "admin.this_week",
    "Which reminders are coming up?": "admin.reminders",
    "Any upcoming reminders?": "admin.reminders",
    "Who has the most open tasks?": "admin.most_open_tasks",
    "Which staff member has the most tasks?": "admin.most_open_tasks",
}


@pytest.mark.parametrize(("question", "intent"), MATCHES.items())
def test_admin_questions_match_their_template(app, question, intent):
    found = match_intent(question, app.assistant.registry.modules(), None, TODAY)
    assert found is not None and found.intent.id == intent, question


NEAR_MISSES = [
    "What is due?",  # no day: not "due today"
    "What is due tomorrow?",
    "What was due yesterday?",
    "What is due today for Ramesh?",
    "What tasks are overdue for Ramesh?",
    "Which tasks were overdue last month?",
    "Why are tasks overdue?",
    "What do I need to do next week?",
    "What do I need to do in October?",
    "What did we do last week?",
    "Which reminders are coming up in 2027?",
    "Which reminders did I miss?",
    "Who has the most overdue invoices?",
    "Which invoices are due this week?",
    "Who has the most open tasks except me?",
    "How many staff do we have?",
    "How much did staff wages cost last month?",
    "Is the licence renewal due?",
    "Remind me to pay rent",
    "Add a task to call Patil",
    "What is due today in invoices?",
    "What tasks did Ganesh finish?",
    "Compare tasks this week with last week",
    "What is overdue?",  # invoices or tasks: not a template
    "Who owes me money this week?",
    "Show my tasks only",
    "What do I need to do if Ramesh is on leave?",
    "Is anything due today and tomorrow?",
    "What should I do about my overdue tasks?",
    "Which tasks are high priority?",
]


@pytest.mark.parametrize("question", NEAR_MISSES)
def test_near_misses_go_to_the_normal_path(app, question):
    found = match_intent(question, app.assistant.registry.modules(), None, TODAY)
    assert found is None or not found.intent.id.startswith("admin."), (question, found.intent.id)


def test_there_are_enough_near_misses():
    assert len(NEAR_MISSES) >= 30


@pytest.mark.parametrize("business", [TRADERS, KITCHEN, NEW_SHOP])
@pytest.mark.parametrize("question", ["What is due today?", "What tasks are overdue?", "What do I need to do this week?",
                                      "Which reminders are coming up?", "Who has the most open tasks?"])  # fmt: skip
def test_template_answers_are_verified_and_name_their_date_first(app, business, question):
    answer = app.assistant.answer(ctx(app, business), question)
    assert answer.mode is AnswerMode.TEMPLATE and answer.unverified == () and not answer.is_ai_written, (question, answer.text[:80])
    assert answer.text.startswith(("As of 9 October 2026,", "Today (9 October 2026),", "This week (5 to 11 October 2026"))


def test_template_answers_show_full_titles_and_real_names_locally(app):
    text = app.assistant.answer(ctx(app), "What is due today?").text
    assert text.startswith("Today (9 October 2026), 2 tasks are due and 3 are overdue")
    assert "Count LED panels before the Diwali rush (Ganesh Pawar)" in text
    week = app.assistant.answer(ctx(app, KITCHEN), "What do I need to do this week?").text
    assert "· yours" not in week or "assigned to you" in week


def test_last_week_is_not_a_to_do_question(app):
    answer = app.assistant.answer(ctx(app), "What do I need to do last week?")
    assert answer.mode is not AnswerMode.TEMPLATE  # the template declines


# ------------------------------------------------------------------ scoring


@pytest.mark.parametrize(("question", "expected"), [
    ("Which tasks are overdue?", {"admin", "finance"}),  # "overdue" is also Finance's (invoices); the template answers it
    ("Show the staff directory", {"admin"}),
    ("When is the licence renewal reminder?", {"admin"}),
    ("Tell me about my staff", {"admin"}),
])  # fmt: skip
def test_admin_questions_select_admin(app, question, expected):
    assert select_modules(question, app.assistant.registry.modules()) == expected


OTHER_MODULES = [
    "What was my revenue last month?", "Who owes me money?", "Why did my expenses go up?", "What are my top expenses?",
    "How much did staff wages cost last month?", "Which invoices are overdue?", "What was my profit margin last month?",
    "Which products sold best last month?", "Which customers stopped buying?", "Which days are busiest?",
    "What is my average order value?", "Who are my top customers by sales booked?",
    "What is running low?", "What is my stock worth?", "Is any stock missing?", "How much stock did we buy last month?",
    "Which ingredients did we use most?", "Why are my sales higher than revenue received?",
]  # fmt: skip


@pytest.mark.parametrize("question", OTHER_MODULES)
def test_finance_sales_and_inventory_questions_do_not_pull_in_admin(app, question):
    selected = select_modules(question, app.assistant.registry.modules())
    assert selected is not None and "admin" not in selected, (question, selected)
