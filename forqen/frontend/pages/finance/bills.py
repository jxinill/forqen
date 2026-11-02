"""Bills to pay: what the business owes its suppliers, grouped by supplier with the oldest due first, and the ways to
add bills (by hand or from a CSV or Excel file), record payments and link bills to the expense transactions that
paid them."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.money import money_view
from forqen.modules.finance.bill_importer import (
    BillRowStatus,
    build_rows,
    guess_mapping,
    template_csv,
    validate_bill_rows,
)
from forqen.modules.finance.bill_importer import FIELDS as BILL_FIELDS
from forqen.modules.finance.bills import BillCategory, BillDraft, BillStatus, BillView, signed_paise
from forqen.modules.finance.money import parse_amount
from forqen.services.auth import BusinessContext
from forqen.services.importing.tables import read_table

from ...design.components import empty_state, page_header, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from ..inventory.bill_photo import add_from_photo
from .common import link_suggestions_panel, can_edit, finance_eyebrow, money

KEY = "fin_bills"


def _summary(services: AppServices, ctx: BusinessContext) -> None:
    p = services.finance.payables(ctx)
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-payables")
    with money_view((p.owed_paise, p.overdue_paise, p.due_this_week_paise, p.due_next_30_days_paise)):
        row.metric("You owe", money(p.owed_paise), border=True, help=f"Unpaid balance of {p.open_bills} open bill(s).")
        row.metric("Overdue", money(p.overdue_paise), border=True, help=f"{p.overdue_bills} bill(s) past their due date.")
        row.metric("Due this week", money(p.due_this_week_paise), border=True, help="Due from today to Sunday, not yet overdue.")
        row.metric("Due in the next 30 days", money(p.due_next_30_days_paise), border=True,
                   help="Due from today to 30 days from today, not yet overdue (includes this week).")  # fmt: skip
    if not p.by_supplier:
        empty_state("Nothing to pay", "No supplier bill is waiting to be paid.", glyph="✓")
        return
    section_title("By supplier", badge_html="")
    st.caption("Oldest due date first. Bills are what you owe; they are not expenses until a payment is made.")
    with money_view(v.outstanding_paise for s in p.by_supplier for v in s.bills):
        st.dataframe(pd.DataFrame([{"Supplier": s.supplier_name, "Owed": money(s.owed_paise),
                                    "Overdue": money(s.overdue_paise) if s.overdue_paise else "—", "Oldest due": s.oldest_due,
                                    "Open bills": len(s.bills)} for s in p.by_supplier]),
                     hide_index=True, width="stretch",
                     column_config={"Oldest due": st.column_config.DateColumn("Oldest due", format="DD MMM YYYY")})  # fmt: skip
        st.dataframe(pd.DataFrame([{"Supplier": v.bill.supplier_name, "Bill": v.bill.bill_number, "Bill date": v.bill.bill_date,
                                    "Due": v.bill.due_date, "Amount": money(v.bill.amount_paise), "Paid": money(v.paid_paise),
                                    "Outstanding": money(v.outstanding_paise), "Status": v.status.label,
                                    "Days overdue": str(v.days_overdue) if v.days_overdue else "—", "Category": v.bill.category.label}
                                   for s in p.by_supplier for v in s.bills]), hide_index=True, width="stretch",
                     column_config={"Bill date": st.column_config.DateColumn("Bill date", format="DD MMM YYYY"),
                                    "Due": st.column_config.DateColumn("Due", format="DD MMM YYYY")})  # fmt: skip


def _add_bill(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    with st.expander("Add bill", icon=":material/add:"):
        names = sorted({s.name for s in services.parties.suppliers(ctx)}, key=str.lower)
        left, right = st.columns(2)
        supplier = left.selectbox("Supplier", names, index=None, accept_new_options=True, placeholder="Choose or type a new supplier",
                                  key=f"{KEY}_supplier")  # fmt: skip
        bill_date = right.date_input("Bill date", value=today, max_value=today, format="DD/MM/YYYY", key=f"{KEY}_date")
        suggested = services.finance.suggested_due_date(ctx, supplier or "", bill_date)
        with st.form(f"{KEY}_add", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            number = left.text_input("Bill number", max_chars=60)
            due = right.date_input("Due date", value=suggested, min_value=bill_date, format="DD/MM/YYYY",
                                   help="Suggested from the supplier's credit days (30 days when none are set).")  # fmt: skip
            amount = left.number_input("Amount (₹)", min_value=0.0, step=1.0, format="%.2f")
            category = right.selectbox("Category", list(BillCategory), format_func=lambda c: c.label)
            notes = st.text_area("Notes (optional)", max_chars=500, height=70, help="Kept for your business only. Never sent to an AI service.")
            st.caption("GST (optional). Leave empty if the bill shows no GST or you do not want to record it: the CA pack then "
                       "marks it “tax not recorded”. When filled, taxable value + CGST + SGST (same state) or + IGST (other "
                       "state) + round off must equal the amount.")  # fmt: skip
            gstin = left.text_input("Supplier GSTIN", max_chars=20)
            taxable = right.number_input("Taxable value (₹)", min_value=0.0, step=1.0, format="%.2f", value=None)
            a, b, c, d = st.columns(4)
            cgst = a.number_input("CGST (₹)", min_value=0.0, step=1.0, format="%.2f", value=None)
            sgst = b.number_input("SGST (₹)", min_value=0.0, step=1.0, format="%.2f", value=None)
            igst = c.number_input("IGST (₹)", min_value=0.0, step=1.0, format="%.2f", value=None)
            round_off = d.number_input("Round off (₹)", min_value=-1.0, max_value=1.0, step=0.01, format="%.2f", value=None, help="As printed on the bill, between −₹1 and +₹1.")
            if st.form_submit_button("Save bill", type="primary"):
                try:
                    tax = [None if v is None else parse_amount(str(v)) for v in (taxable, cgst, sgst, igst)]
                    services.finance.add_bill(ctx, BillDraft(supplier or "", number, bill_date, due, parse_amount(str(amount)),
                                                             category, notes, gstin, *tax, signed_paise(round_off) or 0))  # fmt: skip
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash(f"Bill {number.strip()} from {supplier} saved, due {due:%d %b %Y}.")
                    st.rerun()


def _pay(services: AppServices, ctx: BusinessContext, open_views: list[BillView]) -> None:
    with st.expander("Record a payment or link a transaction", icon=":material/payments:"):
        if not open_views:
            st.caption("No open bills.")
            return
        choice = st.selectbox("Bill", range(len(open_views)), key=f"{KEY}_pay_bill",
                              format_func=lambda n: f"{open_views[n].bill.supplier_name} · {open_views[n].bill.bill_number} · "
                                                    f"{money(open_views[n].outstanding_paise, 2)} due {open_views[n].bill.due_date:%d %b %Y}")  # fmt: skip
        view = open_views[choice]
        link, manual = st.tabs(["Link a transaction", "Record a payment by hand"])
        with link:
            candidates = services.finance.linkable_transactions(ctx, view.bill.id)[:50]
            if not candidates:
                st.caption("No money-out transaction on or after the bill date has an amount left to link.")
            else:
                with st.form(f"{KEY}_link_{view.bill.id}", border=False):
                    pick = st.selectbox("Transaction", range(len(candidates)), format_func=lambda n: (
                        f"{candidates[n][0].date:%d %b %Y} · {candidates[n][0].description or candidates[n][0].category} · "
                        f"{money(candidates[n][1], 2)} not yet linked"))  # fmt: skip
                    st.caption("Links at most what is still due on the bill and what is left of the transaction, so the same money is "
                               "never counted twice.")  # fmt: skip
                    if st.form_submit_button("Link to this bill", type="primary"):
                        try:
                            services.finance.link_bill_transaction(ctx, view.bill.id, candidates[pick][0].id)
                        except ForqenError as exc:
                            st.error(exc.user_message, icon=":material/error:")
                        else:
                            flash(f"Transaction linked to bill {view.bill.bill_number}.")
                            st.rerun()
        with manual:
            with st.form(f"{KEY}_manual_{view.bill.id}", border=False):
                left, right = st.columns(2)
                amount = left.number_input("Amount (₹)", min_value=0.0, value=view.outstanding_paise / 100, step=1.0, format="%.2f")
                when = right.date_input("Paid on", value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
                note = st.text_input("Note (optional)", max_chars=200, placeholder="e.g. paid in cash")
                st.caption("Use this for money that is not in your imported bank records, so it is not counted twice.")
                if st.form_submit_button("Record payment", type="primary"):
                    try:
                        services.finance.record_bill_payment(ctx, view.bill.id, amount_paise=parse_amount(str(amount)), payment_date=when, note=note)
                    except (ForqenError, ValueError) as exc:
                        st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                    else:
                        flash(f"Payment recorded on bill {view.bill.bill_number}.")
                        st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander("Import bills from a CSV or Excel file", icon=":material/upload_file:"):
        st.markdown("One row per bill: " + ", ".join(f"**{f.label.lower()}**" if f.required else f.label.lower() for f in BILL_FIELDS) + ".")
        st.download_button("Download an example file", template_csv(), file_name="forqen_bills_example.csv", mime="text/csv",
                           icon=":material/download:")  # fmt: skip
        uploaded = st.file_uploader("Bills file", type=["csv", "xlsx"], key=f"{KEY}_file")
        if uploaded is None:
            return
        try:
            table = read_table(uploaded.getvalue(), uploaded.name)
            guessed = guess_mapping(table.columns)
            options = [None, *table.columns]
            cols = st.columns(len(BILL_FIELDS))
            mapping = {f.key: cols[n].selectbox(f.label + (" *" if f.required else ""), options,
                                                index=options.index(guessed[f.key]), key=f"{KEY}_map_{f.key}",
                                                format_func=lambda c: "—" if c is None else str(c))
                       for n, f in enumerate(BILL_FIELDS)}  # fmt: skip
            existing, credit_days = services.finance.bill_import_context(ctx)
            report = validate_bill_rows(build_rows(table, mapping), services.finance.today(), existing=existing, credit_days=credit_days)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        st.caption(f"{report.count(BillRowStatus.READY)} ready · {report.count(BillRowStatus.DUPLICATE)} duplicate(s) skipped · "
                   f"{report.count(BillRowStatus.ERROR)} error(s) skipped")  # fmt: skip
        st.dataframe(pd.DataFrame([{"Row": c.row, "Status": c.status.label, "Supplier": c.draft.supplier_name if c.draft else "",
                                    "Bill": c.draft.bill_number if c.draft else "", "Due": c.draft.due_date if c.draft else None,
                                    "Amount": money(c.draft.amount_paise, 2) if c.draft else "", "Notes": " ".join(c.messages)}
                                   for c in report.checks]), hide_index=True, width="stretch")  # fmt: skip
        if report.ready and st.button(f"Import {len(report.ready)} bill(s)", type="primary", key=f"{KEY}_import_go"):
            try:
                count = services.finance.import_bills(ctx, report, source_name=uploaded.name)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.session_state.pop(f"{KEY}_file", None)
                flash(f"Imported {count} bill(s) from {uploaded.name}.")
                st.rerun()


def _credit_days(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander("Supplier credit days", icon=":material/schedule:"):
        suppliers = services.parties.suppliers(ctx)
        if not suppliers:
            st.caption("No suppliers yet.")
            return
        with st.form(f"{KEY}_credit", border=False):
            left, right = st.columns(2)
            pick = left.selectbox("Supplier", range(len(suppliers)), format_func=lambda n: suppliers[n].name
                                  + (f" ({suppliers[n].credit_days} days)" if suppliers[n].credit_days is not None else ""))  # fmt: skip
            days = right.number_input("Credit days (empty for none)", min_value=0, max_value=365, value=None, step=1)
            st.caption("Used to suggest the due date of this supplier's bills.")
            if st.form_submit_button("Save credit days"):
                try:
                    services.parties.set_credit_days(ctx, suppliers[pick].id, None if days is None else int(days))
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"Credit days saved for {suppliers[pick].name}.")
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Bills to pay", "What you owe your suppliers, oldest due first.", eyebrow=finance_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    _summary(services, ctx)
    link_suggestions_panel(services, ctx, "bill")
    views = services.finance.bills(ctx)
    if can_edit(ctx):
        section_title("Add and pay bills")
        add_from_photo(services, ctx, credit_default=True)
        _add_bill(services, ctx)
        _pay(services, ctx, sorted((v for v in views if v.outstanding_paise > 0), key=lambda v: (v.bill.due_date, v.bill.id)))
        _import(services, ctx)
        _credit_days(services, ctx)
    paid = [v for v in views if v.status is BillStatus.PAID]
    if paid:
        with st.expander(f"Paid bills ({len(paid)})", icon=":material/task_alt:"):
            recent = sorted(paid, key=lambda v: v.last_paid or date.min, reverse=True)[:200]
            st.dataframe(pd.DataFrame([{"Supplier": v.bill.supplier_name, "Bill": v.bill.bill_number, "Amount": money(v.bill.amount_paise, 2),
                                        "Due": v.bill.due_date, "Paid on": v.last_paid,
                                        "Days late": str(max(0, (v.last_paid - v.bill.due_date).days)) if v.last_paid else "—"}
                                       for v in recent]), hide_index=True, width="stretch")  # fmt: skip
    st.caption(md("Bill notes are kept for your business only and are never sent to an AI service."))


__all__ = ["render"]
