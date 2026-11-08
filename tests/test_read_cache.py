"""The read cache: records are read once per page run or answer, and any write empties the cache at once."""

from __future__ import annotations

from datetime import date

from forqen.modules.finance.importer import ParseOptions, build_plan, validate_rows
from forqen.modules.finance.service import FinanceService
from forqen.services.read_cache import cached, read_cache

TODAY = date(2026, 10, 9)


def _import(finance, ctx, description):
    rows = [{"row": 2, "date": "05/09/2026", "type": "Income", "amount": "1000", "category": "Sales", "counterparty": "A",
             "description": description}]  # fmt: skip
    report = validate_rows(rows, ParseOptions(today=TODAY), finance.existing_records(ctx))
    finance.import_transactions(ctx, build_plan(report, [2], source_name=f"{description}.csv"))


def test_reads_are_reused_inside_a_block_and_fresh_outside(auth, access):
    loads = []
    with read_cache():
        assert cached("k", lambda: loads.append(1) or "first") == "first"
        assert cached("k", lambda: loads.append(1) or "second") == "first"
    assert cached("k", lambda: "outside") == "outside" and loads == [1]


def test_a_write_empties_the_cache_so_the_same_page_run_sees_it(auth, access):
    finance = FinanceService(clock=lambda: TODAY)
    ctx = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_newshop")
    with read_cache():  # one page run
        before = len(finance.transactions(ctx))
        assert len(finance.transactions(ctx)) == before  # reused
        _import(finance, ctx, "saved during the run")
        assert len(finance.transactions(ctx)) == before + 1  # the write emptied the cache


def test_a_read_only_transaction_keeps_the_cache(auth, access):
    finance = FinanceService(clock=lambda: TODAY)
    ctx = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_newshop")
    with read_cache():
        finance.transactions(ctx)
        loads = []
        finance.data_state(ctx)  # a read through its own transaction: nothing changed, nothing forgotten
        cached(("finance.transactions", ctx.business.id), lambda: loads.append(1) or [])
        assert loads == []  # still cached: the transactions were not loaded again


# ---------------------------------------------------------------------------------------------------- between page runs


def test_loaded_records_are_reused_until_anything_changes(seeded_db):
    import sqlite3

    from forqen.data.recent import remembered

    loads = []

    def load():
        loads.append(1)
        with seeded_db.transaction() as conn:
            return [r[0] for r in conn.execute("SELECT name FROM businesses ORDER BY id")]

    first = remembered(seeded_db, "names", load)
    assert remembered(seeded_db, "names", load) == first and loads == [1]  # reused: nothing changed
    with seeded_db.transaction() as conn:  # a write through the app
        conn.execute("UPDATE businesses SET name = 'Renamed by the app' WHERE id = 'biz_demo_traders'")
    assert "Renamed by the app" in remembered(seeded_db, "names", load) and loads == [1, 1]
    outside = sqlite3.connect(seeded_db.path)  # a write by another program (e.g. the reset tool)
    with outside:
        outside.execute("UPDATE businesses SET name = 'Renamed elsewhere' WHERE id = 'biz_demo_kitchen'")
    outside.close()
    assert "Renamed elsewhere" in remembered(seeded_db, "names", load) and loads == [1, 1, 1]


def test_each_business_and_kind_of_record_is_kept_apart(seeded_db):
    from forqen.data.recent import remembered

    assert remembered(seeded_db, ("finance.transactions", "a"), lambda: ["a"]) == ["a"]
    assert remembered(seeded_db, ("finance.transactions", "b"), lambda: ["b"]) == ["b"]
    copy = remembered(seeded_db, ("finance.transactions", "a"), lambda: ["never"])
    copy.append("changed by a caller")
    assert remembered(seeded_db, ("finance.transactions", "a"), lambda: ["never"]) == ["a"]  # callers get their own list


def test_signing_in_and_the_activity_log_do_not_count_as_changes(seeded_db):
    from forqen.data.recent import remembered
    from forqen.data.repositories import AuditLogRepository

    loads = []
    remembered(seeded_db, "x", lambda: loads.append(1) or [1])
    with seeded_db.transaction() as conn:  # what every page run does: the session's last activity
        conn.execute("UPDATE sessions SET last_active_at = 'now'")
    AuditLogRepository(seeded_db, "biz_demo_traders").record("data.exported", details="an export")
    remembered(seeded_db, "x", lambda: loads.append(1) or [1])
    assert loads == [1]


def test_every_table_of_business_records_moves_the_revision(db):
    """A new table of business records must get the revision triggers (migration 13), or pages could show old records."""
    not_cached = {"audit_log", "invites", "memberships", "question_log", "alert_states", "alert_history", "alert_reads"}  # read fresh every time
    with db.transaction() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        business = {t for t in tables if "business_id" in {c[1] for c in conn.execute(f"PRAGMA table_info({t})")}} | {"businesses"}
        triggers = {r[0] for r in conn.execute("SELECT tbl_name FROM sqlite_master WHERE type = 'trigger' AND name LIKE '%_revision'")}
    assert business - not_cached == triggers
