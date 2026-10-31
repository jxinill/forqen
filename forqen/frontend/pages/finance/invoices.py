"""Invoices and payments: add, track, record payments, edit and delete."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.finance.calculations import InvoiceView, receivables_summary
from forqen.modules.finance.models import InvoiceDraft, InvoiceStatus, PaymentDraft
from forqen.modules.finance.money import rupees_to_paise
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ..sample_ui import sample_notice
from ...state import flash, show_flash
from .common import link_suggestions_panel, finance_eyebrow, can_edit, demo_banner, money


def _table(views: list[InvoiceView]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Invoice no.": v.invoice.invoice_number,
                "Customer": v.invoice.customer_name,
                "Issue date": v.invoice.issue_date,
                "Due date": v.invoice.due_date,
                "Amount": money(v.invoice.amount_paise, 2),
                "Paid": money(v.invoice.paid_paise, 2),
                "Outstanding": money(v.outstanding_paise, 2),
                "Status": v.status_label,
                "Days overdue": v.days_overdue or None,
                "Demo": "DEMO DATA" if v.invoice.is_demo else "",
            }
            for v in views
        ]
    )


def _label(v: InvoiceView) -> str:
    return f"{v.invoice.invoice_number} · {v.invoice.customer_name} · {money(v.outstanding_paise, 2)} due"


def _paise(rupees: float) -> int:
    return rupees_to_paise(str(rupees))  # the input's own text, never rounded through float formatting


def _list_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    statuses = [s.label for s in InvoiceStatus]
    chosen = st.pills("Show", statuses, selection_mode="multi", key="fin_inv_status", default=None)
    shown = [v for v in views if not chosen or v.status.label in chosen]
    if not shown:
        st.caption("No invoices match.")
        return
    st.dataframe(
        _table(shown),
        hide_index=True,
        width="stretch",
        column_config={
            "Issue date": st.column_config.DateColumn(format="DD MMM YYYY"),
            "Due date": st.column_config.DateColumn(format="DD MMM YYYY"),
            "Days overdue": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption("Invoice no., customer, dates and amount are what you entered. **Paid, Outstanding, Status and Days overdue are calculated.**")

    section_title("Payment history")
    pick = st.selectbox("Invoice", shown, format_func=lambda v: f"{v.invoice.invoice_number} · {v.invoice.customer_name}", key="fin_inv_history")
    payments = services.finance.payments(ctx, pick.invoice.id)
    if not payments:
        st.caption("No payments recorded for this invoice.")
        return
    for p in payments:
        left, right = st.columns([5, 1], vertical_alignment="center")
        linked = " · added to revenue" if p.transaction_id else ""
        left.markdown(f"**{money(p.amount_paise, 2)}** on {p.payment_date:%d %b %Y}{linked}" + (f"  \n{md(p.note)}" if p.note else ""))
        if can_edit(ctx):
            with right.popover("Undo", icon=":material/undo:"):
                st.write("Delete this payment? The invoice balance goes back up" + (", and the linked income is removed." if p.transaction_id else "."))
                if st.button("Yes, delete payment", key=f"fin_del_pay_{p.id}", type="primary"):
                    services.finance.delete_payment(ctx, p.id)
                    flash("Payment deleted.")
                    st.rerun()


def _add_tab(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    with st.form("fin_add_invoice", clear_on_submit=False, border=False):
        c1, c2 = st.columns(2)
        number = c1.text_input("Invoice number *", max_chars=40, placeholder="e.g. INV-2026-001")
        customer = c2.text_input("Customer name *", max_chars=120)
        issue = c1.date_input("Issue date *", value=today, max_value=today, format="DD/MM/YYYY")
        due = c2.date_input("Due date *", value=today + timedelta(days=30), format="DD/MM/YYYY")
        amount = c1.number_input("Invoice amount (₹) *", min_value=0.0, step=500.0, format="%.2f")
        paid = c2.number_input("Amount already paid (₹)", min_value=0.0, step=500.0, format="%.2f",
                               help="Leave at 0 if nothing has been received yet. You can record payments later.")  # fmt: skip
        submitted = st.form_submit_button("Add invoice", type="primary", icon=":material/add:")
    if submitted:
        try:
            services.finance.create_invoice(
                ctx, InvoiceDraft(number, customer, issue, due, _paise(amount)), amount_paid_paise=_paise(paid)
            )
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(f"Invoice {md(number.strip())} added.")
            st.rerun()


def _payment_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    open_views = [v for v in views if v.outstanding_paise > 0]
    if not open_views:
        st.caption("There are no unpaid invoices.")
        return
    pick = st.selectbox("Invoice", open_views, format_func=_label, key="fin_pay_invoice")
    today = services.finance.today()
    with st.form(f"fin_record_payment_{pick.invoice.id}", border=False):
        c1, c2 = st.columns(2)
        amount = c1.number_input(
            "Amount received (₹)", min_value=0.0, max_value=pick.outstanding_paise / 100,
            value=pick.outstanding_paise / 100, step=500.0, format="%.2f",
        )  # fmt: skip
        paid_on = c2.date_input("Date received", value=today, max_value=today, format="DD/MM/YYYY")
        note = st.text_input("Note (optional)", max_chars=200, placeholder="e.g. UPI reference")
        add_income = st.checkbox(
            "Also add this payment to revenue as an income transaction",
            help="Leave this off if the same receipt will arrive in a file you import (for example a bank statement). "
            "Otherwise it would be counted twice.",
        )
        category = st.text_input("Income category", value="Sales", max_chars=60, disabled=False,
                                 help="Used only when the payment is added to revenue.")  # fmt: skip
        submitted = st.form_submit_button("Record payment", type="primary", icon=":material/payments:")
    st.caption("Recording a payment reduces what the customer owes. On its own it does not change revenue.")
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
                f"Payment recorded for {pick.invoice.invoice_number}. "
                + ("Invoice is now fully paid." if remaining == 0 else f"{money(remaining, 2)} still due.")
            )
            st.rerun()


def _edit_tab(services: AppServices, ctx: BusinessContext, views: list[InvoiceView]) -> None:
    pick = st.selectbox("Invoice", views, format_func=lambda v: f"{v.invoice.invoice_number} · {v.invoice.customer_name}", key="fin_edit_invoice")
    inv = pick.invoice
    with st.form(f"fin_edit_{inv.id}", border=False):
        c1, c2 = st.columns(2)
        number = c1.text_input("Invoice number", inv.invoice_number, max_chars=40)
        customer = c2.text_input("Customer name", inv.customer_name, max_chars=120)
        issue = c1.date_input("Issue date", inv.issue_date, format="DD/MM/YYYY")
        due = c2.date_input("Due date", inv.due_date, format="DD/MM/YYYY")
        amount = c1.number_input("Invoice amount (₹)", min_value=0.0, value=inv.amount_paise / 100, step=500.0, format="%.2f")
        c2.text_input("Amount paid so far (calculated)", money(inv.paid_paise, 2), disabled=True)
        saved = st.form_submit_button("Save changes", type="primary", icon=":material/save:")
    if saved:
        try:
            services.finance.update_invoice(ctx, inv.id, InvoiceDraft(number, customer, issue, due, _paise(amount)))
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(f"Invoice {md(number.strip())} updated.")
            st.rerun()

    with st.popover("Delete invoice", icon=":material/delete:"):
        st.write(
            f"Delete invoice {md(inv.invoice_number)} and its payment records? Income transactions already in your "
            "records are kept, but are no longer linked to it."
        )
        if st.button("Yes, delete invoice", key=f"fin_del_inv_{inv.id}", type="primary"):
            services.finance.delete_invoice(ctx, inv.id)
            flash(f"Invoice {md(inv.invoice_number)} deleted.")
            st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        "Invoices & payments",
        "Track what customers owe you. Outstanding and overdue amounts are calculated automatically.",
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_invoices")

    views = services.finance.invoices(ctx)
    summary = receivables_summary(views)
    metrics = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-invoices")
    metrics.metric("Outstanding", money(summary.outstanding_paise), border=True, help="Unpaid balance of all invoices (calculated).")
    metrics.metric("Overdue", money(summary.overdue_paise), border=True, help="Unpaid balance past its due date (calculated).")
    metrics.metric("Overdue invoices", summary.overdue_count, border=True)
    metrics.metric("Partially paid", summary.partially_paid_count, border=True)
    notice(
        "Invoices are tracked separately from your transactions and are never added to revenue. Revenue comes "
        "only from income transactions, so nothing is counted twice.",
        title="How invoices are counted",
        tone="info",
    )

    link_suggestions_panel(services, ctx, "invoice")

    editable = can_edit(ctx)
    if not editable:
        st.info(f"You have view-only access as **{ctx.role.label}**.", icon=":material/lock:")
    tab_names = ["All invoices"] + (["Add invoice", "Record payment", "Edit or delete"] if editable else [])
    tabs = st.tabs(tab_names)

    with tabs[0]:
        if views:
            _list_tab(services, ctx, views)
        else:
            empty_state(
                f"No invoices in {ctx.business.name}",
                "Invoices belong to one business. Add one here, or switch business in the sidebar to see others.",
                glyph="₹",
            )
    if not editable:
        return
    with tabs[1]:
        if state.has_demo and ctx.business.is_sample:
            sample_notice("add your own invoices")
        elif state.has_demo:
            st.warning("Remove the DEMO DATA before adding your own invoices, so demo and real figures never mix.", icon=":material/warning:")
        else:
            _add_tab(services, ctx)
    with tabs[2]:
        _payment_tab(services, ctx, views)
    with tabs[3]:
        if views:
            _edit_tab(services, ctx, views)
        else:
            st.caption("No invoices to edit.")
