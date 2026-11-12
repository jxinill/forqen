"""Customers: shared customer records with what each has bought (Sales booked)."""

from __future__ import annotations

from forqen.i18n import tr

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
from ..shell import wants_create


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander(tr("sales.customers.add_customer"), icon=":material/person_add:", expanded=wants_create("customer")):
        with st.form("sales_add_customer", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            name = left.text_input(tr("sales.customers.name"), max_chars=120)
            kind = right.selectbox(tr("sales.customers.type"), list(CustomerType), index=list(CustomerType).index(CustomerType.NOT_SET),
                                   format_func=lambda t: str(t.label))  # fmt: skip
            phone = left.text_input(tr("sales.customers.phone_optional"), max_chars=30)
            city = right.text_input(tr("sales.customers.city_optional"), max_chars=80)
            whatsapp = left.text_input(tr("sales.customers.whatsapp_number_optional"), max_chars=20, placeholder="98765 43210",
                                       help=tr("sales.customers.an_indian_mobile_number_used_for"))
            saved = st.form_submit_button(tr("sales.customers.save_customer"), type="primary")
        if saved:
            try:
                normalise_whatsapp(whatsapp)  # checked before the customer is created
                customer_id = services.parties.create_customer(ctx, CustomerDraft(name, phone, city, kind))
                if whatsapp.strip():
                    services.parties.set_whatsapp(ctx, customer_id, whatsapp)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("sales.customers.customer_added", strip=name.strip()))
                st.rerun()


def _billing_form(services: AppServices, ctx: BusinessContext) -> None:
    customers = services.parties.customers(ctx)
    if not customers:
        return
    with st.expander(tr("sales.customers.billing_details_for_invoices"), icon=":material/home_work:"):
        pick = st.selectbox(tr("sales.customers.customer"), range(len(customers)), format_func=lambda n: str(customers[n].name), key="sales_billing_customer")
        c = customers[pick]
        with st.form(f"sales_billing_{c.id}", border=False):
            address = st.text_area(tr("sales.customers.billing_address"), value=c.billing_address, max_chars=300, height=80)
            left, right = st.columns(2)
            states = ["", *STATE_NAMES]
            state = left.selectbox(tr("sales.customers.state"), states, index=states.index(c.state) if c.state in states else 0,
                                   format_func=lambda s: str(s or tr("sales.customers.choose_a_state")))  # fmt: skip
            gstin = right.text_input(tr("sales.customers.gstin_optional"), value=c.gstin, max_chars=15)
            if st.form_submit_button(tr("sales.customers.save_billing_details"), type="primary"):
                try:
                    services.parties.set_billing(ctx, c.id, address=address, state=state, gstin=gstin)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("sales.customers.billing_details_saved_for", name=c.name))
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None, *, table: bool = True) -> None:
    """Customers: adding one, billing details, and the table (Sales → Customers draws its own list and leaves it out)."""
    page_header(tr("sales.customers.customers"), tr("sales.customers.who_buys_from_you_shared_with"), eyebrow=sales_eyebrow(ctx))
    if ctx is None:
        empty_state(tr("sales.customers.no_business_selected"), tr("sales.customers.you_are_not_a_member_of"))
        return
    show_flash()
    demo_banner(services, ctx, key="sales_customers")
    if can_edit(ctx) or ctx.can(Permission.FINANCE_EDIT):
        if can_edit(ctx):
            _add_form(services, ctx)
        _billing_form(services, ctx)
    if not table:
        return
    customers = {c.id: c for c in services.parties.customers(ctx)}
    summary = services.sales.customer_summary(ctx)
    if not customers and services.sales.data_state(ctx).is_empty:
        empty_sales(services, ctx, key="sales_customers", title=tr("sales.customers.no_customers_yet"))
        return

    report = services.parties.link_report(ctx)
    if report.name_variants:
        notice(tr("sales.customers.these_customer_names_differ_only_by")
               + "; ".join(" / ".join(f"“{n}”" for n in group) for group in report.name_variants) + ".",
               title=tr("sales.customers.possible_duplicates_not_merged"), tone="warning")  # fmt: skip

    rows = []
    for s in summary:
        c = customers.get(s.customer_id) if s.customer_id is not None else None
        rows.append({
            tr("sales.customers.customer"): s.name, tr("sales.customers.type"): c.customer_type.label if c else "—", tr("sales.customers.city"): (c.city if c else "") or "—",
            tr("sales.customers.phone"): (c.phone if c else "") or "—", tr("sales.customers.orders"): s.orders, tr("sales.customers.total_bought_sales_booked"): s.booked_paise / 100,
            tr("sales.customers.last_order"): s.last_order,
        })  # fmt: skip
    st.caption(tr("sales.customers.customer_record_s", customers=len(customers)) + (tr("sales.customers.walk_in_and_counter_sales_are") if any(
        s.customer_id is None for s in summary) else ""))  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=480,
                 column_config={tr("sales.customers.total_bought_sales_booked"): st.column_config.NumberColumn(format="₹%.2f"),
                                tr("sales.customers.last_order"): st.column_config.DateColumn(format="DD/MM/YYYY")})  # fmt: skip
    if not summary or all(s.orders == 0 for s in summary):
        st.caption(tr("sales.customers.no_orders_yet_total_bought", value=money(0)))
