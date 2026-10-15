import pytest

from forqen.ai.providers import DisabledProvider
from forqen.app_factory import build_services
from forqen.modules.registry import ModuleStatus, get_module, list_modules


def test_four_modules_with_finance_first():
    modules = list_modules()
    assert [m.name for m in modules] == ["Finance AI", "Sales AI", "Inventory AI", "Admin AI"]
    assert [m.status for m in modules] == [ModuleStatus.AVAILABLE, ModuleStatus.AVAILABLE, ModuleStatus.AVAILABLE, ModuleStatus.PLANNED]
    assert [m.section_title for m in modules[:3]] == ["Finance", "Sales", "Inventory"]
    assert [m.phase for m in modules] == sorted(m.phase for m in modules)


def test_module_keys_are_unique_and_lookup_works():
    keys = [m.key for m in list_modules()]
    assert len(keys) == len(set(keys))
    assert get_module("finance").name == "Finance AI"
    with pytest.raises(KeyError):
        get_module("crypto")


def test_every_module_lists_planned_capabilities():
    assert all(m.planned_capabilities for m in list_modules())


def test_build_services_creates_seeded_working_app(settings):
    services = build_services(settings)
    assert isinstance(services.ai, DisabledProvider)
    users = services.auth.available_users()
    assert len(users) == 4
    principal = services.auth.sign_in(users[0].id)
    assert services.access.accessible_businesses(principal)


def test_build_services_with_demo_mode_off_starts_without_the_switcher_or_demo_finance(settings):
    """Regression (Phase 4.0 live check): development defaults seed demo finance, which needs the demo switcher.
    With demo mode off the app must still start, with no switcher, and leave the unreachable demo businesses empty."""
    from dataclasses import replace

    from forqen.config import Environment

    services = build_services(replace(settings, env=Environment.DEVELOPMENT, demo_mode=False,
                                      seed_demo_data=True, seed_demo_finance=True))  # fmt: skip
    assert services.auth is None
    with services.db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0] == 0
