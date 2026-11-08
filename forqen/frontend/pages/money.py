"""Money (Money.dc.html): Overview, Cash forecast, Bank and cash, Insights, Metrics and For your CA.

Overview leads with four figures for the chosen period, the dark highlight card (the lowest cash in the next 30 days,
with New invoice and Record expense), the next 30 days of cash with money in and bills marked, and the activity feed
(only finance events, only for people who may see the activity log). Cash forecast leads with its answer and "Chase
overdue". Every figure comes from the existing calculations (finance overview, payables, the cash forecast)."""

from __future__ import annotations

from forqen.i18n import tr

import base64
from datetime import date, datetime, timedelta
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.assistant.core.periods import PeriodName, resolve_period
from forqen.errors import ForqenError
from forqen.models.dates import short_date
from forqen.models.identity import Permission
from forqen.models.money import format_money, format_percent, money_view
from forqen.modules.finance.calculations import TransactionFilter
from forqen.modules.finance.forecast import Forecast, ItemKind
from forqen.services.auth import BusinessContext

from ..design.charts import loss_colour, show_chart, success_colour, value_colour, warning_colour
from ..design.components import empty_state, headline
from ..state import SESSION_PAGES, page_link
from .finance import forecast as forecast_page
from .finance import overview as overview_page
from .finance.charts import _axis, money_unit
from .finance.common import money

PERIODS = (PeriodName.THIS_MONTH, PeriodName.LAST_MONTH, PeriodName.LAST_3_MONTHS, PeriodName.THIS_FINANCIAL_YEAR, PeriodName.ALL)
PERIOD_KEY = "fq_money_period"


def kpi(label: str, value: str, note: str, tone: str = "", *, spark: list[int] | None = None, strong: bool = False) -> str:
    """A figure card (the Home figures' style), with a small line of the last months when there is one."""
    line = _sparkline(spark) if spark and len(spark) > 1 else ""
    return (f'<div class="fq-kpi{" strong" if strong else ""}"><span class="label">{escape(label)}</span>'
            f'<span class="v">{escape(value)}</span><span class="note {tone}">{escape(note)}</span>{line}</div>')  # fmt: skip


def _sparkline(values: list[int]) -> str:
    """A small line of the last months (no axis, no labels: the figure above it is the number to read)."""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    points = " ".join(f"{i * 1000 // (len(values) - 1)},{280 - (v - lo) * 240 // span}" for i, v in enumerate(values))  # whole units of a 1000 × 300 box
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 300" preserveAspectRatio="none"><polyline points="{points}" fill="none" '
           f'stroke="{value_colour()}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')  # the theme's own colour (design tokens)
    return f'<img class="fq-spark" alt="" src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}">'


def kpi_row(cards: list[str], key: str) -> None:
    grid = st.container(horizontal=True, wrap=True, gap="medium", key=key)
    for card in cards:
        grid.html(card)


def _period(services: AppServices):
    today = services.finance.today()
    periods = {name: resolve_period(name.value, today) for name in PERIODS}
    with st.container(horizontal=True, horizontal_alignment="right", key="fq-money-period"):
        choice = st.selectbox(tr("money.period"), list(periods), key=PERIOD_KEY, label_visibility="collapsed", width=260,
                              format_func=lambda n: str(periods[n].label))  # fmt: skip
    return periods[choice]


def go_create(kind: str, url_path: str) -> None:
    """Open a page with its form for `kind` opened (as the "+ New" menu does)."""
    from .shell import SESSION_CREATE

    st.session_state[SESSION_CREATE] = kind
    page = st.session_state.get(SESSION_PAGES, {}).get(url_path)
    if page is not None:
        st.switch_page(page)


# ------------------------------------------------------------------------------------------------------------ Overview


def overview(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("finance.overview.no_business_selected"), tr("finance.overview.you_are_not_a_member_of"))
        return
    if not services.finance.data_state(ctx).is_empty:
        period = _period(services)
        data = services.finance.overview(ctx, TransactionFilter(period.start, period.end))
        history = services.finance.overview(ctx).monthly[-6:]
        _figures(data, services.finance.payables(ctx), history, str(period.label))
        try:
            fc = services.forecast.forecast(ctx, 30)
        except ForqenError:
            fc = None
        left, right = st.columns([2, 3], gap="medium")
        with left:
            _highlight(ctx, fc)
        with right:
            _cash_card(fc)
        _activity(services, ctx)
    overview_page.render(services, ctx, lead=False)


def _figures(data, payables, history, period_label: str) -> None:
    totals, receivables = data.totals, data.receivables
    has = totals.transaction_count > 0
    with money_view([totals.revenue_paise, totals.net_profit_paise, receivables.outstanding_paise, payables.owed_paise]):
        cards = [
            kpi(tr("money.revenue_received"), money(totals.revenue_paise) if has else "—", period_label if has else tr("money.no_transactions"),
                spark=[m.revenue_paise for m in history], strong=True),
            kpi(tr("money.net_loss") if has and totals.net_profit_paise < 0 else tr("money.net_profit"), money(totals.net_profit_paise) if has else "—",
                tr("money.margin", pct=format_percent(totals.profit_margin_pct)) if has and totals.profit_margin_pct is not None else "",
                "good" if has and totals.net_profit_paise >= 0 else "bad", spark=[m.net_profit_paise for m in history]),
            kpi(tr("money.customers_owe_you"), money(receivables.outstanding_paise) if receivables.has_invoices else "—",
                tr("money.overdue_amount", amount=money(receivables.overdue_paise)) if receivables.overdue_paise else
                (tr("money.none_overdue") if receivables.has_invoices else tr("money.no_invoices")), "warn" if receivables.overdue_paise else ""),
            kpi(tr("money.you_owe_suppliers"), money(payables.owed_paise) if payables.open_bills else "—",
                tr("money.overdue_bills", count=payables.overdue_bills) if payables.overdue_bills else
                (tr("money.none_overdue") if payables.open_bills else tr("money.no_bills")), "bad" if payables.overdue_bills else ""),
        ]  # fmt: skip
    kpi_row(cards, "fq-figures-money")


def _highlight(ctx: BusinessContext, fc: Forecast | None) -> None:
    """The dark highlight card: the lowest cash in the next 30 days (an estimate)."""
    with st.container(key="fq-hero-money"):
        st.html(f'<p class="fq-hero-eyebrow">{escape(tr("money.lowest_cash_30_days"))}</p>')
        if fc is None:
            st.html(f'<p class="fq-hero-figure">—</p><p class="fq-hero-note">{escape(tr("money.add_a_balance"))}</p>')
            page_link("money-forecast", tr("money.open_forecast"))
            return
        with money_view((fc.lowest.closing_paise, fc.overdue_not_counted_paise)):
            figure, overdue = money(fc.lowest.closing_paise), money(fc.overdue_not_counted_paise)
        warn = tr("money.may_go_below_zero") if fc.below_zero else tr("money.may_go_below_buffer") if fc.below_buffer else tr("money.stays_above")
        extra = tr("money.overdue_not_counted", amount=overdue) if fc.overdue_not_counted_paise else ""
        st.html(f'<p class="fq-hero-figure{" neg" if fc.lowest.closing_paise < 0 else ""}">{escape(figure)}</p>'
                f'<p class="fq-hero-note">{escape(tr("money.lowest_on", day=short_date(fc.lowest.day)))} {escape(warn)} {escape(extra)}</p>')  # fmt: skip
        if ctx.can(Permission.FINANCE_EDIT):
            with st.container(horizontal=True, wrap=True, gap="small", key="fq-hero-money-actions"):
                with st.container(width="content", key="fq-accent-btn-invoice"):
                    if st.button(tr("money.new_invoice"), key="fq_money_new_invoice", icon=":material/receipt_long:"):
                        go_create("invoice", "payments-documents")
                with st.container(width="content", key="fq-ghost-btn-expense"):
                    if st.button(tr("money.record_expense"), key="fq_money_expense", icon=":material/shopping_bag:"):
                        go_create("expense", "money-bank")


def cash_chart(fc: Forecast, *, height: int = 230) -> alt.Chart:
    """The next days of cash (an estimate): the balance, the safety buffer dashed, money in (green dots) and bills
    and other payments out (red dots)."""
    values = [d.closing_paise for d in fc.days] + ([fc.safety_buffer_paise] if fc.safety_buffer_paise is not None else [])
    divisor, unit = money_unit(max((abs(v) for v in values), default=0))
    by_day = {d.day: d for d in fc.days}
    frame = pd.DataFrame([{"Date": d.day.isoformat(), "Value": d.closing_paise / divisor, "Balance": format_money(d.closing_paise)} for d in fc.days])
    x = alt.X("Date:T", title=None, axis=alt.Axis(format="%d %b", labelAngle=0, tickCount=6, **_axis()))
    layers = [alt.Chart(frame).mark_line(strokeWidth=2.4, color=value_colour(), interpolate="step-after").encode(
        x=x, y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=4, **_axis())),
        tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"), alt.Tooltip("Balance:N", title=tr("finance.charts.projected_balance"))])]  # fmt: skip
    if fc.safety_buffer_paise is not None:
        layers.append(alt.Chart(pd.DataFrame({"y": [fc.safety_buffer_paise / divisor], "label": [tr("finance.charts.safety_buffer")]}))
                      .mark_rule(color=warning_colour(), strokeDash=[6, 4], strokeWidth=1.5).encode(y="y:Q", tooltip=["label:N"]))  # fmt: skip
    marks = [{"Date": i.day.isoformat(), "Value": by_day[i.day].closing_paise / divisor, "What": i.label, "Amount": format_money(i.amount_paise),
              "Kind": tr("money.money_in") if i.kind.is_in else tr("money.money_out")}
             for i in fc.items if i.kind not in (ItemKind.EVERYDAY_IN, ItemKind.EVERYDAY_OUT) and i.day in by_day]  # fmt: skip
    if marks:
        layers.append(alt.Chart(pd.DataFrame(marks)).mark_point(size=60, filled=True, opacity=0.9).encode(
            x=x, y="Value:Q",
            color=alt.Color("Kind:N", scale=alt.Scale(domain=[tr("money.money_in"), tr("money.money_out")], range=[success_colour(), loss_colour()]),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"), "What:N", "Amount:N"]))  # fmt: skip
    return alt.layer(*layers).properties(height=height)


def _cash_card(fc: Forecast | None) -> None:
    with st.container(key="fq-card-cash"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-cash-head")
        head.html(f'<div class="fq-cardhead"><h2>{escape(tr("money.cash_next_30_days"))}</h2></div>', width="stretch")
        with head:
            page_link("money-forecast", tr("money.open_forecast"))
        if fc is None:
            st.html(f'<p class="fq-panel-empty">{escape(tr("money.add_a_balance"))}</p>')
            return
        show_chart(st, cash_chart(fc))
        st.caption(tr("money.chart_note"))


def when(stamp: str) -> str:
    """'Today', 'Yesterday' or '4 Nov', for an activity log time."""
    try:
        day = datetime.fromisoformat(stamp).date()
    except ValueError:
        return ""
    today = date.today()
    return tr("money.today") if day == today else tr("money.yesterday") if day == today - timedelta(days=1) else short_date(day)


def activity_feed(services: AppServices, ctx: BusinessContext, modules: tuple[str, ...], *, key: str) -> None:
    """Recent activity of these modules from the activity log (only for people who may see it, only modules they may see)."""
    entries = services.businesses.activity(ctx, modules, limit=6)
    if not entries:
        return
    with st.container(key=key):
        rows = [f'<div class="fq-cardhead"><h2>{escape(tr("money.activity"))}</h2></div>']
        for e in entries:
            who = e.actor_name or tr("money.forqen")
            rows.append(f'<div class="fq-feed-row"><span class="fq-feed-icon" aria-hidden="true">●</span><span class="t">{escape(e.details)}'
                        f'<small>{escape(when(e.created_at))} · {escape(who)}</small></span></div>')  # fmt: skip
        st.html("".join(rows))


def _activity(services: AppServices, ctx: BusinessContext) -> None:
    activity_feed(services, ctx, ("finance",), key="fq-card-activity")


# ------------------------------------------------------------------------------------------------------- Cash forecast


def forecast(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None and services.forecast.starting_balance(ctx) is not None:
        horizon = st.session_state.get(f"{forecast_page.KEY}_horizon") or 30
        try:
            fc = services.forecast.forecast(ctx, horizon)
        except ForqenError:
            fc = None
        if fc is not None:
            _answer(fc)
    forecast_page.render(services, ctx)


def _answer(fc: Forecast) -> None:
    """The forecast's answer first: will there be enough, and the overdue money not counted, with "Chase overdue"."""
    with money_view((fc.lowest.closing_paise, fc.overdue_not_counted_paise)):
        lowest, overdue = money(fc.lowest.closing_paise), money(fc.overdue_not_counted_paise)
    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(key="fq-strong-card-forecast"):
        tone = "danger" if fc.below_zero else "warning" if fc.below_buffer else "neutral"
        level = tr("money.urgent_estimate") if fc.below_zero else tr("money.important_estimate") if fc.below_buffer else tr("money.estimate")
        first = (tr("money.may_run_short", day=short_date(fc.below_zero[0])) if fc.below_zero
                 else tr("money.may_dip_below_buffer", day=short_date(fc.below_buffer[0])) if fc.below_buffer
                 else tr("money.should_have_enough", days=fc.horizon))  # fmt: skip
        st.html(f'<span class="fq-badge {tone}">{escape(level)}</span>'
                + headline(first, tr("money.lowest_balance", amount=lowest, day=short_date(fc.lowest.day)), level=2, size="figure")
                + f'<p class="fq-answer-note">{escape(fc.summary_line)}</p>')  # fmt: skip
    with right, st.container(key="fq-card-not-counted"):
        st.html(f'<p class="fq-kpi-label">{escape(tr("money.overdue_from_customers"))}</p><p class="fq-kpi-value">{escape(overdue)}</p>'
                f'<p class="fq-panel-empty">{escape(tr("money.overdue_explain"))}</p>')  # fmt: skip
        if fc.overdue_not_counted_paise > 0:
            with st.container(key="fq-strong-btn-chase"):
                page_link("payments", tr("money.chase_overdue"), ":material/payments:")


__all__ = ["activity_feed", "cash_chart", "forecast", "go_create", "kpi", "kpi_row", "overview", "when"]
