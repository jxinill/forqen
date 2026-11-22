"""The assistant question log and feedback: what is stored (names hidden, no task text, no answer text), tools and exact
dates, feedback on every answer path, Owner-only access, tenant isolation, retention, export, business and account
deletion, the one-time notice, and that logging never contacts an AI provider."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from datetime import date

import pytest

from forqen.ai.providers import AIProvider
from forqen.assistant.core import AnswerMode, AssistantAnswer
from forqen.assistant.question_log import NOT_STORED, PATHS, build_entry
from forqen.config import AIProviderName
from forqen.data.question_log import QuestionEntry, QuestionLogRepository
from forqen.errors import NotFoundError, PermissionDeniedError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role

from .manual_entry_harness import click, isolated_app, run_page  # noqa: F401 - isolated_app is an autouse fixture

TODAY = date(2026, 10, 9)
TRADERS, KITCHEN = "biz_demo_traders", "biz_demo_kitchen"


class NoCallsProvider(AIProvider):
    """Counts every request; the log must never make one."""

    name = AIProviderName.GEMINI
    model = "test-model"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, *, system="", tools=(), json_mode=False):
        self.calls += 1
        raise AssertionError("No AI request may be made here.")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """Its own app over demo data (Traders with Admin staff and tasks, Kitchen), AI off, today = 9 Oct 2026."""
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("qlog") / "qlog.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()
        services.finance._clock = lambda: TODAY
        seed_demo_finance(services)
    finally:
        mp.undo()
    return services


def ctx_for(app, business=TRADERS, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def ask(app, ctx, question):
    answer = app.assistant.answer(ctx, question)
    entry_id = app.questions.record(ctx, build_entry(app.assistant, ctx, answer, 42))
    return answer, entry_id


def raw_row(app, entry_id) -> dict:
    with sqlite3.connect(app.settings.database_path) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM question_log WHERE id = ?", (entry_id,)).fetchone())


# ---------------------------------------------------------------------------------------------------- what is stored


def test_customer_supplier_and_staff_names_are_replaced_by_labels(app):
    ctx = ctx_for(app)
    customer = app.parties.customers(ctx)[0].name
    staff = app.admin.staff(ctx)[0].name
    _, entry_id = ask(app, ctx, f"How much did {customer} buy, and what is {staff} working on?")
    stored = raw_row(app, entry_id)["question"]
    assert customer not in stored and staff not in stored
    assert "Party A" in stored and "Party B" in stored  # the shared redactor's labels


def test_task_text_and_ai_answer_text_are_never_stored(app):
    ctx = ctx_for(app)
    task = app.admin.tasks(ctx)[0].title
    _, entry_id = ask(app, ctx, f"Is this done: {task}")
    row = raw_row(app, entry_id)
    assert all(task not in str(value) for value in row.values())
    answer = AssistantAnswer("How are sales?", "ZEBRA-ANSWER-TEXT with figures", AnswerMode.AI, model="test-model")
    entry_id = app.questions.record(ctx, build_entry(app.assistant, ctx, answer, 10))
    assert all("ZEBRA-ANSWER-TEXT" not in str(value) for value in raw_row(app, entry_id).values())


def test_a_question_that_cannot_be_checked_is_not_stored(app, monkeypatch):
    ctx = ctx_for(app)
    monkeypatch.setattr(app.assistant.registry, "redact_names", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    answer = AssistantAnswer("Did Sharma Traders pay?", "x", AnswerMode.OFFLINE)
    assert build_entry(app.assistant, ctx, answer, 5).question == NOT_STORED


def test_tools_arguments_and_the_exact_resolved_dates_are_recorded(app):
    ctx = ctx_for(app)
    answer, entry_id = ask(app, ctx, "How did my business perform last month?")
    entry = ctx.repository(QuestionLogRepository).get(entry_id).entry
    assert [t.tool for t in entry.tools] == [r.tool for r in answer.results] and entry.tools
    for tool, result in zip(entry.tools, answer.results, strict=True):
        assert tool.arguments == {k: v for k, v in result.arguments.items()}
        assert (tool.start, tool.end) == (result.period_start.isoformat() if result.period_start else "",
                                          result.period_end.isoformat() if result.period_end else "")  # fmt: skip
    assert ("2026-09-01", "2026-09-30") in {(t.start, t.end) for t in entry.tools}  # last month, as of 9 Oct 2026
    assert entry.answer_path == PATHS[answer.mode] and entry.latency_ms == 42
    assert entry.leak_check == "not_needed"  # AI is off: nothing was to be sent


@pytest.mark.parametrize("mode", list(AnswerMode))
def test_every_answer_path_is_logged_and_takes_feedback(app, mode):
    ctx = ctx_for(app)
    answer = AssistantAnswer("How are sales?", "text", mode, unverified=("₹9,99,999",) if mode is AnswerMode.AI_REJECTED else (),
                             model="test-model" if mode in (AnswerMode.AI, AnswerMode.AI_GENERAL, AnswerMode.AI_REJECTED) else "")  # fmt: skip
    entry = build_entry(app.assistant, ctx, answer, 7)
    assert entry.answer_path == PATHS[mode]
    assert entry.grounding == {"ai_rejected": "rejected", "ai": "passed", "template": "passed"}.get(PATHS[mode], "not_checked")
    entry_id = app.questions.record(ctx, entry)
    app.questions.feedback(ctx, entry_id, "down", "Wrong period")
    row = raw_row(app, entry_id)
    assert (row["feedback"], row["feedback_reason"]) == ("down", "Wrong period")
    app.questions.feedback(ctx, entry_id, "up")
    assert (raw_row(app, entry_id)["feedback"], raw_row(app, entry_id)["feedback_reason"]) == ("up", "")
    if mode is AnswerMode.AI_REJECTED:
        assert row["failed_figures"] == '["₹9,99,999"]'


def test_logging_never_contacts_an_ai_provider(app):
    from forqen.assistant.core import Assistant

    ctx = ctx_for(app)
    provider = NoCallsProvider()
    assistant = Assistant(provider, app.assistant.registry, clock=app.finance.today)
    for mode in AnswerMode:
        answer = AssistantAnswer("What were sales last month for Alpha?", "t", mode, tools_offered=5)
        app.questions.record(ctx, build_entry(assistant, ctx, answer, 1))
    assert provider.calls == 0


# ---------------------------------------------------------------------------------------------------- access


def test_only_an_owner_sees_the_log(app):
    viewer = ctx_for(app, KITCHEN, "usr_demo_meera")
    with pytest.raises(PermissionDeniedError):
        app.questions.summary(viewer)
    with pytest.raises(PermissionDeniedError):
        app.questions.thumbs_down(viewer)
    owner = ctx_for(app)
    app.questions.record(owner, QuestionEntry("Owner check", "template", "passed", "not_needed", 3))  # its own entry
    assert app.questions.summary(owner).questions >= 1


def test_businesses_never_see_each_others_questions_or_feedback(app):
    traders, kitchen = ctx_for(app), ctx_for(app, KITCHEN)
    entry = QuestionEntry("Traders only question", "template", "passed", "not_needed", 3)
    entry_id = app.questions.record(traders, entry)
    with pytest.raises(NotFoundError):
        app.questions.feedback(kitchen, entry_id, "down", "Other")
    app.questions.feedback(traders, entry_id, "down", "Other")
    assert "Traders only question" not in [q.entry.question for q in app.questions.thumbs_down(kitchen)]
    assert "Traders only question" in [q.entry.question for q in app.questions.thumbs_down(traders)]


def test_feedback_only_on_ones_own_answers(app):
    owner = ctx_for(app)
    entry_id = app.questions.record(owner, QuestionEntry("Asha's question", "template", "passed", "not_needed", 3))
    other = ctx_for(app, TRADERS, "usr_demo_ravi")
    with pytest.raises(NotFoundError):
        app.questions.feedback(other, entry_id, "up")


# ---------------------------------------------------------------------------------------------------- retention, export, deletion


def test_old_entries_are_deleted_after_the_retention_period(app):
    ctx = ctx_for(app)
    old = app.questions.record(ctx, QuestionEntry("an old question", "template", "passed", "not_needed", 3))
    with sqlite3.connect(app.settings.database_path) as conn:
        conn.execute("UPDATE question_log SET created_at = '2025-01-01T00:00:00+00:00' WHERE id = ?", (old,))
    assert app.questions.retention_days == 180
    assert app.questions.purge_expired() >= 1
    with sqlite3.connect(app.settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM question_log WHERE id = ?", (old,)).fetchone()[0] == 0
    old = app.questions.record(ctx, QuestionEntry("another old one", "template", "passed", "not_needed", 3))
    with sqlite3.connect(app.settings.database_path) as conn:
        conn.execute("UPDATE question_log SET created_at = '2025-01-01T00:00:00+00:00' WHERE id = ?", (old,))
    app.questions.record(ctx, QuestionEntry("a new question", "template", "passed", "not_needed", 3))  # clears old ones
    with sqlite3.connect(app.settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM question_log WHERE id = ?", (old,)).fetchone()[0] == 0


def _own_business(app, email):
    profile = BusinessProfileInput("Log Test Stores", "IN", "INR", BusinessType.RETAIL)
    signed = app.accounts.sign_up(email, "Owner", "harbour-lantern-42", business=profile)
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    return signed, ctx


def test_the_log_is_exported_deleted_with_the_business_and_unlinked_from_a_deleted_account(app):
    from forqen.data.repositories import BusinessExportReader
    from forqen.data_control import delete_account, delete_business, export_business

    owner, ctx = _own_business(app, "log.owner@example.com")
    _, code = app.accounts.create_invite(ctx, Role.ACCOUNTANT)
    member = app.accounts.sign_up("log.member@example.com", "Member", "harbour-lantern-43", invite_code=code)
    member_ctx = app.access.open_business(member.principal, ctx.business.id)
    member_entry = app.questions.record(member_ctx, QuestionEntry("Member's question", "template", "passed", "not_needed", 3))
    app.questions.record(ctx, QuestionEntry("Owner's question", "template", "passed", "not_needed", 3))

    with zipfile.ZipFile(io.BytesIO(export_business(app, ctx))) as zf:
        exported = zf.read("question_log.csv").decode("utf-8-sig")
    assert "Owner's question" in exported and "Member's question" in exported

    delete_account(app, member.principal, "harbour-lantern-43")
    row = raw_row(app, member_entry)
    assert row["user_id"] is None and row["question"] == "Member's question"

    delete_business(app, ctx, "Log Test Stores")
    assert ctx.repository(BusinessExportReader).remaining_rows().get("question_log", 0) == 0


# ---------------------------------------------------------------------------------------------------- the pages


def test_the_one_time_notice_is_shown_until_dismissed(tmp_path):
    at = run_page("assistant")
    assert "Questions are saved, with names hidden" in " ".join(m.value for m in at.markdown)
    click(at, "Got it")
    assert "Questions are saved, with names hidden" not in " ".join(m.value for m in at.markdown)
    again = run_page("assistant")
    assert "Questions are saved, with names hidden" not in " ".join(m.value for m in again.markdown)


def test_thumbs_down_with_a_reason_is_saved_for_a_real_answer(tmp_path):
    at = run_page("assistant")
    click(at, "Analyse my financial performance.")
    down = next(b for b in at.button if str(b.key).startswith("fq_fb_down_"))
    down.click().run()
    click(at, "Wrong period")
    assert "Thanks, your feedback was saved." in " ".join(t.value for t in at.toast)
    with sqlite3.connect(tmp_path / "manual.db") as conn:
        assert conn.execute("SELECT feedback, feedback_reason FROM question_log").fetchall() == [("down", "Wrong period")]


def test_assistant_activity_is_shown_to_owners_only():
    owner = run_page("settings_screen:ai")
    assert "Assistant activity" in " ".join(m.value for m in owner.markdown) + str([h.proto for h in owner.get("html")])
    viewer = run_page("settings_screen:ai", user="usr_demo_meera", business=KITCHEN)
    assert "Assistant activity" not in " ".join(m.value for m in viewer.markdown) + str([h.proto for h in viewer.get("html")])
