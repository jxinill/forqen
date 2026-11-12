"""Bills to pay: what the business owes its suppliers, grouped by supplier with the oldest due first, and the ways to
add bills (by hand or from a CSV or Excel file), record payments and link bills to the expense transactions that
paid them."""

from __future__ import annotations

from forqen.i18n import tr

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

from ...design.components import empty_state, page_header, plain_page, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from ..inventory.bill_photo import add_from_photo
from .common import link_suggestions_panel, can_edit, finance_eyebrow, money
from ..shell import wants_create

KEY = "fin_bills"


def _summary(services: AppServices, ctx: BusinessContext) -> None:
    p = services.finance.payables(ctx)
    row = st.container(horizontal=True, wrap=True, gap="medium", key="fq-metrics-payables")
    with money_view((p.owed_paise, p.overdue_paise, p.due_this_week_paise, p.due_next_30_days_paise)):
        row.metric(tr("finance.bills.you_owe"), money(p.owed_paise), border=True, help=tr("finance.bills.unpaid_balance_of_open_bill_s", open_bills=p.open_bills))
        row.metric(tr("finance.bills.overdue"), money(p.overdue_paise), border=True, help=tr("finance.bills.bill_s_past_their_due_date", overdue_bills=p.overdue_bills))
        row.metric(tr("finance.bills.due_this_week"), money(p.due_this_week_paise), border=True, help=tr("finance.bills.due_from_today_to_sunday_not"))
        row.metric(tr("finance.bills.due_in_the_next_30_days"), money(p.due_next_30_days_paise), border=True,
                   help=tr("finance.bills.due_from_today_to_30_days"))  # fmt: skip
    if not p.by_supplier:
        empty_state(tr("finance.bills.nothing_to_pay"), tr("finance.bills.no_supplier_bill_is_waiting_to"), glyph="✓")
        return
    section_title(tr("finance.bills.by_supplier"), badge_html="")
    st.caption(tr("finance.bills.oldest_due_date_first_bills_are"))
    with money_view(v.outstanding_paise for s in p.by_supplier for v in s.bills):
        st.dataframe(pd.DataFrame([{tr("finance.bills.supplier"): s.supplier_name, tr("finance.bills.owed"): money(s.owed_paise),
                                    tr("finance.bills.overdue"): money(s.overdue_paise) if s.overdue_paise else "—", tr("finance.bills.oldest_due"): s.oldest_due,
                                    tr("finance.bills.open_bills"): len(s.bills)} for s in p.by_supplier]),
                     hide_index=True, width="stretch",
                     column_config={tr("finance.bills.oldest_due"): st.column_config.DateColumn(tr("finance.bills.oldest_due"), format="DD MMM YYYY")})  # fmt: skip
        st.dataframe(pd.DataFrame([{tr("finance.bills.supplier"): v.bill.supplier_name, tr("finance.bills.bill"): v.bill.bill_number, tr("finance.bills.bill_date"): v.bill.bill_date,
                                    tr("finance.bills.due"): v.bill.due_date, tr("finance.bills.amount"): money(v.bill.amount_paise), tr("finance.bills.paid"): money(v.paid_paise),
                                    tr("finance.bills.outstanding"): money(v.outstanding_paise), tr("finance.bills.status"): v.status.label,
                                    tr("finance.bills.days_overdue"): str(v.days_overdue) if v.days_overdue else "—", tr("finance.bills.category"): v.bill.category.label}
                                   for s in p.by_supplier for v in s.bills]), hide_index=True, width="stretch",
                     column_config={tr("finance.bills.bill_date"): st.column_config.DateColumn(tr("finance.bills.bill_date"), format="DD MMM YYYY"),
                                    tr("finance.bills.due"): st.column_config.DateColumn(tr("finance.bills.due"), format="DD MMM YYYY")})  # fmt: skip


def _add_bill(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    with st.expander(tr("finance.bills.add_bill"), icon=":material/add:", expanded=wants_create("bill")):
        names = sorted({s.name for s in services.parties.suppliers(ctx)}, key=str.lower)
        left, right = st.columns(2)
        supplier = left.selectbox(tr("finance.bills.supplier"), names, index=None, accept_new_options=True, placeholder=tr("finance.bills.choose_or_type_a_new_supplier"),
                                  key=f"{KEY}_supplier")  # fmt: skip
        bill_date = right.date_input(tr("finance.bills.bill_date"), value=today, max_value=today, format="DD/MM/YYYY", key=f"{KEY}_date")
        suggested = services.finance.suggested_due_date(ctx, supplier or "", bill_date)
        with st.form(f"{KEY}_add", border=False, clear_on_submit=True):
            left, right = st.columns(2)
            number = left.text_input(tr("finance.bills.bill_number"), max_chars=60)
            due = right.date_input(tr("finance.bills.due_date"), value=suggested, min_value=bill_date, format="DD/MM/YYYY",
                                   help=tr("finance.bills.suggested_from_the_supplier_s_credit"))  # fmt: skip
            amount = left.number_input(tr("finance.bills.amount_2"), min_value=0.0, step=1.0, format="%.2f")
            category = right.selectbox(tr("finance.bills.category"), list(BillCategory), format_func=lambda c: str(c.label))
            notes = st.text_area(tr("finance.bills.notes_optional"), max_chars=500, height=70, help=tr("finance.bills.kept_for_your_business_only_never"))
            st.caption(tr("finance.bills.gst_optional_leave_empty_if_the"))  # fmt: skip
            gstin = left.text_input(tr("finance.bills.supplier_gstin"), max_chars=20)
            taxable = right.number_input(tr("finance.bills.taxable_value"), min_value=0.0, step=1.0, format="%.2f", value=None)
            a, b, c, d = st.columns(4)
            cgst = a.number_input(tr("finance.bills.cgst"), min_value=0.0, step=1.0, format="%.2f", value=None)
            sgst = b.number_input(tr("finance.bills.sgst"), min_value=0.0, step=1.0, format="%.2f", value=None)
            igst = c.number_input(tr("finance.bills.igst"), min_value=0.0, step=1.0, format="%.2f", value=None)
            round_off = d.number_input(tr("finance.bills.round_off"), min_value=-1.0, max_value=1.0, step=0.01, format="%.2f", value=None, help=tr("finance.bills.as_printed_on_the_bill_between"))
            if st.form_submit_button(tr("finance.bills.save_bill"), type="primary"):
                try:
                    tax = [None if v is None else parse_amount(str(v)) for v in (taxable, cgst, sgst, igst)]
                    services.finance.add_bill(ctx, BillDraft(supplier or "", number, bill_date, due, parse_amount(str(amount)),
                                                             category, notes, gstin, *tax, signed_paise(round_off) or 0))  # fmt: skip
                except (ForqenError, ValueError) as exc:
                    st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                else:
                    flash(tr("finance.bills.bill_from_saved_due", strip=number.strip(), supplier=supplier, due=due))
                    st.rerun()


def _pay(services: AppServices, ctx: BusinessContext, open_views: list[BillView]) -> None:
    with st.expander(tr("finance.bills.record_a_payment_or_link_a"), icon=":material/payments:"):
        if not open_views:
            st.caption(tr("finance.bills.no_open_bills"))
            return
        choice = st.selectbox(tr("finance.bills.bill"), range(len(open_views)), key=f"{KEY}_pay_bill",
                              format_func=lambda n: str(tr("finance.bills.due_2", supplier_name=open_views[n].bill.supplier_name, bill_number=open_views[n].bill.bill_number, outstanding_paise=money(open_views[n].outstanding_paise, 2), due_date=open_views[n].bill.due_date)))  # fmt: skip
        view = open_views[choice]
        link, manual = st.tabs([tr("finance.bills.link_a_transaction"), tr("finance.bills.record_a_payment_by_hand")])
        with link:
            candidates = services.finance.linkable_transactions(ctx, view.bill.id)[:50]
            if not candidates:
                st.caption(tr("finance.bills.no_money_out_transaction_on_or"))
            else:
                with st.form(f"{KEY}_link_{view.bill.id}", border=False):
                    pick = st.selectbox(tr("finance.bills.transaction"), range(len(candidates)), format_func=lambda n: (
                        str(tr("finance.bills.not_yet_linked", date=candidates[n][0].date, value=candidates[n][0].description or candidates[n][0].category, value2=money(candidates[n][1], 2)))))  # fmt: skip
                    st.caption(tr("finance.bills.links_at_most_what_is_still"))  # fmt: skip
                    if st.form_submit_button(tr("finance.bills.link_to_this_bill"), type="primary"):
                        try:
                            services.finance.link_bill_transaction(ctx, view.bill.id, candidates[pick][0].id)
                        except ForqenError as exc:
                            st.error(exc.user_message, icon=":material/error:")
                        else:
                            flash(tr("finance.bills.transaction_linked_to_bill", bill_number=view.bill.bill_number))
                            st.rerun()
        with manual:
            with st.form(f"{KEY}_manual_{view.bill.id}", border=False):
                left, right = st.columns(2)
                amount = left.number_input(tr("finance.bills.amount_2"), min_value=0.0, value=view.outstanding_paise / 100, step=1.0, format="%.2f")
                when = right.date_input(tr("finance.bills.paid_on"), value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
                note = st.text_input(tr("finance.bills.note_optional"), max_chars=200, placeholder=tr("finance.bills.e_g_paid_in_cash"))
                st.caption(tr("finance.bills.use_this_for_money_that_is"))
                if st.form_submit_button(tr("finance.bills.record_payment"), type="primary"):
                    try:
                        services.finance.record_bill_payment(ctx, view.bill.id, amount_paise=parse_amount(str(amount)), payment_date=when, note=note)
                    except (ForqenError, ValueError) as exc:
                        st.error(getattr(exc, "user_message", str(exc)), icon=":material/error:")
                    else:
                        flash(tr("finance.bills.payment_recorded_on_bill", bill_number=view.bill.bill_number))
                        st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander(tr("finance.bills.import_bills_from_a_csv_or"), icon=":material/upload_file:"):
        st.markdown(tr("finance.bills.one_row_per_bill") + ", ".join(f"**{f.label.lower()}**" if f.required else f.label.lower() for f in BILL_FIELDS) + ".")
        st.download_button(tr("finance.bills.download_an_example_file"), template_csv(), file_name="forqen_bills_example.csv", mime="text/csv",
                           icon=":material/download:")  # fmt: skip
        uploaded = st.file_uploader(tr("finance.bills.bills_file"), type=["csv", "xlsx"], key=f"{KEY}_file")
        if uploaded is None:
            return
        try:
            table = read_table(uploaded.getvalue(), uploaded.name)
            guessed = guess_mapping(table.columns)
            options = [None, *table.columns]
            cols = st.columns(len(BILL_FIELDS))
            mapping = {f.key: cols[n].selectbox(f.label + (" *" if f.required else ""), options,
                                                index=options.index(guessed[f.key]), key=f"{KEY}_map_{f.key}",
                                                format_func=lambda c: str("—" if c is None else str(c)))
                       for n, f in enumerate(BILL_FIELDS)}  # fmt: skip
            existing, credit_days = services.finance.bill_import_context(ctx)
            report = validate_bill_rows(build_rows(table, mapping), services.finance.today(), existing=existing, credit_days=credit_days)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        st.caption(tr("finance.bills.ready_duplicate_s_skipped_error_s", READY=report.count(BillRowStatus.READY), DUPLICATE=report.count(BillRowStatus.DUPLICATE), ERROR=report.count(BillRowStatus.ERROR)))  # fmt: skip
        st.dataframe(pd.DataFrame([{tr("finance.bills.row"): c.row, tr("finance.bills.status"): c.status.label, tr("finance.bills.supplier"): c.draft.supplier_name if c.draft else "",
                                    tr("finance.bills.bill"): c.draft.bill_number if c.draft else "", tr("finance.bills.due"): c.draft.due_date if c.draft else None,
                                    tr("finance.bills.amount"): money(c.draft.amount_paise, 2) if c.draft else "", tr("finance.bills.notes"): " ".join(c.messages)}
                                   for c in report.checks]), hide_index=True, width="stretch")  # fmt: skip
        if report.ready and st.button(tr("finance.bills.import_bill_s", ready=len(report.ready)), type="primary", key=f"{KEY}_import_go"):
            try:
                count = services.finance.import_bills(ctx, report, source_name=uploaded.name)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.session_state.pop(f"{KEY}_file", None)
                flash(tr("finance.bills.imported_bill_s_from", count=count, name=uploaded.name))
                st.rerun()


def _credit_days(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander(tr("finance.bills.supplier_credit_days"), icon=":material/schedule:"):
        suppliers = services.parties.suppliers(ctx)
        if not suppliers:
            st.caption(tr("finance.bills.no_suppliers_yet"))
            return
        with st.form(f"{KEY}_credit", border=False):
            left, right = st.columns(2)
            pick = left.selectbox(tr("finance.bills.supplier"), range(len(suppliers)), format_func=lambda n: str(suppliers[n].name
                                  + (tr("finance.bills.days", credit_days=suppliers[n].credit_days) if suppliers[n].credit_days is not None else "")))  # fmt: skip
            days = right.number_input(tr("finance.bills.credit_days_empty_for_none"), min_value=0, max_value=365, value=None, step=1)
            st.caption(tr("finance.bills.used_to_suggest_the_due_date"))
            if st.form_submit_button(tr("finance.bills.save_credit_days")):
                try:
                    services.parties.set_credit_days(ctx, suppliers[pick].id, None if days is None else int(days))
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("finance.bills.credit_days_saved_for", name=suppliers[pick].name))
                    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None, *, summary: bool = True) -> None:
    """Bills to pay; Payments → To pay draws its own figures above and leaves out the summary (summary=False)."""
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("finance.bills.bills_to_pay"), tr("finance.bills.what_you_owe_your_suppliers_oldest"), eyebrow=finance_eyebrow(ctx))
    if ctx is None:
        empty_state(tr("finance.bills.no_business_selected"), tr("finance.bills.you_are_not_a_member_of"))
        return
    show_flash()
    if summary:
        _summary(services, ctx)
    link_suggestions_panel(services, ctx, "bill")
    views = services.finance.bills(ctx)
    if can_edit(ctx):
        section_title(tr("finance.bills.add_and_pay_bills"))
        add_from_photo(services, ctx, credit_default=True)
        _add_bill(services, ctx)
        _pay(services, ctx, sorted((v for v in views if v.outstanding_paise > 0), key=lambda v: (v.bill.due_date, v.bill.id)))
        _import(services, ctx)
        _credit_days(services, ctx)
    paid = [v for v in views if v.status is BillStatus.PAID]
    if paid:
        with st.expander(tr("finance.bills.paid_bills", paid=len(paid)), icon=":material/task_alt:"):
            recent = sorted(paid, key=lambda v: v.last_paid or date.min, reverse=True)[:200]
            st.dataframe(pd.DataFrame([{tr("finance.bills.supplier"): v.bill.supplier_name, tr("finance.bills.bill"): v.bill.bill_number, tr("finance.bills.amount"): money(v.bill.amount_paise, 2),
                                        tr("finance.bills.due"): v.bill.due_date, tr("finance.bills.paid_on"): v.last_paid,
                                        tr("finance.bills.days_late"): str(max(0, (v.last_paid - v.bill.due_date).days)) if v.last_paid else "—"}
                                       for v in recent]), hide_index=True, width="stretch")  # fmt: skip
    st.caption(md(tr("finance.bills.bill_notes_are_kept_for_your")))


__all__ = ["render"]
