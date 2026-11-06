"""Invoices and payments: add, track, record payments, edit and delete."""

from __future__ import annotations

from forqen.i18n import tr


from datetime import timedelta

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.finance.calculations import InvoiceView, receivables_summary
from forqen.modules.finance.models import InvoiceDraft, InvoiceStatus, PaymentDraft
from forqen.modules.finance.money import rupees_to_paise
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ...design.formatting import md
from ..sample_ui import sample_notice
from ...state import flash, show_flash
from .common import link_suggestions_panel, finance_eyebrow, can_edit, demo_banner, money


def _table(views: list[InvoiceView]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                tr("finance.invoices.invoice_no"): v.invoice.invoice_number,
                tr("finance.invoices.customer"): v.invoice.customer_name,
                tr("finance.invoices.issue_date"): v.invoice.issue_date,
                tr("finance.invoices.due_date"): v.invoice.due_date,
                tr("finance.invoices.amount"): money(v.invoice.amount_paise, 2),
                tr("finance.invoices.paid"): money(v.invoice.paid_paise, 2),
                tr("finance.invoices.outstanding"): money(v.outstanding_paise, 2),
                tr("finance.invoices.status"): v.status_label,
                tr("finance.invoices.days_overdue"): v.days_overdue or None,
                tr("finance.invoices.demo"): tr("finance.invoices.demo_data") if v.invoice.is_demo else "",
            }
            for v in views
        ]
    )


def _label(v: InvoiceView) -> str:
    return tr("finance.invoices.due", invoice_number=v.invoice.invoice_number, customer_name=v.invoice.customer_name, outstanding_paise=money(v.outstanding_paise, 2))


def _paise(rupees: float) -> int:
    return rupees_to_paise(str(rupees))  # the input's own text, never rounded through float formatting


def _list_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    statuses = [s.label for s in InvoiceStatus]
    chosen = st.pills(tr("finance.invoices.show"), statuses, selection_mode="multi", key="fin_inv_status", default=None)
    shown = [v for v in views if not chosen or v.status.label in chosen]
    if not shown:
        st.caption(tr("finance.invoices.no_invoices_match"))
        return
    st.dataframe(
        _table(shown),
        hide_index=True,
        width="stretch",
        column_config={
            tr("finance.invoices.issue_date"): st.column_config.DateColumn(format="DD MMM YYYY"),
            tr("finance.invoices.due_date"): st.column_config.DateColumn(format="DD MMM YYYY"),
            tr("finance.invoices.days_overdue"): st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption(tr("finance.invoices.invoice_no_customer_dates_and_amount"))

    section_title(tr("finance.invoices.payment_history"))
    pick = st.selectbox(tr("finance.invoices.invoice"), shown, format_func=lambda v: str(f"{v.invoice.invoice_number} · {v.invoice.customer_name}"), key="fin_inv_history")
    payments = services.finance.payments(ctx, pick.invoice.id)
    if not payments:
        st.caption(tr("finance.invoices.no_payments_recorded_for_this_invoice"))
        return
    for p in payments:
        left, right = st.columns([5, 1], vertical_alignment="center")
        linked = tr("finance.invoices.added_to_revenue") if p.transaction_id else ""
        left.markdown(tr("finance.invoices.on", amount_paise=money(p.amount_paise, 2), payment_date=p.payment_date, linked=linked) + (f"  \n{md(p.note)}" if p.note else ""))
        if can_edit(ctx):
            with right.popover(tr("finance.invoices.undo"), icon=":material/undo:"):
                st.write(tr("finance.invoices.delete_this_payment_the_invoice_balance") + (tr("finance.invoices.and_the_linked_income_is_removed") if p.transaction_id else "."))
                if st.button(tr("finance.invoices.yes_delete_payment"), key=f"fin_del_pay_{p.id}", type="primary"):
                    services.finance.delete_payment(ctx, p.id)
                    flash(tr("finance.invoices.payment_deleted"))
                    st.rerun()


def _add_tab(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    with st.form("fin_add_invoice", clear_on_submit=False, border=False):
        c1, c2 = st.columns(2)
        number = c1.text_input(tr("finance.invoices.invoice_number"), max_chars=40, placeholder=tr("finance.invoices.e_g_inv_2026_001"))
        customer = c2.text_input(tr("finance.invoices.customer_name"), max_chars=120)
        issue = c1.date_input(tr("finance.invoices.issue_date_2"), value=today, max_value=today, format="DD/MM/YYYY")
        due = c2.date_input(tr("finance.invoices.due_date_2"), value=today + timedelta(days=30), format="DD/MM/YYYY")
        amount = c1.number_input(tr("finance.invoices.invoice_amount"), min_value=0.0, step=500.0, format="%.2f")
        paid = c2.number_input(tr("finance.invoices.amount_already_paid"), min_value=0.0, step=500.0, format="%.2f",
                               help=tr("finance.invoices.leave_at_0_if_nothing_has"))  # fmt: skip
        submitted = st.form_submit_button(tr("finance.invoices.add_invoice"), type="primary", icon=":material/add:")
    if submitted:
        try:
            services.finance.create_invoice(
                ctx, InvoiceDraft(number, customer, issue, due, _paise(amount)), amount_paid_paise=_paise(paid)
            )
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("finance.invoices.invoice_added", strip=md(number.strip())))
            st.rerun()


def _payment_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    open_views = [v for v in views if v.outstanding_paise > 0]
    if not open_views:
        st.caption(tr("finance.invoices.there_are_no_unpaid_invoices"))
        return
    pick = st.selectbox(tr("finance.invoices.invoice"), open_views, format_func=_label, key="fin_pay_invoice")
    today = services.finance.today()
    with st.form(f"fin_record_payment_{pick.invoice.id}", border=False):
        c1, c2 = st.columns(2)
        amount = c1.number_input(
            tr("finance.invoices.amount_received"), min_value=0.0, max_value=pick.outstanding_paise / 100,
            value=pick.outstanding_paise / 100, step=500.0, format="%.2f",
        )  # fmt: skip
        paid_on = c2.date_input(tr("finance.invoices.date_received"), value=today, max_value=today, format="DD/MM/YYYY")
        note = st.text_input(tr("finance.invoices.note_optional"), max_chars=200, placeholder=tr("finance.invoices.e_g_upi_reference"))
        add_income = st.checkbox(
            tr("finance.invoices.also_add_this_payment_to_revenue"),
            help=tr("finance.invoices.leave_this_off_if_the_same"),
        )
        category = st.text_input(tr("finance.invoices.income_category"), value=tr("finance.invoices.sales"), max_chars=60, disabled=False,
                                 help=tr("finance.invoices.used_only_when_the_payment_is"))  # fmt: skip
        submitted = st.form_submit_button(tr("finance.invoices.record_payment"), type="primary", icon=":material/payments:")
    st.caption(tr("finance.invoices.recording_a_payment_reduces_what_the"))
    if submitted:
        try:
            services.finance.record_payment(
                ctx, pick.invoice.id, PaymentDraft(_paise(amount), paid_on, note, add_income, category)
            )
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            remaining = pick.outstanding_paise - _paise(amount)
            flash(
                tr("finance.invoices.payment_recorded_for", invoice_number=pick.invoice.invoice_number)
                + (tr("finance.invoices.invoice_is_now_fully_paid") if remaining == 0 else tr("finance.invoices.still_due", remaining=money(remaining, 2)))
            )
            st.rerun()


def _edit_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    pick = st.selectbox(tr("finance.invoices.invoice"), views, format_func=lambda v: str(f"{v.invoice.invoice_number} · {v.invoice.customer_name}"), key="fin_edit_invoice")
    inv = pick.invoice
    with st.form(f"fin_edit_{inv.id}", border=False):
        c1, c2 = st.columns(2)
        number = c1.text_input(tr("finance.invoices.invoice_number_2"), inv.invoice_number, max_chars=40)
        customer = c2.text_input(tr("finance.invoices.customer_name_2"), inv.customer_name, max_chars=120)
        issue = c1.date_input(tr("finance.invoices.issue_date"), inv.issue_date, format="DD/MM/YYYY")
        due = c2.date_input(tr("finance.invoices.due_date"), inv.due_date, format="DD/MM/YYYY")
        amount = c1.number_input(tr("finance.invoices.invoice_amount_2"), min_value=0.0, value=inv.amount_paise / 100, step=500.0, format="%.2f")
        c2.text_input(tr("finance.invoices.amount_paid_so_far_calculated"), money(inv.paid_paise, 2), disabled=True)
        saved = st.form_submit_button(tr("finance.invoices.save_changes"), type="primary", icon=":material/save:")
    if saved:
        try:
            services.finance.update_invoice(ctx, inv.id, InvoiceDraft(number, customer, issue, due, _paise(amount)))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("finance.invoices.invoice_updated", strip=md(number.strip())))
            st.rerun()

    with st.popover(tr("finance.invoices.delete_invoice"), icon=":material/delete:"):
        st.write(
            tr("finance.invoices.delete_invoice_and_its_payment_records", invoice_number=md(inv.invoice_number))
        )
        if st.button(tr("finance.invoices.yes_delete_invoice"), key=f"fin_del_inv_{inv.id}", type="primary"):
            services.finance.delete_invoice(ctx, inv.id)
            flash(tr("finance.invoices.invoice_deleted", invoice_number=md(inv.invoice_number)))
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(
        tr("finance.invoices.invoices_payments"),
        tr("finance.invoices.track_what_customers_owe_you_outstanding"),
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state(tr("finance.invoices.no_business_selected"), tr("finance.invoices.you_are_not_a_member_of"))
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_invoices")

    views = services.finance.invoices(ctx)
    summary = receivables_summary(views)
    metrics = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-invoices")
    metrics.metric(tr("finance.invoices.outstanding"), money(summary.outstanding_paise), border=True, help=tr("finance.invoices.unpaid_balance_of_all_invoices_calculated"))
    metrics.metric(tr("finance.invoices.overdue"), money(summary.overdue_paise), border=True, help=tr("finance.invoices.unpaid_balance_past_its_due_date"))
    metrics.metric(tr("finance.invoices.overdue_invoices"), summary.overdue_count, border=True)
    metrics.metric(tr("finance.invoices.partially_paid"), summary.partially_paid_count, border=True)
    notice(
        tr("finance.invoices.invoices_are_tracked_separately_from_your"),
        title=tr("finance.invoices.how_invoices_are_counted"),
        tone="info",
    )

    link_suggestions_panel(services, ctx, "invoice")

    editable = can_edit(ctx)
    if not editable:
        st.info(tr("finance.invoices.you_have_view_only_access_as", label=ctx.role.label), icon=":material/lock:")
    tab_names = [tr("finance.invoices.all_invoices")] + ([tr("finance.invoices.add_invoice"), tr("finance.invoices.record_payment"), tr("finance.invoices.edit_or_delete")] if editable else [])
    tabs = st.tabs(tab_names)

    with tabs[0]:
        if views:
            _list_tab(services, ctx, views)
        else:
            empty_state(
                tr("finance.invoices.no_invoices_in", name=ctx.business.name),
                tr("finance.invoices.invoices_belong_to_one_business_add"),
                glyph="₹",
            )
    if not editable:
        return
    with tabs[1]:
        if state.has_demo and ctx.business.is_sample:
            sample_notice(tr("finance.invoices.add_your_own_invoices"))
        elif state.has_demo:
            st.warning(tr("finance.invoices.remove_the_demo_data_before_adding"), icon=":material/warning:")
        else:
            _add_tab(services, ctx)
    with tabs[2]:
        _payment_tab(services, ctx, views)
    with tabs[3]:
        if views:
            _edit_tab(services, ctx, views)
        else:
            st.caption(tr("finance.invoices.no_invoices_to_edit"))
