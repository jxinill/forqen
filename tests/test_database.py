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
