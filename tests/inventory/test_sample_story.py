"""The samples' price rises and expiry: what they show, and that no headline figure moves because of them."""

from __future__ import annotations

from datetime import date

import pytest

from forqen.app_factory import build_services
from forqen.config import Environment, Settings
from forqen.demo import loader
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.samples import create_sample

DATES = (date(2026, 11, 1), date(2027, 3, 18))
KITCHEN_EXPIRY = {"Paneer", "Sunflower oil", "Spices and masalas", "Milk (tetra pack, 1 litre)", "Curd (1 kg tub)", "Tomato sauce (1 kg bottle)"}
KINDS = ("traders", "restaurant")


@pytest.fixture(scope="module", params=DATES, ids=str)
def world(request, tmp_path_factory):
    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("s") / "s.db", demo_mode=False))
    app.finance._clock = lambda: request.param
    app.inventory._clock = lambda: request.param
    signed = app.accounts.sign_up("story@example.com", "Owner", "harbour-lantern-91", business=BusinessProfileInput("Own", "IN", "INR", BusinessType.RETAIL))
    with_story = {k: app.access.open_business(signed.principal, create_sample(app, signed.principal, k)) for k in KINDS}
    mp = pytest.MonkeyPatch()
    mp.setattr(loader, "sample_story", lambda data: data)
    without = {k: app.access.open_business(signed.principal, create_sample(app, signed.principal, k)) for k in KINDS}
    mp.undo()
    return app, with_story, without


def _headlines(app, ctx):
    totals = app.finance.overview(ctx).totals
    return {"revenue": totals.revenue_paise, "expenses": totals.expenses_paise, "stock": app.inventory.overview(ctx).summary.stock_value_paise,
            "purchases": sum(p.total_paise for p in app.inventory.purchases(ctx))}  # fmt: skip


@pytest.mark.parametrize("kind", KINDS)
def test_no_headline_figure_changes(world, kind):
    app, with_story, without = world
    story, plain = _headlines(app, with_story[kind]), _headlines(app, without[kind])
    if kind == "traders":  # its salaries and overheads were reset in Phase 6.5: stock and revenue never move
        story, plain = {k: v for k, v in story.items() if k != "expenses"}, {k: v for k, v in plain.items() if k != "expenses"}
    assert story == plain


def test_the_trader_sample_shows_supplier_price_rises_and_two_suppliers_and_no_expiry(world):
    app, samples, _ = world
    ctx = samples["traders"]
    rises = {(r.product_name, r.supplier) for r in app.inventory.price_rises(ctx)}
    assert {("Copper wire 1.5 sq mm (90 m roll)", "Vidyut Cables Pvt. Ltd."), ("Copper wire 2.5 sq mm (90 m roll)", "Vidyut Cables Pvt. Ltd."),
            ("LED panel 18W", "Rajhans Lighting Co.")} <= rises  # fmt: skip
    copper = next(c for c in app.inventory.supplier_comparison(ctx) if c.product_name.startswith("Copper wire 1.5"))
    assert len(copper.prices) == 2 and copper.cheapest
    assert app.inventory.expiry_overview(ctx) == []
    assert not any(p.tracks_expiry for p in app.parties.products(ctx))


def test_the_restaurant_sample_tracks_expiry_with_an_expired_sauce_and_items_expiring(world):
    app, samples, _ = world
    ctx = samples["restaurant"]
    overview = {p.product_name: p for p in app.inventory.expiry_overview(ctx)}
    assert set(overview) == KITCHEN_EXPIRY
    assert all(b.batch_ref and b.expiry_date for p in overview.values() for b in p.batches)
    assert [name for name, p in overview.items() if p.expired] == ["Tomato sauce (1 kg bottle)"]
    assert len(overview["Tomato sauce (1 kg bottle)"].expired) == 1
    assert sum(1 for p in overview.values() if p.expiring) >= 2
    assert all(p.difference == 0 for p in overview.values())
    assert any(r.product_name == "Sunflower oil" for r in app.inventory.price_rises(ctx))


def test_the_new_alerts_fire_on_the_samples(world):
    app, samples, _ = world
    active = {k: {a.rule_id for a in app.alerts.view(ctx).active} for k, ctx in samples.items()}
    assert "inventory.price_up" in active["traders"] and "inventory.expired" not in active["traders"]
    assert {"inventory.price_up", "inventory.expired", "inventory.expiring"} <= active["restaurant"]
