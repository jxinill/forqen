"""Payroll: a month's pay per person, finalising and payment, payslips, advances, pay setup and settings. Needs PAYROLL_VIEW."""

from __future__ import annotations

from forqen.i18n import tr


from datetime import date
from html import escape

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
    UNMARKED_SHOWN,
    unmarked_groups,
    ADVANCE_NOTE,
    STATUTORY_NOTE,
    WEEKDAYS,
    AdvanceDraft,
    AdvancePlan,
    ItemKind,
    PayLine,
    PaySetupDraft,
    PayType,
    PayrollMonth,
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

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ...design.formatting import md
from ...state import flash, show_flash, switch_to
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
    rows = [{tr("admin.payroll.name"): x.staff_name, tr("admin.payroll.paid_days"): days_text(x.paid_days), tr("admin.payroll.gross"): money(x.gross_paise), tr("admin.payroll.net"): money(x.net_paise), tr("admin.payroll.paid"): _paid_text(x), tr("admin.payroll.additions"): money(x.additions_paise),
             tr("admin.payroll.deductions"): money(x.deductions_paise), tr("admin.payroll.advance_recovered"): money(x.advance_recovered_paise), tr("admin.payroll.advance_left"): money(x.advance_balance_paise),
             tr("admin.payroll.not_marked"): len(x.unmarked)} for x in view.lines]  # fmt: skip
    return drop_empty_columns(rows, {tr("admin.payroll.additions"): [x.additions_paise for x in view.lines],
                                     tr("admin.payroll.deductions"): [x.deductions_paise for x in view.lines],
                                     tr("admin.payroll.advance_recovered"): [x.advance_recovered_paise for x in view.lines],
                                     tr("admin.payroll.advance_left"): [x.advance_balance_paise for x in view.lines],
                                     tr("admin.payroll.not_marked"): [len(x.unmarked) for x in view.lines]})  # fmt: skip


def drop_empty_columns(rows: list[dict], numbers: dict[str, list[int]]) -> list[dict]:
    """Leave out a column whose figures are all zero (a column of ₹0 says nothing)."""
    empty = {name for name, values in numbers.items() if not any(values)}
    return [{k: v for k, v in r.items() if k not in empty} for r in rows]


def _muted(frame: pd.DataFrame):
    """"Not set" and "Not set up" cells in the muted colour, so what is filled in stands out."""
    from ...design.charts import mode
    from ...design.tokens import THEME

    blank, muted = {tr("admin.payroll.not_set"), tr("admin.payroll.not_set_up")}, THEME[mode()]["text-muted"]  # the reader's mode
    return frame.style.map(lambda v: f"color: {muted}" if v in blank else "")


def _paid_text(x: PayLine) -> str:
    if not x.payments:
        return tr("admin.payroll.not_yet")
    return tr("admin.payroll.paid_on", days=", ".join(sorted({f"{p.paid_on:%d %b}" for p in x.payments}))) if x.unpaid_paise == 0 else tr("admin.payroll.part_paid")


def _month_section(services: AppServices, ctx: BusinessContext, view: PayrollMonth) -> None:
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    label = month_label(view.month)
    rule = view.proration.label + (tr("admin.payroll.the_default") if view.proration_is_default else "")
    rule_text = tr("admin.payroll.monthly_salary_is_prorated_by", value=tr("admin.payroll.finalised") if view.finalised else tr("admin.payroll.draft"), lower=rule.lower())
    if not view.lines:
        empty_state(tr("admin.payroll.no_pay_set_up_for_this"), tr("admin.payroll.set_up_pay_below_then_come"), glyph="₹")
        return
    amounts = [v for x in view.lines for v in (x.gross_paise, x.net_paise, x.additions_paise, x.deductions_paise, x.advance_recovered_paise, x.advance_balance_paise)]
    with money_view(amounts):
        row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-payroll")
        row.metric(tr("admin.payroll.gross"), money(view.gross_paise), border=True, help=rule_text)
        row.metric(tr("admin.payroll.net_payable"), money(view.net_paise), border=True)
        row.metric(tr("admin.payroll.left_to_pay") if view.finalised else tr("admin.payroll.people"), money(view.unpaid_paise) if view.finalised else len(view.lines), border=True)
        st.dataframe(pd.DataFrame(_rows(view)), hide_index=True, width="stretch",
                     column_config={c: st.column_config.TextColumn(c, width="medium") for c in (tr("admin.payroll.name"), tr("admin.payroll.gross"), tr("admin.payroll.net"), tr("admin.payroll.paid"))})  # fmt: skip
    if view.not_set_up:
        st.caption(tr("admin.payroll.no_pay_set_up_so_not", not_set_up=md(', '.join(view.not_set_up))))
    if view.assumption:
        st.warning(md(view.assumption), icon=":material/rule:")
    if not view.finalised:
        _draft_actions(services, ctx, view, edit, label)
    else:
        _payment_actions(services, ctx, view, edit, label)


def _draft_actions(services: AppServices, ctx: BusinessContext, view: PayrollMonth, edit: bool, label: str) -> None:
    if view.unmarked:
        section_title(tr("admin.payroll.days_not_marked", unmarked=len(view.unmarked)), info=tr("admin.payroll.draft_figures_count_these_days_and"))
        groups = unmarked_groups(view.unmarked)
        shown = st.container() if len(groups) <= UNMARKED_SHOWN else st.expander(tr("admin.payroll.people_with_days_not_marked", people=sum(len(g[0]) for g in groups)), icon=":material/event_busy:")
        with shown:
            for names, days in groups:
                st.markdown(f"**{md(', '.join(names))}**: {days} {label}")
        if view.blocking and edit and ctx.role is Role.OWNER and st.button(tr("admin.payroll.accept_count_these_days_as_paid"), icon=":material/rule:", key=f"{KEY}_accept"):
            _do(lambda: services.payroll.accept_unmarked(ctx, view.month), tr("admin.payroll.accepted_as_a_stated_assumption_it"))
    if not edit:
        return
    with st.expander(tr("admin.payroll.add_an_addition_or_deduction"), icon=":material/add:"):
        people = {x.staff_id: x.staff_name for x in view.lines}
        with st.form(f"{KEY}_item_{view.month}", border=False):
            who = st.selectbox(tr("admin.payroll.who"), list(people), format_func=people.get)
            kind = st.radio(tr("admin.payroll.type"), list(ItemKind), format_func=lambda k: str(k.value.capitalize()), horizontal=True)
            text = st.text_input(tr("admin.payroll.label"), max_chars=60, placeholder=tr("admin.payroll.e_g_overtime_bonus_uniform"))
            amount = st.text_input(tr("admin.payroll.amount_in_rupees"))
            saved = st.form_submit_button(tr("admin.payroll.add"))
        if saved:
            _do(lambda: services.payroll.add_item(ctx, view.month, who, kind, text, parse_rupees(amount, tr("admin.payroll.amount"))), tr("admin.payroll.added"))
        for x in view.lines:
            for i in x.items:
                left, right = st.columns([4, 1], vertical_alignment="center")
                left.markdown(f"{md(x.staff_name)}: {md(i.label)}, {'+' if i.kind is ItemKind.ADDITION else '−'}{money(i.amount_paise)}")
                if right.button(tr("admin.payroll.remove"), key=f"{KEY}_item_del_{i.id}"):
                    _do(lambda d=i.id: services.payroll.delete_item(ctx, view.month, d), tr("admin.payroll.removed"))
    if st.button(tr("admin.payroll.finalise", label=label), type="primary", icon=":material/lock:", key=f"{KEY}_finalise", disabled=bool(view.blocking)):
        _do(lambda: services.payroll.finalise(ctx, view.month), tr("admin.payroll.finalised_its_figures_are_locked", label=label))


def _payment_actions(services: AppServices, ctx: BusinessContext, view: PayrollMonth, edit: bool, label: str) -> None:
    if edit:
        suggestions = services.payroll.suggestions(ctx, view.month)
        if suggestions:
            section_title(tr("admin.payroll.already_in_finance"), info=tr("admin.payroll.these_salary_transactions_match_what_is"))
            for s in suggestions:
                t = s.transaction
                st.markdown(f"{t.day:%d %b %Y} · {money(t.amount_paise)} · {md(t.description)} → **{md(s.who)}**")
                a, b = st.columns(2)
                if a.button(tr("admin.payroll.link_it"), key=f"{KEY}_link_{s.key}", type="primary"):
                    _do(lambda x=s: services.payroll.accept_link(ctx, view.month, x.transaction.id, x.staff_ids), tr("admin.payroll.linked_this_salary_is_counted_once"))
                if b.button(tr("admin.payroll.not_this"), key=f"{KEY}_nolink_{s.key}"):
                    _do(lambda x=s: services.payroll.reject_link(ctx, view.month, x.transaction.id), tr("admin.payroll.noted"))
        unpaid = [x for x in view.lines if x.unpaid_paise > 0]
        if unpaid:
            section_title(tr("admin.payroll.record_payment"), info=tr("admin.payroll.this_adds_an_expense_in_finance"))
            with st.form(f"{KEY}_pay_{view.month}", border=False):
                people = {0: tr("admin.payroll.everyone", unpaid_paise=money(view.unpaid_paise)), **{x.staff_id: f"{x.staff_name} ({money(x.unpaid_paise)})" for x in unpaid}}
                who = st.selectbox(tr("admin.payroll.who"), list(people), format_func=people.get)
                left, right = st.columns(2)
                day = left.date_input(tr("admin.payroll.payment_date"), value=services.payroll.today(), max_value=services.payroll.today(), format="DD/MM/YYYY")
                method = right.selectbox(tr("admin.payroll.method"), METHODS)
                separate = st.checkbox(tr("admin.payroll.this_is_separate_from_any_transaction"), disabled=not suggestions)
                paid = st.form_submit_button(tr("admin.payroll.record_payment"), type="primary")
            if paid:
                _do(lambda: services.payroll.record_payment(ctx, view.month, staff_ids=None if who == 0 else [who], day=day, method=method, ignore_matches=separate),
                    tr("admin.payroll.payment_recorded_in_finance"))  # fmt: skip
    _payslips(services, ctx, view)
    if edit:
        with st.expander(tr("admin.payroll.change_a_finalised_month"), icon=":material/lock_open:"):
            payments = sorted({(p.txn_id, p.created_txn, p.paid_on) for x in view.lines for p in x.payments})
            for txn, created, paid_on in payments:
                left, right = st.columns([3, 1], vertical_alignment="center")
                left.markdown(tr("admin.payroll.payment_on", paid_on=paid_on) + ("" if created else tr("admin.payroll.a_linked_transaction_it_stays_in")))
                if right.button(tr("admin.payroll.remove"), key=f"{KEY}_unpay_{txn}"):
                    _do(lambda t=txn: services.payroll.remove_payment(ctx, view.month, t), tr("admin.payroll.payment_removed"))
            st.caption(tr("admin.payroll.reopening_unlocks_the_month_it_needs"))
            if st.button(tr("admin.payroll.reopen", label=label), icon=":material/lock_open:", key=f"{KEY}_reopen", disabled=bool(payments)):
                _do(lambda: services.payroll.reopen(ctx, view.month), tr("admin.payroll.reopened", label=label))


def _payslips(services: AppServices, ctx: BusinessContext, view: PayrollMonth) -> None:
    section_title(tr("admin.payroll.payslips"), info=tr("admin.payroll.whatsapp_opens_with_the_message_filled"))
    people = {x.staff_id or -n: x for n, x in enumerate(view.lines, 1)}
    pick = st.selectbox(tr("admin.payroll.payslip_for"), list(people), format_func=lambda k: str(people[k].staff_name), key=f"{KEY}_slip_{view.month}")
    line = people[pick]
    languages = {s.id: s.language for s in services.admin.staff(ctx)}
    pdf = payslip_pdf(line, view.month, ctx.business, view.proration, view.assumption, language=languages.get(line.staff_id, ""))
    name = file_name(line, view.month)
    a, b = st.columns([1, 2], vertical_alignment="center")
    a.download_button(tr("admin.payroll.download_payslip"), pdf, file_name=name, mime="application/pdf", icon=":material/download:", key=f"{KEY}_dl_{pick}")
    with b:
        share_file_button(pdf, name, "application/pdf", tr("admin.payroll.share_payslip"))
    language = st.radio(tr("admin.payroll.message_language"), list(Language), format_func=lambda x: str(x.label), horizontal=True, key=f"{KEY}_lang_{pick}")
    message = payslip_message(language, line, view.month, ctx.business.name)
    text = st.text_area(tr("admin.payroll.whatsapp_message"), message, key=f"{KEY}_msg_{pick}_{language.value}_{line.paid_paise}", height=90)  # a payment refreshes it
    st.link_button(tr("admin.payroll.open_in_whatsapp"), whatsapp_link("", text), icon=":material/chat:", key=f"{KEY}_wa_{pick}")


def _advances(services: AppServices, ctx: BusinessContext, staff) -> None:
    section_title(tr("admin.payroll.advances"), info=str(ADVANCE_NOTE))
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    balances = services.payroll.advance_balances(ctx)
    if balances:
        with money_view(v for b in balances for v in (b.given_paise, b.recovered_paise, b.balance_paise)):
            st.dataframe(pd.DataFrame([{tr("admin.payroll.name"): b.name, tr("admin.payroll.given"): money(b.given_paise), tr("admin.payroll.recovered"): money(b.recovered_paise), tr("admin.payroll.balance"): money(b.balance_paise)}
                                       for b in balances]), hide_index=True, width="stretch")  # fmt: skip
        with st.expander(tr("admin.payroll.each_advance"), icon=":material/list_alt:"):
            for b in balances:
                for a in b.advances:
                    plan = a.plan.label if a.monthly_paise is None else tr("admin.payroll.per_month", monthly_paise=money(a.monthly_paise))
                    plan += tr("admin.payroll.in_finance") if a.txn_id is not None else tr("admin.payroll.not_in_finance")
                    left, right = st.columns([4, 1], vertical_alignment="center")
                    left.markdown(f"{md(b.name)}, {a.given_on:%d %b %Y}: {money(a.amount_paise)}, {md(plan)}" + (f" · {md(a.reason)}" if a.reason else ""))
                    if edit and right.button(tr("admin.payroll.delete"), key=f"{KEY}_adv_del_{a.id}"):
                        _do(lambda i=a.id: services.payroll.delete_advance(ctx, i), tr("admin.payroll.advance_deleted"))
    else:
        st.caption(tr("admin.payroll.no_advances_recorded"))
    if edit and staff:
        with st.expander(tr("admin.payroll.record_an_advance"), icon=":material/add:"):
            people = {s.id: s.name for s in staff}
            with st.form(f"{KEY}_advance", border=False, clear_on_submit=True):
                who = st.selectbox(tr("admin.payroll.who"), list(people), format_func=people.get)
                left, right = st.columns(2)
                given = left.date_input(tr("admin.payroll.date"), value=services.payroll.today(), max_value=services.payroll.today(), format="DD/MM/YYYY")
                amount = right.text_input(tr("admin.payroll.amount_in_rupees"))
                reason = st.text_input(tr("admin.payroll.reason_stays_in_forqen_never_sent"), max_chars=200)
                plan = st.radio(tr("admin.payroll.recovery"), list(AdvancePlan), format_func=lambda p: str(p.label), horizontal=True)
                monthly = st.text_input(tr("admin.payroll.amount_per_month_in_rupees_for"))
                cash = st.checkbox(tr("admin.payroll.record_the_cash_paid_in_finance"), value=True,
                                   help=tr("admin.payroll.adds_a_salaries_expense_described_as"))  # fmt: skip
                saved = st.form_submit_button(tr("admin.payroll.save_advance"))
            if saved:
                _do(lambda: services.payroll.add_advance(ctx, AdvanceDraft(who, given, parse_rupees(amount, tr("admin.payroll.amount")), reason, plan,
                                                                           parse_rupees(monthly, tr("admin.payroll.amount_per_month")) if plan is AdvancePlan.MONTHLY else None),
                                                         record_in_finance=cash),
                    tr("admin.payroll.advance_recorded_it_is_recovered_from"))  # fmt: skip
    if edit:
        _advance_links(services, ctx, {b.staff_id: b.name for b in balances})


def _advance_links(services: AppServices, ctx: BusinessContext, names: dict[int, str]) -> None:
    for a, t in services.payroll.advance_suggestions(ctx):
        st.markdown(tr("admin.payroll.s_advance_of_on_may_be", staff_id=md(names.get(a.staff_id, '')), amount_paise=money(a.amount_paise), given_on=a.given_on, day=t.day, description=md(t.description)))
        left, right = st.columns(2)
        if left.button(tr("admin.payroll.link_it"), key=f"{KEY}_advlink_{a.id}_{t.id}", type="primary"):
            _do(lambda x=a.id, y=t.id: services.payroll.link_advance(ctx, x, y), tr("admin.payroll.linked_the_advance_is_counted_once"))
        if right.button(tr("admin.payroll.not_this"), key=f"{KEY}_advno_{a.id}_{t.id}"):
            _do(lambda x=a.id, y=t.id: services.payroll.reject_advance_link(ctx, x, y), tr("admin.payroll.noted"))
    for b in services.payroll.advance_balances(ctx):
        for a in b.advances:
            if a.txn_id is None and st.button(tr("admin.payroll.record_the_cash_paid_in_finance_2", name=b.name, amount_paise=money(a.amount_paise)), key=f"{KEY}_advcash_{a.id}"):
                _do(lambda x=a.id: services.payroll.record_advance_cash(ctx, x), tr("admin.payroll.the_cash_paid_is_now_in"))


def _pay_setup(services: AppServices, ctx: BusinessContext, staff) -> None:
    section_title(tr("admin.payroll.pay_setup"), info=tr("admin.payroll.paid_through_payroll_pay_advances_and", staff=count_noun(
        len(staff), tr("admin.payroll.active_staff_member"), tr("admin.payroll.active_staff_members"))))
    edit = ctx.can(Permission.PAYROLL_EDIT) and not ctx.business.is_sample
    today = services.payroll.today()
    setups = services.payroll.setups(ctx)
    rows = []
    with money_view(s.amount_paise for s in setups):
        for person in staff:
            own = [s for s in setups if s.staff_id == person.id]
            current = setup_on(own, today) or (own[-1] if own else None)
            unset = tr("admin.payroll.not_set")
            rows.append({tr("admin.payroll.name"): person.name, tr("admin.payroll.pay"): money(current.amount_paise) if current else tr("admin.payroll.not_set_up"),
                         tr("admin.payroll.type"): str(current.pay_type.label) if current else unset,
                         tr("admin.payroll.weekly_off"): (", ".join(WEEKDAYS[d][:3] for d in current.weekly_off) or unset) if current else unset,
                         tr("admin.payroll.from"): f"{current.effective_from:%d %b %Y}" if current else unset,
                         tr("admin.payroll.bank_or_upi"): (current.payment_details or unset) if current else unset,
                         tr("admin.payroll.changes"): max(0, len(own) - 1)})  # fmt: skip
    rows = drop_empty_columns(rows, {tr("admin.payroll.changes"): [r[tr("admin.payroll.changes")] for r in rows]})
    if rows:
        st.dataframe(_muted(pd.DataFrame(rows)), hide_index=True, width="stretch")
    if not edit or not staff:
        return
    with st.expander(tr("admin.payroll.set_or_change_pay"), icon=":material/edit:"):
        people = {s.id: s.name for s in staff}
        with st.form(f"{KEY}_setup", border=False):
            who = st.selectbox(tr("admin.payroll.who"), list(people), format_func=people.get)
            left, right = st.columns(2)
            kind = left.radio(tr("admin.payroll.pay_type"), list(PayType), format_func=lambda p: str(p.label))
            amount = right.text_input(tr("admin.payroll.amount_in_rupees_per_month_or"))
            off = st.multiselect(tr("admin.payroll.weekly_off_days"), range(7), format_func=lambda d: str(WEEKDAYS[d]))
            start = st.date_input(tr("admin.payroll.effective_from"), value=today, format="DD/MM/YYYY", help=tr("admin.payroll.a_change_from_a_new_date"))
            details = st.text_input(tr("admin.payroll.bank_or_upi_details_optional_never"), max_chars=200)
            saved = st.form_submit_button(tr("admin.payroll.save_pay"), type="primary")
        if saved:
            _do(lambda: services.payroll.save_setup(ctx, PaySetupDraft(who, kind, parse_rupees(amount, tr("admin.payroll.amount")), start, tuple(off), details)), tr("admin.payroll.pay_saved"))


def _settings(services: AppServices, ctx: BusinessContext) -> None:
    proration, is_default, pay_day = services.payroll.settings(ctx)
    with st.container(key="fq-pay-settings"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-pay-settings-head")
        head.html(f'<h2 class="fq-panel-title">{escape(tr("admin.payroll.payroll_settings"))}</h2>', width="stretch")
        if ctx.role is Role.OWNER and not ctx.business.is_sample:
            with head:
                if st.button(tr("admin.payroll.edit"), key=f"{KEY}_settings_edit", icon=":material/edit:"):
                    switch_to("settings-payroll")
        rule = str(proration.label) + (tr("admin.payroll.the_default") if is_default else "")
        day = str(pay_day) if pay_day else tr("admin.payroll.summary_last_day")
        st.html(f'<dl class="fq-summary"><dt>{escape(tr("admin.payroll.summary_proration"))}</dt><dd>{escape(rule)}</dd>'
                f'<dt>{escape(tr("admin.payroll.summary_pay_day"))}</dt><dd>{escape(day)}</dd></dl>')  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("admin.payroll.payroll"), tr("admin.payroll.a_month_s_pay_per_person"), eyebrow=admin_eyebrow(ctx))
    if ctx is None:
        st.info(tr("admin.payroll.you_are_not_a_member_of"), icon=":material/info:")
        return
    ctx.require(Permission.PAYROLL_VIEW)
    show_flash()
    if ctx.business.is_sample:
        notice(tr("admin.payroll.this_is_a_sample_business_with"), title=tr("admin.payroll.sample_business"), tone="neutral")
    notice(STATUTORY_NOTE, title=tr("admin.payroll.not_calculated"), tone="neutral")
    staff = services.payroll.payroll_staff(ctx)
    today = services.payroll.today()
    months = _months(today)
    finalised = [m for m in months if services.payroll.month(ctx, m).finalised]
    latest_open = next_month(finalised[0]) if finalised and next_month(finalised[0]) in months else months[0]
    month = st.selectbox(tr("admin.payroll.month"), months, index=months.index(latest_open), format_func=month_label, key=f"{KEY}_month")
    _month_section(services, ctx, services.payroll.month(ctx, month))
    _advances(services, ctx, staff)
    _pay_setup(services, ctx, staff)
    _settings(services, ctx)
