"""Supplier prices: recent price rises with their margin effect, a product's cost history by supplier, and the supplier
comparison. Read only; the rules are in forqen/modules/inventory/prices.py."""

from __future__ import annotations

from forqen.i18n import tr


import altair as alt
import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.money import format_percent, money_view, round_half_up
from forqen.modules.inventory.prices import COMPARISON_DAYS, DEFAULT_RISE_PERCENT, MARGIN_ASSUMPTION, CostPoint, SupplierComparison
from forqen.services.auth import BusinessContext

from ...design.charts import axis, show_chart
from ...design.components import empty_state, page_header, section_title
from ...design.formatting import md
from ...state import show_flash
from .common import PRODUCT_KEY, demo_banner, inventory_eyebrow, money

KEY = "inv_prices"


def paise(value) -> int:
    return int(round_half_up(value))


def _rises(services: AppServices, ctx: BusinessContext) -> None:
    threshold = services.inventory.rise_threshold(ctx)
    section_title(tr("inventory.supplier_prices.recent_price_rises"))
    default = tr("inventory.supplier_prices.the_default") if threshold == DEFAULT_RISE_PERCENT else tr("inventory.supplier_prices.the_default_is", DEFAULT_RISE_PERCENT=DEFAULT_RISE_PERCENT)
    st.caption(tr("inventory.supplier_prices.a_rise_of_or_more_in", threshold=threshold, default=default))  # fmt: skip
    rises = services.inventory.price_rises(ctx)
    if not rises:
        empty_state(tr("inventory.supplier_prices.no_recent_price_rises"), tr("inventory.supplier_prices.no_supplier_has_raised_a_price"), glyph="✓")
        return
    effects = services.inventory.margin_effects(ctx, rises)
    with money_view(v for r in rises for v in (paise(r.old_cost_paise), r.new_cost_paise)):
        rows = []
        for r in rises:
            effect = effects.get((r.product_id, r.supplier))
            rows.append({tr("inventory.supplier_prices.product"): r.product_name, tr("inventory.supplier_prices.supplier"): r.supplier, tr("inventory.supplier_prices.unit"): r.unit.label, tr("inventory.supplier_prices.old_cost"): money(paise(r.old_cost_paise)),
                         tr("inventory.supplier_prices.compared_with"): r.old_basis, tr("inventory.supplier_prices.new_cost"): money(r.new_cost_paise), tr("inventory.supplier_prices.rise"): format_percent(r.rise_percent),
                         tr("inventory.supplier_prices.rose_on"): r.risen_on, tr("inventory.supplier_prices.latest_purchase"): r.new_date,
                         tr("inventory.supplier_prices.gross_margin_old_new_cost"): (f"{format_percent(effect.old_margin_percent)} → {format_percent(effect.new_margin_percent)}"
                                                          if effect else tr("inventory.supplier_prices.no_selling_price"))})  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={d: st.column_config.DateColumn(d, format="DD MMM YYYY") for d in (tr("inventory.supplier_prices.rose_on"), tr("inventory.supplier_prices.latest_purchase"))})  # fmt: skip
    st.caption(tr("inventory.supplier_prices.gross_margin_uses_your_average_selling", MARGIN_ASSUMPTION=MARGIN_ASSUMPTION))  # fmt: skip


def history_chart(points: list[CostPoint]) -> alt.Chart:
    frame = pd.DataFrame([{"Date": p.day.isoformat(), "Supplier": p.supplier or tr("inventory.supplier_prices.no_supplier_recorded"), "Unit cost (₹)": p.unit_cost_paise / 100}
                          for p in points])  # fmt: skip
    return (alt.Chart(frame).mark_line(point=True, strokeWidth=2)
            .encode(x=alt.X("Date:T", title=None, axis=alt.Axis(**axis(), format="%b %Y")),
                    y=alt.Y("Unit cost (₹):Q", title=tr("inventory.supplier_prices.unit_cost_title"), scale=alt.Scale(zero=False), axis=alt.Axis(**axis())),
                    color=alt.Color("Supplier:N", title=None),
                    tooltip=[alt.Tooltip("Date:T", title=tr("chart.date")), alt.Tooltip("Supplier:N", title=tr("chart.supplier")), alt.Tooltip("Unit cost (₹):Q", title=tr("inventory.supplier_prices.unit_cost_title"), format=",.2f")])
            .properties(height=280))  # fmt: skip


def show_history(services: AppServices, ctx: BusinessContext, product, *, chart: bool = True) -> None:
    """A product's cost history by supplier. Lines in another unit are listed separately, never mixed with the product's own."""
    points = services.inventory.cost_history(ctx, product.id)
    if not points:
        st.caption(tr("inventory.supplier_prices.no_purchases_of_this_product_are"))
        return
    own = [p for p in points if p.unit is product.unit]
    other = [p for p in points if p.unit is not product.unit]
    if chart and own:
        show_chart(st, history_chart(own))
    with money_view(p.unit_cost_paise for p in points):
        with st.expander(tr("inventory.supplier_prices.all_purchases_per", label=product.unit.label, own=len(own)), icon=":material/list_alt:"):
            st.dataframe(pd.DataFrame([{tr("inventory.supplier_prices.date"): p.day, "Supplier": p.supplier or "—", tr("inventory.supplier_prices.unit"): p.unit.label, tr("inventory.supplier_prices.unit_cost_2"): money(p.unit_cost_paise),
                                        tr("inventory.supplier_prices.quantity"): format(p.quantity, "f"), tr("inventory.supplier_prices.reference"): p.reference or "—"} for p in reversed(own)]),
                         hide_index=True, width="stretch", column_config={tr("inventory.supplier_prices.date"): st.column_config.DateColumn(tr("inventory.supplier_prices.date"), format="DD MMM YYYY")})  # fmt: skip
        if other:
            st.markdown(tr("inventory.supplier_prices.bought_in_another_unit_listed_separately"))
            st.dataframe(pd.DataFrame([{tr("inventory.supplier_prices.date"): p.day, "Supplier": p.supplier or "—", tr("inventory.supplier_prices.unit"): p.unit.label, tr("inventory.supplier_prices.unit_cost_2"): money(p.unit_cost_paise),
                                        tr("inventory.supplier_prices.quantity"): format(p.quantity, "f"), tr("inventory.supplier_prices.reference"): p.reference or "—"} for p in reversed(other)]),
                         hide_index=True, width="stretch", column_config={tr("inventory.supplier_prices.date"): st.column_config.DateColumn(tr("inventory.supplier_prices.date"), format="DD MMM YYYY")})  # fmt: skip


def _history(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.supplier_prices.cost_history"))
    bought = {p.product_id for p in services.inventory.cost_history(ctx)}
    products = [p for p in services.inventory.products(ctx) if p.id in bought]
    if not products:
        empty_state(tr("inventory.supplier_prices.no_purchases_yet"), tr("inventory.supplier_prices.cost_history_starts_with_your_first"), glyph="▦")
        return
    by_id = {p.id: p for p in products}
    ids = list(by_id)
    risen = next((r.product_id for r in services.inventory.price_rises(ctx) if r.product_id in by_id), None)
    current = st.session_state.get(PRODUCT_KEY)
    start = current if current in by_id else risen
    pick = st.selectbox(tr("inventory.supplier_prices.product"), ids, index=ids.index(start) if start in by_id else 0, format_func=lambda i: str(by_id[i].name), key=f"{KEY}_product")
    show_history(services, ctx, by_id[pick])


def comparison_sentence(c: SupplierComparison) -> list[str]:
    """Only between prices in the same unit, each at most 180 days old (the comparison holds no older ones)."""
    out = []
    for unit, best in sorted(c.cheapest.items(), key=lambda kv: kv[0].value):
        others = [x for x in c.prices if x.unit is unit and x is not best]
        versus = ", ".join(tr("inventory.supplier_prices.at", supplier=md(x.supplier), unit_cost_paise=money(x.unit_cost_paise), day=x.day) for x in others)
        out.append(tr("inventory.supplier_prices.is_cheaper_per_against", supplier=md(best.supplier), label=unit.label, unit_cost_paise=money(best.unit_cost_paise), day=best.day, versus=versus))
    return out


def _comparison(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.supplier_prices.supplier_comparison"))
    st.caption(tr("inventory.supplier_prices.products_bought_from_more_than_one", COMPARISON_DAYS=COMPARISON_DAYS))  # fmt: skip
    comparisons = services.inventory.supplier_comparison(ctx)
    if not comparisons:
        st.caption(tr("inventory.supplier_prices.no_product_was_bought_from_more"))
        return
    for c in comparisons:
        with st.container(border=True):
            st.markdown(f"**{md(c.product_name)}**")
            with money_view(x.unit_cost_paise for x in c.prices):
                st.dataframe(pd.DataFrame([{tr("inventory.supplier_prices.supplier"): x.supplier, tr("inventory.supplier_prices.unit"): x.unit.label, tr("inventory.supplier_prices.latest_price"): money(x.unit_cost_paise), tr("inventory.supplier_prices.date"): x.day,
                                            tr("inventory.supplier_prices.days_old"): x.days_old} for x in c.prices]), hide_index=True, width="stretch",
                             column_config={tr("inventory.supplier_prices.date"): st.column_config.DateColumn(tr("inventory.supplier_prices.date"), format="DD MMM YYYY")})  # fmt: skip
                for line in comparison_sentence(c):
                    st.markdown(line)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("inventory.supplier_prices.supplier_prices"), tr("inventory.supplier_prices.what_each_supplier_charged_over_time"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.supplier_prices.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    _rises(services, ctx)
    _history(services, ctx)
    _comparison(services, ctx)


__all__ = ["render", "show_history"]
