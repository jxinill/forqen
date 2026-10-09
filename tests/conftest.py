from pathlib import Path

import pytest

from forqen.config import Environment, Settings
from forqen.data.database import SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.services.auth import AccessControl, DemoAuthProvider


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(env=Environment.TEST, database_path=tmp_path / "test.db")


@pytest.fixture
def db(settings: Settings) -> SQLiteDatabase:
    database = SQLiteDatabase(settings.database_path)
    database.migrate()
    return database


@pytest.fixture
def seeded_db(db: SQLiteDatabase) -> SQLiteDatabase:
    seed_demo_data(db)
    return db


@pytest.fixture
def auth(settings: Settings, seeded_db: SQLiteDatabase) -> DemoAuthProvider:
    return DemoAuthProvider(settings, seeded_db)


@pytest.fixture
def access(seeded_db: SQLiteDatabase) -> AccessControl:
    return AccessControl(seeded_db)
