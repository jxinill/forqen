import pytest

from forqen.data.database import LATEST_SCHEMA_VERSION, SQLiteDatabase
from forqen.data.repositories import BusinessRepository, MembershipRepository
from forqen.data.seed import DEMO_BUSINESSES, DEMO_USERS, seed_demo_data
from forqen.errors import DatabaseError, NotFoundError
from forqen.models.identity import Role


def test_migrate_is_idempotent(tmp_path):
    db = SQLiteDatabase(tmp_path / "nested" / "forqen.db")
    assert db.migrate() == LATEST_SCHEMA_VERSION
    assert db.migrate() == LATEST_SCHEMA_VERSION
    assert db.path.exists()


def test_seed_runs_once(db):
    assert seed_demo_data(db) is True
    assert seed_demo_data(db) is False
    assert BusinessRepository(db).count() == len(DEMO_BUSINESSES)


def test_demo_data_is_marked_as_demo(seeded_db):
    business = BusinessRepository(seeded_db).get(DEMO_BUSINESSES[0][0])
    assert business.is_demo is True
    assert all(user.email.endswith("@example.com") for user in DEMO_USERS)


def test_foreign_keys_are_enforced(seeded_db):
    with pytest.raises(DatabaseError, match="conflicts"):
        MembershipRepository(seeded_db).add("usr_missing", "biz_demo_traders", Role.VIEWER)


def test_duplicate_membership_is_rejected(seeded_db):
    with pytest.raises(DatabaseError):
        MembershipRepository(seeded_db).add("usr_demo_asha", "biz_demo_traders", Role.VIEWER)


def test_missing_business_raises_not_found(db):
    with pytest.raises(NotFoundError):
        BusinessRepository(db).get("biz_nope")


def test_failed_transaction_rolls_back(seeded_db):
    with pytest.raises(RuntimeError):
        with seeded_db.transaction() as conn:
            conn.execute("UPDATE businesses SET name = 'Changed' WHERE id = 'biz_demo_traders'")
            raise RuntimeError("boom")
    assert BusinessRepository(seeded_db).get("biz_demo_traders").name == "Demo Traders Pvt. Ltd."


def test_unopenable_database_raises_friendly_error(tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("not a directory")
    db = SQLiteDatabase(blocker / "forqen.db")
    with pytest.raises(DatabaseError, match="Could not open"):
        db.migrate()


# ------------------------------------------------------------------ tests never open a real database (hard guard)


def test_opening_the_real_database_in_a_test_fails_at_once():
    """Companion of the guard in forqen/data/database.py: the real database path is refused before anything touches it."""
    from forqen.config import PROJECT_ROOT
    from forqen.data.database import TestOpenedRealDatabase

    real = PROJECT_ROOT / "data" / "forqen.db"
    before = real.stat().st_mtime_ns if real.exists() else None
    with pytest.raises(TestOpenedRealDatabase, match="only databases inside the temporary directory"):
        SQLiteDatabase(real)
    assert (real.stat().st_mtime_ns if real.exists() else None) == before  # not opened, not created, not touched


def test_any_database_outside_the_temporary_directory_is_refused_and_inside_it_works(tmp_path):
    from pathlib import Path

    from forqen.data.database import TestOpenedRealDatabase

    with pytest.raises(TestOpenedRealDatabase):
        SQLiteDatabase(Path.home() / "forqen-never.db")
    db = SQLiteDatabase(tmp_path / "ok.db")
    assert db.migrate() == LATEST_SCHEMA_VERSION  # a test's own temporary database is fine
    db.path = Path.home() / "forqen-never.db"  # changed after construction: the next connection is refused too
    with pytest.raises(TestOpenedRealDatabase):
        db.migrate()


def test_the_app_and_the_reset_tool_refuse_the_real_database_in_tests(monkeypatch):
    from forqen.app_factory import build_services
    from forqen.config import PROJECT_ROOT, Environment, Settings
    from forqen.data.database import TestOpenedRealDatabase
    from forqen.demo_reset import plan_reset

    real = PROJECT_ROOT / "data" / "forqen.db"
    with pytest.raises(TestOpenedRealDatabase):
        build_services(Settings(env=Environment.TEST, database_path=real, demo_mode=True))
    with pytest.raises(TestOpenedRealDatabase):
        plan_reset(real, __import__("datetime").date(2026, 10, 9))
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(real))  # even when the environment points there (as the app's pages read it)
    with pytest.raises(TestOpenedRealDatabase):
        build_services()
