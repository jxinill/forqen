import pytest

from forqen.ai.providers import DisabledProvider
from forqen.app_factory import build_services
from forqen.modules.registry import ModuleStatus, get_module, list_modules


def test_four_modules_with_finance_first():
    modules = list_modules()
    assert [m.name for m in modules] == ["Finance AI", "Sales AI", "Inventory AI", "Admin AI"]
    assert [m.status for m in modules] == [ModuleStatus.AVAILABLE, ModuleStatus.AVAILABLE, ModuleStatus.PLANNED, ModuleStatus.PLANNED]
    assert [m.section_title for m in modules[:2]] == ["Finance", "Sales"]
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
