"""Payroll: a month's pay per person, finalising and payment, payslips, advances, pay setup and settings. Needs PAYROLL_VIEW."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission, Role
from forqen.models.languages import Language
from forqen.models.money import money_view
from forqen.models.payments import whatsapp_link
from forqen.models.wording import count_noun
from forqen.modules.admin.payroll import (
    ADVANCE_NOTE,
    DEFAULT_PRORATION,
    STATUTORY_NOTE,
    WEEKDAYS,
    AdvanceDraft,
    AdvancePlan,
    ItemKind,
    PayLine,
    PaySetupDraft,
    PayType,
    PayrollMonth,
    Proration,
    days_text,
    month_key,
    month_label,
    next_month,
    parse_rupees,
    setup_on,
)
from forqen.modules.admin.payroll_service import METHODS
from forqen.modules.admin.payslip import file_name, payslip_message, payslip_pdf
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from ..finance.common import money, share_file_button
from .common import admin_eyebrow

KEY = "adm_pay"
MONTHS_SHOWN = 15


def _do(action, message: str) -> None:
    try:
        action()
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    else:
        flash(message)
        st.rerun()


def _months(today: date) -> list[str]:
    month, out = month_key(today.replace(day=1)), []
    year, number = int(month[:4]), int(month[5:])
    for _ in range(MONTHS_SHOWN):
        out.append(f"{year}-{number:02d}")
        year, number = (year - 1, 12) if number == 1 else (year, number - 1)
    return out


def _rows(view: PayrollMonth) -> list[dict]:
    return [{"Name": x.staff_name, "Paid days": days_text(x.paid_days), "Gross": money(x.gross_paise), "Additions": money(x.additions_paise),
             "Deductions": money(x.deductions_paise), "Advance recovered": money(x.advance_recovered_paise), "Net": money(x.net_paise),
             "Advance left": money(x.advance_balance_paise), "Not marked": len(x.unmarked), "Paid": _paid_text(x)} for x in view.lines]  # fmt: skip


def _paid_text(x: PayLine) -> str:
    if not x.payments:
        return "not yet"
    return "paid " + ", ".join(sorted({f"{p.paid_on:%d %b}" for p in x.payments})) if x.unpaid_paise == 0 else "part paid"


def _month_section(services: AppServices, ctx: BusinessContext, view: PayrollMonth) -> None:
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    label = month_label(view.month)
    rule = view.proration.label + (" (the default)" if view.proration_is_default else "")
    st.caption(f"{'Finalised' if view.finalised else 'Draft'}. Monthly salary is prorated by: {rule.lower()}.")
    if not view.lines:
        empty_state("No pay set up for this month", "Set up pay below, then come back to run the month.", glyph="₹")
        return
    amounts = [v for x in view.lines for v in (x.gross_paise, x.net_paise, x.additions_paise, x.deductions_paise, x.advance_recovered_paise, x.advance_balance_paise)]
    with money_view(amounts):
        row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-payroll")
        row.metric("Gross", money(view.gross_paise), border=True)
        row.metric("Net payable", money(view.net_paise), border=True)
        row.metric("Left to pay" if view.finalised else "People", money(view.unpaid_paise) if view.finalised else len(view.lines), border=True)
        st.dataframe(pd.DataFrame(_rows(view)), hide_index=True, width="stretch",
                     column_config={c: st.column_config.TextColumn(c, width="medium") for c in ("Name", "Gross", "Net", "Paid")})  # fmt: skip
    if view.not_set_up:
        st.caption(f"No pay set up, so not in this month: {md(', '.join(view.not_set_up))}.")
    if view.assumption:
        st.warning(md(view.assumption), icon=":material/rule:")
    if not view.finalised:
        _draft_actions(services, ctx, view, edit, label)
    else:
        _payment_actions(services, ctx, view, edit, label)


def _draft_actions(services: AppServices, ctx: BusinessContext, view: PayrollMonth, edit: bool, label: str) -> None:
    if view.unmarked:
        section_title(f"Days not marked ({len(view.unmarked)})")
        st.caption("Draft figures count these days, and days still to come, as paid. Days up to today block finalising until they are marked on the Attendance page, or the Owner accepts them as a stated assumption.")
        per_person: dict[str, list[str]] = {}
        for name, day in view.unmarked:
            per_person.setdefault(name, []).append(f"{day:%d}")
        for name, days in per_person.items():
            st.markdown(f"**{md(name)}**: {', '.join(days)} {label}")
        if view.blocking and edit and ctx.role is Role.OWNER and st.button("Accept: count these days as paid", icon=":material/rule:", key=f"{KEY}_accept"):
            _do(lambda: services.payroll.accept_unmarked(ctx, view.month), "Accepted as a stated assumption. It is shown on the payslips.")
    if not edit:
        return
    with st.expander("Add an addition or deduction", icon=":material/add:"):
        people = {x.staff_id: x.staff_name for x in view.lines}
        with st.form(f"{KEY}_item_{view.month}", border=False):
            who = st.selectbox("Who", list(people), format_func=people.get)
            kind = st.radio("Type", list(ItemKind), format_func=lambda k: k.value.capitalize(), horizontal=True)
            text = st.text_input("Label", max_chars=60, placeholder="e.g. Overtime, Bonus, Uniform")
            amount = st.text_input("Amount in rupees")
            saved = st.form_submit_button("Add")
        if saved:
            _do(lambda: services.payroll.add_item(ctx, view.month, who, kind, text, parse_rupees(amount, "Amount")), "Added.")
        for x in view.lines:
            for i in x.items:
                left, right = st.columns([4, 1], vertical_alignment="center")
                left.markdown(f"{md(x.staff_name)}: {md(i.label)}, {'+' if i.kind is ItemKind.ADDITION else '−'}{money(i.amount_paise)}")
                if right.button("Remove", key=f"{KEY}_item_del_{i.id}"):
                    _do(lambda d=i.id: services.payroll.delete_item(ctx, view.month, d), "Removed.")
    if st.button(f"Finalise {label}", type="primary", icon=":material/lock:", key=f"{KEY}_finalise", disabled=bool(view.blocking)):
        _do(lambda: services.payroll.finalise(ctx, view.month), f"Finalised {label}. Its figures are locked.")


def _payment_actions(services: AppServices, ctx: BusinessContext, view: PayrollMonth, edit: bool, label: str) -> None:
    if edit:
        suggestions = services.payroll.suggestions(ctx, view.month)
        if suggestions:
            section_title("Already in Finance?")
            st.caption("These salary transactions match what is unpaid. Link one, or say it is something else. Forqen never links them by itself.")
            for s in suggestions:
                t = s.transaction
                st.markdown(f"{t.day:%d %b %Y} · {money(t.amount_paise)} · {md(t.description)} → **{md(s.who)}**")
                a, b = st.columns(2)
                if a.button("Link it", key=f"{KEY}_link_{s.key}", type="primary"):
                    _do(lambda x=s: services.payroll.accept_link(ctx, view.month, x.transaction.id, x.staff_ids), "Linked. This salary is counted once.")
                if b.button("Not this", key=f"{KEY}_nolink_{s.key}"):
                    _do(lambda x=s: services.payroll.reject_link(ctx, view.month, x.transaction.id), "Noted.")
        unpaid = [x for x in view.lines if x.unpaid_paise > 0]
        if unpaid:
            section_title("Record payment")
            st.caption("This adds an expense in Finance in the Salaries category. Its description never names the person, because anyone who may view Finance can see it.")
            with st.form(f"{KEY}_pay_{view.month}", border=False):
                people = {0: f"Everyone ({money(view.unpaid_paise)})", **{x.staff_id: f"{x.staff_name} ({money(x.unpaid_paise)})" for x in unpaid}}
                who = st.selectbox("Who", list(people), format_func=people.get)
                left, right = st.columns(2)
                day = left.date_input("Payment date", value=services.payroll.today(), max_value=services.payroll.today(), format="DD/MM/YYYY")
                method = right.selectbox("Method", METHODS)
                separate = st.checkbox("This is separate from any transaction suggested above", disabled=not suggestions)
                paid = st.form_submit_button("Record payment", type="primary")
            if paid:
                _do(lambda: services.payroll.record_payment(ctx, view.month, staff_ids=None if who == 0 else [who], day=day, method=method, ignore_matches=separate),
                    "Payment recorded in Finance.")  # fmt: skip
    _payslips(services, ctx, view)
    if edit:
        with st.expander("Change a finalised month", icon=":material/lock_open:"):
            payments = sorted({(p.txn_id, p.created_txn, p.paid_on) for x in view.lines for p in x.payments})
            for txn, created, paid_on in payments:
                left, right = st.columns([3, 1], vertical_alignment="center")
                left.markdown(f"Payment on {paid_on:%d %b %Y}" + ("" if created else " (a linked transaction: it stays in Finance)"))
                if right.button("Remove", key=f"{KEY}_unpay_{txn}"):
                    _do(lambda t=txn: services.payroll.remove_payment(ctx, view.month, t), "Payment removed.")
            st.caption("Reopening unlocks the month. It needs its payments removed first, and it is recorded in the activity log.")
            if st.button(f"Reopen {label}", icon=":material/lock_open:", key=f"{KEY}_reopen", disabled=bool(payments)):
                _do(lambda: services.payroll.reopen(ctx, view.month), f"Reopened {label}.")


def _payslips(services: AppServices, ctx: BusinessContext, view: PayrollMonth) -> None:
    section_title("Payslips")
    people = {x.staff_id or -n: x for n, x in enumerate(view.lines, 1)}
    pick = st.selectbox("Payslip for", list(people), format_func=lambda k: people[k].staff_name, key=f"{KEY}_slip_{view.month}")
    line = people[pick]
    pdf = payslip_pdf(line, view.month, ctx.business, view.proration, view.assumption)
    name = file_name(line, view.month)
    a, b = st.columns([1, 2], vertical_alignment="center")
    a.download_button("Download payslip", pdf, file_name=name, mime="application/pdf", icon=":material/download:", key=f"{KEY}_dl_{pick}")
    with b:
        share_file_button(pdf, name, "application/pdf", "Share payslip")
    language = st.radio("Message language", list(Language), format_func=lambda x: x.label, horizontal=True, key=f"{KEY}_lang_{pick}")
    message = payslip_message(language, line, view.month, ctx.business.name)
    text = st.text_area("WhatsApp message", message, key=f"{KEY}_msg_{pick}_{language.value}_{line.paid_paise}", height=90)  # a payment refreshes it
    st.link_button("Open in WhatsApp", whatsapp_link("", text), icon=":material/chat:", key=f"{KEY}_wa_{pick}")
    st.caption("WhatsApp opens with the message filled in; you choose the contact and attach the payslip. Forqen sends nothing.")


def _advances(services: AppServices, ctx: BusinessContext, staff) -> None:
    section_title("Advances")
    st.caption(ADVANCE_NOTE)
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    balances = services.payroll.advance_balances(ctx)
    if balances:
        with money_view(v for b in balances for v in (b.given_paise, b.recovered_paise, b.balance_paise)):
            st.dataframe(pd.DataFrame([{"Name": b.name, "Given": money(b.given_paise), "Recovered": money(b.recovered_paise), "Balance": money(b.balance_paise)}
                                       for b in balances]), hide_index=True, width="stretch")  # fmt: skip
        with st.expander("Each advance", icon=":material/list_alt:"):
            for b in balances:
                for a in b.advances:
                    plan = a.plan.label if a.monthly_paise is None else f"{money(a.monthly_paise)} per month"
                    plan += ", in Finance" if a.txn_id is not None else ", not in Finance"
                    left, right = st.columns([4, 1], vertical_alignment="center")
                    left.markdown(f"{md(b.name)}, {a.given_on:%d %b %Y}: {money(a.amount_paise)}, {md(plan)}" + (f" · {md(a.reason)}" if a.reason else ""))
                    if edit and right.button("Delete", key=f"{KEY}_adv_del_{a.id}"):
                        _do(lambda i=a.id: services.payroll.delete_advance(ctx, i), "Advance deleted.")
    else:
        st.caption("No advances recorded.")
    if edit and staff:
        with st.expander("Record an advance", icon=":material/add:"):
            people = {s.id: s.name for s in staff}
            with st.form(f"{KEY}_advance", border=False, clear_on_submit=True):
                who = st.selectbox("Who", list(people), format_func=people.get)
                left, right = st.columns(2)
                given = left.date_input("Date", value=services.payroll.today(), max_value=services.payroll.today(), format="DD/MM/YYYY")
                amount = right.text_input("Amount in rupees")
                reason = st.text_input("Reason (stays in Forqen, never sent to AI)", max_chars=200)
                plan = st.radio("Recovery", list(AdvancePlan), format_func=lambda p: p.label, horizontal=True)
                monthly = st.text_input("Amount per month in rupees (for a fixed amount per month)")
                cash = st.checkbox("Record the cash paid in Finance", value=True,
                                   help="Adds a Salaries expense described as a staff advance, with no name in it. Leave this off if the transaction is already in Finance: it is then suggested below.")  # fmt: skip
                saved = st.form_submit_button("Save advance")
            if saved:
                _do(lambda: services.payroll.add_advance(ctx, AdvanceDraft(who, given, parse_rupees(amount, "Amount"), reason, plan,
                                                                           parse_rupees(monthly, "Amount per month") if plan is AdvancePlan.MONTHLY else None),
                                                         record_in_finance=cash),
                    "Advance recorded. It is recovered from payroll by its plan.")  # fmt: skip
    if edit:
        _advance_links(services, ctx, {b.staff_id: b.name for b in balances})


def _advance_links(services: AppServices, ctx: BusinessContext, names: dict[int, str]) -> None:
    for a, t in services.payroll.advance_suggestions(ctx):
        st.markdown(f"**{md(names.get(a.staff_id, ''))}**'s advance of {money(a.amount_paise)} on {a.given_on:%d %b %Y} may be this transaction: {t.day:%d %b %Y}, {md(t.description)}.")
        left, right = st.columns(2)
        if left.button("Link it", key=f"{KEY}_advlink_{a.id}_{t.id}", type="primary"):
            _do(lambda x=a.id, y=t.id: services.payroll.link_advance(ctx, x, y), "Linked. The advance is counted once.")
        if right.button("Not this", key=f"{KEY}_advno_{a.id}_{t.id}"):
            _do(lambda x=a.id, y=t.id: services.payroll.reject_advance_link(ctx, x, y), "Noted.")
    for b in services.payroll.advance_balances(ctx):
        for a in b.advances:
            if a.txn_id is None and st.button(f"Record the cash paid in Finance: {b.name}, {money(a.amount_paise)}", key=f"{KEY}_advcash_{a.id}"):
                _do(lambda x=a.id: services.payroll.record_advance_cash(ctx, x), "The cash paid is now in Finance.")


def _pay_setup(services: AppServices, ctx: BusinessContext, staff) -> None:
    section_title("Pay setup")
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    today = services.payroll.today()
    setups = services.payroll.setups(ctx)
    rows = []
    with money_view(s.amount_paise for s in setups):
        for person in staff:
            own = [s for s in setups if s.staff_id == person.id]
            current = setup_on(own, today) or (own[-1] if own else None)
            rows.append({"Name": person.name, "Pay": money(current.amount_paise) if current else "not set up", "Type": current.pay_type.label if current else "",
                         "Weekly off": ", ".join(WEEKDAYS[d][:3] for d in current.weekly_off) if current else "", "From": current.effective_from if current else None,
                         "Bank or UPI": current.payment_details if current else "", "Changes": max(0, len(own) - 1)})  # fmt: skip
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={"From": st.column_config.DateColumn("From", format="DD MMM YYYY")})
    if not edit or not staff:
        return
    with st.expander("Set or change pay", icon=":material/edit:"):
        st.caption("A change from a new date keeps the earlier pay: a month with both is worked out day by day.")
        people = {s.id: s.name for s in staff}
        with st.form(f"{KEY}_setup", border=False):
            who = st.selectbox("Who", list(people), format_func=people.get)
            left, right = st.columns(2)
            kind = left.radio("Pay type", list(PayType), format_func=lambda p: p.label)
            amount = right.text_input("Amount in rupees (per month, or per day for a daily wage)")
            off = st.multiselect("Weekly off days", range(7), format_func=lambda d: WEEKDAYS[d])
            start = st.date_input("Effective from", value=today, format="DD/MM/YYYY")
            details = st.text_input("Bank or UPI details (optional; never sent to AI)", max_chars=200)
            saved = st.form_submit_button("Save pay", type="primary")
        if saved:
            _do(lambda: services.payroll.save_setup(ctx, PaySetupDraft(who, kind, parse_rupees(amount, "Amount"), start, tuple(off), details)), "Pay saved.")


def _settings(services: AppServices, ctx: BusinessContext) -> None:
    proration, is_default, pay_day = services.payroll.settings(ctx)
    section_title("Payroll settings")
    st.caption(f"Monthly salary is prorated by: {proration.label.lower()}{' (the default)' if is_default else ''}. It is shown on every payslip. "
               f"Salaries are paid on: {f'day {pay_day} of the month' if pay_day else 'the last day of the month (the default)'}.")  # fmt: skip
    if ctx.role is not Role.OWNER or ctx.business.is_sample:
        return
    with st.expander("Change (Owner only)", icon=":material/tune:"):
        with st.form(f"{KEY}_settings", border=False):
            choices = [None, *Proration]
            rule = st.selectbox("How monthly salary is prorated", choices, index=0 if is_default else choices.index(proration),
                                format_func=lambda p: f"{DEFAULT_PRORATION.label} (the default)" if p is None else p.label)  # fmt: skip
            day = st.number_input("Pay day of the month. Blank means the last day, the default", min_value=1, max_value=31, value=pay_day, step=1)
            saved = st.form_submit_button("Save settings")
        if saved:
            _do(lambda: services.payroll.save_settings(ctx, rule, None if day is None else int(day)), "Payroll settings saved.")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Payroll", "A month's pay per person, worked out from attendance and pay setup.", eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    ctx.require(Permission.PAYROLL_VIEW)
    show_flash()
    if ctx.business.is_sample:
        notice("This is a sample business with synthetic staff and pay: its payroll stays as it is.", title="Sample business", tone="neutral")
    notice(STATUTORY_NOTE, title="Not calculated", tone="neutral")
    staff = services.payroll.payroll_staff(ctx)
    today = services.payroll.today()
    months = _months(today)
    finalised = [m for m in months if services.payroll.month(ctx, m).finalised]
    latest_open = next_month(finalised[0]) if finalised and next_month(finalised[0]) in months else months[0]
    month = st.selectbox("Month", months, index=months.index(latest_open), format_func=month_label, key=f"{KEY}_month")
    _month_section(services, ctx, services.payroll.month(ctx, month))
    _advances(services, ctx, staff)
    _pay_setup(services, ctx, staff)
    _settings(services, ctx)
    st.caption(f"{count_noun(len(staff), 'active staff member', 'active staff members')} paid through payroll. Pay, advances and payslips are visible only to the Owner and Accountants.")
