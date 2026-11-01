"""Admin's template answers: what is due, overdue, this week's tasks, coming reminders and who has the most open tasks.

Template answers run locally (nothing is sent to an AI provider), so they show full task and reminder titles (from the
tools' local rows) and real names. Each names its date first and inserts figures exactly as the tools display them.
"""

from __future__ import annotations

from datetime import date, timedelta

from forqen.assistant.core.contracts import Intent, PeriodUse, TemplateInput
from forqen.models.wording import agree, count_noun

from .payroll import STATUTORY_NOTE

SUMMARY = "admin.get_tasks_summary"
OVERDUE = "admin.get_overdue_tasks"
REMINDERS = "admin.get_upcoming_reminders"
BILL = "admin.get_salary_bill"
ADVANCES = "admin.get_advances_total"
ABSENCES = "admin.get_absences"
LIST = 12
MY = r"(?:my |our |the )?"


def _empty(inp: TemplateInput, tool: str) -> str | None:
    result = inp.result(tool)
    if result.facts:
        return None
    reason = result.missing[0] if result.missing else "Nothing has been added yet."
    return f"{inp.when}, there is nothing to show: {reason}"


def _day(iso: str) -> str:
    return f"{date.fromisoformat(iso):%a %d %b}" if iso else "no due date"


def _task_line(row: dict) -> str:
    who = "" if row["assignee"] == "Not assigned" else f" ({row['assignee']})"
    flag = " · high priority" if row["priority"] == "high" else ""
    late = f", {count_noun(row['days_overdue'], 'day')} overdue" if "days_overdue" in row else ""
    return f"- {row['title']}{who}: due {_day(row['due_date'])}{late}{flag}"


def _reminder_line(row: dict) -> str:
    repeat = "" if row["repeats"] == "Does not repeat" else f" ({row['repeats'].lower()})"
    return f"- {row['title']}: {_day(row['due_date'])}{repeat}" + (" · overdue" if row["status"] == "overdue" else "")


def _demo(inp: TemplateInput, tool: str) -> list[str]:
    notes = [m for m in inp.result(tool).missing if "DEMO DATA" in m]
    return ["", *notes] if notes else []  # a blank line first, so the note does not run into a list above it


def _due_and_late(due: int, late: int, noun: str) -> str:
    """'2 tasks are due and 3 are overdue', '1 reminder is overdue', 'no reminders are due or overdue'."""
    if not due and not late:
        return f"no {noun}s are due or overdue"
    if not late:
        return f"{count_noun(due, noun)} {agree(due, 'is', 'are')} due"
    if not due:
        return f"{count_noun(late, noun)} {agree(late, 'is', 'are')} overdue"
    return f"{count_noun(due, noun)} {agree(due, 'is', 'are')} due and {late} {agree(late, 'is', 'are')} overdue"


# ------------------------------------------------------------------ the answers


def due_today(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    s, r = inp.result(SUMMARY), inp.result(REMINDERS)
    tasks = [row for row in s.local_rows if row["overdue"] or row["due_date"] == s.period_end.isoformat()]
    today_tasks, late_tasks = [t for t in tasks if not t["overdue"]], [t for t in tasks if t["overdue"]]
    reminders = list(r.local_rows)
    if not tasks and not reminders:
        return f"{inp.when}, nothing is due: no tasks or reminders are due today or overdue."
    lines = [f"{inp.when}, {_due_and_late(len(today_tasks), len(late_tasks), 'task')}; "
             f"{_due_and_late(inp.amount(REMINDERS, 'Reminders due today'), inp.amount(REMINDERS, 'Overdue reminders'), 'reminder')}."]  # fmt: skip
    if today_tasks:
        lines += ["", "Tasks due today:"] + [_task_line(t) for t in today_tasks[:LIST]]
    if late_tasks:
        lines += ["", "Overdue tasks:"] + [_task_line(t) for t in late_tasks[:LIST]]
    if reminders:
        lines += ["", "Reminders:"] + [_reminder_line(x) for x in reminders[:LIST]]
    return "\n".join(lines + _demo(inp, SUMMARY))


def overdue(inp: TemplateInput) -> str:
    if empty := _empty(inp, OVERDUE):
        return empty
    rows = inp.result(OVERDUE).local_rows
    if not rows:
        return f"{inp.when}, no task is overdue."
    lines = [f"{inp.when}, {count_noun(len(rows), 'task is', 'tasks are')} overdue, the oldest by "
             f"{count_noun(inp.amount(OVERDUE, 'Days overdue (oldest)'), 'day')}:"]  # fmt: skip
    lines += [_task_line(r) + (f" · {r['linked_to']}" if r["linked_to"] else "") for r in rows[:LIST]]
    if len(rows) > LIST:
        lines += ["", f"…and {count_noun(len(rows) - LIST, 'more task')}."]
    return "\n".join(lines + _demo(inp, OVERDUE))


def this_week(inp: TemplateInput) -> str | None:
    if not inp.when.startswith("This week"):
        return None  # "last week" is not a to-do question: the normal path answers it
    if empty := _empty(inp, SUMMARY):
        return empty
    s, r = inp.result(SUMMARY), inp.result(REMINDERS)
    today = s.period_end
    sunday = (today + timedelta(days=6 - today.weekday())).isoformat()
    tasks = list(s.local_rows)
    reminders = [x for x in r.local_rows if x["due_date"] <= sunday]  # this week only (ISO dates compare as text)
    if not tasks and not reminders:
        return f"{inp.when}, nothing is due: no open tasks or reminders are due this week or overdue."
    mine = sum(1 for t in tasks if t["mine"])
    yours = "none of them assigned to you" if not mine else f"{mine} of them assigned to you"
    due_reminders = f"{count_noun(len(reminders), 'reminder')} {agree(len(reminders), 'is', 'are')} due" if reminders else "no reminders are due"
    lines = [f"{inp.when}, {count_noun(len(tasks), 'task')} {agree(len(tasks), 'needs', 'need')} doing (due this week or "
             f"overdue), {yours}, and {due_reminders}:"]  # fmt: skip
    lines += [_task_line(t) + (" · yours" if t["mine"] else "") for t in tasks[:LIST]]
    if reminders:
        lines += ["", "Reminders:"] + [_reminder_line(x) for x in reminders[:LIST]]
    return "\n".join(lines + _demo(inp, SUMMARY))


def reminders(inp: TemplateInput) -> str:
    if empty := _empty(inp, REMINDERS):
        return empty
    rows = inp.result(REMINDERS).local_rows
    if not rows:
        return f"{inp.when}, no reminders are overdue or due in the next 14 days."
    lines = [f"{inp.when}, {count_noun(len(rows), 'reminder')} {agree(len(rows), 'is', 'are')} overdue or due in the next 14 days:"]
    lines += [_reminder_line(r) for r in rows[:LIST]]
    lines += ["", "Reminders are shown only in Forqen; nothing is sent by message or email."]
    return "\n".join(lines + _demo(inp, REMINDERS))


def most_open(inp: TemplateInput) -> str:
    if empty := _empty(inp, SUMMARY):
        return empty
    rows = [r for r in inp.result(SUMMARY).rows if r["assignee"] != "Not assigned"]
    unassigned = next((r["open"] for r in inp.result(SUMMARY).rows if r["assignee"] == "Not assigned"), 0)
    if not rows:
        return f"{inp.when}, no open task is assigned to anyone" + (f" ({count_noun(unassigned, 'open task')} not assigned)." if unassigned else ".")
    top = rows[0]
    lines = [f"{inp.when}, {top['assignee']} has the most open tasks: {top['open']} ({top['overdue']} overdue). Open tasks by person:"]
    lines += [f"- {r['assignee']}: {count_noun(r['open'], 'open task')}, {r['overdue']} overdue, {r['due_this_week']} due this week"
              for r in rows[:LIST]]  # fmt: skip
    if unassigned:
        lines += ["", f"{count_noun(unassigned, 'open task')} {agree(unassigned, 'is', 'are')} not assigned to anyone."]
    return "\n".join(lines + _demo(inp, SUMMARY))


def salary_bill(inp: TemplateInput) -> str:
    rows = inp.result(BILL).local_rows
    if not rows:
        return f"{inp.when}, there is nothing to show: {inp.result(BILL).missing[0]}"
    total = rows[0]
    lines = [f"{inp.when}, the salary bill is {total['net']} net payable ({total['gross']} gross) for {count_noun(total['people'], 'person', 'people')}, {total['status']}:"]
    lines += [f"- {r['name']}: {r['net']}" for r in rows[1:]]
    return "\n".join([*lines, "", STATUTORY_NOTE])


def advances(inp: TemplateInput) -> str:
    rows = inp.result(ADVANCES).local_rows
    if len(rows) < 2:
        return f"{inp.when}, no staff member has an advance outstanding."
    lines = [f"{inp.when}, {count_noun(rows[0]['people'], 'person has', 'people have')} advances outstanding, {rows[0]['total']} in all:"]
    return "\n".join(lines + [f"- {r['name']}: {r['balance']} left of {r['given']} given" for r in rows[1:]])


def absent(inp: TemplateInput) -> str:
    rows = inp.result(ABSENCES).local_rows
    if not rows:
        return f"{inp.when}, nobody is marked absent, on a half day or on unpaid leave."
    return "\n".join([f"{inp.when}, as marked:", *(f"- {r['name']}: {r['status'].lower()}, {_day(r['date'])}" for r in rows[:LIST])])


INTENTS = (
    Intent("admin.salary_bill", (
        rf"(?:what is|what's|how much is) {MY}salary bill", rf"(?:show )?{MY}salary bill",
    ), (BILL,), salary_bill, period=PeriodUse.SPECIFIC),
    Intent("admin.advances", (
        r"who has (?:an? |any )?advances? outstanding", r"who (?:has|have) taken (?:an? )?advances?", r"which staff have advances? outstanding",
    ), (ADVANCES,), advances, period=PeriodUse.NONE),
    Intent("admin.absent", (r"who (?:was|is|has been) absent",), (ABSENCES,), absent, extra_periods=("week",), extra_period_required=True),
    # The phrasings leave out "today": the matcher takes it out as the intent's period (extra_periods).
    Intent("admin.due_today", (
        r"what is due", r"(?:is )?anything due", r"what (?:do (?:i|we) have|have (?:i|we) got)(?: due| to do)?",
        r"what (?:tasks|reminders|tasks and reminders) are due", rf"(?:show )?{MY}(?:tasks|to-?dos?)(?: due)?",
    ), (SUMMARY, REMINDERS), due_today, tool_args={REMINDERS: {"days": 0}}, extra_periods=("today",), extra_period_required=True),
    Intent("admin.overdue_tasks", (
        r"(?:what|which) tasks are (?:overdue|late|pending past (?:their|the) due date)", rf"(?:show )?{MY}overdue tasks",
        r"(?:are there |any )?overdue tasks", r"which tasks have we missed",
    ), (OVERDUE,), overdue, period=PeriodUse.NONE),
    Intent("admin.this_week", (
        r"what do (?:i|we) (?:need|have) to do", r"what (?:tasks )?(?:is|are) due", rf"(?:show )?{MY}(?:tasks|to-?dos?|to-?do list)(?: due)?",
        r"what is on (?:my|our) (?:plate|list|to-?do list)",
    ), (SUMMARY, REMINDERS), this_week, extra_periods=("week",), extra_period_required=True, tool_args={REMINDERS: {"days": 7}}),
    Intent("admin.reminders", (
        r"(?:which|what) reminders are (?:coming up|due|upcoming)", r"(?:any )?(?:upcoming )?reminders(?: coming up)?",
        rf"(?:show )?{MY}(?:upcoming )?reminders", r"what reminders do (?:i|we) have",
    ), (REMINDERS,), reminders, period=PeriodUse.NONE),
    Intent("admin.most_open_tasks", (
        r"who has the most (?:open )?tasks", r"who has the most work", r"which staff (?:member )?has the most (?:open )?tasks",
        r"who is the busiest",
    ), (SUMMARY,), most_open, period=PeriodUse.NONE),
)  # fmt: skip

# Task and reminder words are Admin's own. "staff", "due today" and "deadline" are shared (1): Finance has staff wages and
# invoices due, so "How much did staff wages cost?" stays with Finance.
TOPICS = (
    (r"\bsalary bill\b|\bpayroll\b", 3), (r"\bstaff advances?\b|\badvances? outstanding\b", 3), (r"\battendance\b", 3), (r"\babsent\b|\babsences?\b", 3),
    (r"\btasks?\b", 3), (r"\bto-?dos?\b", 3), (r"\breminders?\b", 3), (r"\bassigned\b|\bassignees?\b", 3),
    (r"\bstaff (?:directory|list|members?)\b|\bemployees?\b|\bwho works\b", 3), (r"\brenewals?\b|\blicen[cs]es?\b", 3),
    (r"\b(?:my|our) staff\b", 3), (r"\bstaff\b", 1), (r"\bdue (?:today|tomorrow|this week)\b", 1), (r"\bdeadlines?\b", 1), (r"\bteam\b", 1),
)  # fmt: skip

__all__ = ["INTENTS", "TOPICS"]
