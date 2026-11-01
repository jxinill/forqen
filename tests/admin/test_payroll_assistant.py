"""Payroll and the assistant: tools give totals only, individual pay, advances, reasons and bank details never reach an AI
provider (the leak check blocks them), and the local templates may show names and amounts to those allowed to see them."""

from __future__ import annotations

from datetime import date
from itertools import count

import pytest

from forqen.app_factory import build_services
from forqen.assistant.core import AnswerMode, Redactor
from forqen.assistant.core.contracts import ToolResult
from forqen.assistant.core.templates import match_intent
from forqen.config import Environment, Settings
from forqen.data.repositories import MembershipRepository
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.models.identity import Role
from forqen.modules.admin.models import StaffDraft
from forqen.modules.admin.payroll import AdvanceDraft, AdvancePlan, Attendance, PaySetupDraft, PayType, month_days

TODAY = date(2026, 10, 15)  # a Thursday
_n = count(1)
REASON, DETAILS = "Daughter's hospital bill", "UPI asha.patil@okbank"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("pa") / "p.db", demo_mode=False, sign_ups_per_hour=100000))
    services.finance._clock = lambda: TODAY
    return services


def business(app, people=(("Asha Patil", 31_750_00), ("Bhavesh Rao", 22_250_00))):
    n = next(_n)
    signed = app.accounts.sign_up(f"payai{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Pay AI {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    ctx = app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)
    for i, (name, amount) in enumerate(people):
        staff_id = app.admin.add_staff(ctx, StaffDraft(name, "Helper"))
        app.payroll.save_setup(ctx, PaySetupDraft(staff_id, PayType.MONTHLY, amount, date(2026, 1, 1), (), DETAILS if i == 0 else ""))
        if i == 0:
            app.payroll.add_advance(ctx, AdvanceDraft(staff_id, date(2026, 8, 1), 7_300_00, REASON, AdvancePlan.MONTHLY, 1_100_00))
        for day in month_days("2026-09"):
            app.payroll.mark(ctx, staff_id, day, Attendance.PRESENT)
    app.payroll.finalise(ctx, "2026-09")
    return ctx


def _empty(app):
    n = next(_n)
    signed = app.accounts.sign_up(f"payempty{n}@example.com", "Owner", "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Pay Empty {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    return app.access.open_business(signed.principal, app.access.accessible_businesses(signed.principal)[0][0].id)


def member(app, ctx, role):
    n = next(_n)
    signed = app.accounts.sign_up(f"payai{role.value}{n}@example.com", role.label, "harbour-lantern-91",
                                  business=BusinessProfileInput(f"Other {n}", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    MembershipRepository(app.db).add(signed.principal.user.id, ctx.business.id, role)
    return app.access.open_business(signed.principal, ctx.business.id)


def run(app, ctx, tool, args=None):
    return app.assistant.registry.run(ctx, f"admin.{tool}", args if args is not None else {"period": "last_month"})


TOOLS = ("get_salary_bill", "get_advances_total", "get_attendance_rate", "get_absences")
SECRETS = ("Asha", "Bhavesh", REASON, DETAILS, "₹31,750", "₹22,250", "₹30,650", "₹20,650", "₹7,300", "₹6,200", "₹1,100")


@pytest.mark.parametrize("tool", TOOLS)
def test_what_the_model_receives_has_totals_only(app, tool):
    ctx = business(app, (("Asha Patil", 31_750_00), ("Bhavesh Rao", 22_250_00), ("Chitra Nair", 15_000_00)))
    result = run(app, ctx, tool)
    assert result.rows == ()
    text = str(result.payload()) + result.as_text()
    for secret in SECRETS:
        assert secret not in text, secret
    assert app.assistant.registry.private_leaking_tools(ctx, [result]) == [] and app.assistant.registry.leaking_tools(ctx, [result]) == []


def test_the_salary_bill_is_the_total(app):
    ctx = business(app)
    result = run(app, ctx, "get_salary_bill")
    assert result.fact("Salary bill (net payable)").amount == 31_750_00 + 22_250_00 - 1_100_00
    assert result.fact("People").amount == 2


def test_a_total_of_one_person_is_held_back_from_the_model(app):
    ctx = business(app, (("Asha Patil", 31_750_00),))
    bill, advances = run(app, ctx, "get_salary_bill"), run(app, ctx, "get_advances_total", {})
    assert bill.facts == () and advances.facts == ()
    assert "₹" not in str(bill.payload()) and "₹" not in str(advances.payload())


def test_the_attendance_rate(app):
    ctx = business(app)
    assert run(app, ctx, "get_attendance_rate").fact("Attendance rate").value == "100.0%"
    assert run(app, ctx, "get_attendance_rate", {"period": "this_month"}).missing


@pytest.mark.parametrize("planted", [
    {"rows": ({"staff": "Label A", "pay": "₹31,750"},)},  # any row in a totals-only tool
    {"source": "paid ₹31,750 to a label"},  # an individual's amount anywhere in what the model gets
    {"source": "paid ₹7,300"},  # an advance
    {"missing": (REASON,)},  # a reason
    {"missing": (DETAILS,)},  # bank or UPI details
])  # fmt: skip
def test_the_leak_check_blocks_individual_figures(app, planted):
    ctx = business(app)
    result = ToolResult("admin.get_salary_bill", "Salary bill", **planted)
    assert app.assistant.registry.private_leaking_tools(ctx, [result]) == ["admin.get_salary_bill"]


def test_the_leak_check_blocks_reasons_and_details_from_any_admin_tool(app):
    ctx = business(app)
    assert app.assistant.registry.private_leaking_tools(ctx, [ToolResult("admin.get_staff_summary", "Staff", missing=(DETAILS,))]) == ["admin.get_staff_summary"]


def test_the_leak_check_catches_staff_names(app):
    ctx = business(app)
    result = ToolResult("admin.get_salary_bill", "Salary bill", missing=("Asha Patil",))
    assert app.assistant.registry.leaking_tools(ctx, [result]) == ["admin.get_salary_bill"]


def test_the_check_fails_closed_when_the_amounts_cannot_be_read(app, monkeypatch):
    ctx = business(app)
    monkeypatch.setattr(type(app.assistant.registry), "_amounts_pattern", lambda *a: 1 / 0)
    assert app.assistant.registry.private_leaking_tools(ctx, [ToolResult("admin.get_salary_bill", "Salary bill")]) == ["admin.get_salary_bill"]


def test_individual_amounts_and_reasons_are_removed_from_history(app):
    ctx = business(app)
    history = f"- Asha Patil: ₹31,750 and ₹7,300 for {REASON}. Rent was ₹18,000."
    scrubbed = app.assistant.registry.scrub_private(ctx, history)
    assert "₹31,750" not in scrubbed and "₹7,300" not in scrubbed and REASON not in scrubbed and "₹18,000" in scrubbed


@pytest.mark.parametrize("tool", ["get_salary_bill", "get_advances_total"])
@pytest.mark.parametrize("role", [Role.ADMIN, Role.VIEWER])
def test_money_tools_need_payroll_view(app, tool, role):
    ctx = business(app)
    other = member(app, ctx, role)
    assert f"admin.{tool}" not in {t.name for t in app.assistant.registry.tools_for(other)}
    assert run(app, other, tool, {"period": "last_month"}).facts == ()


def test_attendance_tools_follow_admin_view(app):
    other = member(app, business(app), Role.VIEWER)
    assert {"admin.get_attendance_rate", "admin.get_absences"} <= {t.name for t in app.assistant.registry.tools_for(other)}


def test_payroll_alerts_are_private(app):
    ctx = business(app)
    tool = next(s for m in app.assistant.registry.modules() if m.id == "alerts" for s in m.tools)
    assert "Salaries due" not in str(tool.handler(ctx, {}, Redactor(share=False)).payload())


# ------------------------------------------------------------------ templates


def ask(app, ctx, question):
    return app.assistant.answer(ctx, question)


@pytest.mark.parametrize("question, intent", [
    ("What is the salary bill this month?", "admin.salary_bill"), ("What is the salary bill last month?", "admin.salary_bill"), ("Show my salary bill", "admin.salary_bill"),
    ("Who has advances outstanding?", "admin.advances"), ("Who has an advance outstanding?", "admin.advances"), ("Who was absent this week?", "admin.absent"),
    ("Who was absent last week?", "admin.absent"),
])  # fmt: skip
def test_questions_match_their_intent(app, question, intent):
    found = match_intent(question, app.assistant.registry.modules(), today=TODAY)
    assert found is not None and found.intent.id == intent, question


@pytest.mark.parametrize("question", [
    "What is Asha's salary?", "What is the salary bill of Asha?", "What is the salary bill except Asha?", "Why is the salary bill so high?", "Who has advances outstanding above 5000?",
    "Who has advances outstanding last month?", "Should I give Asha an advance?", "Who was absent?", "Who was absent in the kitchen this week?", "Who was absent most this week?",
    "How much do I pay Asha?", "What is Asha's bank account?",
])  # fmt: skip
def test_near_misses_do_not_match(app, question):
    assert match_intent(question, app.assistant.registry.modules(), today=TODAY) is None, question


def test_the_salary_bill_template_may_show_names_and_says_what_is_not_calculated(app):
    answer = ask(app, business(app), "What is the salary bill last month?")
    assert answer.mode is AnswerMode.TEMPLATE and answer.intent == "admin.salary_bill" and answer.unverified == ()
    assert "₹52,900" in answer.text and "Asha Patil: ₹30,650" in answer.text and "Bhavesh Rao: ₹22,250" in answer.text and "PF, ESI" in answer.text


def test_the_advances_template_shows_balances_but_never_the_reason(app):
    answer = ask(app, business(app), "Who has advances outstanding?")
    assert answer.mode is AnswerMode.TEMPLATE and "Asha Patil: ₹6,200 left of ₹7,300" in answer.text and REASON not in answer.text


def test_the_absence_template_has_no_amounts(app):
    ctx = business(app)
    staff = app.admin.staff(ctx)[0]
    app.payroll.mark(ctx, staff.id, date(2026, 10, 13), Attendance.ABSENT)
    answer = ask(app, ctx, "Who was absent this week?")
    assert answer.mode is AnswerMode.TEMPLATE and staff.name in answer.text and "absent" in answer.text and "₹" not in answer.text


@pytest.mark.parametrize("role", [Role.ADMIN, Role.VIEWER])
def test_admin_view_gets_absences_but_no_money_template(app, role):
    ctx = business(app)
    other = member(app, ctx, role)
    assert ask(app, other, "Who was absent this week?").mode is AnswerMode.TEMPLATE
    for question in ("What is the salary bill last month?", "Who has advances outstanding?"):
        answer = ask(app, other, question)
        assert answer.mode is not AnswerMode.TEMPLATE and "₹" not in answer.text and "Asha" not in answer.text


def test_with_no_payroll_the_templates_say_so(app):
    ctx = _empty(app)
    assert "No pay is set up" in ask(app, ctx, "What is the salary bill last month?").text
    assert "no staff member has an advance" in ask(app, ctx, "Who has advances outstanding?").text
