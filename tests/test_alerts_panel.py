"""The alerts panel (Phase 8.1): unread counts, read state per person, and alerts staying until resolved.

"Read" only clears the dot and the badge, for one person: the alert stays in the panel until its condition clears, or it
is snoozed or dismissed. An alert that clears and comes back is unread again. Read state never crosses businesses."""

from __future__ import annotations

from datetime import date, timedelta

from forqen.models.identity import Role

from .test_alerts import CLOCK, TODAY, app, bill, business  # noqa: F401  (the module's services, shared)

RULE = "finance.bills_overdue"


def second_reader(app, ctx, role=Role.ACCOUNTANT, n=[0]):  # noqa: B006  (a counter for unique emails)
    n[0] += 1
    _, code = app.accounts.create_invite(ctx, role)
    other = app.accounts.sign_up(f"panel.reader{n[0]}@example.com", "Second Reader", "harbour-lantern-77", invite_code=code)
    return app.access.open_business(other.principal, ctx.business.id)


def entries(app, ctx):
    return {e.alert.key: e for e in app.alerts.inbox(ctx).entries}


def test_every_new_alert_is_unread_and_counted(app):
    ctx = business(app)
    bill(app, ctx, "P-1", TODAY - timedelta(days=2))
    inbox = app.alerts.inbox(ctx)
    assert inbox.unread == len(inbox.entries) >= 1
    assert all(not e.read for e in inbox.entries)
    assert entries(app, ctx)[RULE].since <= date.today()  # since when: the day it was first seen


def test_mark_as_read_clears_only_the_dot_and_the_badge(app):
    ctx = business(app)
    bill(app, ctx, "P-2", TODAY - timedelta(days=2))
    before = app.alerts.inbox(ctx)
    app.alerts.mark_read(ctx, [RULE])
    after = app.alerts.inbox(ctx)
    assert after.unread == before.unread - 1 and entries(app, ctx)[RULE].read
    assert RULE in [a.key for a in app.alerts.view(ctx).active]  # still there: read is not resolved


def test_read_state_is_per_person(app):
    ctx = business(app)
    bill(app, ctx, "P-3", TODAY - timedelta(days=2))
    other = second_reader(app, ctx)
    app.alerts.mark_all_read(ctx)
    assert app.alerts.inbox(ctx).unread == 0
    assert not entries(app, other)[RULE].read and app.alerts.inbox(other).unread >= 1


def test_an_alert_stays_until_its_condition_clears_then_comes_back_unread(app):
    ctx = business(app)
    bill_id = bill(app, ctx, "P-4", TODAY - timedelta(days=2))
    app.alerts.mark_read(ctx, [RULE])
    assert entries(app, ctx)[RULE].read
    app.finance.record_bill_payment(ctx, bill_id, amount_paise=1_000_00, payment_date=TODAY)
    assert RULE not in entries(app, ctx)  # cleared: gone from the panel, into the history
    assert RULE in [h.key for h in app.alerts.history(ctx)]
    bill(app, ctx, "P-5", TODAY - timedelta(days=3))
    assert RULE in entries(app, ctx) and not entries(app, ctx)[RULE].read  # a new occurrence: unread again


def test_snoozed_and_dismissed_alerts_leave_the_panel_as_before(app):
    ctx = business(app)
    bill(app, ctx, "P-6", TODAY - timedelta(days=2), amount=10_000_00)
    app.alerts.snooze(ctx, RULE, 1)
    assert RULE not in entries(app, ctx)
    CLOCK[0] = TODAY + timedelta(days=1)
    assert RULE in entries(app, ctx)  # the snooze ran out
    app.alerts.dismiss(ctx, RULE)
    assert RULE not in entries(app, ctx)


def test_read_state_never_crosses_businesses(app):
    first, second = business(app), business(app)
    bill(app, first, "P-7", TODAY - timedelta(days=2))
    bill(app, second, "P-8", TODAY - timedelta(days=2))
    app.alerts.mark_all_read(first)
    assert app.alerts.inbox(first).unread == 0 and app.alerts.inbox(second).unread >= 1
    # A history row of another business is ignored even when asked for directly.
    from forqen.data.alerts import AlertRepository

    foreign = list(second.repository(AlertRepository).open_since().values())[0][0]
    first.repository(AlertRepository).mark_read(first.principal.user.id, [foreign])
    assert second.repository(AlertRepository).read_ids(first.principal.user.id) == set()
    assert not entries(app, second)[RULE].read


def test_mark_all_read_keeps_every_alert(app):
    ctx = business(app)
    bill(app, ctx, "P-9", TODAY - timedelta(days=2))
    active = [a.key for a in app.alerts.view(ctx).active]
    app.alerts.mark_all_read(ctx)
    assert [a.key for a in app.alerts.view(ctx).active] == active and app.alerts.inbox(ctx).unread == 0


def test_read_rows_go_with_the_business(app):
    ctx = business(app)
    bill(app, ctx, "P-10", TODAY - timedelta(days=2))
    app.alerts.mark_all_read(ctx)
    with app.db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM alert_reads WHERE business_id = ?", (ctx.business.id,)).fetchone()[0] >= 1
        conn.execute("DELETE FROM businesses WHERE id = ?", (ctx.business.id,))
        assert conn.execute("SELECT COUNT(*) FROM alert_reads WHERE business_id = ?", (ctx.business.id,)).fetchone()[0] == 0
