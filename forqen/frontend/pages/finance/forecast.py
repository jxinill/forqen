"""Cash forecast: the projected bank-and-cash balance for the next 30, 60 or 90 days, always shown as an estimate, with
what drives each dip, money in and out by week, what is not counted, and the forms for the starting balance, planned
payments, suggestions and the safety buffer. Calculations: forqen/modules/finance/forecast.py."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

from datetime import timedelta

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.money import money_view
from forqen.modules.finance.forecast import (
    HORIZONS,
    STALE_DAYS,
    Forecast,
    Frequency,
    ItemKind,
    PlannedPaymentDraft,
)
from forqen.modules.finance.forecast_repository import ForecastSettings
from forqen.modules.finance.money import parse_amount
from forqen.services.auth import BusinessContext

from ...design.charts import show_chart
from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ...state import flash, page_link, show_flash
from .charts import forecast_chart
from .common import can_edit, finance_eyebrow, money

KEY = "fin_forecast"
WEEK_COLUMNS = (ItemKind.INVOICE, ItemKind.PROMISE, ItemKind.EVERYDAY_IN, ItemKind.BILL, ItemKind.PLANNED, ItemKind.PAYROLL, ItemKind.EVERYDAY_OUT)
DIP_TITLES = {"lowest": lt("finance.forecast.lowest_point"), "below_zero": lt("finance.forecast.first_day_below_zero"), "below_buffer": lt("finance.forecast.first_day_below_your_safety_buffer")}


def _rupees(value: float | None) -> int:
    return parse_amount(str(value or 0))


def _balance_form(services: AppServices, ctx: BusinessContext, *, first: bool) -> None:
    today = services.forecast.today()
    with st.form(f"{KEY}_balance", border=not first, clear_on_submit=True):
        st.markdown("**" + (tr("finance.forecast.add_your_current_bank_and_cash") if first else tr("finance.forecast.update_your_balance")) + "**")
        left, mid, right = st.columns(3)
        bank = left.number_input(tr("finance.forecast.bank_balance"), value=None, step=1000.0, format="%.2f", help=tr("finance.forecast.negative_if_overdrawn"))
        cash = mid.number_input(tr("finance.forecast.cash_in_hand"), min_value=0.0, value=0.0, step=500.0, format="%.2f")
        as_of = right.date_input(tr("finance.forecast.as_of"), value=today, max_value=today, format="DD/MM/YYYY")
        if st.form_submit_button(tr("finance.forecast.save_balance"), type="primary"):
            if bank is None:
                st.error(tr("finance.forecast.enter_the_bank_balance_it_can"), icon=":material/error:")
                return
            try:
                services.forecast.enter_balance(ctx, bank_paise=_rupees(bank), cash_paise=_rupees(cash), as_of=as_of)
            except (ForqenError, ValueError) as exc:
                st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
            else:
                flash(tr("finance.forecast.balance_saved_the_forecast_starts_from"))
                st.rerun()


def _summary(fc: Forecast) -> None:
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-forecast")
    with money_view((fc.start.amount_paise, fc.lowest.closing_paise, fc.closing_paise, fc.overdue_not_counted_paise)):
        row.metric(tr("finance.forecast.starting_balance"), money(fc.start.amount_paise), border=True, help=fc.start.detail + tr("finance.forecast.as_of_2", as_of=fc.start.as_of))
        row.metric(tr("finance.forecast.lowest_in_days", horizon=fc.horizon), money(fc.lowest.closing_paise), border=True,
                   delta=tr("finance.forecast.on_day", day=f"{fc.lowest.day:%d %b %Y}"), delta_color="off", delta_arrow="off")  # fmt: skip
        row.metric(tr("finance.forecast.on", end=fc.end), money(fc.closing_paise), border=True, help=tr("finance.forecast.projected_balance_at_the_end_of"))
        row.metric(tr("finance.forecast.overdue_not_counted"), money(fc.overdue_not_counted_paise), border=True,
                   help=tr("finance.forecast.overdue_invoices_with_no_promised_payment"))  # fmt: skip
        if fc.overdue_not_counted_paise > 0:
            page_link("payments", tr("finance.forecast.chase_overdue_not_counted", overdue_not_counted_paise=money(fc.overdue_not_counted_paise)), ":material/payments:")


def _forecast(services: AppServices, ctx: BusinessContext, fc: Forecast) -> None:
    today = fc.today
    if fc.start.stale(today):
        notice(tr("finance.forecast.your_starting_balance_is_from_days", as_of=fc.start.as_of, today=fc.start.days_old(today)), title=tr("finance.forecast.old_starting_balance"), tone="warning")  # fmt: skip
    notice(fc.summary_line, title=tr("finance.forecast.estimate"), tone="neutral")
    _summary(fc)
    if fc.below_zero:
        notice(tr("finance.forecast.the_balance_is_projected_to_go", below_zero=len(fc.below_zero), below_zero2=fc.below_zero[0]),
               title=tr("finance.forecast.possible_shortfall"), tone="warning")  # fmt: skip
    elif fc.below_buffer:
        notice(tr("finance.forecast.the_balance_is_projected_to_go_2", safety_buffer_paise=money(fc.safety_buffer_paise, 0), below_buffer=len(fc.below_buffer), below_buffer2=fc.below_buffer[0]), title=tr("finance.forecast.below_your_safety_buffer"), tone="warning")  # fmt: skip
    show_chart(st, forecast_chart(fc.days, safety_buffer_paise=fc.safety_buffer_paise, lowest_day=fc.lowest.day))
    st.caption(tr("finance.forecast.projected_balance_at_the_end_of_2") + (tr("finance.forecast.dashed_line_your_safety_buffer") if fc.safety_buffer_paise
               is not None else "") + tr("finance.forecast.dot_the_lowest_point"))  # fmt: skip

    section_title(tr("finance.forecast.what_drives_the_dips"))
    for dip in fc.dips:
        drivers = "; ".join(tr("finance.forecast.on_2", label=d.label, value=' to ' + d.party if d.party else '', amount_paise=money(d.amount_paise, 0), day=d.day) for d in dip.drivers)
        st.markdown(tr("finance.forecast.on_3", DIP_TITLES=str(DIP_TITLES[dip.reason]), closing_paise=money(dip.day.closing_paise, 0), day=dip.day.day)
                    + (md(tr("finance.forecast.largest_payments_in_the_week_before", drivers=drivers)) if drivers else tr("finance.forecast.no_large_payment_in_the_week")))  # fmt: skip

    section_title(tr("finance.forecast.money_in_and_out_by_week"))
    with money_view(v for w in fc.weeks for v in [*w.by_kind.values(), w.closing_paise]):
        st.dataframe(pd.DataFrame([{tr("finance.forecast.week"): f"{w.start:%d %b} – {w.end:%d %b}",
                                    **{k.label: money(w.by_kind.get(k, 0)) for k in WEEK_COLUMNS
                                       if fc.everyday_included or k not in (ItemKind.EVERYDAY_IN, ItemKind.EVERYDAY_OUT)},
                                    tr("finance.forecast.balance_at_week_end"): money(w.closing_paise)} for w in fc.weeks]),
                     hide_index=True, width="stretch")  # fmt: skip
    if fc.everyday_included and fc.everyday is not None:
        e = fc.everyday
        st.caption(tr("finance.forecast.estimated_everyday_sales_and_spending_the", weeks=e.weeks, transactions_used=e.transactions_used, excluded_linked=e.excluded_linked, excluded_planned=e.excluded_planned))  # fmt: skip

    left, right = st.columns(2, gap="medium")
    with left:
        section_title(tr("finance.forecast.biggest_payments_coming_up"))
        if fc.biggest_payments:
            st.dataframe(pd.DataFrame([{tr("finance.forecast.date"): i.day, tr("finance.forecast.payment"): i.label, tr("finance.forecast.to"): i.party or "—", tr("finance.forecast.amount"): money(i.amount_paise, 0)}
                                       for i in fc.biggest_payments]), hide_index=True, width="stretch",
                         column_config={tr("finance.forecast.date"): st.column_config.DateColumn(tr("finance.forecast.date"), format="DD MMM YYYY")})  # fmt: skip
        else:
            st.caption(tr("finance.forecast.no_bills_or_planned_payments_in"))
    with right:
        section_title(tr("finance.forecast.overdue_not_counted"))
        if fc.not_counted:
            st.dataframe(pd.DataFrame([{tr("finance.forecast.customer"): n.customer, tr("finance.forecast.overdue"): money(n.amount_paise, 0), tr("finance.forecast.why"): n.reason}
                                       for n in fc.not_counted]), hide_index=True, width="stretch")  # fmt: skip
            page_link("payments", tr("finance.forecast.record_a_promised_date_in_collections"), ":material/payments:")
        else:
            st.caption(tr("finance.forecast.no_overdue_invoices"))
    with st.expander(tr("finance.forecast.every_item_in_the_forecast"), icon=":material/list_alt:"):
        st.dataframe(pd.DataFrame([{tr("finance.forecast.date"): i.day, tr("finance.forecast.line"): i.kind.label, tr("finance.forecast.item"): i.label, tr("finance.forecast.party"): i.party or "—",
                                    tr("finance.forecast.in"): money(i.amount_paise, 0) if i.kind.is_in else "", tr("finance.forecast.out"): "" if i.kind.is_in else money(i.amount_paise, 0),
                                    tr("finance.forecast.note"): i.note, tr("finance.forecast.source"): i.ref} for i in fc.items]), hide_index=True, width="stretch",
                     column_config={tr("finance.forecast.date"): st.column_config.DateColumn(tr("finance.forecast.date"), format="DD MMM YYYY")})  # fmt: skip


def _planned(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("finance.forecast.planned_payments"))
    st.caption(tr("finance.forecast.regular_payments_you_expect_to_make"))
    planned = services.forecast.planned(ctx)
    if planned:
        st.dataframe(pd.DataFrame([{tr("finance.forecast.payment"): p.name, tr("finance.forecast.category"): p.category or "—", tr("finance.forecast.amount"): money(p.amount_paise, 2),
                                    tr("finance.forecast.how_often"): p.frequency.label, tr("finance.forecast.next_date"): p.next_date, tr("finance.forecast.status"): tr("finance.forecast.active") if p.active else tr("finance.forecast.paused")}
                                   for p in planned]), hide_index=True, width="stretch",
                     column_config={tr("finance.forecast.next_date"): st.column_config.DateColumn(tr("finance.forecast.next_date"), format="DD MMM YYYY")})  # fmt: skip
    if not can_edit(ctx):
        return
    with st.expander(tr("finance.forecast.add_a_planned_payment"), icon=":material/add:"):
        with st.form(f"{KEY}_add_planned", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input(tr("finance.forecast.name"), max_chars=80, placeholder=tr("finance.forecast.e_g_salaries"))
            category = right.text_input(tr("finance.forecast.category_optional"), max_chars=60, help=tr("finance.forecast.transactions_in_this_category_are_this"))  # fmt: skip
            amount = left.number_input(tr("finance.forecast.amount_2"), min_value=0.0, step=500.0, format="%.2f")
            frequency = right.selectbox(tr("finance.forecast.how_often"), list(Frequency), index=1, format_func=lambda f: str(f.label))
            next_date = left.date_input(tr("finance.forecast.next_date"), value=services.forecast.today(), format="DD/MM/YYYY")
            if st.form_submit_button(tr("finance.forecast.save_planned_payment"), type="primary"):
                try:
                    services.forecast.add_planned(ctx, PlannedPaymentDraft(name, _rupees(amount), frequency, next_date, category))
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash(tr("finance.forecast.planned_payment_saved", strip=name.strip()))
                    st.rerun()
    if planned:
        with st.expander(tr("finance.forecast.pause_or_remove_a_planned_payment"), icon=":material/edit:"):
            pick = st.selectbox(tr("finance.forecast.planned_payment"), range(len(planned)), key=f"{KEY}_pick_planned",
                                format_func=lambda n: str(f"{planned[n].name} · {money(planned[n].amount_paise, 2)}"))  # fmt: skip
            p = planned[pick]
            a, b = st.columns(2)
            if a.button(tr("finance.forecast.resume") if not p.active else tr("finance.forecast.pause"), key=f"{KEY}_toggle_{p.id}"):
                try:
                    services.forecast.update_planned(ctx, p.id, PlannedPaymentDraft(p.name, p.amount_paise, p.frequency, p.next_date, p.category),
                                                     active=not p.active)  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"{p.name} {'resumed' if not p.active else 'paused'}.")
                    st.rerun()
            if b.button(tr("finance.forecast.remove"), key=f"{KEY}_delete_{p.id}"):
                try:
                    services.forecast.delete_planned(ctx, p.id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"{p.name} removed.")
                    st.rerun()


def _suggestions(services: AppServices, ctx: BusinessContext) -> None:
    suggestions = services.forecast.suggestions(ctx)
    if not suggestions:
        return
    section_title(tr("finance.forecast.suggested_planned_payments"))
    st.caption(tr("finance.forecast.expenses_that_look_regular_the_same"))  # fmt: skip
    for s in suggestions[:8]:
        with st.container(border=True):
            st.markdown(tr("finance.forecast.a_month_seen_in_months_next", name=md(s.name), category=md(s.category), amount_paise=money(s.amount_paise, 2), months_seen=s.months_seen, next_date=s.next_date))  # fmt: skip
            if can_edit(ctx):
                a, b = st.columns(2)
                if a.button(tr("finance.forecast.confirm"), key=f"{KEY}_confirm_{s.key}", type="primary"):
                    try:
                        services.forecast.confirm_suggestion(ctx, s.key)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(tr("finance.forecast.added_as_a_planned_payment", name=s.name))
                        st.rerun()
                if b.button(tr("finance.forecast.not_a_regular_payment"), key=f"{KEY}_dismiss_{s.key}"):
                    services.forecast.dismiss_suggestion(ctx, s.key)
                    st.rerun()


def _settings(services: AppServices, ctx: BusinessContext) -> None:
    current = services.forecast.settings(ctx)
    with st.expander(tr("finance.forecast.forecast_settings"), icon=":material/tune:"):
        with st.form(f"{KEY}_settings", border=False):
            buffer = st.number_input(tr("finance.forecast.safety_buffer_optional"), min_value=0.0, step=10000.0, format="%.2f",
                                     value=None if current.safety_buffer_paise is None else current.safety_buffer_paise / 100,
                                     help=tr("finance.forecast.the_least_you_want_in_the"))  # fmt: skip
            shift = st.toggle(tr("finance.forecast.move_expected_invoice_dates_for_customers"), value=current.shift_by_history,
                              help=tr("finance.forecast.only_for_customers_with_at_least"))  # fmt: skip
            everyday = st.toggle(tr("finance.forecast.include_estimated_everyday_sales_and_spendin"), value=current.include_everyday)
            if st.form_submit_button(tr("finance.forecast.save_settings"), type="primary"):
                try:
                    services.forecast.save_settings(ctx, ForecastSettings(None if buffer is None else _rupees(buffer), shift, everyday))
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash(tr("finance.forecast.forecast_settings_saved"))
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("finance.forecast.cash_forecast"), tr("finance.forecast.what_your_bank_and_cash_balance"),
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state(tr("finance.forecast.no_business_selected"), tr("finance.forecast.you_are_not_a_member_of"))
        return
    show_flash()
    start = services.forecast.starting_balance(ctx)
    if start is None:
        empty_state(tr("finance.forecast.add_your_current_bank_balance_to"),
                    tr("finance.forecast.forqen_does_not_know_how_much"), glyph="₹")  # fmt: skip
        if can_edit(ctx):
            _balance_form(services, ctx, first=True)
        else:
            st.caption(tr("finance.forecast.an_owner_or_accountant_can_add"))
        _planned(services, ctx)
        return
    today = services.forecast.today()
    chosen = st.session_state.get(f"{KEY}_horizon") or 30
    horizon = st.segmented_control(tr("finance.forecast.forecast_for"), HORIZONS, default=30, format_func=lambda d: str(f"{d} days"), key=f"{KEY}_horizon",
                                   help=tr("finance.forecast.a_starting_balance_older_than_days", STALE_DAYS=STALE_DAYS, today=today,
                                           value=today + timedelta(days=chosen - 1))) or 30  # fmt: skip
    settings = services.forecast.settings(ctx)
    everyday = st.toggle(tr("finance.forecast.include_estimated_everyday_sales_and_spendin_2"), value=settings.include_everyday, key=f"{KEY}_everyday")
    fc = services.forecast.forecast(ctx, horizon, include_everyday=everyday)
    if fc is not None:
        _forecast(services, ctx, fc)
    if can_edit(ctx):
        with st.expander(tr("finance.forecast.update_your_balance"), icon=":material/account_balance:"):
            _balance_form(services, ctx, first=False)
    _planned(services, ctx)
    _suggestions(services, ctx)
    if can_edit(ctx):
        _settings(services, ctx)


__all__ = ["render"]
