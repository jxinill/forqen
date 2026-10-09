from dataclasses import replace
from datetime import date

import pytest

from forqen.errors import PermissionDeniedError, ValidationError
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.services.business_service import BusinessService
from forqen.services.demo_metrics import demo_overview


@pytest.fixture
def service(seeded_db):
    return BusinessService(seeded_db)


def _profile_input(profile):
    return BusinessProfileInput(
        profile.name, profile.country_code, profile.currency_code, profile.business_type, profile.state, profile.city
    )


def test_owner_can_update_profile_and_it_is_audited(auth, access, service):
    ctx = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    data = replace(_profile_input(ctx.business), name="Demo Traders India", business_type=BusinessType.RETAIL)

    updated = service.update_profile(ctx, data)

    assert updated.name == "Demo Traders India"
    assert updated.business_type is BusinessType.RETAIL
    latest = service.recent_activity(ctx, limit=1)[0]
    assert latest.action == "business.profile_updated"
    assert latest.user_id == "usr_demo_asha"
    assert latest.actor_name == "Asha Rao"
    assert "name" in latest.details and "business type" in latest.details


def test_unchanged_save_does_not_write_audit_entry(auth, access, service):
    ctx = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    before = len(service.recent_activity(ctx, limit=50))
    service.update_profile(ctx, _profile_input(ctx.business))
    assert len(service.recent_activity(ctx, limit=50)) == before


def test_viewer_cannot_update_profile(auth, access, service):
    ctx = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        service.update_profile(ctx, _profile_input(ctx.business))
    assert service.get_profile(ctx).name == "Demo Spice Kitchen"


def test_viewer_cannot_read_activity_log(auth, access, service):
    ctx = access.open_business(auth.sign_in("usr_demo_meera"), "biz_demo_kitchen")
    with pytest.raises(PermissionDeniedError):
        service.recent_activity(ctx)


def test_invalid_update_is_rejected_and_nothing_changes(auth, access, service):
    ctx = access.open_business(auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    with pytest.raises(ValidationError):
        service.update_profile(ctx, replace(_profile_input(ctx.business), name="x"))
    assert service.get_profile(ctx).name == "Demo Traders Pvt. Ltd."


def test_demo_overview_is_deterministic_and_labelled_synthetic():
    first = demo_overview("biz_demo_traders", end=date(2026, 10, 9))
    second = demo_overview("biz_demo_traders", end=date(2026, 10, 9))
    other = demo_overview("biz_demo_kitchen", end=date(2026, 10, 9))
    assert first == second
    assert first.revenue_lakh != other.revenue_lakh
    assert first.is_synthetic is True
    assert first.months == ("May 26", "Jun 26", "Jul 26", "Aug 26", "Sep 26", "Oct 26")
    assert all(0 < first.margin_pct(i) < 100 for i in range(6))


def test_demo_overview_month_labels_cross_year_boundary():
    overview = demo_overview("x", end=date(2027, 2, 1), months=4)
    assert overview.months == ("Nov 26", "Dec 26", "Jan 27", "Feb 27")
