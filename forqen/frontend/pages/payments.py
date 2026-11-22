"""Payments (Payments.dc.html): To collect, To pay, and Invoices and quotations.

To collect: four figures, then "Who to call today" in the existing ranking (oldest overdue group first, then the largest
amount), each customer with Send reminder (the four language WhatsApp message with its tone) and Record payment. The
follow-up records, WhatsApp numbers and payment behaviour stay below. To pay: four figures from the payables summary,
then the bills. Every figure comes from the existing calculations."""

from __future__ import annotations

from forqen.i18n import tr

from datetime import timedelta
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.dates import short_date
from forqen.models.identity import Permission
from forqen.models.languages import Language
from forqen.models.money import format_number, money_view
from forqen.models.payments import whatsapp_link
from forqen.modules.finance.billing import DocKind
from forqen.modules.finance.followups import RANKING_RULE, CollectionRow
from forqen.modules.finance.reminders import Tone, reminder_text
from forqen.services.auth import BusinessContext

from ..design.components import empty_actions, empty_state
from ..state import page_link
from .finance import billing_page, bills, collections, invoices
from .finance.common import can_edit, money
from .money import go_create, kpi, kpi_row
from .shell import SESSION_CREATE

KEY = "fq_pay"
SHOWN = 12  # customers in "Who to call today"; the rest are in the follow-ups below


def _rows(services: AppServices, ctx: BusinessContext) -> list[CollectionRow]:
    try:
        return services.finance.collections(ctx)
    except ForqenError:
        return []


def collect_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    rows = _rows(services, ctx)
    if not rows:
        return tr("payments.nobody_overdue")
    with money_view(r.overdue_paise for r in rows):
        return tr("payments.overdue_call_first", amount=money(sum(r.overdue_paise for r in rows)))


def pay_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    p = services.finance.payables(ctx)
    if not p.overdue_bills:
        return tr("payments.no_bill_overdue")
    with money_view((p.overdue_paise,)):
        return tr("payments.overdue_across_bills", amount=money(p.overdue_paise), count=p.overdue_bills)


# ---------------------------------------------------------------------------------------------------------- To collect


def collect(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("finance.collections.no_business_selected"), tr("finance.collections.you_are_not_a_member_of"))
        return
    rows = _rows(services, ctx)
    today = services.finance.today()
    receivables = services.finance.overview(ctx).receivables
    overdue = sum(r.overdue_paise for r in rows)
    old = [r for r in rows if r.bucket == 3]
    promised = sorted((r for r in rows if r.promised_date and today <= r.promised_date <= today + timedelta(days=6)), key=lambda r: r.promised_date)
    not_due = receivables.outstanding_paise - receivables.overdue_paise
    if not rows and not receivables.has_invoices:  # nothing to collect yet: how to start, not four empty figures
        empty_state(tr("payments.empty_collect_title"), tr("payments.empty_collect_body"), glyph="₹")
        with empty_actions("collect"):
            page_link("payments-documents", tr("payments.empty_make_invoice"), ":material/receipt_long:")
            page_link("add-data", tr("payments.empty_import"), ":material/upload_file:")
        return
    with money_view((overdue, not_due)):
        kpi_row([
            kpi(tr("payments.overdue"), money(overdue) if rows else "—", tr("payments.from_customers", count=len(rows)), "bad" if rows else "", strong=True),
            kpi(tr("payments.over_60_days"), tr("payments.n_customers", count=len(old)), tr("payments.call_these_first") if old else tr("payments.none")),
            kpi(tr("payments.promised_this_week"), tr("payments.n_customers", count=len(promised)),
                tr("payments.promised_by", name=promised[0].customer_name, day=short_date(promised[0].promised_date)) if promised else tr("payments.none")),
            kpi(tr("payments.not_yet_due"), money(not_due) if receivables.has_invoices else "—", tr("payments.see_invoices")),
        ], "fq-figures-collect")  # fmt: skip
    if st.session_state.get(SESSION_CREATE) == "payment":  # "+ New" → Payment received
        del st.session_state[SESSION_CREATE]
        _record_payment_dialog(services, ctx, None)
    with st.container(key="fq-card-call"):
        st.html(f'<div class="fq-cardhead"><h2>{escape(tr("payments.who_to_call"))}</h2></div><p class="fq-card-note">{escape(str(RANKING_RULE))}</p>')
        if not rows:
            st.html(f'<p class="fq-panel-empty">{escape(tr("finance.collections.no_customer_has_an_invoice_past"))}</p>')
        behaviour = {b.customer_name: b for b in services.finance.payment_behaviour(ctx)}
        for n, row in enumerate(rows[:SHOWN]):
            _call_row(services, ctx, row, behaviour.get(row.customer_name), n)
        if len(rows) > SHOWN:
            st.caption(tr("payments.more_below", count=len(rows) - SHOWN))
    with st.expander(tr("payments.follow_ups_and_history"), icon=":material/history:"):
        collections.render(services, ctx, plain=False)


def _detail(row: CollectionRow, behaviour) -> str:
    parts = [tr("payments.oldest_overdue", days=row.oldest.days_overdue)]
    parts.append(tr("payments.last_payment", day=short_date(row.last_payment)) if row.last_payment else tr("payments.no_payment_yet"))
    if row.promised_date:
        parts.append(tr("payments.promise_passed", day=short_date(row.promised_date)) if row.promise_passed else
                     tr("payments.promised", day=short_date(row.promised_date)))  # fmt: skip
    elif row.last_followup:
        parts.append(tr("payments.last_follow_up", what=row.last_followup.label, day=short_date(row.last_followup.followup_date)))
    if behaviour is not None and behaviour.enough_history and behaviour.avg_days_late is not None:
        parts.append(tr("payments.usually_late", days=format_number(behaviour.avg_days_late, 0)) if behaviour.avg_days_late > 0
                     else tr("payments.usually_on_time"))  # fmt: skip
    return " · ".join(parts)


def _call_row(services: AppServices, ctx: BusinessContext, row: CollectionRow, behaviour, n: int) -> None:
    tone = {3: "danger", 2: "warning", 1: "info"}[row.bucket]
    with money_view((row.overdue_paise,)):
        amount = money(row.overdue_paise)
    with st.container(horizontal=True, wrap=True, vertical_alignment="center", gap="medium", key=f"fq-call-row-{n}"):
        st.html(f'<div class="fq-call-who"><span class="name">{escape(row.customer_name)}</span> <span class="fq-badge {tone}">{escape(row.bucket_label)}</span>'
                f'<small>{escape(_detail(row, behaviour))}</small></div>', width="stretch")  # fmt: skip
        st.html(f'<div class="fq-call-amount"><b>{escape(amount)}</b><small>{escape(tr("payments.overdue_word"))}</small></div>', width="content")
        if can_edit(ctx):
            with st.container(width="content", key=f"fq-strong-btn-remind-{n}"):
                if st.button(tr("payments.send_reminder"), key=f"{KEY}_remind_{n}", icon=":material/chat:"):
                    _reminder_dialog(services, ctx, row)
            if st.button(tr("payments.record_payment"), key=f"{KEY}_paid_{n}"):
                _record_payment_dialog(services, ctx, row)


def _reminder_dialog(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    st.dialog(tr("payments.reminder_to", name=row.customer_name), width="medium")(reminder)(services, ctx, row)


def reminder(services: AppServices, ctx: BusinessContext, row: CollectionRow) -> None:
    """The WhatsApp reminder: four languages, three tones, the message editable before it is sent."""
    st.html('<span class="fq-reminder-dialog" aria-hidden="true"></span>')
    languages = list(Language)
    language = st.segmented_control(tr("finance.collections.language"), languages, format_func=lambda x: str(x.label), default=languages[0],
                                    key=f"{KEY}_lang_{row.key}") or languages[0]  # fmt: skip
    tone = st.segmented_control(tr("finance.collections.tone"), list(Tone), format_func=lambda x: str(x.label), default=Tone.GENTLE,
                                key=f"{KEY}_tone_{row.key}") or Tone.GENTLE  # fmt: skip
    business = ctx.business
    text = reminder_text(language, tone, customer=row.customer_name, business=business.payment_name, invoices=row.invoices, upi_id=business.upi_id)
    edited = st.text_area(tr("finance.collections.message_you_can_edit_it_before"), value=text, height=220, key=f"{KEY}_text_{row.key}_{language}_{tone}")
    customer = next((c for c in services.parties.customers(ctx) if c.id == row.customer_id), None) if row.customer_id else None
    number = customer.whatsapp if customer else ""
    with st.container(key="fq-accent-btn-whatsapp"):
        st.link_button(tr("finance.collections.open_in_whatsapp"), whatsapp_link(number, edited), icon=":material/chat:", type="primary",
                       on_click=collections._opened, args=(services, ctx, row), key=f"{KEY}_open_{row.key}", width="stretch")  # fmt: skip
    st.caption(tr("payments.opened_not_sent") + " " + (tr("finance.collections.opens_whatsapp_with_this_message_to", number=number) if number
                                                         else tr("finance.collections.this_customer_has_no_whatsapp_number")))  # fmt: skip


def _record_payment_dialog(services: AppServices, ctx: BusinessContext, row: CollectionRow | None) -> None:
    title = tr("payments.payment_from", name=row.customer_name) if row else tr("shell.new_payment_received")
    st.dialog(title, width="medium")(_record_payment)(services, ctx, row)


def _record_payment(services: AppServices, ctx: BusinessContext, row: CollectionRow | None) -> None:
    views = services.finance.invoices(ctx)
    if row is not None:
        views = [v for v in views if v.invoice.customer_name == row.customer_name]
    invoices._payment_tab(services, ctx, views)


# -------------------------------------------------------------------------------------------------------------- To pay


def pay(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        p = services.finance.payables(ctx)
        if p.open_bills:  # no unpaid bills: no figures of "—"; the list below says how to add one
            with money_view((p.overdue_paise, p.due_this_week_paise, p.due_next_30_days_paise, p.owed_paise)):
                kpi_row([
                    kpi(tr("payments.overdue"), money(p.overdue_paise) if p.open_bills else "—", tr("payments.n_bills", count=p.overdue_bills),
                        "bad" if p.overdue_bills else "", strong=True),
                    kpi(tr("payments.due_this_week"), money(p.due_this_week_paise) if p.open_bills else "—", tr("payments.until_sunday"),
                        "warn" if p.due_this_week_paise else ""),
                    kpi(tr("payments.next_30_days"), money(p.due_next_30_days_paise) if p.open_bills else "—", tr("payments.not_yet_due_word")),
                    kpi(tr("payments.total_you_owe"), money(p.owed_paise) if p.open_bills else "—", tr("payments.all_unpaid_bills", count=p.open_bills)),
                ], "fq-figures-pay")  # fmt: skip
        if ctx.can(Permission.INVENTORY_EDIT) or ctx.can(Permission.FINANCE_EDIT):
            with st.container(horizontal=True, horizontal_alignment="right", gap="small", key="fq-pay-actions"):
                if ctx.can(Permission.INVENTORY_EDIT):
                    page_link("add-data-photo", tr("payments.add_from_photo"), ":material/photo_camera:")
                if ctx.can(Permission.FINANCE_EDIT):
                    with st.container(width="content", key="fq-accent-btn-add-bill"):
                        if st.button(tr("payments.add_bill"), key=f"{KEY}_add_bill", icon=":material/add:"):
                            go_create("bill", "payments-pay")
    bills.render(services, ctx, summary=ctx is None)


# ------------------------------------------------------------------------------------------- Invoices and quotations


def documents(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        billing_page.render(services, ctx)
        return
    kinds = {"invoice": tr("payments.invoices"), "quotation": tr("payments.quotations"), "records": tr("payments.invoice_records")}
    if st.session_state.get(SESSION_CREATE) in ("invoice", "quotation"):
        st.session_state[f"{KEY}_kind"] = st.session_state[SESSION_CREATE]
    with st.container(horizontal=True, wrap=True, gap="medium", vertical_alignment="center", key="fq-docs-bar"):
        kind = st.segmented_control(tr("payments.document_type"), list(kinds), format_func=kinds.__getitem__, default="invoice", key=f"{KEY}_kind",
                                    label_visibility="collapsed") or "invoice"  # fmt: skip
        search = "" if kind == "records" else st.text_input(tr("payments.search"), placeholder=tr("payments.search_number_or_customer"),
                                                             key=f"{KEY}_search", label_visibility="collapsed", width=360)  # fmt: skip
    if kind == "records":
        st.caption(tr("payments.records_explain"))
        invoices.render(services, ctx)
    else:
        billing_page.render(services, ctx, only=DocKind(kind), search=search)


__all__ = ["collect", "collect_subtitle", "documents", "pay", "pay_subtitle", "reminder"]
