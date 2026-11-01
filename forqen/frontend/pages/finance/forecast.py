"""Cash forecast: the projected bank-and-cash balance for the next 30, 60 or 90 days, always shown as an estimate, with
what drives each dip, money in and out by week, what is not counted, and the forms for the starting balance, planned
payments, suggestions and the safety buffer. Calculations: forqen/modules/finance/forecast.py."""

from __future__ import annotations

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
DIP_TITLES = {"lowest": "Lowest point", "below_zero": "First day below zero", "below_buffer": "First day below your safety buffer"}


def _rupees(value: float | None) -> int:
    return parse_amount(str(value or 0))


def _balance_form(services: AppServices, ctx: BusinessContext, *, first: bool) -> None:
    today = services.forecast.today()
    with st.form(f"{KEY}_balance", border=not first, clear_on_submit=True):
        st.markdown("**" + ("Add your current bank and cash balance" if first else "Update your balance") + "**")
        left, mid, right = st.columns(3)
        bank = left.number_input("Bank balance (₹)", value=None, step=1000.0, format="%.2f", help="Negative if overdrawn.")
        cash = mid.number_input("Cash in hand (₹)", min_value=0.0, value=0.0, step=500.0, format="%.2f")
        as_of = right.date_input("As of", value=today, max_value=today, format="DD/MM/YYYY")
        if st.form_submit_button("Save balance", type="primary"):
            if bank is None:
                st.error("Enter the bank balance (it can be zero or negative).", icon=":material/error:")
                return
            try:
                services.forecast.enter_balance(ctx, bank_paise=_rupees(bank), cash_paise=_rupees(cash), as_of=as_of)
            except (ForqenError, ValueError) as exc:
                st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
            else:
                flash("Balance saved. The forecast starts from it.")
                st.rerun()


def _summary(fc: Forecast) -> None:
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-forecast")
    with money_view((fc.start.amount_paise, fc.lowest.closing_paise, fc.closing_paise, fc.overdue_not_counted_paise)):
        row.metric("Starting balance", money(fc.start.amount_paise), border=True, help=fc.start.detail + f" (as of {fc.start.as_of:%d %b %Y}).")
        row.metric(f"Lowest in {fc.horizon} days", money(fc.lowest.closing_paise), border=True,
                   delta=f"on {fc.lowest.day:%d %b %Y}", delta_color="off", delta_arrow="off")  # fmt: skip
        row.metric(f"On {fc.end:%d %b %Y}", money(fc.closing_paise), border=True, help="Projected balance at the end of the forecast.")
        row.metric("Overdue, not counted", money(fc.overdue_not_counted_paise), border=True,
                   help="Overdue invoices with no promised payment date. Record a promise in Collections to count one.")  # fmt: skip
        if fc.overdue_not_counted_paise > 0:
            page_link("finance-collections", f"Chase overdue: {money(fc.overdue_not_counted_paise)} not counted", ":material/payments:")


def _forecast(services: AppServices, ctx: BusinessContext, fc: Forecast) -> None:
    today = fc.today
    if fc.start.stale(today):
        notice(f"Your starting balance is from {fc.start.as_of:%d %b %Y}, {fc.start.days_old(today)} days ago. Payments since then are "
               "not in it: enter today's balance for a better forecast.", title="Old starting balance", tone="warning")  # fmt: skip
    notice(fc.summary_line, title="Estimate", tone="neutral")
    _summary(fc)
    if fc.below_zero:
        notice(f"The balance is projected to go below zero on {len(fc.below_zero)} day(s), first on {fc.below_zero[0]:%d %b %Y}.",
               title="Possible shortfall", tone="warning")  # fmt: skip
    elif fc.below_buffer:
        notice(f"The balance is projected to go below your safety buffer of {money(fc.safety_buffer_paise, 0)} on {len(fc.below_buffer)} "
               f"day(s), first on {fc.below_buffer[0]:%d %b %Y}.", title="Below your safety buffer", tone="warning")  # fmt: skip
    show_chart(st, forecast_chart(fc.days, safety_buffer_paise=fc.safety_buffer_paise, lowest_day=fc.lowest.day))
    st.caption("Projected balance at the end of each day. Red line: zero" + (". Dashed line: your safety buffer" if fc.safety_buffer_paise
               is not None else "") + ". Dot: the lowest point.")  # fmt: skip

    section_title("What drives the dips")
    for dip in fc.dips:
        drivers = "; ".join(f"{d.label}{' to ' + d.party if d.party else ''}, {money(d.amount_paise, 0)} on {d.day:%d %b}" for d in dip.drivers)
        st.markdown(f"**{DIP_TITLES[dip.reason]}: {money(dip.day.closing_paise, 0)} on {dip.day.day:%d %b %Y}.** "
                    + (md(f"Largest payments in the week before: {drivers}.") if drivers else "No large payment in the week before."))  # fmt: skip

    section_title("Money in and out by week")
    with money_view(v for w in fc.weeks for v in [*w.by_kind.values(), w.closing_paise]):
        st.dataframe(pd.DataFrame([{"Week": f"{w.start:%d %b} – {w.end:%d %b}",
                                    **{k.label: money(w.by_kind.get(k, 0)) for k in WEEK_COLUMNS
                                       if fc.everyday_included or k not in (ItemKind.EVERYDAY_IN, ItemKind.EVERYDAY_OUT)},
                                    "Balance at week end": money(w.closing_paise)} for w in fc.weeks]),
                     hide_index=True, width="stretch")  # fmt: skip
    if fc.everyday_included and fc.everyday is not None:
        e = fc.everyday
        st.caption(f"Estimated everyday sales and spending: the average of each weekday over the last {e.weeks} weeks, from "
                   f"{e.transactions_used} transactions. Left out so nothing is counted twice: {e.excluded_linked} linked to invoices or "
                   f"bills, {e.excluded_planned} matched to planned payments.")  # fmt: skip

    left, right = st.columns(2, gap="medium")
    with left:
        section_title("Biggest payments coming up")
        if fc.biggest_payments:
            st.dataframe(pd.DataFrame([{"Date": i.day, "Payment": i.label, "To": i.party or "—", "Amount": money(i.amount_paise, 0)}
                                       for i in fc.biggest_payments]), hide_index=True, width="stretch",
                         column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")})  # fmt: skip
        else:
            st.caption("No bills or planned payments in this period.")
    with right:
        section_title("Overdue, not counted")
        if fc.not_counted:
            st.dataframe(pd.DataFrame([{"Customer": n.customer, "Overdue": money(n.amount_paise, 0), "Why": n.reason}
                                       for n in fc.not_counted]), hide_index=True, width="stretch")  # fmt: skip
            page_link("finance-collections", "Record a promised date in Collections", ":material/payments:")
        else:
            st.caption("No overdue invoices.")
    with st.expander("Every item in the forecast", icon=":material/list_alt:"):
        st.dataframe(pd.DataFrame([{"Date": i.day, "Line": i.kind.label, "Item": i.label, "Party": i.party or "—",
                                    "In": money(i.amount_paise, 0) if i.kind.is_in else "", "Out": "" if i.kind.is_in else money(i.amount_paise, 0),
                                    "Note": i.note, "Source": i.ref} for i in fc.items]), hide_index=True, width="stretch",
                     column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")})  # fmt: skip


def _planned(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Planned payments")
    st.caption("Regular payments you expect to make: salaries, rent, EMIs, utilities. They count on every date of their schedule.")
    planned = services.forecast.planned(ctx)
    if planned:
        st.dataframe(pd.DataFrame([{"Payment": p.name, "Category": p.category or "—", "Amount": money(p.amount_paise, 2),
                                    "How often": p.frequency.label, "Next date": p.next_date, "Status": "Active" if p.active else "Paused"}
                                   for p in planned]), hide_index=True, width="stretch",
                     column_config={"Next date": st.column_config.DateColumn("Next date", format="DD MMM YYYY")})  # fmt: skip
    if not can_edit(ctx):
        return
    with st.expander("Add a planned payment", icon=":material/add:"):
        with st.form(f"{KEY}_add_planned", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input("Name", max_chars=80, placeholder="e.g. Salaries")
            category = right.text_input("Category (optional)", max_chars=60, help="Transactions in this category are this payment, so "
                                        "they are not counted again as everyday spending.")  # fmt: skip
            amount = left.number_input("Amount (₹)", min_value=0.0, step=500.0, format="%.2f")
            frequency = right.selectbox("How often", list(Frequency), index=1, format_func=lambda f: f.label)
            next_date = left.date_input("Next date", value=services.forecast.today(), format="DD/MM/YYYY")
            if st.form_submit_button("Save planned payment", type="primary"):
                try:
                    services.forecast.add_planned(ctx, PlannedPaymentDraft(name, _rupees(amount), frequency, next_date, category))
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash(f"Planned payment {name.strip()} saved.")
                    st.rerun()
    if planned:
        with st.expander("Pause or remove a planned payment", icon=":material/edit:"):
            pick = st.selectbox("Planned payment", range(len(planned)), key=f"{KEY}_pick_planned",
                                format_func=lambda n: f"{planned[n].name} · {money(planned[n].amount_paise, 2)}")  # fmt: skip
            p = planned[pick]
            a, b = st.columns(2)
            if a.button("Resume" if not p.active else "Pause", key=f"{KEY}_toggle_{p.id}"):
                try:
                    services.forecast.update_planned(ctx, p.id, PlannedPaymentDraft(p.name, p.amount_paise, p.frequency, p.next_date, p.category),
                                                     active=not p.active)  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"{p.name} {'resumed' if not p.active else 'paused'}.")
                    st.rerun()
            if b.button("Remove", key=f"{KEY}_delete_{p.id}"):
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
    section_title("Suggested planned payments")
    st.caption("Expenses that look regular: the same category and payee, a similar amount, in at least 3 of the last 4 months. "
               "A suggestion does not count in the forecast until you confirm it.")  # fmt: skip
    for s in suggestions[:8]:
        with st.container(border=True):
            st.markdown(f"**{md(s.name)}** · {md(s.category)} · {money(s.amount_paise, 2)} a month (seen in {s.months_seen} months) · "
                        f"next about {s.next_date:%d %b %Y}")  # fmt: skip
            if can_edit(ctx):
                a, b = st.columns(2)
                if a.button("Confirm", key=f"{KEY}_confirm_{s.key}", type="primary"):
                    try:
                        services.forecast.confirm_suggestion(ctx, s.key)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(f"{s.name} added as a planned payment.")
                        st.rerun()
                if b.button("Not a regular payment", key=f"{KEY}_dismiss_{s.key}"):
                    services.forecast.dismiss_suggestion(ctx, s.key)
                    st.rerun()


def _settings(services: AppServices, ctx: BusinessContext) -> None:
    current = services.forecast.settings(ctx)
    with st.expander("Forecast settings", icon=":material/tune:"):
        with st.form(f"{KEY}_settings", border=False):
            buffer = st.number_input("Safety buffer (₹, optional)", min_value=0.0, step=10000.0, format="%.2f",
                                     value=None if current.safety_buffer_paise is None else current.safety_buffer_paise / 100,
                                     help="The least you want in the bank. Days below it are flagged.")  # fmt: skip
            shift = st.toggle("Move expected invoice dates for customers who usually pay late", value=current.shift_by_history,
                              help="Only for customers with at least 3 paid invoices: by their average days late.")  # fmt: skip
            everyday = st.toggle("Include estimated everyday sales and spending by default", value=current.include_everyday)
            if st.form_submit_button("Save settings", type="primary"):
                try:
                    services.forecast.save_settings(ctx, ForecastSettings(None if buffer is None else _rupees(buffer), shift, everyday))
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash("Forecast settings saved.")
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Cash forecast", "What your bank and cash balance may look like in the coming weeks. An estimate, not a guarantee.",
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    start = services.forecast.starting_balance(ctx)
    if start is None:
        empty_state("Add your current bank balance to see a forecast",
                    "Forqen does not know how much money you have today, and never assumes it is zero. Enter today's bank and cash "
                    "balance, or import a bank statement whose balances reconcile.", glyph="₹")  # fmt: skip
        if can_edit(ctx):
            _balance_form(services, ctx, first=True)
        else:
            st.caption("An Owner or Accountant can add the balance.")
        _planned(services, ctx)
        return
    horizon = st.segmented_control("Forecast for", HORIZONS, default=30, format_func=lambda d: f"{d} days", key=f"{KEY}_horizon") or 30
    settings = services.forecast.settings(ctx)
    everyday = st.toggle("Include estimated everyday sales and spending", value=settings.include_everyday, key=f"{KEY}_everyday")
    fc = services.forecast.forecast(ctx, horizon, include_everyday=everyday)
    if fc is not None:
        _forecast(services, ctx, fc)
    if can_edit(ctx):
        with st.expander("Update your balance", icon=":material/account_balance:"):
            _balance_form(services, ctx, first=False)
    _planned(services, ctx)
    _suggestions(services, ctx)
    if can_edit(ctx):
        _settings(services, ctx)
    st.caption(f"A starting balance older than {STALE_DAYS} days is flagged. Forecast from {services.forecast.today():%d %b %Y}"
               f" to {services.forecast.today() + timedelta(days=horizon - 1):%d %b %Y}.")  # fmt: skip


__all__ = ["render"]
