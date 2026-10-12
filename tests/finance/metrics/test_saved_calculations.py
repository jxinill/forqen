"""Saved calculations: persistence across restarts, no silent overwrites, permissions, isolation."""

from dataclasses import replace
from datetime import date

import pytest

from forqen.app_factory import build_services
from forqen.errors import PermissionDeniedError, ValidationError
from forqen.modules.finance.metrics.repository import DataSource, SavedCalculationDraft, SavedInput


def draft(name="ROAS – Meta – Sep", metric="roas", inputs=None, **kw):
    inputs = inputs or {"attributed_revenue": "35000", "ad_spend": "10000"}
    fields = dict(
        name=name, metric_key=metric,
        inputs={k: SavedInput(v, DataSource.MANUAL) for k, v in inputs.items()},
        confirmations={}, result_status="", result_value=None, result_display="", result_text="",
        currency="INR", period_start=date(2026, 9, 1), period_end=date(2026, 9, 30), channel="Meta Ads",
        data_source=DataSource.MANUAL, is_estimate=False,
    )  # fmt: skip
    fields.update(kw)
    return SavedCalculationDraft(**fields)


def open_app(settings, user="usr_demo_asha", business="biz_demo_traders"):
    services = build_services(settings)
    ctx = services.access.open_business(services.auth.sign_in(user), business)
    return services, ctx


def test_saved_calculation_survives_restart(settings):
    services, ctx = open_app(settings)
    saved_id = services.metrics.save(ctx, draft())

    services, ctx = open_app(settings)  # restart
    [saved] = services.metrics.saved(ctx)
    assert saved.id == saved_id
    assert (saved.name, saved.metric_key, saved.result_display) == ("ROAS – Meta – Sep", "roas", "3.50x")
    assert saved.inputs["ad_spend"] == SavedInput("10000", DataSource.MANUAL)
    assert (saved.channel, saved.period_start, saved.currency) == ("Meta Ads", date(2026, 9, 1), "INR")
    assert saved.created_by == "Asha Rao"


def test_duplicate_names_are_refused_and_nothing_is_overwritten(settings):
    services, ctx = open_app(settings)
    services.metrics.save(ctx, draft())
    with pytest.raises(ValidationError, match="already exists"):
        services.metrics.save(ctx, draft(name="  roas – META – sep ", inputs={"attributed_revenue": "1", "ad_spend": "1"}))
    [saved] = services.metrics.saved(ctx)
    assert saved.result_display == "3.50x"
    assert services.metrics.name_taken(ctx, "ROAS – Meta – Sep")


def test_result_is_recalculated_on_save_not_trusted_from_the_page(settings):
    services, ctx = open_app(settings)
    services.metrics.save(ctx, draft(result_display="999x", result_value="999"))
    [saved] = services.metrics.saved(ctx)
    assert (saved.result_display, saved.result_value) == ("3.50x", "3.5")


def test_unavailable_results_cannot_be_saved(settings):
    services, ctx = open_app(settings)
    with pytest.raises(ValidationError, match="Only calculated results"):
        services.metrics.save(ctx, draft(inputs={"attributed_revenue": "100", "ad_spend": "0"}))
    with pytest.raises(ValidationError, match="name"):
        services.metrics.save(ctx, draft(name="  "))


def test_estimates_and_sources_are_recorded(settings):
    services, ctx = open_app(settings)
    ltv = {"average_order_value": "800", "purchases_per_year": "4", "customer_lifespan_years": "3", "gross_margin_pct": "40"}
    services.metrics.save(ctx, draft(name="LTV estimate", metric="ltv", inputs=ltv))
    mixed = draft(name="Mixed", data_source=DataSource.MIXED)
    mixed = replace(mixed, inputs={**mixed.inputs, "attributed_revenue": SavedInput("35000", DataSource.IMPORTED)})
    services.metrics.save(ctx, mixed)
    by_name = {s.name: s for s in services.metrics.saved(ctx)}
    assert by_name["LTV estimate"].is_estimate is True
    assert by_name["Mixed"].data_source is DataSource.MIXED
    assert by_name["Mixed"].inputs["attributed_revenue"].source is DataSource.IMPORTED


def test_imported_data_cannot_be_saved_in_another_currency(settings):
    services, ctx = open_app(settings)
    with pytest.raises(ValidationError, match="another currency"):
        services.metrics.save(ctx, draft(currency="USD", data_source=DataSource.IMPORTED))
    services.metrics.save(ctx, draft(name="USD manual", currency="USD"))
    assert services.metrics.saved(ctx)[0].result_display == "3.50x"


def test_delete(settings):
    services, ctx = open_app(settings)
    saved_id = services.metrics.save(ctx, draft())
    services.metrics.delete_saved(ctx, saved_id)
    assert services.metrics.saved(ctx) == []


def test_viewers_can_read_but_not_save(settings):
    services, owner = open_app(settings, business="biz_demo_kitchen")
    services.metrics.save(owner, draft())
    _, viewer = open_app(settings, user="usr_demo_meera", business="biz_demo_kitchen")
    assert len(services.metrics.saved(viewer)) == 1
    with pytest.raises(PermissionDeniedError):
        services.metrics.save(viewer, draft(name="Other"))
    with pytest.raises(PermissionDeniedError):
        services.metrics.delete_saved(viewer, services.metrics.saved(viewer)[0].id)


def test_saved_calculations_are_isolated_per_business(settings):
    services, traders = open_app(settings)
    services.metrics.save(traders, draft())
    _, kitchen = open_app(settings, business="biz_demo_kitchen")
    assert services.metrics.saved(kitchen) == []
    services.metrics.save(kitchen, draft())  # same name in another business is fine
    assert len(services.metrics.saved(kitchen)) == 1
