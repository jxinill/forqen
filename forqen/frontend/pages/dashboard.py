"""BusinessOS AI dashboard."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.modules.registry import list_modules
from forqen.services.auth import BusinessContext
from forqen.services.demo_metrics import DemoOverview, demo_overview

from ..design.components import (
    activity_list,
    badge,
    demo_badge,
    demo_data_notice,
    empty_state,
    key_value_list,
    module_grid,
    page_header,
    section_title,
)
from ..design.formatting import lakh, signed
from ..design.theme import CHART_SERIES


def _revenue_chart(overview: DemoOverview, symbol: str) -> alt.Chart:
    rows = [
        {"Month": month, "Series": series, "Value": value}
        for series, values in (("Revenue", overview.revenue_lakh), ("Expenses", overview.expenses_lakh))
        for month, value in zip(overview.months, values, strict=True)
    ]
    return (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("Month:N", sort=list(overview.months), axis=alt.Axis(labelAngle=0, title=None)),
            xOffset=alt.XOffset("Series:N", sort=list(CHART_SERIES)),
            y=alt.Y("Value:Q", title=f"{symbol} lakh", axis=alt.Axis(grid=True, tickCount=5)),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(domain=list(CHART_SERIES), range=list(CHART_SERIES.values())),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[
                alt.Tooltip("Month:N"),
                alt.Tooltip("Series:N"),
                alt.Tooltip("Value:Q", title=f"{symbol} lakh", format=",.1f"),
            ],
        )
        .properties(height=280)
    )


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        page_header("Welcome to Forqen", "Your BusinessOS AI workspace.")
        empty_state("No business yet", "You are not a member of any business. Ask an owner to invite you.")
        return

    business = ctx.business
    symbol = business.currency.symbol
    page_header(
        f"Welcome, {ctx.principal.user.first_name}",
        "Your BusinessOS AI workspace: finance, sales, inventory and admin in one place. "
        "Finance AI is the first module being built.",
        eyebrow=business.name,
    )
    demo_data_notice()

    section_title("Modules")
    module_grid(list_modules())

    section_title("Business snapshot", badge_html=demo_badge())
    overview = demo_overview(business.id)
    metrics = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics")
    metrics.metric(
        "Revenue this month",
        lakh(overview.latest_revenue, symbol),
        f"{signed(overview.revenue_change_pct, '%')} vs last month",
        border=True,
        chart_data=list(overview.revenue_lakh),
        chart_type="area",
    )
    metrics.metric("Net margin", f"{overview.margin_pct():.1f}%", signed(overview.margin_change_pts, " pts"), border=True)
    metrics.metric(
        "Receivables",
        lakh(overview.receivables_lakh, symbol),
        signed(overview.receivables_change_lakh, " L"),
        delta_color="inverse",
        border=True,
    )
    metrics.metric(
        "Low-stock items",
        str(overview.low_stock_items),
        signed(overview.low_stock_change, decimals=0),
        delta_color="inverse",
        border=True,
    )

    chart_col, side_col = st.columns([2, 1], gap="medium")
    with chart_col, st.container(border=True):
        st.markdown("**Revenue vs expenses**")
        st.caption(f"Last 6 months · {symbol} lakh · synthetic demo data")
        st.altair_chart(_revenue_chart(overview, symbol), width="stretch")

    with side_col:
        with st.container(border=True):
            st.markdown("**Workspace**")
            key_value_list(
                [
                    ("Business type", business.business_type.label),
                    ("Location", business.location),
                    ("Currency", f"{business.currency.code} ({symbol})"),
                    ("Your role", ctx.role.label),
                ]
            )
        with st.container(border=True):
            st.markdown("**AI assistant**")
            if services.ai.available:
                st.html(badge(f"Configured · {services.ai.name.value}", "success", dot=True))
                st.caption("AI features arrive with Finance AI in Phase 1.")
            else:
                st.html(badge("Not configured · optional", "neutral"))
                st.caption("The demo runs without AI or API keys. See Platform settings to connect a provider.")

    if ctx.can(Permission.AUDIT_VIEW):
        section_title("Recent activity")
        with st.container(border=True):
            activity_list(services.businesses.recent_activity(ctx, limit=5))
