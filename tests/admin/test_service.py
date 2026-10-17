"""Admin service: staff, tasks and reminders, permissions (completing your own task included), audit entries, repeating
reminders, validation and record links."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.parties import CustomerDraft
from forqen.modules.admin.models import LinkKind, Priority, ReminderDraft, Repeat, StaffDraft, Status, TaskDraft

TODAY = date(2026, 10, 14)
KITCHEN, TRADERS, NEW_SHOP = "biz_demo_kitchen", "biz_demo_traders", "biz_demo_newshop"


@pytest.fixture
def app(tmp_path):
    services = build_services(Settings(env=Environment.TEST, database_path=tmp_path / "admin.db", demo_mode=True))
    services.finance._clock = lambda: TODAY
    return services


def ctx(app, business=NEW_SHOP, user="usr_demo_asha"):
    return app.access.open_business(app.auth.sign_in(user), business)


def audit(app, c):
    return [(e.action, e.details) for e in app.businesses.recent_activity(c, limit=200)]


# ------------------------------------------------------------------ staff


def test_staff_are_validated_saved_edited_and_audited(app):
    c = ctx(app)
    with pytest.raises(ValidationError, match="Name is required"):
        app.admin.add_staff(c, StaffDraft("  "))
    with pytest.raises(ValidationError, match="Phone"):
        app.admin.add_staff(c, StaffDraft("Divya", phone="call me"))
    with pytest.raises(ValidationError, match="future"):
        app.admin.add_staff(c, StaffDraft("Divya", joined_on=TODAY + timedelta(days=1)))
    with pytest.raises(ValidationError, match="not a member"):
        app.admin.add_staff(c, StaffDraft("Divya", member_user_id="usr_demo_meera"))  # not a member of New Shop
    staff_id = app.admin.add_staff(c, StaffDraft("  Divya   Rao ", "Cashier", "96635 21047", date(2021, 11, 1), member_user_id="usr_demo_asha"))
    [person] = app.admin.staff(c)
    assert (person.name, person.job_title, person.active, person.member_user_id) == ("Divya Rao", "Cashier", True, "usr_demo_asha")
    app.admin.update_staff(c, staff_id, StaffDraft("Divya Rao", "Cashier", active=False))
    assert not app.admin.staff(c)[0].active
    actions = [a for a, _ in audit(app, c)]
    assert "admin.staff_added" in actions and "admin.staff_edited" in actions


def test_deleting_a_staff_member_keeps_their_tasks_unassigned(app):
    c = ctx(app)
    staff_id = app.admin.add_staff(c, StaffDraft("Manjunath", "Delivery"))
    task_id = app.admin.add_task(c, TaskDraft("Service the scooter", assignee_staff_id=staff_id, due_date=TODAY))
    app.admin.delete_staff(c, staff_id)
    task = next(t for t in app.admin.tasks(c) if t.id == task_id)
    assert task.assignee_staff_id is None and task.is_open
    assert any(a == "admin.staff_deleted" and "unassigned" in d for a, d in audit(app, c))


# ------------------------------------------------------------------ tasks


def test_tasks_are_validated_and_every_change_is_audited(app):
    c = ctx(app)
    staff_id = app.admin.add_staff(c, StaffDraft("Ramesh", "Accounts"))
    with pytest.raises(ValidationError, match="one person"):
        app.admin.add_task(c, TaskDraft("Pay rent", assignee_staff_id=staff_id, assignee_user_id="usr_demo_asha"))
    with pytest.raises(ValidationError, match="not in this business"):
        app.admin.add_task(c, TaskDraft("Pay rent", assignee_staff_id=99999))
    with pytest.raises(ValidationError, match="Title is required"):
        app.admin.add_task(c, TaskDraft(""))
    task_id = app.admin.add_task(c, TaskDraft("Pay rent", "By NEFT", staff_id, None, TODAY, Priority.HIGH))
    app.admin.update_task(c, task_id, TaskDraft("Pay shop rent", "By NEFT", staff_id, None, TODAY + timedelta(days=1)))
    app.admin.complete_task(c, task_id)
    done = app.admin.tasks(c)[0]
    assert (done.status, done.completed_on, done.completed_by_name) == (Status.DONE, TODAY, "Asha Rao")
    app.admin.complete_task(c, task_id, done=False)
    assert app.admin.tasks(c)[0].is_open and app.admin.tasks(c)[0].completed_on is None
    app.admin.delete_task(c, task_id)
    assert app.admin.tasks(c) == []
    actions = [a for a, _ in audit(app, c)]
    for action in ("admin.task_created", "admin.task_edited", "admin.task_completed", "admin.task_reopened", "admin.task_deleted"):
        assert action in actions, action
    with pytest.raises(NotFoundError):
        app.admin.complete_task(c, task_id)


def test_a_task_links_only_to_a_record_of_this_business(app):
    c = ctx(app)
    customer = app.parties.create_customer(c, CustomerDraft("Alpha Retail"))
    task_id = app.admin.add_task(c, TaskDraft("Call about the invoice", link_kind=LinkKind.CUSTOMER, link_id=customer))
    task = app.admin.tasks(c)[0]
    assert task.id == task_id and app.admin.link_name(c, task.link_kind, task.link_id) == "Alpha Retail"
    other = ctx(app, TRADERS)
    foreign = app.parties.create_customer(other, CustomerDraft("Zeta Stores"))
    with pytest.raises(ValidationError, match="not in this business"):
        app.admin.add_task(c, TaskDraft("Call Zeta", link_kind=LinkKind.CUSTOMER, link_id=foreign))
    with pytest.raises(ValidationError, match="both"):
        app.admin.add_task(c, TaskDraft("Call", link_kind=LinkKind.CUSTOMER))


# ------------------------------------------------------------------ permissions


def test_viewers_can_view_but_not_change_and_can_complete_only_their_own_tasks(app):
    owner, viewer = ctx(app, KITCHEN), ctx(app, KITCHEN, "usr_demo_meera")
    mine = app.admin.add_task(owner, TaskDraft("Check the cash register", assignee_user_id="usr_demo_meera"))
    linked = app.admin.add_staff(owner, StaffDraft("Meera Shah", "Cashier", member_user_id="usr_demo_meera"))
    via_staff = app.admin.add_task(owner, TaskDraft("Count the float", assignee_staff_id=linked))
    theirs = app.admin.add_task(owner, TaskDraft("Book gas cylinders"))
    assert len(app.admin.tasks(viewer)) == 3  # ADMIN_VIEW
    with pytest.raises(PermissionDeniedError):
        app.admin.add_task(viewer, TaskDraft("Anything"))
    with pytest.raises(PermissionDeniedError):
        app.admin.add_reminder(viewer, ReminderDraft("Rent", TODAY))
    with pytest.raises(PermissionDeniedError):
        app.admin.add_staff(viewer, StaffDraft("Someone"))
    app.admin.complete_task(viewer, mine)  # assigned to them directly
    app.admin.complete_task(viewer, via_staff)  # assigned to the staff record linked to them
    with pytest.raises(PermissionDeniedError, match="only tasks assigned to you"):
        app.admin.complete_task(viewer, theirs)
    states = {t.id: t.status for t in app.admin.tasks(owner)}
    assert states == {mine: Status.DONE, via_staff: Status.DONE, theirs: Status.OPEN}
    assert any(a == "admin.task_completed" and "Check the cash register" in d for a, d in audit(app, owner))


def test_accountants_view_admin_but_do_not_edit_it(app):
    accountant = ctx(app, TRADERS, "usr_demo_ravi")
    assert app.admin.tasks(accountant) == [] and app.admin.reminders(accountant) == []
    with pytest.raises(PermissionDeniedError):
        app.admin.add_task(accountant, TaskDraft("Anything"))


# ------------------------------------------------------------------ reminders


def test_marking_a_repeating_reminder_done_adds_the_next_one(app):
    c = ctx(app)
    first = app.admin.add_reminder(c, ReminderDraft("Staff salary day", date(2027, 1, 31), Repeat.MONTHLY))
    second = app.admin.complete_reminder(c, first)
    third = app.admin.complete_reminder(c, second)
    by_id = {r.id: r for r in app.admin.reminders(c)}
    assert by_id[first].status is Status.DONE and by_id[first].completed_on == TODAY
    assert (by_id[second].due_date, by_id[third].due_date) == (date(2027, 2, 28), date(2027, 3, 31))  # the 31st kept
    assert by_id[second].series_id == by_id[third].series_id == first
    assert by_id[third].is_open
    with pytest.raises(ValidationError, match="already done"):
        app.admin.complete_reminder(c, first)
    one_off = app.admin.add_reminder(c, ReminderDraft("Pay the CA", TODAY))
    assert app.admin.complete_reminder(c, one_off) is None  # nothing comes next
    actions = [d for a, d in audit(app, c) if a == "admin.reminder_completed"]
    assert any("next on 28 Feb 2027" in d for d in actions)


def test_reminders_are_validated_edited_deleted_and_audited(app):
    c = ctx(app)
    with pytest.raises(ValidationError, match="Title is required"):
        app.admin.add_reminder(c, ReminderDraft(" ", TODAY))
    rid = app.admin.add_reminder(c, ReminderDraft("FSSAI licence renewal", date(2027, 12, 15), Repeat.YEARLY))
    app.admin.update_reminder(c, rid, ReminderDraft("FSSAI licence renewal", date(2027, 12, 10), Repeat.YEARLY, "Online"))
    assert app.admin.reminders(c)[0].due_date == date(2027, 12, 10) and app.admin.reminders(c)[0].notes == "Online"
    app.admin.delete_reminder(c, rid)
    assert app.admin.reminders(c) == []
    actions = [a for a, _ in audit(app, c)]
    assert {"admin.reminder_created", "admin.reminder_edited", "admin.reminder_deleted"} <= set(actions)


# ------------------------------------------------------------------ due today (Home panel)


def test_due_today_lists_overdue_and_today_only(app):
    c = ctx(app)
    app.admin.add_task(c, TaskDraft("Late", due_date=TODAY - timedelta(days=2)))
    app.admin.add_task(c, TaskDraft("Today", due_date=TODAY))
    app.admin.add_task(c, TaskDraft("Tomorrow", due_date=TODAY + timedelta(days=1)))
    done = app.admin.add_task(c, TaskDraft("Done late", due_date=TODAY - timedelta(days=1)))
    app.admin.complete_task(c, done)
    app.admin.add_reminder(c, ReminderDraft("Rent", TODAY - timedelta(days=1), Repeat.MONTHLY))
    app.admin.add_reminder(c, ReminderDraft("Electricity", TODAY))
    app.admin.add_reminder(c, ReminderDraft("Licence", TODAY + timedelta(days=5)))
    due = app.admin.due_today(c)
    assert [t.title for t in due.overdue_tasks] == ["Late"] and [t.title for t in due.tasks_today] == ["Today"]
    assert [r.title for r in due.overdue_reminders] == ["Rent"] and [r.title for r in due.reminders_today] == ["Electricity"]
