"""Collections: who to call today about overdue invoices, with WhatsApp reminders and follow-up records.

Ranking and payment-behaviour rules live in forqen/modules/finance/followups.py and are stated on the page. A WhatsApp
reminder is a wa.me link the user opens; Forqen cannot know whether the message was then sent, so opening it is
recorded as "Reminder opened in WhatsApp" and the user can mark it as sent.
"""

from __future__ import annotations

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

from ...design.components import badge, empty_state, notice, page_header, section_title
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
    return ("Passed · " if row.promise_passed else "") + _day(row.promised_date)


def _table(rows: list[CollectionRow]) -> pd.DataFrame:
    return pd.DataFrame([{
        "#": n, "Customer": r.customer_name, "Overdue group": r.bucket_label, "Amount overdue": _money(r.overdue_paise),
        "Oldest invoice": r.oldest.invoice_number, "Days overdue": r.oldest.days_overdue, "Last payment": _day(r.last_payment),
        "Last follow-up": f"{r.last_followup.label}, {_day(r.last_followup.followup_date)}" if r.last_followup else "—",
        "Promised date": _promise(r),
    } for n, r in enumerate(rows, start=1)])  # fmt: skip


def _highlight(frame: pd.DataFrame):
    return frame.style.apply(lambda col: ["color: #F87171; font-weight: 600" if str(v).startswith("Passed") else "" for v in col],
                             subset=["Promised date"])  # fmt: skip


def _opened(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    """Called when the WhatsApp link is clicked: record honestly that the reminder was opened, not that it was sent."""
    try:
        services.finance.record_followup(ctx, FollowUpDraft(row.customer_name, FollowUpKind.WHATSAPP_OPENED, services.finance.today(),
                                                            customer_id=row.customer_id,
                                                            invoice_id=row.oldest.invoice_id))  # fmt: skip
    except ForqenError as exc:
        st.session_state[f"{KEY}_error"] = exc.user_message
    else:
        flash(f"Recorded: reminder to {row.customer_name} opened in WhatsApp. Mark it as sent once you have sent it.")


def _reminder(services: AppServices, ctx: BusinessContext, row: CollectionRow, number: str) -> None:
    left, right = st.columns(2)
    language = left.radio("Language", list(Language), format_func=lambda x: x.label, horizontal=True, key=f"{KEY}_lang_{row.key}")
    tone = right.radio("Tone", list(Tone), format_func=lambda x: x.label, horizontal=True, key=f"{KEY}_tone_{row.key}")
    business = ctx.business
    text = reminder_text(language, tone, customer=row.customer_name, business=business.payment_name, invoices=row.invoices,
                         upi_id=business.upi_id)  # fmt: skip
    edited = st.text_area("Message (you can edit it before opening WhatsApp)", value=text, height=260,
                          key=f"{KEY}_text_{row.key}_{language}_{tone}")  # fmt: skip
    if not business.upi_id and ctx.can(Permission.DATA_CONTROL):
        st.caption("Add your UPI ID in Settings → Payments to include it, with the amount, in reminders.")
    st.caption(f"Opens WhatsApp with this message to {number}." if number else
               "This customer has no WhatsApp number: WhatsApp opens and you choose the contact.")  # fmt: skip
    st.link_button("Open in WhatsApp", whatsapp_link(number, edited), icon=":material/chat:", type="primary",
                   on_click=_opened, args=(services, ctx, row), key=f"{KEY}_open_{row.key}")  # fmt: skip


def _pending_opened(services: AppServices, ctx: BusinessContext, row: CollectionRow, followups: list[FollowUp]) -> None:
    mine = [f for f in followups if f.kind is FollowUpKind.WHATSAPP_OPENED and not f.sent
            and (f.customer_id, f.customer_name) == (row.customer_id, row.customer_name)]  # fmt: skip
    if not mine:
        return
    latest = mine[-1]
    with st.form(f"{KEY}_sent_{latest.id}", border=True):
        st.markdown(f"**Reminder opened in WhatsApp on {_day(latest.followup_date)}.** Forqen cannot see whether it was sent.")
        sent = st.checkbox("I sent it", value=True)
        promised = st.date_input("Promised payment date (optional)", value=None, min_value=latest.followup_date, format="DD/MM/YYYY")
        if st.form_submit_button("Save"):
            try:
                services.finance.update_followup(ctx, latest.id, sent=sent, promised_date=promised)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash("Follow-up updated.")
                st.rerun()


def _record_other(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    with st.expander("Record a call, visit or other follow-up", icon=":material/edit_note:"):
        with st.form(f"{KEY}_other_{row.key}", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            kind = left.selectbox("Type", [FollowUpKind.CALL, FollowUpKind.VISIT, FollowUpKind.OTHER], format_func=lambda k: k.label)
            when = right.date_input("Date", value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
            note = st.text_area("Outcome (optional)", max_chars=500, height=80,
                                help="Kept for your business only. Never sent to an AI service.")  # fmt: skip
            promised = st.date_input("Promised payment date (optional)", value=None, format="DD/MM/YYYY")
            if st.form_submit_button("Save follow-up", type="primary"):
                try:
                    services.finance.record_followup(ctx, FollowUpDraft(row.customer_name, kind, when, note, promised,
                                                                        row.customer_id, row.oldest.invoice_id))  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"Follow-up with {row.customer_name} saved.")
                    st.rerun()


def _whatsapp_number(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> str:
    customer = next((c for c in services.parties.customers(ctx) if c.id == row.customer_id), None) if row.customer_id else None
    number = customer.whatsapp if customer else ""
    if customer is not None:
        with st.expander(f"WhatsApp number: {number or 'not set'}", icon=":material/call:"):
            with st.form(f"{KEY}_number_{row.key}", border=False):
                value = st.text_input("WhatsApp number", value=number, max_chars=20, placeholder="98765 43210",
                                      help="An Indian mobile number. Leave empty to remove it.")  # fmt: skip
                if st.form_submit_button("Save number"):
                    try:
                        services.parties.set_whatsapp(ctx, customer.id, value)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash("WhatsApp number saved.")
                        st.rerun()
    return number


def _customer_panel(services: AppServices, ctx: BusinessContext, row: CollectionRow, followups: list[FollowUp]) -> None:
    st.markdown(f"**{md(row.customer_name)}** · {_money(row.overdue_paise)} overdue · {row.bucket_label}"
                + (f" · total owed {_money(row.owed_paise)}" if row.owed_paise != row.overdue_paise else ""))  # fmt: skip
    opening = services.tally.opening_invoices(ctx)
    st.dataframe(pd.DataFrame([{"Invoice": i.invoice_number, "Due": i.due_date, "Outstanding": _money(i.outstanding_paise),
                                "Days overdue": i.days_overdue, "Note": OPENING_LABEL if i.invoice_id in opening else ""} for i in row.invoices]), hide_index=True, width="stretch",
                 column_config={"Due": st.column_config.DateColumn("Due", format="DD MMM YYYY")})  # fmt: skip
    if row.promise_passed:
        notice(f"The promised payment date ({_day(row.promised_date)}) has passed.", tone="warning")
    if not can_edit(ctx):
        st.caption("You can view collections. Owners and Accountants can send reminders and record follow-ups.")
        return
    if error := st.session_state.pop(f"{KEY}_error", None):
        st.error(error, icon=":material/error:")
    number = _whatsapp_number(services, ctx, row)
    _reminder(services, ctx, row, number)
    _pending_opened(services, ctx, row, followups)
    _record_other(services, ctx, row)
    if st.button("Create follow-up task", icon=":material/add_task:", key=f"{KEY}_task_{row.key}",
                 help="Adds a high-priority task for today in Admin → Tasks, linked to this customer."):  # fmt: skip
        try:
            services.finance.create_followup_task(ctx, row)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(f"Task created: follow up payment from {row.customer_name}.")
            st.rerun()


def _behaviour(services: AppServices, ctx: BusinessContext) -> None:
    section_title("How customers have paid")
    st.caption(f"Based on their past invoices: only fully paid invoices count. Days late = the date of the payment that "
               f"completed the invoice minus its due date (0 if paid on time). Shown only for customers with at least "
               f"{MIN_PAID_INVOICES} paid invoices.")  # fmt: skip
    rows = services.finance.payment_behaviour(ctx)
    if not rows:
        st.caption("No invoices yet.")
        return
    st.dataframe(pd.DataFrame([{
        "Customer": b.customer_name, "Paid invoices": b.paid_invoices,
        "Average days late": format_number(b.avg_days_late) if b.enough_history else "Not enough history",
        "Paid on time": format_percent(b.on_time_pct, 0) if b.enough_history and b.on_time_pct is not None else "Not enough history",
    } for b in rows]), hide_index=True, width="stretch")  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Collections", "Who to call today about overdue invoices, and how each customer has paid.",
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    rows = services.finance.collections(ctx)
    notice(RANKING_RULE, title="How the list is ordered", tone="neutral")
    if not rows:
        empty_state("Nobody is overdue", "No customer has an invoice past its due date.", glyph="✓")
    else:
        passed = sum(r.promise_passed for r in rows)
        st.html('<div style="display:flex;flex-wrap:wrap;gap:8px">' + badge(f"{len(rows):,} customer(s) overdue", "neutral")
                + badge(f"Overdue {_money(sum(r.overdue_paise for r in rows))}", "warning")
                + (badge(f"{passed} promised date(s) passed", "danger") if passed else "") + "</div>")  # one row, side by side
        st.dataframe(_highlight(_table(rows)), hide_index=True, width="stretch")
        section_title("Follow up")
        choice = st.selectbox("Customer", range(len(rows)), key=f"{KEY}_customer",
                              format_func=lambda n: f"{n + 1}. {rows[n].customer_name} · {_money(rows[n].overdue_paise)}")  # fmt: skip
        with st.container(border=True):
            _customer_panel(services, ctx, rows[choice], services.finance.followups(ctx))
    _behaviour(services, ctx)


__all__ = ["render"]
