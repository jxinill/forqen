import os
import tempfile
from pathlib import Path

# No test may ever open the real database (data/forqen.db). Services built from default settings in a test that forgot
# to set its own path (as one did on 17 Oct 2026, migrating the real database) get this throwaway one instead.
# Environment variables take precedence over .env, so this holds whatever .env says.
_THROWAWAY_DB = Path(tempfile.mkdtemp(prefix="forqen-tests-")) / "default.db"
os.environ.setdefault("FORQEN_DATABASE_PATH", str(_THROWAWAY_DB))

# The existing tests run in demo mode (the demo user switcher, synthetic users) so development and eval workflows keep
# working; tests of real accounts and of demo-mode gating set or clear FORQEN_DEMO_MODE themselves.
os.environ.setdefault("FORQEN_DEMO_MODE", "true")

import httpx
import pytest

from forqen.config import Environment, Settings
from forqen.data.database import SQLiteDatabase
from forqen.data.seed import seed_demo_data
from forqen.services.auth import AccessControl, DemoAuthProvider


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(env=Environment.TEST, database_path=tmp_path / "test.db", demo_mode=True)  # demo users, like the app in development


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


GEMINI_HOST = "generativelanguage.googleapis.com"


@pytest.fixture(autouse=True, scope="session")
def no_real_gemini_calls():
    """No test may call the real Gemini API: any HTTP request to it fails the test run loudly."""
    real_send, real_async_send = httpx.Client.send, httpx.AsyncClient.send

    def guard(request):
        if request.url.host == GEMINI_HOST:
            raise RuntimeError(f"Tests must not call the real Gemini API ({request.url.host}).")

    def send(self, request, *args, **kwargs):
        guard(request)
        return real_send(self, request, *args, **kwargs)

    async def async_send(self, request, *args, **kwargs):
        guard(request)
        return await real_async_send(self, request, *args, **kwargs)

    mp = pytest.MonkeyPatch()
    mp.setattr(httpx.Client, "send", send)
    mp.setattr(httpx.AsyncClient, "send", async_send)
    yield
    mp.undo()


DEMO_TODAY = __import__("datetime").date(2026, 10, 9)


@pytest.fixture(scope="session")
def demo_services(tmp_path_factory):
    """The app's services over generated demo data (Traders, Kitchen, empty New Shop; no sentinels), today = 9 Oct 2026.

    Built once per test session and shared by the read-only assistant tests (bridge contracts, figure checks, period
    checks, behaviour baselines). Tests using it must not write to it; tests that write build their own app."""
    mp = pytest.MonkeyPatch()
    mp.setenv("FORQEN_ENV_FILE", "")
    mp.setenv("FORQEN_ENV", "test")
    mp.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.mktemp("demo") / "demo.db"))
    mp.setenv("FORQEN_AI_PROVIDER", "none")
    mp.delenv("GEMINI_API_KEY", raising=False)
    try:
        from forqen.app_factory import build_services, seed_demo_finance

        services = build_services()  # settings are read here; nothing reads the environment later
        services.finance._clock = lambda: DEMO_TODAY
        assert seed_demo_finance(services) == ["biz_demo_kitchen", "biz_demo_traders"]
    finally:
        mp.undo()
    return services
