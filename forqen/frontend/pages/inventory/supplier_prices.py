"""Supplier prices: recent price rises with their margin effect, a product's cost history by supplier, and the supplier
comparison. Read only; the rules are in forqen/modules/inventory/prices.py."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import format_percent, money_view, round_half_up
from forqen.modules.inventory.prices import COMPARISON_DAYS, DEFAULT_RISE_PERCENT, MARGIN_ASSUMPTION, CostPoint, SupplierComparison
from forqen.services.auth import BusinessContext

from ...design.charts import AXIS, show_chart
from ...design.components import empty_state, page_header, section_title
from ...design.formatting import md
from ...state import show_flash
from .common import PRODUCT_KEY, demo_banner, inventory_eyebrow, money

KEY = "inv_prices"


def paise(value) -> int:
    return int(round_half_up(value))


def _rises(services: AppServices, ctx: BusinessContext) -> None:
    threshold = services.inventory.rise_threshold(ctx)
    section_title("Recent price rises")
    default = " (the default)" if threshold == DEFAULT_RISE_PERCENT else f" (the default is {DEFAULT_RISE_PERCENT}%)"
    st.caption(f"A rise of {threshold}% or more{default}, in the same unit. Change it in Settings → Alerts. By default a product compares "
               "with the last purchase from the same supplier, and a product that tracks expiry with that supplier's 90 day average; "
               "a product can set its own comparison and threshold, or mute its price alert, on its Product stock page or from the alert.")  # fmt: skip
    rises = services.inventory.price_rises(ctx)
    if not rises:
        empty_state("No recent price rises", "No supplier has raised a price by this much in the last 90 days.", glyph="✓")
        return
    effects = services.inventory.margin_effects(ctx, rises)
    with money_view(v for r in rises for v in (paise(r.old_cost_paise), r.new_cost_paise)):
        rows = []
        for r in rises:
            effect = effects.get((r.product_id, r.supplier))
            rows.append({"Product": r.product_name, "Supplier": r.supplier, "Unit": r.unit.label, "Old cost": money(paise(r.old_cost_paise)),
                         "Compared with": r.old_basis, "New cost": money(r.new_cost_paise), "Rise": format_percent(r.rise_percent),
                         "Rose on": r.risen_on, "Latest purchase": r.new_date,
                         "Gross margin, old → new cost": (f"{format_percent(effect.old_margin_percent)} → {format_percent(effect.new_margin_percent)}"
                                                          if effect else "no selling price")})  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={d: st.column_config.DateColumn(d, format="DD MMM YYYY") for d in ("Rose on", "Latest purchase")})  # fmt: skip
    st.caption(f"Gross margin uses your average selling price over the last 90 days, or the product's default selling price. "
               f"{MARGIN_ASSUMPTION}")  # fmt: skip


def history_chart(points: list[CostPoint]) -> alt.Chart:
    frame = pd.DataFrame([{"Date": p.day.isoformat(), "Supplier": p.supplier or "No supplier recorded", "Unit cost (₹)": p.unit_cost_paise / 100}
                          for p in points])  # fmt: skip
    return (alt.Chart(frame).mark_line(point=True, strokeWidth=2)
            .encode(x=alt.X("Date:T", title=None, axis=alt.Axis(**AXIS, format="%b %Y")),
                    y=alt.Y("Unit cost (₹):Q", scale=alt.Scale(zero=False), axis=alt.Axis(**AXIS)),
                    color=alt.Color("Supplier:N", title=None),
                    tooltip=["Date:T", "Supplier:N", alt.Tooltip("Unit cost (₹):Q", format=",.2f")])
            .properties(height=280))  # fmt: skip


def show_history(services: AppServices, ctx: BusinessContext, product, *, chart: bool = True) -> None:
    """A product's cost history by supplier. Lines in another unit are listed separately, never mixed with the product's own."""
    points = services.inventory.cost_history(ctx, product.id)
    if not points:
        st.caption("No purchases of this product are recorded yet.")
        return
    own = [p for p in points if p.unit is product.unit]
    other = [p for p in points if p.unit is not product.unit]
    if chart and own:
        show_chart(st, history_chart(own))
    with money_view(p.unit_cost_paise for p in points):
        with st.expander(f"All purchases, per {product.unit.label} ({len(own)})", icon=":material/list_alt:"):
            st.dataframe(pd.DataFrame([{"Date": p.day, "Supplier": p.supplier or "—", "Unit": p.unit.label, "Unit cost": money(p.unit_cost_paise),
                                        "Quantity": format(p.quantity, "f"), "Reference": p.reference or "—"} for p in reversed(own)]),
                         hide_index=True, width="stretch", column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")})  # fmt: skip
        if other:
            st.markdown("**Bought in another unit** · listed separately, never converted or compared")
            st.dataframe(pd.DataFrame([{"Date": p.day, "Supplier": p.supplier or "—", "Unit": p.unit.label, "Unit cost": money(p.unit_cost_paise),
                                        "Quantity": format(p.quantity, "f"), "Reference": p.reference or "—"} for p in reversed(other)]),
                         hide_index=True, width="stretch", column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")})  # fmt: skip


def _history(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Cost history")
    bought = {p.product_id for p in services.inventory.cost_history(ctx)}
    products = [p for p in services.inventory.products(ctx) if p.id in bought]
    if not products:
        empty_state("No purchases yet", "Cost history starts with your first purchase.", glyph="▦")
        return
    by_id = {p.id: p for p in products}
    ids = list(by_id)
    risen = next((r.product_id for r in services.inventory.price_rises(ctx) if r.product_id in by_id), None)
    current = st.session_state.get(PRODUCT_KEY)
    start = current if current in by_id else risen
    pick = st.selectbox("Product", ids, index=ids.index(start) if start in by_id else 0, format_func=lambda i: by_id[i].name, key=f"{KEY}_product")
    show_history(services, ctx, by_id[pick])


def comparison_sentence(c: SupplierComparison) -> list[str]:
    """Only between prices in the same unit, each at most 180 days old (the comparison holds no older ones)."""
    out = []
    for unit, best in sorted(c.cheapest.items(), key=lambda kv: kv[0].value):
        others = [x for x in c.prices if x.unit is unit and x is not best]
        versus = ", ".join(f"{md(x.supplier)} at {money(x.unit_cost_paise)} ({x.day:%d %b %Y})" for x in others)
        out.append(f"**{md(best.supplier)}** is cheaper per {unit.label}: {money(best.unit_cost_paise)} ({best.day:%d %b %Y}), against {versus}.")
    return out


def _comparison(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Supplier comparison")
    st.caption(f"Products bought from more than one supplier in the last {COMPARISON_DAYS} days: each supplier's latest price. “Cheaper” is "
               "said only between prices in the same unit.")  # fmt: skip
    comparisons = services.inventory.supplier_comparison(ctx)
    if not comparisons:
        st.caption("No product was bought from more than one supplier in this time.")
        return
    for c in comparisons:
        with st.container(border=True):
            st.markdown(f"**{md(c.product_name)}**")
            with money_view(x.unit_cost_paise for x in c.prices):
                st.dataframe(pd.DataFrame([{"Supplier": x.supplier, "Unit": x.unit.label, "Latest price": money(x.unit_cost_paise), "Date": x.day,
                                            "Days old": x.days_old} for x in c.prices]), hide_index=True, width="stretch",
                             column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")})  # fmt: skip
                for line in comparison_sentence(c):
                    st.markdown(line)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Supplier prices", "What each supplier charged over time, and where prices have gone up.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    _rises(services, ctx)
    _history(services, ctx)
    _comparison(services, ctx)


__all__ = ["render", "show_history"]
