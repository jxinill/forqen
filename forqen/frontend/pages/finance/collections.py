"""Collections: who to call today about overdue invoices, with WhatsApp reminders and follow-up records.

Ranking and payment-behaviour rules live in forqen/modules/finance/followups.py and are stated on the page. A WhatsApp
reminder is a wa.me link the user opens; ForQen cannot know whether the message was then sent, so opening it is
recorded as "Reminder opened in WhatsApp" and the user can mark it as sent.
"""

from __future__ import annotations

from forqen.i18n import tr

from datetime import date

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.finance.tally.plan import OPENING_LABEL
from forqen.errors import ForqenError
from forqen.models.payments import whatsapp_link
from forqen.modules.finance.followups import (
    MIN_PAID_INVOICES,
    RANKING_RULE,
    CollectionRow,
    FollowUp,
    FollowUpDraft,
    FollowUpKind,
)
from forqen.modules.finance.money import format_inr
from forqen.modules.finance.reminders import Language, Tone, reminder_text
from forqen.models.identity import Permission
from forqen.models.money import format_number, format_percent
from forqen.services.auth import BusinessContext

from ...design.charts import loss_colour
from ...design.components import badge, empty_state, notice, page_header, plain_page, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, finance_eyebrow

KEY = "fin_collect"


def _money(paise: int) -> str:
    return format_inr(paise, decimals=2 if paise % 100 else 0)


def _day(value: date | None) -> str:
    return f"{value:%d %b %Y}" if value else "—"


def _promise(row: CollectionRow) -> str:
    if row.promised_date is None:
        return "—"
    return (tr("finance.collections.passed") if row.promise_passed else "") + _day(row.promised_date)


def _table(rows: list[CollectionRow]) -> pd.DataFrame:
    return pd.DataFrame([{
        "#": n, tr("finance.collections.customer"): r.customer_name, tr("finance.collections.overdue_group"): r.bucket_label, tr("finance.collections.amount_overdue"): _money(r.overdue_paise),
        tr("finance.collections.oldest_invoice"): r.oldest.invoice_number, tr("finance.collections.days_overdue"): r.oldest.days_overdue, tr("finance.collections.last_payment"): _day(r.last_payment),
        tr("finance.collections.last_follow_up"): f"{r.last_followup.label}, {_day(r.last_followup.followup_date)}" if r.last_followup else "—",
        tr("finance.collections.promised_date"): _promise(r),
    } for n, r in enumerate(rows, start=1)])  # fmt: skip


def _highlight(frame: pd.DataFrame):
    return frame.style.apply(lambda col: [f"color: {loss_colour()}; font-weight: 600" if str(v).startswith(tr("finance.collections.passed")) else "" for v in col],
                             subset=[tr("finance.collections.promised_date")])  # fmt: skip


def _opened(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    """Called when the WhatsApp link is clicked: record honestly that the reminder was opened, not that it was sent."""
    try:
        services.finance.record_followup(ctx, FollowUpDraft(row.customer_name, FollowUpKind.WHATSAPP_OPENED, services.finance.today(),
                                                            customer_id=row.customer_id,
                                                            invoice_id=row.oldest.invoice_id))  # fmt: skip
    except ForqenError as exc:
        st.session_state[f"{KEY}_error"] = exc.user_message
    else:
        flash(tr("finance.collections.recorded_reminder_to_opened_in_whatsapp", customer_name=row.customer_name))


def _reminder(services: AppServices, ctx: BusinessContext, row: CollectionRow, number: str) -> None:
    left, right = st.columns(2)
    language = left.radio(tr("finance.collections.language"), list(Language), format_func=lambda x: str(x.label), horizontal=True, key=f"{KEY}_lang_{row.key}")
    tone = right.radio(tr("finance.collections.tone"), list(Tone), format_func=lambda x: str(x.label), horizontal=True, key=f"{KEY}_tone_{row.key}")
    business = ctx.business
    text = reminder_text(language, tone, customer=row.customer_name, business=business.payment_name, invoices=row.invoices,
                         upi_id=business.upi_id)  # fmt: skip
    edited = st.text_area(tr("finance.collections.message_you_can_edit_it_before"), value=text, height=260,
                          key=f"{KEY}_text_{row.key}_{language}_{tone}")  # fmt: skip
    if not business.upi_id and ctx.can(Permission.DATA_CONTROL):
        st.caption(tr("finance.collections.add_your_upi_id_in_settings"))
    st.caption(tr("finance.collections.opens_whatsapp_with_this_message_to", number=number) if number else
               tr("finance.collections.this_customer_has_no_whatsapp_number"))  # fmt: skip
    st.link_button(tr("finance.collections.open_in_whatsapp"), whatsapp_link(number, edited), icon=":material/chat:", type="primary",
                   on_click=_opened, args=(services, ctx, row), key=f"{KEY}_open_{row.key}")  # fmt: skip


def _pending_opened(services: AppServices, ctx: BusinessContext, row: CollectionRow, followups: list[FollowUp]) -> None:
    mine = [f for f in followups if f.kind is FollowUpKind.WHATSAPP_OPENED and not f.sent
            and (f.customer_id, f.customer_name) == (row.customer_id, row.customer_name)]  # fmt: skip
    if not mine:
        return
    latest = mine[-1]
    with st.form(f"{KEY}_sent_{latest.id}", border=True):
        st.markdown(tr("finance.collections.reminder_opened_in_whatsapp_on_forqen", followup_date=_day(latest.followup_date)))
        sent = st.checkbox(tr("finance.collections.i_sent_it"), value=True)
        promised = st.date_input(tr("finance.collections.promised_payment_date_optional"), value=None, min_value=latest.followup_date, format="DD/MM/YYYY")
        if st.form_submit_button(tr("finance.collections.save")):
            try:
                services.finance.update_followup(ctx, latest.id, sent=sent, promised_date=promised)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("finance.collections.follow_up_updated"))
                st.rerun()


def _record_other(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    with st.expander(tr("finance.collections.record_a_call_visit_or_other"), icon=":material/edit_note:"):
        with st.form(f"{KEY}_other_{row.key}", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            kind = left.selectbox(tr("finance.collections.type"), [FollowUpKind.CALL, FollowUpKind.VISIT, FollowUpKind.OTHER], format_func=lambda k: str(k.label))
            when = right.date_input(tr("finance.collections.date"), value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
            note = st.text_area(tr("finance.collections.outcome_optional"), max_chars=500, height=80,
                                help=tr("finance.collections.kept_for_your_business_only_never"))  # fmt: skip
            promised = st.date_input(tr("finance.collections.promised_payment_date_optional"), value=None, format="DD/MM/YYYY")
            if st.form_submit_button(tr("finance.collections.save_follow_up"), type="primary"):
                try:
                    services.finance.record_followup(ctx, FollowUpDraft(row.customer_name, kind, when, note, promised,
                                                                        row.customer_id, row.oldest.invoice_id))  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("finance.collections.follow_up_with_saved", customer_name=row.customer_name))
                    st.rerun()


def _whatsapp_number(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> str:
    customer = next((c for c in services.parties.customers(ctx) if c.id == row.customer_id), None) if row.customer_id else None
    number = customer.whatsapp if customer else ""
    if customer is not None:
        with st.expander(tr("finance.collections.whatsapp_number", value=number or tr("finance.collections.not_set")), icon=":material/call:"):
            with st.form(f"{KEY}_number_{row.key}", border=False):
                value = st.text_input(tr("finance.collections.whatsapp_number_2"), value=number, max_chars=20, placeholder="98765 43210",
                                      help=tr("finance.collections.an_indian_mobile_number_leave_empty"))  # fmt: skip
                if st.form_submit_button(tr("finance.collections.save_number")):
                    try:
                        services.parties.set_whatsapp(ctx, customer.id, value)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(tr("finance.collections.whatsapp_number_saved"))
                        st.rerun()
    return number


def _customer_panel(services: AppServices, ctx: BusinessContext, row: CollectionRow, followups: list[FollowUp]) -> None:
    st.markdown(tr("finance.collections.overdue", customer_name=md(row.customer_name), overdue_paise=_money(row.overdue_paise), bucket_label=row.bucket_label)
                + (tr("finance.collections.total_owed", owed_paise=_money(row.owed_paise)) if row.owed_paise != row.overdue_paise else ""))  # fmt: skip
    opening = services.tally.opening_invoices(ctx)
    st.dataframe(pd.DataFrame([{tr("finance.collections.invoice"): i.invoice_number, tr("finance.collections.due"): i.due_date, tr("finance.collections.outstanding"): _money(i.outstanding_paise),
                                tr("finance.collections.days_overdue"): i.days_overdue, tr("finance.collections.note"): OPENING_LABEL if i.invoice_id in opening else ""} for i in row.invoices]), hide_index=True, width="stretch",
                 column_config={tr("finance.collections.due"): st.column_config.DateColumn(tr("finance.collections.due"), format="DD MMM YYYY")})  # fmt: skip
    if row.promise_passed:
        notice(tr("finance.collections.the_promised_payment_date_has_passed", promised_date=_day(row.promised_date)), tone="warning")
    if not can_edit(ctx):
        st.caption(tr("finance.collections.you_can_view_collections_owners_and"))
        return
    if error := st.session_state.pop(f"{KEY}_error", None):
        st.error(error, icon=":material/error:")
    number = _whatsapp_number(services, ctx, row)
    _reminder(services, ctx, row, number)
    _pending_opened(services, ctx, row, followups)
    _record_other(services, ctx, row)
    if st.button(tr("finance.collections.create_follow_up_task"), icon=":material/add_task:", key=f"{KEY}_task_{row.key}",
                 help=tr("finance.collections.adds_a_high_priority_task_for")):  # fmt: skip
        try:
            services.finance.create_followup_task(ctx, row)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("finance.collections.task_created_follow_up_payment_from", customer_name=row.customer_name))
            st.rerun()


def _behaviour(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("finance.collections.how_customers_have_paid"))
    st.caption(tr("finance.collections.based_on_their_past_invoices_only", MIN_PAID_INVOICES=MIN_PAID_INVOICES))  # fmt: skip
    rows = services.finance.payment_behaviour(ctx)
    if not rows:
        st.caption(tr("finance.collections.no_invoices_yet"))
        return
    st.dataframe(pd.DataFrame([{
        tr("finance.collections.customer"): b.customer_name, tr("finance.collections.paid_invoices"): b.paid_invoices,
        tr("finance.collections.average_days_late"): format_number(b.avg_days_late) if b.enough_history else tr("finance.collections.not_enough_history"),
        tr("finance.collections.paid_on_time"): format_percent(b.on_time_pct, 0) if b.enough_history and b.on_time_pct is not None else tr("finance.collections.not_enough_history"),
    } for b in rows]), hide_index=True, width="stretch")  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None, *, plain: bool = True) -> None:
    if plain:
        plain_page()  # a table heavy page: calm, plain background
    page_header(tr("finance.collections.collections"), tr("finance.collections.who_to_call_today_about_overdue"),
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state(tr("finance.collections.no_business_selected"), tr("finance.collections.you_are_not_a_member_of"))
        return
    show_flash()
    rows = services.finance.collections(ctx)
    notice(RANKING_RULE, title=tr("finance.collections.how_the_list_is_ordered"), tone="neutral")
    if not rows:
        empty_state(tr("finance.collections.nobody_is_overdue"), tr("finance.collections.no_customer_has_an_invoice_past"), glyph="✓")
    else:
        passed = sum(r.promise_passed for r in rows)
        st.html('<div style="display:flex;flex-wrap:wrap;gap:8px">' + badge(tr("finance.collections.customers_overdue", count=f"{len(rows):,}"), "neutral")
                + badge(tr("finance.collections.overdue_total", amount=_money(sum(r.overdue_paise for r in rows))), "warning")
                + (badge(tr("finance.collections.promises_passed", passed=passed), "danger") if passed else "") + "</div>")  # one row, side by side
        st.dataframe(_highlight(_table(rows)), hide_index=True, width="stretch")
        section_title(tr("finance.collections.follow_up"))
        choice = st.selectbox(tr("finance.collections.customer"), range(len(rows)), key=f"{KEY}_customer",
                              format_func=lambda n: str(f"{n + 1}. {rows[n].customer_name} · {_money(rows[n].overdue_paise)}"))  # fmt: skip
        with st.container(border=True):
            _customer_panel(services, ctx, rows[choice], services.finance.followups(ctx))
    _behaviour(services, ctx)


__all__ = ["render"]
