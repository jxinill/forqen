"""Customers: shared customer records with what each has bought (Sales booked)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.gst import STATE_NAMES
from forqen.models.identity import Permission
from forqen.models.parties import CustomerDraft, CustomerType
from forqen.models.payments import normalise_whatsapp
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header
from ...state import flash, show_flash
from .common import can_edit, demo_banner, empty_sales, money, sales_eyebrow


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander("Add customer", icon=":material/person_add:"):
        with st.form("sales_add_customer", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input("Name", max_chars=120)
            kind = right.selectbox("Type", list(CustomerType), index=list(CustomerType).index(CustomerType.NOT_SET),
                                   format_func=lambda t: t.label)  # fmt: skip
            phone = left.text_input("Phone (optional)", max_chars=30)
            city = right.text_input("City (optional)", max_chars=80)
            whatsapp = left.text_input("WhatsApp number (optional)", max_chars=20, placeholder="98765 43210",
                                       help="An Indian mobile number, used for payment reminders that you send yourself.")
            saved = st.form_submit_button("Save customer", type="primary")
        if saved:
            try:
                normalise_whatsapp(whatsapp)  # checked before the customer is created
                customer_id = services.parties.create_customer(ctx, CustomerDraft(name, phone, city, kind))
                if whatsapp.strip():
                    services.parties.set_whatsapp(ctx, customer_id, whatsapp)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Customer {name.strip()} added.")
                st.rerun()


def _billing_form(services: AppServices, ctx: BusinessContext) -> None:
    customers = services.parties.customers(ctx)
    if not customers:
        return
    with st.expander("Billing details for invoices", icon=":material/home_work:"):
        pick = st.selectbox("Customer", range(len(customers)), format_func=lambda n: customers[n].name, key="sales_billing_customer")
        c = customers[pick]
        with st.form(f"sales_billing_{c.id}", border=False):
            address = st.text_area("Billing address", value=c.billing_address, max_chars=300, height=80)
            left, right = st.columns(2)
            states = ["", *STATE_NAMES]
            state = left.selectbox("State", states, index=states.index(c.state) if c.state in states else 0,
                                   format_func=lambda s: s or "Choose a state")  # fmt: skip
            gstin = right.text_input("GSTIN (optional)", value=c.gstin, max_chars=15)
            if st.form_submit_button("Save billing details", type="primary"):
                try:
                    services.parties.set_billing(ctx, c.id, address=address, state=state, gstin=gstin)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"Billing details saved for {c.name}.")
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Customers", "Who buys from you. Shared with Finance invoices. Figures are Sales booked.", eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    demo_banner(services, ctx, key="sales_customers")
    if can_edit(ctx) or ctx.can(Permission.FINANCE_EDIT):
        if can_edit(ctx):
            _add_form(services, ctx)
        _billing_form(services, ctx)
    customers = {c.id: c for c in services.parties.customers(ctx)}
    summary = services.sales.customer_summary(ctx)
    if not customers and services.sales.data_state(ctx).is_empty:
        empty_sales(services, ctx, key="sales_customers", title="No customers yet")
        return

    report = services.parties.link_report(ctx)
    if report.name_variants:
        notice("These customer names differ only by capital letters or spaces. Forqen keeps them separate rather than guess: "
               + "; ".join(" / ".join(f"“{n}”" for n in group) for group in report.name_variants) + ".",
               title="Possible duplicates, not merged", tone="warning")  # fmt: skip

    rows = []
    for s in summary:
        c = customers.get(s.customer_id) if s.customer_id is not None else None
        rows.append({
            "Customer": s.name, "Type": c.customer_type.label if c else "—", "City": (c.city if c else "") or "—",
            "Phone": (c.phone if c else "") or "—", "Orders": s.orders, "Total bought (Sales booked)": s.booked_paise / 100,
            "Last order": s.last_order,
        })  # fmt: skip
    st.caption(f"{len(customers):,} customer record(s)" + (" · walk-in and counter sales are shown as one row" if any(
        s.customer_id is None for s in summary) else ""))  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=480,
                 column_config={"Total bought (Sales booked)": st.column_config.NumberColumn(format="₹%.2f"),
                                "Last order": st.column_config.DateColumn(format="DD/MM/YYYY")})  # fmt: skip
    if not summary or all(s.orders == 0 for s in summary):
        st.caption(f"No orders yet. Total bought {money(0)}.")
