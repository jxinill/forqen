"""BusinessOS AI dashboard."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.modules.registry import list_modules
from forqen.services.auth import BusinessContext

from ..design.components import (
    activity_list,
    badge,
    demo_badge,
    empty_state,
    key_value_list,
    module_grid,
    notice,
    page_header,
    section_title,
)
from ..state import page_link
from .finance.charts import revenue_expense_chart
from .finance.common import money


def _finance_snapshot(services: AppServices, ctx: BusinessContext) -> None:
    """Real figures from Finance AI (all dates), or an empty state. Never invented numbers."""
    state = services.finance.data_state(ctx)
    section_title(
        "Business snapshot",
        badge_html=demo_badge() if state.has_demo else badge("From Finance AI · calculated", "primary"),
    )
    if state.is_empty:
        empty_state(
            "No financial records yet",
            "Import your transactions in Finance AI to see revenue, expenses, profit and money owed to you here.",
            glyph="₹",
        )
        page_link("finance-import", "Import records in Finance AI", ":material/upload_file:")
        return

    if state.has_demo:
        notice("These figures come from synthetic DEMO DATA, not real business records.", title="DEMO DATA", tone="warning")
    overview = services.finance.overview(ctx)
    totals, receivables = overview.totals, overview.receivables
    recent = overview.monthly[-6:]
    metrics = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics")
    metrics.metric(
        "Revenue (all records)",
        money(totals.revenue_paise),
        border=True,
        chart_data=[m.revenue_paise / 100 for m in recent] if len(recent) > 1 else None,
        chart_type="area",
    )
    metrics.metric("Expenses (all records)", money(totals.expenses_paise), border=True)
    metrics.metric("Net loss" if totals.net_profit_paise < 0 else "Net profit", money(totals.net_profit_paise), border=True)
    metrics.metric(
        "Owed by customers",
        money(receivables.outstanding_paise),
        delta=f"{money(receivables.overdue_paise)} overdue" if receivables.overdue_count else None,
        delta_color="inverse",
        delta_arrow="off",
        border=True,
    )

    chart_col, side_col = st.columns([2, 1], gap="medium")
    with chart_col, st.container(border=True):
        st.markdown("**Revenue vs expenses**")
        if recent:
            st.caption(f"Last {len(recent)} month(s) with records")
            st.altair_chart(revenue_expense_chart(recent), width="stretch")
        else:
            st.caption("No transactions yet. Invoices are tracked, but invoices alone are not revenue.")
        page_link("finance", "Open Finance overview", ":material/monitoring:")
    with side_col:
        _side_panels(services, ctx)


def _side_panels(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    with st.container(border=True):
        st.markdown("**Workspace**")
        key_value_list(
            [
                ("Business type", business.business_type.label),
                ("Location", business.location),
                ("Currency", f"{business.currency.code} ({business.currency.symbol})"),
                ("Your role", ctx.role.label),
            ]
        )
    with st.container(border=True):
        st.markdown("**AI assistant**")
        if services.ai.available:
            st.html(badge(f"Configured · {services.ai.name.value}", "success", dot=True))
            st.caption("Finance insights currently use transparent rules. An AI provider can be connected to them later.")
        else:
            st.html(badge("Not configured · optional", "neutral"))
            st.caption("Finance insights use transparent rules and need no AI or API key.")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        page_header("Welcome to Forqen", "Your BusinessOS AI workspace.")
        empty_state("No business yet", "You are not a member of any business. Ask an owner to invite you.")
        return

    page_header(
        f"Welcome, {ctx.principal.user.first_name}",
        "Your BusinessOS AI workspace: finance, sales, inventory and admin in one place. "
        "Finance AI is available now.",
        eyebrow=ctx.business.name,
    )

    section_title("Modules")
    module_grid(list_modules())

    if ctx.can(Permission.FINANCE_VIEW):
        _finance_snapshot(services, ctx)
    else:
        _side_panels(services, ctx)

    if ctx.can(Permission.AUDIT_VIEW):
        section_title("Recent activity")
        with st.container(border=True):
            activity_list(services.businesses.recent_activity(ctx, limit=5))
